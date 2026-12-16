"""The rules engine: match a record to a hook call and evaluate it (loom-myg3).

This half evaluates. A condition tree is read in three-valued logic: True,
False or None for unknown. A rule fires when some binding from its now
patterns makes the tree True. It reads unknown when none is True and some
are None.

Standard library only.
"""
import dataclasses
import fnmatch
import os
import re
import sys

_PLUGIN = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..")
for _p in (_PLUGIN, os.path.join(_PLUGIN, "spine")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from . import cond, facts, probes, ruleset  # noqa: E402

BOUNDARY = {"PreToolUse": "tool", "PreCompact": "compact",
            "SessionStart": "session-start", "Stop": "stop",
            "SubagentStop": "subagent-stop"}


@dataclasses.dataclass
class Ctx:
    event: str
    payload: dict
    root: str
    repo_key: str
    start: float


@dataclasses.dataclass
class Decision:
    rule: str
    mode: str
    fired: object  # True, False or None
    bindings: list
    why: str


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
    def __init__(self, rec, ctx, fb, cache, fn_root):
        self.ctx, self.fb, self.cache = ctx, fb, cache
        self.watch = rec.get("mode") == "watch"
        self.fn_root = fn_root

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
            return bool(fb.now(val, b))
        if op == "exists":
            return bool(fb.occurrences(val, b))
        if op == "holds":
            return bool(fb.holds(val, b))
        if op == "since":
            return _since(fb, val[0], val[1], b)
        return _before(fb, val[0], val[1], b)

    def fn(self, ref, b):
        key = ("fn", self.fn_root, ref)
        try:
            if key not in self.cache:
                self.cache[key] = cond.resolve_fn(ref, self.fn_root)
            r = self.cache[key](self.fb, dict(b), self.ctx)
        except Exception:  # the hatch fails open as unknown
            return None
        return r if isinstance(r, bool) else None


def evaluate(rec, ctx, fb, cache, fn_root=None):
    """Decide REC for one hook call. CACHE lives for the whole hook call, so a
    probe runs once however many records or bindings ask for it. FN_ROOT is
    the folder that holds plugin/rules/fns.py, loom's own repo by default."""
    tree = rec.get("condition")
    rid, mode = rec.get("id"), rec.get("mode")
    if tree in (None, "", [], {}):
        return Decision(rid, mode, True, [{}], "fires whenever its boundary "
                        "is reached")
    ev = _Eval(rec, ctx, fb, cache, fn_root or ruleset.REPO)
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
