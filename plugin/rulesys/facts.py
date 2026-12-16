"""Facts over the event log (loom-myg3).

A fact is a name and a tuple of arguments, stated by one logged event, in the
event calculus style. This module reads a session's slice of the log, derives
the facts, and answers three questions about a pattern: what the current call
states (now), what earlier events stated (occurrences) and what still stands
(holds). It only reads. Evaluation lives in the engine.

Standard library only.
"""
import fnmatch
import importlib.util
import hashlib
import json
import os
import re
import sys
import threading
import time

_PLUGIN = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..")
for _p in (_PLUGIN, os.path.join(_PLUGIN, "spine")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from memory import save  # noqa: E402

LOGGER_PATH = os.path.join(_PLUGIN, "checks", "01-event-log.py")
BEAD_ID = re.compile(r"^[A-Za-z0-9_]+-[A-Za-z0-9.]+$")
# Flags of bd close that take a value. The value is never a bead id.
CLOSE_VALUE_FLAGS = ("--reason", "-r", "--reason-file", "--session")
# Flags of bd update that take a value, so a value like "a-b" isn't an id.
UPDATE_VALUE_FLAGS = (
    "--title", "-t", "--description", "-d", "--notes", "--append-notes",
    "--design", "--acceptance", "--assignee", "-a", "--status", "-s",
    "--priority", "-p", "--type", "--label", "--add-label", "--remove-label",
    "--set-labels", "--estimate", "--external-ref", "--parent", "--due",
    "--defer", "--session", "--reason")
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
# A fact ends when a later TERMINATOR fact appears. "same" needs equal
# arguments, "any" doesn't.
TERMINATORS = {"claimed": ("closed", "same"), "edited": ("compacted", "any")}

# Side facts: name to the provider that reads it for the current call. Each
# provider is fn(payload, root, state, memo) and returns a list of string
# tuples. Their names equal cond.NOW_ONLY.
SIDE_FACTS = {name: "plugin/intent/rulefacts.py:%s" % name for name in (
    "delta_unanswered", "record_unreadable", "options_over_cap",
    "capture_session", "candidates_waiting", "delta_format_gap")}
# The longest a side fact may take. A slower provider reads as unknown.
SIDE_LIMIT_S = 1.5

_logger_mod = None
_side_mods = {}


def _logger():
    """Load check 01 by path, as dispatch.run_listen does."""
    global _logger_mod
    if _logger_mod is None:
        spec = importlib.util.spec_from_file_location(
            "loom_rulesys_event_log", LOGGER_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _logger_mod = mod
    return _logger_mod


def side_provider(name):
    """The provider function for side fact NAME.

    Loads the file SIDE_FACTS names by path under the plugin root, once per
    process. Never imports by package name, so a plugin-only copy works."""
    from . import cond, ruleset
    rel, _sep, fn = SIDE_FACTS[name].partition(":")
    full = cond.plugin_file(ruleset.PLUGIN, rel)
    mod = _side_mods.get(full)
    if mod is None:
        spec = importlib.util.spec_from_file_location(
            "loom_rulesys_side_%d" % len(_side_mods), full)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _side_mods[full] = mod
    return getattr(mod, fn)


def _rows_ok(rows):
    return isinstance(rows, list) and all(
        isinstance(r, tuple) and all(isinstance(a, str) for a in r)
        for r in rows)


def event_log_base(cwd):
    """The log path without its extension, or None outside a repo."""
    lg = _logger()
    cdir = lg.common_dir(cwd)
    if cdir is None:
        return None
    key = hashlib.sha1(cdir.encode()).hexdigest()[:16]
    return os.path.join(lg.log_dir(), key)


def archives(base):
    """The rotated files <base>.jsonl.N, oldest (lowest N) first."""
    d, name = os.path.split(base)
    pre = name + ".jsonl."
    try:
        names = os.listdir(d or ".")
    except OSError:
        return []
    nums = sorted(int(n[len(pre):]) for n in names
                  if n.startswith(pre) and n[len(pre):].isdigit())
    return ["%s.jsonl.%d" % (base, n) for n in nums]


def log_files(base):
    """Every event-log file of BASE, oldest first. The live file is last."""
    return archives(base) + [base + ".jsonl"]


def read_events(base, session_id):
    """The session's events, rotated files first, in seq order."""
    out = []
    for path in log_files(base):
        try:
            f = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with f:
            for line in f:
                if session_id not in line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("session_id") == session_id:
                    out.append(ev)
    out.sort(key=lambda e: e.get("seq") if isinstance(e.get("seq"), int) else 0)
    return out


def reread(base, session_id, delay=0.25):
    """Read the session's events again after DELAY seconds.

    A save sent in the same message as a close reaches the log a moment after
    the close's own line (F7). The engine calls this once before it records a
    disagreement with check 32."""
    time.sleep(delay)
    return read_events(base, session_id)


def order(t, seq):
    """A sort key for a fact. Log times carry microseconds and transcript times
    milliseconds, so they are parsed, never compared as strings."""
    dt = save._parse(t)
    if dt is None:
        dt = save._parse("1970-01-01T00:00:00Z")
    return (dt, seq)


def _simple_commands(command):
    import shellwords
    return [w for w, _t in shellwords.commands(
        shellwords.marked_tokens(command))]


def _fallback_commands(command):
    return [[w.strip("'\"") for w in part.split()]
            for part in re.split(r"[;&|()\n`]", command)]


BD_WORD = re.compile(r"\bbd\b")


def bash_facts(command):
    """The facts one Bash command states: claimed, closed, declined_close.

    The close rules are check 32's, copied because a digit-prefixed check file
    can't be imported by name. See plugin/checks/32-memory-close.py:closed_ids
    and keep the two in step."""
    try:
        cmds = _simple_commands(command)
    except Exception:
        cmds = _fallback_commands(command)
    out, closed, carries = [], [], {}
    for words in cmds:
        while words and "=" in words[0] and not words[0].startswith("-"):
            words = words[1:]
        if not words or words[0] != "bd":
            continue
        rest = words[1:]
        if "update" in rest and "--claim" in rest:
            skip = False
            for w in rest[rest.index("update") + 1:]:
                if skip:
                    skip = False
                elif w in UPDATE_VALUE_FLAGS:
                    skip = True
                elif BEAD_ID.match(w) and ("claimed", (w,)) not in out:
                    out.append(("claimed", (w,)))
        if "close" not in rest:
            continue
        skip = None
        reasons, these = [], []
        for w in rest[rest.index("close") + 1:]:
            if skip:
                if skip in ("--reason", "-r"):
                    reasons.append(w)
                skip = None
            elif w in CLOSE_VALUE_FLAGS:
                skip = w
            elif w.startswith("--reason="):
                reasons.append(w[len("--reason="):])
            elif BEAD_ID.match(w) and w not in these:
                these.append(w)
        for w in these:
            if w not in closed:
                closed.append(w)
            # bd maps reasons to ids by position, so a decline covers its ids
            # only when every reason value is the decline.
            this = bool(reasons) and all(save.is_decline(r) for r in reasons)
            carries[w] = carries.get(w, True) and this
    out += [("closed", (w,)) for w in closed]
    out += [("declined_close", (w,)) for w in closed if carries.get(w)]
    return out


def _is_write_tool(name):
    return isinstance(name, str) and any(
        name == t or name.endswith("__" + t) for t in save.WRITE_TOOLS)


def _rel(path, root):
    if not os.path.isabs(path):
        return os.path.normpath(path)
    for r in (root, os.path.realpath(root)):
        rel = os.path.relpath(path, r)
        if not rel.startswith(".."):
            return rel
    return path


def _event_facts(ev, root):
    """Facts one event states, as (name, args). A save's failure is not read
    here, FactBase looks at the result lines for that."""
    kind, tool, target = ev.get("event"), ev.get("tool"), ev.get("target")
    if kind == "PreCompact":
        return [("compacted", ())]
    if kind != "PreToolUse":
        return []
    out = []
    if _is_write_tool(tool):
        out.append(("saved_memory", ()))
    if not isinstance(target, str):
        return out
    if tool == "Bash":
        # Only a bd command states a fact, and tokenizing every logged
        # command made each close and compaction slow in a long session.
        if not BD_WORD.search(target):
            return out
        for name, args in bash_facts(target):
            if name == "claimed" and ev.get("agent_id"):
                continue
            out.append((name, args))
    elif tool == "Skill":
        out.append(("skill_called", (target,)))
    elif tool in EDIT_TOOLS:
        out.append(("edited", (_rel(target, root),)))
    return out


def _is_var(a):
    return isinstance(a, str) and a[:1].isupper()


def _match(pattern, args, b):
    """Extend bindings B so PATTERN matches a fact's ARGS, or return None."""
    pargs = pattern.get("args", [])
    if len(pargs) != len(args):
        return None
    out = dict(b)
    for p, a in zip(pargs, args):
        if isinstance(p, dict):
            if not fnmatch.fnmatchcase(a, p["glob"]):
                return None
        elif p == "_":
            continue
        elif _is_var(p):
            if p in out and out[p] != a:
                return None
            out[p] = a
        elif p != a:
            return None
    return out


class FactBase:
    """The facts of one session at one hook call.

    EVENTS is read_events' output. PAYLOAD is the hook payload being judged,
    whose own log line is already in EVENTS and is left out of the past. ROOT
    makes edited paths relative. TRANSCRIPT is read only when a pattern names
    declined_text. DEADLINE is a time.monotonic() value for that read, and
    reading past it raises save.Expired, and it also bounds each side fact.
    STATE is the repo's Loom state, which some side facts read. SHARED holds
    the side facts' results, memo and hang flag. Fact bases built for one
    hook call pass the same dict, so the F7 reread never runs a provider
    twice or starts a load beside a hung one."""

    def __init__(self, events, payload, root, transcript=None, deadline=None,
                 state=None, shared=None):
        self.events = events
        self.payload = payload if isinstance(payload, dict) else {}
        self.root = root
        self.transcript = transcript
        self.deadline = deadline
        self.state = state
        self.read_transcript = False
        self._past = None
        self._declines = None
        shared = {} if shared is None else shared
        self._side = shared.setdefault("rows", {})
        self._memo = shared.setdefault("memo", {})
        self._shared = shared

    def side(self, name):
        """The rows side fact NAME gives for this call, or None for unknown.

        The provider runs once per fact base, in a daemon thread. It gets
        SIDE_LIMIT_S, or less when the deadline is nearer (F5). An overrun,
        a raise or a result that isn't a list of string tuples is unknown.
        After one overrun every later side fact is unknown too, since the
        hung thread may still hold the shared memo."""
        if name in self._side:
            return self._side[name]
        out = None
        limit = SIDE_LIMIT_S
        if self.deadline is not None:
            limit = min(limit, self.deadline - time.monotonic())
        if not self._shared.get("hung") and limit > 0:
            box = {}

            def run():
                try:
                    box["r"] = side_provider(name)(
                        self.payload, self.root, self.state, self._memo)
                except Exception:  # a side fact fails open as unknown
                    pass
            t = threading.Thread(target=run, daemon=True)
            t.start()
            t.join(limit)
            if t.is_alive():
                self._shared["hung"] = True
            elif _rows_ok(box.get("r")):
                out = box["r"]
        self._side[name] = out
        return out

    def unknown(self, name):
        """True when side fact NAME couldn't be read for this call."""
        return self.side(name) is None

    def start(self):
        """(time, seq) of the session's first logged event, or None."""
        if not self.events:
            return None
        e = self.events[0]
        return (e.get("time"), e.get("seq", 0))

    def now(self, pattern, b):
        """Bindings from the current payload."""
        p = self.payload
        event = p.get("hook_event_name")
        if pattern["fact"] in SIDE_FACTS:
            names = [(pattern["fact"], r)
                     for r in self.side(pattern["fact"]) or []]
        elif pattern["fact"] == "session_started":
            names = [("session_started", ())] if event == "SessionStart" else []
        elif pattern["fact"] == "declined_text":
            names = []
        else:
            ev = {"event": event, "tool": p.get("tool_name"),
                  "agent_id": p.get("agent_id"),
                  "target": _logger().target(p, event)
                  if isinstance(event, str) else None}
            names = _event_facts(ev, self.root)
        out = []
        for name, args in names:
            if name == pattern["fact"]:
                m = _match(pattern, args, b)
                if m is not None:
                    out.append(m)
        return out

    def _past_facts(self):
        """Every fact the earlier events state, as (key, time, seq, name, args)."""
        if self._past is not None:
            return self._past
        cur = self.payload.get("tool_use_id")
        drop = None
        if self.payload.get("hook_event_name") == "PreCompact":
            # Check 01 logs the compaction first, and the line has no
            # tool_use_id, so the current one is the session's last (F1).
            pcs = [e for e in self.events if e.get("event") == "PreCompact"]
            drop = pcs[-1] if pcs else None
        failed = {}
        for e in self.events:
            tid = e.get("tool_use_id")
            if tid and (e.get("event") == "PostToolUseFailure"
                        or (e.get("event") == "PostToolUse"
                            and e.get("failed"))):
                failed[tid] = e.get("seq", 0)
        out = []
        for e in self.events:
            if e is drop or (cur and e.get("tool_use_id") == cur):
                continue
            seq = e.get("seq", 0)
            for name, args in _event_facts(e, self.root):
                if name == "saved_memory" and failed.get(
                        e.get("tool_use_id"), -1) > seq:
                    continue
                out.append((order(e.get("time"), seq), e.get("time"), seq,
                            name, args))
        out.sort(key=lambda r: r[0])
        self._past = out
        return out

    def _decline_facts(self):
        if self._declines is None:
            self.read_transcript = True
            self._declines = []
            if self.transcript:
                self._declines = [
                    (order(t, 0), t, 0, "declined_text", ())
                    for t in save.decline_times(self.transcript, self.deadline)]
        return self._declines

    def _rows(self, name):
        rows = [r for r in self._past_facts() if r[3] == name]
        if name == "declined_text":
            rows = sorted(self._decline_facts(), key=lambda r: r[0])
        return rows

    def occurrences(self, pattern, b):
        """(time, seq, bindings) for each earlier event that states PATTERN."""
        out = []
        for _k, t, seq, _n, args in self._rows(pattern["fact"]):
            m = _match(pattern, args, b)
            if m is not None:
                out.append((t, seq, m))
        return out

    def holds(self, pattern, b):
        """True when an earlier fact matching PATTERN hasn't been terminated."""
        name = pattern["fact"]
        end = TERMINATORS.get(name)
        ends = self._rows(end[0]) if end else []
        for key, _t, _seq, _n, args in self._rows(name):
            if _match(pattern, args, b) is None:
                continue
            if any(k >= key and (end[1] == "any" or a == args)
                   for k, _t2, _s2, _n2, a in ends):
                continue
            return True
        return False
