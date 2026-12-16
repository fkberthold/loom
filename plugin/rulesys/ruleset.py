"""Rule records: load them, check them and render their messages (loom-myg3).

An area is one JSON file in the rules folder, such as memory.json. Each record
is the single source for one rule: what it says, where it fires, when it
applies, what the agent should do and every message a check emits for it.

Standard library only.
"""
import ast
import glob
import hashlib
import json
import os
import re
import string

from . import cond, probes as _probes

HERE = os.path.dirname(os.path.abspath(__file__))
# The folder that holds the plugin's own files. A record names a file as
# plugin/<path>, which resolves under this folder (cond.plugin_file). Never
# look in its parent: Claude Code installs this folder alone.
PLUGIN = os.path.dirname(HERE)
RULES_DIR = os.environ.get("LOOM_RULES_DIR") or os.path.join(PLUGIN, "rules")

DUTIES = ("forbid", "oblige", "perform", "guide")
LEVELS = ("block", "nudge", "context")
MODES = ("watch", "enforce")
AT = ("tool", "stop", "subagent-stop", "compact", "session-start")

FIELDS = ("id", "statement", "duty", "boundary", "level", "mode", "route",
          "pointer", "why", "portable", "requirements", "messages")
OPTIONAL = ("condition", "fragments", "replaces", "action", "bead")
BOUNDARY_KEYS = ("at", "tool", "match", "replaces")
ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
REQ = re.compile(r"^loom-REQ-\d+$")
ACTION = re.compile(r"^(plugin/[\w./-]+\.py):([A-Za-z_]\w*)$")
MATCH = re.compile(r"^(command|path) (\S.*)$")
BACKTICKS = re.compile(r"`[^`]*`")
# The two names every template may use besides its own placeholders.
RECORD_NAMES = ("route", "pointer")
MAX_WORDS = 25
# The default for a probes argument: the real probe table (F2).
REAL_PROBES = object()


class RuleError(ValueError):
    pass


def default_dir():
    """The rules folder, read from the environment at call time."""
    return os.environ.get("LOOM_RULES_DIR") or os.path.join(PLUGIN, "rules")


def enforces(rec):
    """True for a duty that acts on the agent's work. A guide only informs."""
    return rec.get("duty") in ("forbid", "oblige", "perform")


def placeholders(template):
    """The named fields a template or route uses, in order, without repeats."""
    out = []
    for _lit, name, _spec, _conv in string.Formatter().parse(template):
        if name is not None and name not in out:
            out.append(name)
    return out


def known_requirements(path):
    """Bare requirement ids, such as loom-REQ-47, listed in a rules file."""
    pat = re.compile(r"^- (loom-REQ-\d+)@\d+")
    out = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = pat.match(line)
            if m:
                out.add(m.group(1))
    return out


def _has_function(relpath, name):
    """True when the file defines the function. Parsed, never imported."""
    full = cond.plugin_file(PLUGIN, relpath)
    try:
        with open(full, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=full)
    except (OSError, SyntaxError, ValueError):
        return False
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name == name for n in tree.body)


def _regex_ok(text):
    try:
        re.compile(text)
    except re.error:
        return False
    return True


def _prose(no, label, text):
    if "—" in text:
        no("%s has an em dash" % label)
    if ";" in BACKTICKS.sub("", text):
        no("%s has a semicolon" % label)


def _boundary(no, b):
    if not isinstance(b, dict):
        no("a boundary is not an object")
        return
    for k in b:
        if k not in BOUNDARY_KEYS:
            no("unknown boundary field: %s" % k)
    at = b.get("at")
    if at not in AT:
        no("boundary at must be one of %s" % ", ".join(AT))
    tool, match = b.get("tool"), b.get("match")
    if at != "tool":
        if tool is not None or match is not None:
            no("boundary tool and match need at: tool")
    else:
        if tool is not None and not (isinstance(tool, str) and tool
                                     and _regex_ok(tool)):
            no("boundary tool must be a regex or null")
        if match is not None:
            m = MATCH.match(match) if isinstance(match, str) else None
            if not m:
                no("boundary match must be 'command <regex>' or 'path <glob>'")
            elif m.group(1) == "command" and not _regex_ok(m.group(2)):
                no("boundary match regex doesn't compile")
    rep = b.get("replaces")
    if rep is not None and not (isinstance(rep, str) and rep):
        no("boundary replaces must be a non-empty string")


def _problems(rec, seen, requirements, probes):
    if not isinstance(rec, dict):
        return ["a record is not an object"]
    rid = rec.get("id")
    where = rid if isinstance(rid, str) else "?"
    bad = []

    def no(msg):
        bad.append("%s: %s" % (where, msg))

    for f in FIELDS:
        if f not in rec:
            no("missing field: %s" % f)
    for f in rec:
        if f not in FIELDS + OPTIONAL:
            no("unknown field: %s" % f)
    if bad:
        return bad
    if not isinstance(rid, str) or not ID.match(rid):
        no("id must be lowercase words joined by -")
    elif rid in seen:
        no("id is given twice")

    st = rec["statement"]
    if not isinstance(st, str) or not st.endswith(".") or "\n" in st \
            or ". " in st.rstrip("."):
        no("statement must be one plain sentence ending in a period")
    elif len(st.split()) > MAX_WORDS:
        no("statement is over %d words" % MAX_WORDS)

    duty, level, mode = rec["duty"], rec["level"], rec["mode"]
    if duty not in DUTIES:
        no("duty must be one of %s" % ", ".join(DUTIES))
    if level not in LEVELS:
        no("level must be one of %s" % ", ".join(LEVELS))
    if mode not in MODES:
        no("mode must be one of %s" % ", ".join(MODES))

    bnd = rec["boundary"]
    if not isinstance(bnd, list) or not bnd:
        no("boundary must be a non-empty list")
        bnd = []
    for b in bnd:
        _boundary(no, b)

    if duty != "guide" and duty in DUTIES:
        if rec.get("condition") in (None, "", [], {}):
            no("a %s rule needs a condition" % duty)

    if rec.get("condition") not in (None, "", [], {}):
        for p in cond.problems(rec["condition"], probes, PLUGIN):
            no("condition: %s" % p)

    for f in ("route", "pointer", "why"):
        if not isinstance(rec[f], str):
            no("%s must be a string" % f)
        elif f == "why" and not rec[f].strip():
            no("why is empty")
        elif f != "why" and level in ("block", "nudge") and not rec[f].strip():
            no("a %s rule needs a %s" % (level, f))
    if not isinstance(rec["portable"], bool):
        no("portable must be true or false")

    reqs = rec["requirements"]
    if not isinstance(reqs, list) or not all(
            isinstance(r, str) and REQ.match(r) for r in reqs):
        no("requirements is a list of loom-REQ-<n> ids")
    elif requirements is not None:
        for r in reqs:
            if r not in requirements:
                no("unknown requirement: %s" % r)

    if "replaces" in rec and not (isinstance(rec["replaces"], str)
                                  and rec["replaces"]):
        no("replaces must be a non-empty string")
    if "bead" in rec and not (isinstance(rec["bead"], str) and rec["bead"]):
        no("bead must be a bead id")

    if duty == "perform":
        act = rec.get("action")
        m = ACTION.match(act) if isinstance(act, str) else None
        if not m:
            no("a perform rule needs an action: plugin/<file>.py:<function>")
        elif not _has_function(m.group(1), m.group(2)):
            no("action %s is not a function in %s" % (m.group(2), m.group(1)))
    elif "action" in rec:
        no("only a perform rule has an action")

    if mode == "enforce":
        if duty == "perform":
            no("perform enforcement lands in step 2")
        if any(isinstance(b, dict) and b.get("at") in ("stop", "subagent-stop")
               for b in bnd):
            no("stop enforcement lands in step 2")

    for f in ("statement", "why", "route"):
        if isinstance(rec[f], str):
            _prose(no, f, rec[f])

    msgs = rec["messages"]
    if not isinstance(msgs, dict) or not msgs or not all(
            isinstance(k, str) and isinstance(v, str) and v.strip()
            for k, v in msgs.items()):
        no("messages maps a key to a non-empty template")
        return bad
    frags = rec.get("fragments", [])
    if not isinstance(frags, list) or not all(f in msgs for f in frags):
        no("fragments lists message keys")
        frags = []
    for key, tpl in msgs.items():
        _prose(no, "message %s" % key, tpl)
        try:
            names = placeholders(tpl)
        except ValueError as e:
            no("message %s doesn't parse: %s" % (key, e))
            continue
        # A fragment never stands alone, so it is exempt.
        if level in ("block", "nudge") and key not in frags and not (
                set(names) & set(RECORD_NAMES)):
            no("%s message %s gives neither {route} nor {pointer}"
               % (level, key))
    return bad


def problems(records, requirements=None, probes=REAL_PROBES):
    """Every problem in a list of records, as strings. Empty means valid.

    PROBES maps probe name to arity. By default it's the real probe table.
    None skips the probe checks."""
    if probes is REAL_PROBES:
        probes = _probes.arities()
    bad, seen = [], set()
    for rec in records:
        bad += _problems(rec, seen, requirements, probes)
        if isinstance(rec, dict) and isinstance(rec.get("id"), str):
            seen.add(rec["id"])
    return bad


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise RuleError("%s: can't read the file: %s" % (path, e))


def cache_dir():
    """Where validated areas are kept, read from HOME at call time."""
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".loom", "cache", "rules")


def _stamp(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size]


def _deps(path, data):
    """Every file an area's validation read: the area, the validator's own
    modules and each action or fn file its records name."""
    out = [os.path.abspath(path)]
    out += sorted(glob.glob(os.path.join(HERE, "*.py")))
    for rec in data.get("rules", []) if isinstance(data, dict) else []:
        if not isinstance(rec, dict):
            continue
        m = ACTION.match(rec.get("action") or "") \
            if isinstance(rec.get("action"), str) else None
        if m:
            out.append(cond.plugin_file(PLUGIN, m.group(1)))
        for ref in cond.fns_used(rec.get("condition")):
            f = cond.FN_PATH.match(ref) if isinstance(ref, str) else None
            if f:
                out.append(cond.plugin_file(PLUGIN, f.group(1)))
    # The area stays first, so a cache entry names its own area.
    return out[:1] + sorted(set(out[1:]) - set(out[:1]))


def _cache_file(path):
    key = "%s\0%s" % (os.path.realpath(path), PLUGIN)
    return os.path.join(cache_dir(),
                        hashlib.sha1(key.encode()).hexdigest()[:16] + ".json")


def _cached(path):
    """The area's data from the cache, or None when any file it read moved."""
    try:
        with open(_cache_file(path), encoding="utf-8") as f:
            entry = json.load(f)
        deps = entry["deps"]
        if not deps or deps[0][0] != os.path.abspath(path):
            return None
        for dep, stamp in deps:
            if _stamp(dep) != stamp:
                return None
        return entry["data"]
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def _store(path, data, stamps):
    """Keep a validated area. A failure to write is dropped."""
    try:
        folder = cache_dir()
        os.makedirs(folder, mode=0o700, exist_ok=True)
        target = _cache_file(path)
        tmp = "%s.%d.tmp" % (target, os.getpid())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"deps": stamps, "data": data}, f)
        os.replace(tmp, target)
    except OSError:
        pass


def load_area(path, requirements=None, probes=REAL_PROBES):
    """The area's records as an id-ordered dict. RuleError lists every problem.

    With the default checks, a validated area is kept on disk, keyed on the
    stamp of every file its validation read. A hook call that finds nothing
    moved skips validation."""
    default = requirements is None and probes is REAL_PROBES
    if default:
        data = _cached(path)
        if data is not None:
            return {r["id"]: r for r in data["rules"]}
    # Stamp the area before reading it and the rest before validating, so
    # an edit made meanwhile reads as moved next time.
    first = _stamp(path) if default else None
    data = _read_json(path)
    stamps = None
    if default:
        stamps = [[d, _stamp(d)] for d in _deps(path, data)]
        stamps[0][1] = first
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list) \
            or not isinstance(data.get("area"), str) \
            or not isinstance(data.get("title"), str):
        raise RuleError('%s: expected {"area": ..., "title": ..., '
                        '"rules": [...]}' % path)
    bad = problems(data["rules"], requirements, probes)
    if bad:
        raise RuleError("%s:\n%s" % (path, "\n".join(bad)))
    if default and all(st is not None for _d, st in stamps):
        _store(path, data, stamps)
    return {r["id"]: r for r in data["rules"]}


def load_all(rules_dir=None):
    """Every record in the folder's *.json files, each with its _area.

    With no folder given, LOOM_RULES_DIR is read at call time."""
    folder = rules_dir or default_dir()
    out, owner = {}, {}
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        data = _read_json(path)
        area = data.get("area") if isinstance(data, dict) else None
        for rid, rec in load_area(path).items():
            if rid in out:
                raise RuleError("%s: id %s is also in %s"
                                % (path, rid, owner[rid]))
            out[rid] = dict(rec, _area=area)
            owner[rid] = area
    return out


def render(rec, key="main", **kw):
    """The message KEY of REC with its placeholders filled from KW.

    The route may use the same placeholders as the message."""
    route = rec["route"].format(**kw)
    return rec["messages"][key].format(route=route, pointer=rec["pointer"],
                                       **kw)


class _Shown(dict):
    def __missing__(self, key):
        return "<%s>" % key


def shown_route(rec):
    """The route as a reader sees it, with <name> for each placeholder."""
    return rec["route"].format_map(_Shown())


def shown(rec, key="main"):
    """The message KEY as a reader sees it, with <name> for each placeholder."""
    route = shown_route(rec)
    return rec["messages"][key].format_map(
        _Shown(route=route, pointer=rec["pointer"]))
