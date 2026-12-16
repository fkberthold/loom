"""Check registry: parse headers, load checks, match payloads (loom-4xuv)."""
import fnmatch
import os
import re
import sys
from dataclasses import dataclass
from typing import Optional

EVENTS = ("PreToolUse", "PostToolUse", "PostToolUseFailure", "UserPromptSubmit",
          "SessionStart", "Stop", "SubagentStop", "PreCompact")
TOOL_EVENTS = ("PreToolUse", "PostToolUse", "PostToolUseFailure")
# The spine never blocks or adds context on these. Stop's exit 2 would keep
# the turn going, so a check here can only listen (loom-41om). On PreCompact
# only an enforced oblige rule may hold a manual compaction (loom-myg3).
LISTEN_EVENTS = ("Stop", "SubagentStop", "PreCompact")
REQUIRED = ("check", "event", "fail", "reason", "added")
KNOWN = ("check", "event", "tools", "match", "fail", "reason", "added",
         "priority", "listen")
_NAME_RE = re.compile(r"^\d+-(.+?)(\.[^.]+)?$")
# Shell punctuation, plus the quotes, commas and brackets a path sits
# between inside code, as in open(".claude/requirements.yaml","w").
BASH_SPLIT = re.compile(r"\$\(|[\s;&|()<>`,'\"\[\]{}]+")


@dataclass
class Check:
    name: str
    path: str
    event: str
    tools: Optional["re.Pattern"]
    match_kind: Optional[str]
    match_value: Optional[str]
    fail: str
    reason: str
    added: str
    priority: Optional[int]
    # A `path <glob> command <regex>` match tests Bash with the regex and
    # every other tool with the glob.
    match_command: Optional[str] = None
    # Every event the check registers for. `event` is the first of them. A
    # header may list several, split by spaces or commas (loom-41om).
    events: tuple = ()
    # A listen check is a Python file with handle(payload). The spine calls it
    # in-process, skipping a process start, and ignores what it returns. It
    # can't block, add context or print (loom-41om).
    listen: bool = False


class HeaderError(Exception):
    def __init__(self, path, message):
        super().__init__("%s: %s" % (path, message))
        self.path = path
        self.message = message


def checks_dir():
    """The plugin's checks folder, from CLAUDE_PLUGIN_ROOT or this file's place."""
    root = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if not root:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "checks")


def _read_header(path):
    try:
        with open(path, "r", errors="replace") as f:
            return _header_fields(path, f)
    except OSError as e:
        raise HeaderError(path, "can't read: %s" % (e.strerror or e))


def _header_fields(path, f):
    fields = {}
    for i, line in enumerate(f):
        line = line.rstrip("\n")
        if i == 0 and line.startswith("#!"):
            continue
        m = re.match(r"^#\s*([A-Za-z_][\w-]*):\s?(.*)$", line)
        if not m:
            break
        key = m.group(1)
        if key not in KNOWN:
            raise HeaderError(path, "unknown field: %s" % key)
        if key in fields:
            raise HeaderError(path, "field %s is given twice" % key)
        fields[key] = m.group(2).strip()
    return fields


def parse_header(path):
    if not os.access(path, os.X_OK):
        raise HeaderError(path, "file is not executable")
    f = _read_header(path)
    for key in REQUIRED:
        if not f.get(key):
            raise HeaderError(path, "missing field: %s" % key)
    base = os.path.basename(path)
    m = _NAME_RE.match(base)
    expected = m.group(1) if m else base
    if f["check"] != expected:
        raise HeaderError(
            path, "field check is '%s' but the filename gives '%s'"
            % (f["check"], expected))
    events = tuple(e for e in re.split(r"[\s,]+", f["event"]) if e)
    for e in events:
        if e not in EVENTS:
            raise HeaderError(path, "unknown event: %s" % e)
    if len(set(events)) != len(events):
        raise HeaderError(path, "field event names an event twice")
    event = events[0]
    if f["fail"] not in ("open", "closed"):
        raise HeaderError(path, "field fail must be open or closed")
    tools = None
    if any(e in TOOL_EVENTS for e in events):
        if not f.get("tools"):
            raise HeaderError(path, "missing field: tools")
        try:
            tools = re.compile(f["tools"])
        except re.error as e:
            raise HeaderError(path, "field tools is not a regex: %s" % e)
    priority = None
    if "SessionStart" in events:
        if not f.get("priority"):
            raise HeaderError(path, "missing field: priority")
        try:
            priority = int(f["priority"])
        except ValueError:
            raise HeaderError(path, "field priority must be an integer")
    kind = value = command = None
    if "match" in f and not f["match"]:
        raise HeaderError(path, "field match is empty")
    if f.get("match"):
        parts = f["match"].split(" ", 1)
        kind = parts[0]
        value = parts[1].strip() if len(parts) > 1 else ""
        if kind not in ("path", "command") or not value:
            raise HeaderError(
                path, "field match must be 'path <glob>' or 'command <regex>'")
        if kind == "path" and " command " in " " + value:
            value, command = (v.strip() for v in (" " + value).split(" command ", 1))
            if not value or not command:
                raise HeaderError(
                    path, "field match must be 'path <glob> command <regex>'")
        if kind == "command" or command:
            try:
                re.compile(command or value)
            except re.error as e:
                raise HeaderError(path, "field match is not a regex: %s" % e)
    return Check(f["check"], path, event, tools, kind, value, f["fail"],
                 f["reason"], f["added"], priority, command, events,
                 _listen(path, f))


def _listen(path, f):
    if "listen" not in f:
        return False
    if f["listen"] != "yes":
        raise HeaderError(path, "field listen must be yes")
    if f["fail"] != "open":
        raise HeaderError(path, "a listen check must be fail: open")
    if not path.endswith(".py"):
        raise HeaderError(path, "a listen check must be a .py file")
    return True


def load(checks_dir, event):
    checks, errors = [], []
    try:
        names = sorted(os.listdir(checks_dir))
    except OSError:
        return checks, errors
    for name in names:
        path = os.path.join(checks_dir, name)
        if name.startswith(".") or not os.path.isfile(path):
            continue
        try:
            c = parse_header(path)
        except HeaderError as e:
            errors.append(e)
            continue
        if event in c.events:
            checks.append(c)
    return checks, errors


def _candidates(payload):
    ti = payload.get("tool_input") or {}
    out = []
    for key in ("file_path", "notebook_path"):
        v = ti.get(key)
        if isinstance(v, str) and v:
            out.append(v)
    if payload.get("tool_name") == "Bash":
        cmd = ti.get("command")
        if isinstance(cmd, str):
            # Split on shell punctuation too, so `F;`, `F)` and `F&&` still name F.
            for tok in BASH_SPLIT.split(cmd):
                tok = tok.strip("'\"")
                if tok:
                    out.append(tok)
    return out


def _relative(cand, root):
    base = os.path.realpath(root) if root else ""
    if base and not os.path.isabs(cand):
        cand = os.path.join(base, cand)
    cand = os.path.realpath(cand)
    if base:
        prefix = base.rstrip("/") + "/"
        if cand.startswith(prefix):
            return cand[len(prefix):]
    return cand


def matches(check, payload, root):
    name = payload.get("tool_name") or ""
    if check.tools is not None and not check.tools.fullmatch(name):
        return False
    if check.match_kind is None:
        return True
    if check.match_command and name == "Bash":
        cmd = (payload.get("tool_input") or {}).get("command")
        return isinstance(cmd, str) and re.search(check.match_command, cmd) is not None
    if check.match_kind == "command":
        if name != "Bash":
            return False
        cmd = (payload.get("tool_input") or {}).get("command")
        return isinstance(cmd, str) and re.search(check.match_value, cmd) is not None
    for cand in _candidates(payload):
        if fnmatch.fnmatch(_relative(cand, root), check.match_value):
            return True
    return False


def target(payload):
    name = payload.get("tool_name") or ""
    ti = payload.get("tool_input") or {}
    if name == "Bash":
        return str(ti.get("command") or "").strip()
    for key in ("file_path", "notebook_path"):
        if isinstance(ti.get(key), str) and ti[key]:
            return os.path.realpath(ti[key])
    return name


def _validate(dirs):
    bad = 0
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError as e:
            print("%s: cannot list: %s" % (d, e))
            bad += 1
            continue
        for name in names:
            path = os.path.join(d, name)
            if name.startswith(".") or not os.path.isfile(path):
                continue
            try:
                parse_header(path)
            except HeaderError as e:
                print(e)
                bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "validate":
        sys.exit(_validate(sys.argv[2:]))
    print("usage: registry.py validate DIR...", file=sys.stderr)
    sys.exit(2)
