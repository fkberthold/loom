"""Rule conditions as data (loom-myg3).

A condition says when a rule fires. It is a JSON tree built from a few
operators over session facts and probes. This module checks a tree against the
grammar and prints it as one plain sentence. Evaluation lives elsewhere.

Standard library only.
"""
import ast
import importlib.util
import os
import re

# Fact name to arity. The fact layer derives each one from the event log.
FACTS = {
    "session_started": 0,
    "claimed": 1,
    "closed": 1,
    "declined_close": 1,
    "saved_memory": 0,
    "declined_text": 0,
    "skill_called": 1,
    "edited": 1,
    "compacted": 0,
    # Side facts. A provider in plugin/intent/rulefacts.py reads each one
    # for the current call only, so they have no past.
    "delta_unanswered": 2,
    "record_unreadable": 1,
    "options_over_cap": 2,
    "capture_session": 1,
    "candidates_waiting": 1,
    "delta_format_gap": 1,
}

# Facts known only for the current call. They go under now and nowhere else.
NOW_ONLY = frozenset(("delta_unanswered", "record_unreadable",
                      "options_over_cap", "capture_session",
                      "candidates_waiting", "delta_format_gap"))

# Per fact: (call phrase, negated call phrase, event noun, past phrase).
# "{0}" is the argument. An event noun takes "a" or "an" in front.
PHRASES = {
    "session_started": ("the session starts", "the session isn't starting",
                        "session start", "the session started"),
    "claimed": ("the call claims {0}", "the call doesn't claim {0}",
                "claim of {0}", "{0} was claimed"),
    "closed": ("the call closes {0}", "the call doesn't close {0}",
               "close of {0}", "{0} was closed"),
    "declined_close": ("the close declines {0}", "the close doesn't decline {0}",
                       "declined close of {0}", "the close of {0} was declined"),
    "saved_memory": ("the call saves memory", "the call doesn't save memory",
                     "memory save", "memory was saved"),
    "declined_text": ("the call types a decline",
                      "the call doesn't type a decline",
                      "typed decline", "a decline was typed"),
    "skill_called": ("the call runs skill {0}",
                     "the call doesn't run skill {0}",
                     "run of skill {0}", "skill {0} was run"),
    "edited": ("the call edits {0}", "the call doesn't edit {0}",
               "edit of {0}", "{0} was edited"),
    "compacted": ("the session compacts", "the session isn't compacting",
                  "compaction", "the session compacted"),
    "delta_unanswered": (
        "the design's Requirements delta has items the record hasn't answered",
        "every item in the design's Requirements delta is answered",
        "unanswered delta", "the delta was unanswered"),
    "record_unreadable": ("the requirements record can't be read",
                          "the requirements record reads",
                          "unreadable record", "the record was unreadable"),
    "options_over_cap": (
        "a question carries more authored options than the cap",
        "no question carries more authored options than the cap",
        "over-cap question", "a question went over the cap"),
    "capture_session": (
        "the session starts in an Adopted repo with a readable record",
        "the session isn't capturing intent",
        "capture session start", "capture started"),
    "candidates_waiting": (
        "the record holds candidates waiting for the owner's yes or no",
        "no candidates are waiting", "waiting candidates",
        "candidates were waiting"),
    "delta_format_gap": (
        "the write leaves a changed Requirements delta item outside the "
        "standard format",
        "every changed Requirements delta item follows the standard format",
        "delta format gap", "a delta item skipped the format"),
}

OPS = ("all", "any", "not", "now", "exists", "since", "before", "holds",
       "probe", "fn")
FN_PATH = re.compile(r"^(plugin/rules/fns\.py):([A-Za-z_]\w*)$")


def _is_var(a):
    return isinstance(a, str) and a[:1].isupper()


def _plural(n):
    return "%d argument%s" % (n, "" if n == 1 else "s")


def _arg_ok(a):
    if isinstance(a, str):
        return bool(a)
    return isinstance(a, dict) and list(a) == ["glob"] \
        and isinstance(a["glob"], str) and bool(a["glob"])


def _has_function(path, name):
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=path)
    except (OSError, SyntaxError, ValueError):
        return False
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name == name for n in tree.body)


def plugin_file(plugin_root, rel):
    """The file a record's plugin/... path names, under PLUGIN_ROOT.

    PLUGIN_ROOT is the folder that holds the plugin's own files. A record
    path starts with plugin/, and that segment is the root itself, never a
    folder inside a parent. Claude Code installs only that folder."""
    if rel.startswith("plugin/"):
        rel = rel[len("plugin/"):]
    return os.path.join(plugin_root, rel)


def resolve_fn(ref, plugin_root):
    """Load the function a fn reference names, from under PLUGIN_ROOT.

    Never imports by package name. Raises ValueError for a bad reference."""
    m = FN_PATH.match(ref) if isinstance(ref, str) else None
    if not m:
        raise ValueError("fn %s must be plugin/rules/fns.py:<name>" % (ref,))
    full = plugin_file(plugin_root, m.group(1))
    spec = importlib.util.spec_from_file_location("loom_rule_fns", full)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return getattr(mod, m.group(2))


def _args_of(node):
    args = node.get("args", [])
    return args if isinstance(args, list) else None


def problems(tree, probes, plugin_root):
    """Every problem in a condition tree, as strings. Empty means valid.

    PROBES maps probe name to arity. None skips the probe checks.
    PLUGIN_ROOT is the folder that holds the plugin's own files."""
    bad, bound, used = [], set(), []

    def no(msg):
        if msg not in bad:
            bad.append(msg)

    def args(node, label, arity, under_now, negated):
        a = _args_of(node)
        if a is None or not all(_arg_ok(x) for x in a):
            no("%s has bad arguments" % label)
            return
        if len(a) != arity:
            no("%s takes %s, got %d" % (label, _plural(arity), len(a)))
        for x in a:
            if _is_var(x):
                used.append(x)
                if under_now and not negated:
                    bound.add(x)

    def pattern(p, under_now, negated, now=False):
        if not isinstance(p, dict) or "fact" not in p \
                or set(p) - {"fact", "args"}:
            no("a pattern is {\"fact\": NAME, \"args\": [...]}")
            return
        name = p["fact"]
        if not isinstance(name, str) or name not in FACTS:
            no("unknown fact: %s" % (name,))
            return
        if name in NOW_ONLY and not now:
            no("fact %s is known only for the current call, so it goes "
               "under now" % name)
        args(p, "fact %s" % name, FACTS[name], under_now, negated)

    def walk(n, negated):
        if not isinstance(n, dict) or not n:
            no("a condition is a non-empty object")
            return
        ops = [k for k in n if k in OPS]
        extra = [k for k in n if k not in OPS and not (k == "args"
                                                       and "probe" in n)]
        if len(ops) != 1 or extra:
            no("a condition has exactly one operator: %s" % ", ".join(OPS))
            return
        op, val = ops[0], n[ops[0]]
        if op in ("all", "any"):
            if not isinstance(val, list) or not val:
                no("%s needs a non-empty list" % op)
                return
            for c in val:
                walk(c, negated)
        elif op == "not":
            walk(val, not negated)
        elif op == "now":
            pattern(val, True, negated, now=True)
        elif op in ("exists", "holds"):
            pattern(val, False, negated)
        elif op in ("since", "before"):
            if not isinstance(val, list) or len(val) != 2:
                no("%s needs a list of two patterns" % op)
                return
            for p in val:
                pattern(p, False, negated)
        elif op == "probe":
            if not isinstance(val, str) or not val:
                no("probe needs a name")
            elif probes is not None and val not in probes:
                no("unknown probe: %s" % val)
            else:
                args(n, "probe %s" % val,
                     probes[val] if probes is not None else len(
                         _args_of(n) or []), False, negated)
        elif op == "fn":
            m = FN_PATH.match(val) if isinstance(val, str) else None
            if not m:
                no("fn %s must be plugin/rules/fns.py:<name>" % (val,))
            elif not _has_function(plugin_file(plugin_root, m.group(1)),
                                   m.group(2)):
                no("fn %s doesn't exist" % val)

    walk(tree, False)
    for v in used:
        if v not in bound:
            no("variable %s is never bound by a now pattern" % v)
    return bad


def _walk_patterns(tree, out_probes, out_fns):
    if isinstance(tree, dict):
        for k, v in tree.items():
            if k == "probe" and isinstance(v, str) and v not in out_probes:
                out_probes.append(v)
            elif k == "fn" and isinstance(v, str) and v not in out_fns:
                out_fns.append(v)
            else:
                _walk_patterns(v, out_probes, out_fns)
    elif isinstance(tree, list):
        for v in tree:
            _walk_patterns(v, out_probes, out_fns)


def probes_used(tree):
    """Probe names a tree calls, in order, without repeats."""
    probes, fns = [], []
    _walk_patterns(tree, probes, fns)
    return probes


def fns_used(tree):
    """The fn references a tree calls, in order, without repeats."""
    probes, fns = [], []
    _walk_patterns(tree, probes, fns)
    return fns


def side_facts_used(tree):
    """The side facts a tree names, in order, without repeats."""
    out = []

    def walk(n):
        if isinstance(n, dict):
            f = n.get("fact")
            if isinstance(f, str) and f in NOW_ONLY and f not in out:
                out.append(f)
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(tree)
    return out


def _arg(a):
    if isinstance(a, dict):
        return "a path matching %s" % a["glob"]
    return "anything" if a == "_" else str(a)


def _fill(text, args):
    return text.format(*[_arg(a) for a in args]) if args else text


def _noun(p):
    n = _fill(PHRASES[p["fact"]][2], p.get("args", []))
    return ("an " if n[:1] in "aeiou" else "a ") + n


def _bare(p):
    return _fill(PHRASES[p["fact"]][2], p.get("args", []))


def _past(p):
    return _fill(PHRASES[p["fact"]][3], p.get("args", []))


def _join(items, word="and"):
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return "%s %s %s" % (items[0], word, items[1])
    return "%s, %s %s" % (", ".join(items[:-1]), word, items[-1])


def _join_all(items):
    """Join clauses with commas. A clause that holds its own "and", and the
    last clause, take a leading "and" so the reader sees where each ends."""
    if len(items) < 3:
        return _join(items)
    out = [items[0]]
    for i, it in enumerate(items[1:], 1):
        compound = " and " in it and "(" not in it
        out.append("and " + it if compound or i == len(items) - 1 else it)
    return ", ".join(out)


def _sentence(n, words, neg=False):
    ((op, val),) = [(k, v) for k, v in n.items() if k in OPS]
    if op == "all":
        return _join_all([_sentence(c, words, neg) for c in val])
    if op == "any":
        return "(%s)" % _join([_sentence(c, words, neg) for c in val], "or")
    if op == "not":
        return _negate(val, words)
    if op == "now":
        i = 1 if neg else 0
        return _fill(PHRASES[val["fact"]][i], val.get("args", []))
    if op == "exists":
        if neg:
            return "no %s happened earlier in the session" % _bare(val)
        return "%s happened earlier in the session" % _noun(val)
    if op == "since":
        first, second = val
        if neg:
            return "no %s happened since %s" % (_bare(first), _past(second))
        return "%s happened since %s" % (_noun(first), _past(second))
    if op == "before":
        first, second = val
        if neg:
            return "no %s happened before any %s" % (_bare(first),
                                                      _bare(second))
        return "%s happened before any %s" % (_noun(first), _bare(second))
    if op == "holds":
        if neg:
            return "no %s is still in force" % _bare(val)
        return "%s is still in force" % _noun(val)
    if op == "probe":
        name = val
        said = words.get(name) if words else None
        if said is None:
            said = "probe %s%s passes" % (name, _probe_args(n))
        return ("it isn't true that %s" % said) if neg else said
    said = "the check %s passes" % val.split(":")[-1]
    return ("it isn't true that %s" % said) if neg else said


def _probe_args(n):
    a = n.get("args", [])
    return "(%s)" % ", ".join(_arg(x) for x in a) if a else ""


def _negate(val, words):
    """The sentence for NOT VAL."""
    ((op, inner),) = [(k, v) for k, v in val.items() if k in OPS]
    if op == "any":
        # not(any of X since S, Y since S) reads "no X and no Y happened since S".
        parts = [i for i in inner if len(i) == 1 and "since" in i]
        if len(parts) == len(inner) and len({
                _past(p["since"][1]) for p in parts}) == 1:
            nouns = ["no %s" % _bare(p["since"][0]) for p in parts]
            return "%s happened since %s" % (_join(nouns),
                                             _past(parts[0]["since"][1]))
        return "it isn't true that %s" % _sentence(val, words)
    if op == "all":
        return "it isn't true that %s" % _sentence(val, words)
    if op == "not":
        return _sentence(inner, words)
    return _sentence(val, words, True)


def explain(tree, words=None):
    """One plain-English sentence for a condition.

    WORDS maps a probe name to the phrase that says it passes."""
    return "fires when %s" % _sentence(tree, words)
