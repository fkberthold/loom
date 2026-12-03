"""Checker for the requirements record.

Stdlib only. problems() returns one line per failure. flags() returns the
advisory weak-word smells and never gates. When rules_text is given and the
record is otherwise clean, it must equal a fresh render.

Caps terms: glossary terms are found first, by exact case. What caps text is
left is a run of 2+ letter all-caps words. A name with an underscore (LOOM_STATE)
never matches, and text in backticks is literal and skipped.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ears  # noqa: E402
import generate  # noqa: E402
import record  # noqa: E402

STATUS = ("proposed", "active", "retired")
SOURCES = ("owner", "agreed")
TYPES = ("ears", "bdd", "ui")
CHANGES = ("propose", "activate", "update", "retire", "reinstate", "revisit")
NEEDS_REPLY = ("activate", "update", "retire", "reinstate")
RETIRE_REASONS = ("superseded", "removed", "rejected")
OUTCOMES = ("kept-retired", "reinstated")
CAPS_RUN = re.compile(r"(?<!\w)[A-Z]{2,}[A-Z0-9]*(?: [A-Z]{2,}[A-Z0-9]*)*(?!\w)")


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _blank(v):
    return v is None or v == "" or v == [] or v == {}


def _missing(label, obj, keys, out):
    for k in keys:
        if _blank(obj.get(k)):
            out.append(f"{label}: field '{k}' is missing")


def _history(label, hist, out):
    if _blank(hist):
        return
    if not isinstance(hist, list):
        out.append(f"{label}: history must be a list")
        return
    for h in hist:
        if not isinstance(h, dict):
            out.append(f"{label}: a history entry isn't a mapping")
            continue
        change = h.get("change")
        if change not in CHANGES:
            out.append(f"{label}: history change '{change}' is out of range")
        if change in NEEDS_REPLY:
            reply = h.get("reply")
            if not isinstance(reply, dict) or _blank(reply.get("text")) or _blank(reply.get("date")):
                out.append(f"{label}: history entry '{change}' needs a reply with text and date")
        if change == "retire" and h.get("reason") not in RETIRE_REASONS:
            out.append(f"{label}: history retire reason '{h.get('reason')}' is out of range")
        if change == "revisit" and h.get("outcome") not in OUTCOMES:
            out.append(f"{label}: history revisit outcome '{h.get('outcome')}' is out of range")


def _scan_terms(text, terms):
    """Return (glossary terms found in text, leftover caps runs)."""
    rest = re.sub(r"`[^`]*`", " ", text)
    found = []
    for t in sorted(terms, key=len, reverse=True):
        rx = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(t) + r"(?![A-Za-z0-9_])")
        if rx.search(rest):
            found.append(t)
            rest = rx.sub(" ", rest)
    return found, CAPS_RUN.findall(rest)


def _term_checks(label, it, terms, out):
    text = it["text"]
    found, leftover = _scan_terms(text, terms)
    for run in leftover:
        out.append(f"{label}: caps term '{run}' has no glossary definition")
    if not found:
        out.append(f"{label}: text names no glossary term")
    active = it["status"] == "active"
    for t in found:
        if terms[t] == "retired":
            out.append(f"{label}: uses retired term '{t}'")
        elif active and terms[t] != "active":
            out.append(f"{label}: is active but uses term '{t}' that isn't active")
    if it["type"] != "ears":
        return
    parsed = ears.parse(text, set(terms))
    for e in parsed.errors:
        if not e.startswith("UNKNOWN_SYSTEM"):
            out.append(f"{label}: text fails the EARS parser, {e}")
    sysname = parsed.system
    if not sysname or sysname.lower() in ("system",):
        return
    ok_status = ("active",) if active else ("active", "proposed")
    if terms.get(sysname) in ok_status:
        return
    twin = next((t for t in terms if t.lower() == sysname.lower()), None)
    if twin and sysname != twin:
        out.append(f"{label}: subject '{sysname}' isn't a term as written, write it as {twin}")
    elif twin:
        out.append(f"{label}: subject '{sysname}' is a term that isn't active")
    else:
        out.append(f"{label}: subject '{sysname}' isn't a glossary term")


def _citations(label, it, items, out):
    cl = it.get("clarifies")
    if _blank(cl):
        return
    if not isinstance(cl, list):
        out.append(f"{label}: clarifies must be a list")
        return
    for c in cl:
        m = re.match(r"^(.+)@(\d+)$", c) if isinstance(c, str) else None
        if not m:
            out.append(f"{label}: clarifies entry '{c}' isn't ID@rev")
            continue
        pid, rev = m.group(1), int(m.group(2))
        parent = items.get(pid)
        if parent is None:
            out.append(f"{label}: clarifies {pid}, which points nowhere")
        elif parent.get("status") == "retired":
            out.append(f"{label}: clarifies retired parent {pid}")
        else:
            if parent.get("type") != "ears":
                out.append(f"{label}: parent {pid} isn't ears")
            if parent.get("rev") != rev:
                out.append(f"{label}: cites stale rev {rev} of {pid}, which is at rev {parent.get('rev')}")


def _item(it, i, project, terms, items, ids, out):
    iid = it.get("id")
    label = iid if isinstance(iid, str) and iid else f"requirements[{i}]"
    if not isinstance(iid, str):
        if not _blank(iid):
            out.append(f"{label}: id must be text")
    elif not re.match(r"^" + re.escape(str(project)) + r"-REQ-[0-9]+$", iid):
        out.append(f"{label}: id doesn't match {project}-REQ-<n>")
    _missing(label, it, ["status", "history"], out)
    _history(label, it.get("history"), out)
    st = it.get("status")
    if st not in STATUS:
        out.append(f"{label}: status '{st}' is out of range")
        return
    _missing(label, it, ["type", "rev", "text", "verify"], out)
    if not _blank(it.get("rev")) and (not _int(it["rev"]) or it["rev"] < 1):
        out.append(f"{label}: rev must be an integer of 1 or more")
    if st == "retired":
        # Retired items keep their base fields but skip the EARS and term checks.
        r = it.get("retired")
        if not isinstance(r, dict):
            out.append(f"{label}: field 'retired' is missing")
            return
        _missing(label, r, ["date", "reason", "why"], out)
        if r.get("reason") not in RETIRE_REASONS:
            out.append(f"{label}: retired reason '{r.get('reason')}' is out of range")
        if r.get("reason") == "superseded" and _blank(r.get("by")):
            out.append(f"{label}: superseded needs a non-empty 'by'")
        by = r.get("by")
        if not _blank(by) and not isinstance(by, list):
            out.append(f"{label}: 'by' must be a list")
            by = []
        for b in by or []:
            if not isinstance(b, str):
                out.append(f"{label}: 'by' entry must be text")
            elif b not in ids:
                out.append(f"{label}: 'by' {b} points nowhere")
        return
    if st == "active":
        if it.get("source") not in SOURCES:
            out.append(f"{label}: source '{it.get('source')}' is out of range")
        a = it.get("anchor")
        if not isinstance(a, dict):
            out.append(f"{label}: field 'anchor' is missing")
        else:
            _missing(f"{label} anchor", a, ["quote", "date", "where"], out)
    if it.get("type") not in TYPES:
        if not _blank(it.get("type")):
            out.append(f"{label}: type '{it.get('type')}' is out of range")
    elif it["type"] != "ears":
        out.append(f"{label}: type '{it['type']}' has no checker yet")
    _citations(label, it, items, out)
    if not _blank(it.get("text")) and not isinstance(it["text"], str):
        out.append(f"{label}: text must be text")
    elif not _blank(it.get("text")) and not _blank(it.get("type")):
        _term_checks(label, it, terms, out)


def problems(rec, rules_text=None):
    out = []
    if not isinstance(rec, dict):
        return ["record: top level isn't a mapping"]
    _missing("record", rec, ["project", "budget", "glossary", "requirements"], out)
    if not _blank(rec.get("budget")) and not _int(rec["budget"]):
        out.append("record: budget must be an integer")
    gl, reqs = rec.get("glossary"), rec.get("requirements")
    for field, value in (("glossary", gl), ("requirements", reqs)):
        if not _blank(value) and not isinstance(value, list):
            out.append(f"record: {field} must be a list")
    if not isinstance(gl, list) or not isinstance(reqs, list):
        return out
    terms = {}
    for i, t in enumerate(gl):
        name = t.get("term") if isinstance(t, dict) else None
        label = f"term {name}" if isinstance(name, str) and name else f"glossary[{i}]"
        if not isinstance(t, dict):
            out.append(f"{label}: isn't a mapping")
            continue
        if not _blank(name) and not isinstance(name, str):
            out.append(f"{label}: term must be text")
            name = None
        _missing(label, t, ["term", "status", "definition", "history"], out)
        if t.get("status") not in STATUS:
            out.append(f"{label}: status '{t.get('status')}' is out of range")
        _history(label, t.get("history"), out)
        if name:
            terms[name] = t.get("status")
    items, seen = {}, set()
    for it in reqs:
        iid = it.get("id") if isinstance(it, dict) else None
        if not isinstance(iid, str) or not iid:
            continue
        if iid in seen:
            out.append(f"{iid}: id repeats")
        seen.add(iid)
        items.setdefault(iid, it)
    for i, it in enumerate(reqs):
        if isinstance(it, dict):
            _item(it, i, rec.get("project"), terms, items, seen, out)
        else:
            out.append(f"requirements[{i}]: isn't a mapping")
    if rules_text is not None and not out and rules_text != generate.render(rec):
        out.append("generated file is stale. Stage .claude/requirements.yaml and commit, "
                   "and the pre-commit regenerates it.")
    return out


def warnings(rec):
    """Advisory lines that never gate. Today that's the budget."""
    if not isinstance(rec, dict) or not _int(rec.get("budget")):
        return []
    reqs = rec.get("requirements")
    if not isinstance(reqs, list):
        return []
    n = sum(1 for it in reqs if isinstance(it, dict) and it.get("status") == "active")
    if n > rec["budget"]:
        return [f"record: {n} active items exceed budget {rec['budget']}. "
                "Check that each still sits at the owner's altitude."]
    return []


def flags(rec):
    out = []
    if not isinstance(rec, dict):
        return out
    systems = {t["term"] for t in rec.get("glossary") or [] if isinstance(t, dict) and t.get("term")}
    for it in rec.get("requirements") or []:
        if not isinstance(it, dict) or it.get("type") != "ears" or it.get("status") not in ("proposed", "active"):
            continue
        text = it.get("text")
        if not isinstance(text, str):
            continue
        for s in ears.smells(text, ears.parse(text, systems)):
            out.append(f"{it.get('id')}: {s}")
    return out


def main(argv):
    args = argv[1:]
    rules = None
    if "--rules" in args:
        i = args.index("--rules")
        if i + 1 >= len(args):
            print("check.py: --rules needs a path")
            return 1
        rules = args[i + 1]
        del args[i:i + 2]
    if len(args) != 1:
        print("usage: check.py RECORD [--rules RULES]")
        return 1
    try:
        rec = record.load_path(args[0])
    except record.RecordError as e:
        print(str(e))
        return 1
    except Exception as e:  # backstop, the pre-commit never shows a traceback
        print(f"check.py crashed: {type(e).__name__}: {e}")
        return 1
    rules_text = None
    if rules is not None:
        try:
            with open(rules, encoding="utf-8") as f:
                rules_text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            print(f"check.py: can't read rules file {rules}: {type(e).__name__}")
            return 1
    try:
        probs = problems(rec, rules_text)
    except Exception as e:  # backstop, the pre-commit never shows a traceback
        print(f"check.py crashed: {type(e).__name__}: {e}")
        return 1
    for p in probs:
        print(p)
    try:
        for w in warnings(rec):
            print("warning: " + w)
    except Exception as e:  # backstop, a warning never crashes the CLI
        print(f"check.py crashed: {type(e).__name__}: {e}")
        return 1
    return 1 if probs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
