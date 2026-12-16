"""The rules engine: match a record to a hook call and evaluate it (loom-myg3).

This half evaluates. A condition tree is read in three-valued logic: True,
False or None for unknown. A rule fires when some binding from its now
patterns makes the tree True. It reads unknown when none is True and some
are None.

Standard library only.
"""
import dataclasses
import fnmatch
import json
import os
import re
import sys
import time
import uuid

_PLUGIN = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..")
for _p in (_PLUGIN, os.path.join(_PLUGIN, "spine")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from . import cond, facts, probes, ruleset, watch  # noqa: E402

BOUNDARY = {"PreToolUse": "tool", "PreCompact": "compact",
            "SessionStart": "session-start", "Stop": "stop",
            "SubagentStop": "subagent-stop"}

# An enforced oblige refuses the same boundary this many times running, then
# lets the next try through, so a duty the agent can't meet never wedges it.
GIVE_UP = 2


def refusals_path(repo_key):
    """The file that counts each oblige rule's refusals in a row."""
    import log
    return os.path.join(log.state_dir(repo_key), "oblige.json")


class _Refusals:
    """Refusal counts keyed by session, then rule. Read once, written once.

    A failure to read starts from zero, and a failure to write is dropped.
    Either way the worst case is one refusal too many or too few."""

    def __init__(self, repo_key):
        self.path = refusals_path(repo_key) if repo_key else None
        self.data, self.dirty = None, False

    def _load(self):
        if self.data is None:
            self.data = {}
            try:
                with open(self.path, encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    self.data = d
            except (OSError, ValueError, TypeError):
                pass
        return self.data

    def get(self, sid, rule):
        if self.path is None:
            return 0
        n = self._load().get(sid or "", {}).get(rule, 0)
        return n if isinstance(n, int) else 0

    def set(self, sid, rule, n):
        if self.path is None:
            return
        data = self._load()
        row = data.get(sid or "")
        row = row if isinstance(row, dict) else {}
        if n:
            row[rule] = n
        else:
            if rule not in row:
                return
            del row[rule]
        if row:
            data[sid or ""] = row
        else:
            data.pop(sid or "", None)
        self.dirty = True

    def save(self):
        if not self.dirty:
            return
        try:
            os.makedirs(os.path.dirname(self.path), mode=0o700,
                        exist_ok=True)
            tmp = "%s.%d.tmp" % (self.path, os.getpid())
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f)
            os.replace(tmp, self.path)
        except OSError:
            pass


@dataclasses.dataclass
class Ctx:
    event: str
    payload: dict
    root: str
    repo_key: str
    start: float
    # Check name to the time.monotonic() its run began. A probe that times
    # an old check's budget reads its start here (recall_budget_short).
    check_starts: dict = dataclasses.field(default_factory=dict)
    # The repo's Loom state, such as adopted or guest. Side facts read it.
    state: str = ""


@dataclasses.dataclass
class Decision:
    rule: str
    mode: str
    fired: object  # True, False or None
    bindings: list
    why: str


@dataclasses.dataclass
class Verdict:
    """What the dispatcher does with the rules' decisions for one hook call.

    BLOCK is (rule_id, line) for an enforced forbid or oblige that fired,
    else None. An oblige gives up after GIVE_UP refusals in a row.
    CONTEXTS is text from enforced nudge and context rules that fired."""
    block: object = None
    contexts: list = dataclasses.field(default_factory=list)
    decisions: list = dataclasses.field(default_factory=list)


def match_boundary(rec, event, payload, root):
    """The first boundary entry of REC that this hook call meets, or None.

    The engine calls this before it reads the event log, so a call no record
    matches costs no log read (F10). Tool and match follow the spine's own
    check matching."""
    import registry
    at = BOUNDARY.get(event)
    payload = payload if isinstance(payload, dict) else {}
    for b in rec.get("boundary") or []:
        if not isinstance(b, dict) or b.get("at") != at:
            continue
        if at != "tool":
            return b
        name = payload.get("tool_name") or ""
        if b.get("tool") is not None and not re.fullmatch(b["tool"], name):
            continue
        m = b.get("match")
        if m is None:
            return b
        kind, _sp, value = m.partition(" ")
        if kind == "command":
            cmd = (payload.get("tool_input") or {}).get("command")
            if name == "Bash" and isinstance(cmd, str) \
                    and re.search(value, cmd):
                return b
        elif any(fnmatch.fnmatch(registry._relative(c, root), value)
                 for c in registry._candidates(payload)):
            return b
    return None


def render_args(binding):
    """Keyword arguments for ruleset.render: the binding plus id, set to the
    first bound value. Messages say {id} where conditions say B (F8)."""
    out = dict(binding)
    if binding and "id" not in out:
        out["id"] = next(iter(binding.values()))
    return out


def _now_patterns(n, negated=False, out=None):
    """Every now pattern that isn't under a not, in tree order."""
    out = [] if out is None else out
    if isinstance(n, dict):
        for k, v in n.items():
            if k == "now" and not negated:
                out.append(v)
            elif k == "not":
                _now_patterns(v, not negated, out)
            elif k in ("all", "any"):
                for c in v:
                    _now_patterns(c, negated, out)
    return out


def _candidates(tree, fb):
    """The bindings a rule is tried on. Each now pattern that matches the
    call extends them. With no now pattern there is one empty binding (F3)."""
    cands = [{}]
    for p in _now_patterns(tree):
        nxt = []
        for b in cands:
            ms = fb.now(p, b)
            for m in ms or [b]:
                if m not in nxt:
                    nxt.append(m)
        cands = nxt
    return cands


def _arg(a, b):
    """A probe argument. A variable the binding lacks is None (F3)."""
    if isinstance(a, str) and a == "_":
        return None
    if isinstance(a, str) and a[:1].isupper():
        return b.get(a)
    return a


def _since(fb, first, second, b):
    marks = [facts.order(t, s) for t, s, _m in fb.occurrences(second, b)]
    if marks:
        mark, strict = max(marks), True
    else:
        start = fb.start()
        if start is None:
            mark = None
        else:
            # start() is a raw (time, seq), never compared as a string (F6).
            mark, strict = facts.order(*start), False
    for t, s, _m in fb.occurrences(first, b):
        k = facts.order(t, s)
        if mark is None or k > mark or (not strict and k >= mark):
            return True
    return False


def _before(fb, first, second, b):
    marks = [facts.order(t, s) for t, s, _m in fb.occurrences(second, b)]
    occ = fb.occurrences(first, b)
    if not marks:
        return bool(occ)
    mark = min(marks)
    return any(facts.order(t, s) < mark for t, s, _m in occ)


class _Eval:
    def __init__(self, rec, ctx, fb, cache, plugin_root):
        self.ctx, self.fb, self.cache = ctx, fb, cache
        self.watch = rec.get("mode") == "watch"
        self.plugin_root = plugin_root

    def node(self, n, b):
        ((op, val),) = [(k, v) for k, v in n.items() if k in cond.OPS]
        if op == "all":
            out = True
            for c in val:
                r = self.node(c, b)
                if r is False:
                    return False
                if r is None:
                    out = None
            return out
        if op == "any":
            out = False
            for c in val:
                r = self.node(c, b)
                if r is True:
                    return True
                if r is None:
                    out = None
            return out
        if op == "not":
            r = self.node(val, b)
            return None if r is None else not r
        if op == "probe":
            args = [_arg(a, b) for a in n.get("args", [])]
            return probes.call(val, args, self.ctx, self.cache, self.watch)
        if op == "fn":
            return self.fn(val, b)
        try:
            return self.fact(op, val, b)
        except facts.save.Expired:
            return None

    def fact(self, op, val, b):
        fb = self.fb
        if op == "now":
            if val["fact"] in cond.NOW_ONLY and fb.unknown(val["fact"]):
                return None
            return bool(fb.now(val, b))
        if op == "exists":
            return bool(fb.occurrences(val, b))
        if op == "holds":
            return bool(fb.holds(val, b))
        if op == "since":
            return _since(fb, val[0], val[1], b)
        return _before(fb, val[0], val[1], b)

    def fn(self, ref, b):
        key = ("fn", self.plugin_root, ref)
        try:
            if key not in self.cache:
                self.cache[key] = cond.resolve_fn(ref, self.plugin_root)
            r = self.cache[key](self.fb, dict(b), self.ctx)
        except Exception:  # the hatch fails open as unknown
            return None
        return r if isinstance(r, bool) else None


def evaluate(rec, ctx, fb, cache, plugin_root=None):
    """Decide REC for one hook call. CACHE lives for the whole hook call, so a
    probe runs once however many records or bindings ask for it. PLUGIN_ROOT is
    the folder that holds the plugin's files, this plugin by default."""
    tree = rec.get("condition")
    rid, mode = rec.get("id"), rec.get("mode")
    if tree in (None, "", [], {}):
        return Decision(rid, mode, True, [{}], "fires whenever its boundary "
                        "is reached")
    ev = _Eval(rec, ctx, fb, cache, plugin_root or ruleset.PLUGIN)
    yes, unknown = [], []
    for b in _candidates(tree, fb):
        r = ev.node(tree, b)
        if r is True:
            yes.append(b)
        elif r is None:
            unknown.append(b)
    why = cond.explain(tree, probes.words())
    if yes:
        return Decision(rid, mode, True, yes, why)
    if unknown:
        return Decision(rid, mode, None, unknown, why)
    return Decision(rid, mode, False, [], why)


# How an old check's outcome reads in a comparison. A check that errored or
# didn't run made no decision, so it gets no compare line.
OLD_DECISION = {"deny": "deny", "exception": "deny", "allow": "pass",
                "context": "pass"}


def _transcript(payload):
    try:
        import owner
        return owner.main_transcript(payload.get("transcript_path"),
                                     payload.get("session_id")) or None
    except Exception:
        return None


def _compare(evaluated, outcomes):
    """One compare line per old check that a forbid record replaces."""
    checks = {}
    for rec, entry, d in evaluated:
        rep = entry.get("replaces") or rec.get("replaces")
        if rep and rec.get("duty") == "forbid":
            checks.setdefault(rep, []).append(d)
    out = []
    for check, ds in checks.items():
        old = OLD_DECISION.get(outcomes.get(check))
        if old is None:
            continue
        if any(d.fired is True for d in ds):
            new = "deny"
        elif all(d.fired is False for d in ds):
            new = "pass"
        else:
            new = "unknown"
        out.append({"kind": "compare", "check": check, "old": old, "new": new,
                    "rules": [d.rule for d in ds],
                    "rules_fired": [d.rule for d in ds if d.fired is True],
                    "agree": None if new == "unknown" else new == old})
    return out


# The cache slot that carries side facts across both passes of a hook call.
SIDE_KEY = ("side_facts",)


def _evaluate_all(matched, ctx, events, payload, root, deadline, cache):
    """Evaluate each matched record. CACHE is shared by both passes of one
    hook call, so the F7 reread never repeats a probe or a side fact."""
    fb = facts.FactBase(events, payload, root, transcript=_transcript(payload),
                        deadline=deadline, state=ctx.state,
                        shared=cache.setdefault(SIDE_KEY, {}))
    return [(rec, entry, evaluate(rec, ctx, fb, cache))
            for rec, entry in matched]


def run(event, payload, root, repo_key, outcomes, budget_s=2.0, starts=None,
        state=None):
    """Evaluate every record whose boundary this hook call meets.

    OUTCOMES maps an old check's name to its outcome in this call. STARTS
    maps it to the time.monotonic() its run began. STATE is the repo's Loom
    state, handed to the side facts. Watch
    records only log. An enforced forbid that fires sets the block, and an
    unknown result never blocks. Over BUDGET_S, the verdict is empty and
    nothing is logged, so a slow path can't skew the watch counts."""
    start = time.monotonic()
    deadline = start + budget_s
    payload = payload if isinstance(payload, dict) else {}
    if event not in BOUNDARY:
        # No record can match, so skip loading them.
        return Verdict()
    matched = []
    for rec in ruleset.load_all().values():
        try:
            entry = match_boundary(rec, event, payload, root)
        except (ValueError, OSError):
            # A path realpath can't take, such as one with a NUL. That is a
            # non-match for this record only.
            entry = None
        if entry is not None:
            matched.append((rec, entry))
    if not matched:
        return Verdict()
    sid = payload.get("session_id")
    cwd = root or payload.get("cwd")
    base = facts.event_log_base(cwd) if isinstance(cwd, str) and cwd else None
    if os.environ.get("LOOM_EVENT_LOG", "1").strip() == "0":
        base = None  # the owner turned the log off, so no watch lines either
    events = facts.read_events(base, sid) if base and sid else []
    ctx = Ctx(event, payload, root, repo_key, start, dict(starts or {}),
              state or "")
    cache = {}
    evaluated = _evaluate_all(matched, ctx, events, payload, root, deadline,
                              cache)
    compares = _compare(evaluated, outcomes)
    if base and sid and any(c["agree"] is False for c in compares):
        # A save sent beside a close can reach the log a moment late, so
        # read once more before recording a disagreement (F7).
        events = facts.reread(base, sid, delay=0.25)
        evaluated = _evaluate_all(matched, ctx, events, payload, root,
                                  deadline, cache)
        compares = _compare(evaluated, outcomes)
    if time.monotonic() > deadline:
        return Verdict()
    verdict = Verdict(decisions=[d for _r, _e, d in evaluated])
    lines, call, at = [], uuid.uuid4().hex[:12], BOUNDARY.get(event)
    stamp = watch.now()
    refusals = _Refusals(repo_key)
    # Auto compaction is never held, and a missing trigger counts as auto
    # (spec, "Calls made while planning step 1", F4).
    auto = at == "compact" and payload.get("trigger") != "manual"
    for rec, entry, d in evaluated:
        rep = entry.get("replaces") or rec.get("replaces")
        lines.append({"kind": "rule", "time": stamp, "call": call,
                      "session_id": sid, "rule": d.rule, "mode": d.mode,
                      "at": at, "fired": d.fired, "bindings": d.bindings,
                      "why": d.why, "replaces": rep,
                      "old": (outcomes.get(rep) or "not-run") if rep
                      else None})
        oblige = rec.get("duty") == "oblige" and rec.get("level") == "block"
        if auto and rec.get("level") == "block":
            # Any duty: log what the rule would hold and let it run.
            if d.fired is True:
                lines[-1]["auto_skipped"] = True
            continue
        if oblige and d.mode == "enforce" and d.fired is not True:
            refusals.set(sid, d.rule, 0)
        if d.mode != "enforce" or d.fired is not True:
            continue
        try:
            msg = ruleset.render(rec, **render_args(d.bindings[0]))
        except (KeyError, IndexError, ValueError):
            # A message the bindings can't fill must not take the other
            # records down with it.
            lines[-1]["render_failed"] = True
            continue
        if oblige:
            n = refusals.get(sid, d.rule)
            if n >= GIVE_UP:
                # Let this try through and start the count over (F5).
                lines[-1]["gave_up"] = True
                refusals.set(sid, d.rule, 0)
                continue
            refusals.set(sid, d.rule, n + 1)
            if verdict.block is None:
                verdict.block = (d.rule, msg)
        elif rec.get("level") == "block" and rec.get("duty") == "forbid":
            if verdict.block is None:
                verdict.block = (d.rule, msg)
        elif rec.get("level") in ("nudge", "context"):
            verdict.contexts.append(msg)
    refusals.save()
    for c in compares:
        lines.append(dict(c, time=stamp, call=call, session_id=sid))
    if base:
        watch.write_many(base, lines)
    return verdict
