"""Side-fact providers for the intent rules.

Stdlib only. The rules engine calls each provider as
fn(payload, root, state, memo) and reads the list of string tuples it
returns. A provider may raise, which reads as unknown.

This module loads delta, record and candidates by file path. It never puts
plugin/intent on sys.path, since it runs inside the dispatcher and that
folder's `generate` and `check` would shadow other names.

Each provider tests its payload gate before it loads the record, so a call
for another skill or tool never spawns yq.
"""
import fnmatch
import importlib.util
import json
import os
import re

WRITING_PLANS = "superpowers:writing-plans"
ASK_CAP = 2

# The Requirements delta presentation format (decisions 13 and 17,
# 2026-11-27). An item is `N. <title>` at column 0 with these six parts as
# bullets under it, in this order (F1).
SPEC_GLOB = "docs/superpowers/specs/*.md"
GAP_CAP = 3
PARTS = ("Problem", "Proposal", "Effect", "My pick", "Your call", "References")
EDIT_TOOLS = ("Write", "Edit", "MultiEdit")
# Equal to check.SOURCES. "proposed" is a status, not a source (F3).
SOURCES = ("owner", "agreed")
TYPES = ("ears", "bdd", "ui")
YOUR_CALL = "accept, change, or reject."

_HERE = os.path.dirname(os.path.realpath(__file__))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        "loom_intent_" + name, os.path.join(_HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


delta = _load("delta")
record = _load("record")
candidates = _load("candidates")
ears = _load("ears")


def load_record(root: str, memo: dict) -> tuple:
    """("absent", None), ("error", line) or ("ok", rec). Memoised."""
    if "record" in memo:
        return memo["record"]
    result = ("absent", None)
    path = os.path.join(root, ".claude", "requirements.yaml") if root else ""
    if path and os.path.isfile(path):
        try:
            rec = record.load_path(path)
        except record.RecordError as e:
            result = ("error", delta.error_line(e))
        else:
            if isinstance(rec, dict):
                result = ("ok", rec)
    memo["record"] = result
    return result


def _writing_plans(payload) -> bool:
    if not isinstance(payload, dict):
        return False
    ti = payload.get("tool_input")
    return isinstance(ti, dict) and ti.get("skill") == WRITING_PLANS


def delta_unanswered(payload, root, state, memo) -> list:
    if not _writing_plans(payload):
        return []
    kind, rec = load_record(root, memo)
    if kind != "ok":
        return []
    spec = delta.spec_for(payload["tool_input"].get("args"), root)
    if spec is None:
        return []
    with open(spec, encoding="utf-8", errors="replace") as f:
        text = f.read()
    ids = delta.delta_ids(text, str(rec.get("project") or ""))
    missing = delta.unanswered(rec, ids)
    if not missing:
        return []
    return [(os.path.relpath(spec, root), delta.summary(missing))]


def record_unreadable(payload, root, state, memo) -> list:
    if not _writing_plans(payload):
        return []
    kind, line = load_record(root, memo)
    return [(line,)] if kind == "error" else []


def options_over_cap(payload, root, state, memo) -> list:
    if not isinstance(payload, dict) or payload.get("tool_name") != "AskUserQuestion":
        return []
    ti = payload.get("tool_input")
    questions = ti.get("questions") if isinstance(ti, dict) else None
    if not isinstance(questions, list):
        return []
    counts = [len(q["options"]) for q in questions
              if isinstance(q, dict) and isinstance(q.get("options"), list)]
    most = max(counts) if counts else 0
    if most <= ASK_CAP:
        return []
    return [(str(most), str(ASK_CAP))]


def _session_ok(payload, root, state):
    return (isinstance(payload, dict)
            and payload.get("hook_event_name") == "SessionStart"
            and state == "adopted" and bool(root))


def capture_session(payload, root, state, memo) -> list:
    if not _session_ok(payload, root, state):
        return []
    sid = payload.get("session_id")
    if not isinstance(sid, str) or not sid:
        return []
    kind, _ = load_record(root, memo)
    return [(sid,)] if kind == "ok" else []


def candidates_waiting(payload, root, state, memo) -> list:
    if not _session_ok(payload, root, state):
        return []
    kind, rec = load_record(root, memo)
    if kind != "ok":
        return []
    ids, terms = candidates.waiting(rec)
    names = candidates.names_shown(ids, terms)
    return [(names,)] if names else []


# ------------------------------------------------- delta presentation format

# A copy of plugin/intent/gate.py's _replace and after_text (lines 105 to
# 147). Importing gate would put plugin/intent and plugin/spine on the
# dispatcher's path (gate.py:17-18). Keep the two in step.
def _replace(text, edit):
    if not isinstance(edit, dict):
        return None
    old, new = edit.get("old_string"), edit.get("new_string")
    if not isinstance(old, str) or not old or not isinstance(new, str):
        return None
    n = text.count(old)
    if n == 0:
        return None
    if edit.get("replace_all") is True:
        return text.replace(old, new)
    if n > 1:
        return None
    return text.replace(old, new, 1)


def after_text(tool_name, tool_input, current):
    """The file text after the call, or None when it can't be rebuilt."""
    if not isinstance(tool_input, dict):
        return None
    if tool_name == "Write":
        content = tool_input.get("content")
        return content if isinstance(content, str) else None
    if current is None:
        return None
    if tool_name == "Edit":
        return _replace(current, tool_input)
    if tool_name == "MultiEdit":
        edits = tool_input.get("edits")
        if not isinstance(edits, list) or not edits:
            return None
        text = current
        for e in edits:
            text = _replace(text, e)
            if text is None:
                return None
        return text
    return None


ITEM = re.compile(r"^(\d+)\.(?:[ \t]+(.*))?$")
BULLET = re.compile(r"^(\s*)- ")
PART_LINE = re.compile(r"^(\s*)- ([^:]+):(.*)$")
_ID = r"(?P<id>[\w.-]+-REQ-\d+)@(?P<rev>\d+)"
_NAME = r"[A-Z][A-Z0-9_]*(?:[ -][A-Z][A-Z0-9_]*)*"
REQ_HEAD = re.compile(r"^" + _ID + r"\s+\((?P<type>[^,()]+),\s*"
                      r"(?P<source>[^()]+)\):\s*\"(?P<text>.+)\"\s*$")
TERM_HEAD = re.compile(r"^Term\s+(?P<name>" + _NAME + r")\s+\("
                       r"(?P<source>[^()]+)\):\s*\"(?P<text>.+)\"\s*$")
TERM_NAME = re.compile(r"\bTerm\s+(" + _NAME + r")\b")
ID_REV = re.compile(_ID)
SUB = r"^\s*(?:-\s*)?"
WORDS_DATED = re.compile(SUB + r"Your words \(\d{4}-\d{2}-\d{2}\):\s*\".+\"")
WORDS_NONE = re.compile(SUB + r"Your words:\s*none yet\.?\s*$", re.I)
EXACT = re.compile(SUB + r"Exact text:\s*(.*?)\s*$")
FLAGS = re.compile(SUB + r"Flags:\s*\S")
QUOTED = re.compile(r"\"[^\"]+\"")
WORD = re.compile(r"[A-Za-z0-9][\w.-]*")


def _items(section: str) -> list:
    """Each item as (number, title, head and body lines). An item runs from
    its `N.` line to the next line at column 0."""
    out = []
    cur = None
    for line in section.splitlines():
        m = ITEM.match(line)
        if m:
            cur = (m.group(1), (m.group(2) or "").strip(), [line])
            out.append(cur)
        elif line[:1] not in ("", " ", "\t"):
            cur = None
        elif cur is not None:
            cur[2].append(line)
    return out


def _parts(body: list) -> list:
    """(name, rest, lines) for each part bullet in order. Lines between part
    bullets belong to the part above them."""
    indents = [len(m.group(1)) for m in map(BULLET.match, body) if m]
    if not indents:
        return []
    top = min(indents)
    out = []
    for line in body:
        m = PART_LINE.match(line)
        if m and len(m.group(1)) == top and m.group(2).strip() in PARTS:
            out.append((m.group(2).strip(), m.group(3).strip(), []))
        elif out:
            out[-1][2].append(line)
    return out


def _empty(part) -> bool:
    return not part[1] and not any(x.strip() for x in part[2])


def _out_of_order(names: list) -> set:
    """The parts to move so the rest keep PARTS order: the fewest, and on a
    tie the later ones in PARTS."""
    idx = [PARTS.index(n) for n in names]
    best = ()
    for mask in range(1 << len(idx)):
        kept = tuple(i for k, i in enumerate(idx) if mask >> k & 1)
        if list(kept) != sorted(kept):
            continue
        if len(kept) > len(best) or (len(kept) == len(best) and kept < best):
            best = kept
    return {PARTS[i] for i in idx if i not in best}


def _article(word: str) -> str:
    return ("an " if word[:1].lower() in "aeiou" else "a ") + word


def _bounded(token: str) -> re.Pattern:
    return re.compile(r"(?<![\w.-])" + re.escape(token) + r"(?![\w-])")


def _cited(lines: list, project: str, own: str, bead_ids: set) -> list:
    text = "\n".join(lines)
    prefix = re.escape(project) if project else r"[\w.-]+"
    found = []
    for m in re.finditer(r"(?<![\w.-])(" + prefix + r"-REQ-\d+)(?![\d])", text):
        if m.group(1) != own and m.group(1) not in found:
            found.append(m.group(1))
    for m in WORD.finditer(text):
        tok = m.group(0).rstrip(".-")
        if tok in bead_ids and tok != own and tok not in found:
            found.append(tok)
    return found


def _item_gaps(number, title, lines, project, systems, bead_ids) -> str:
    parts = _parts(lines[1:])
    first = {}
    for p in parts:
        first.setdefault(p[0], p)
    proposal = first.get("Proposal")
    prop_lines = ([proposal[1]] + proposal[2]) if proposal else []
    exact = next((m.group(1) for m in map(EXACT.match, prop_lines) if m), "")
    term = TERM_NAME.search(exact.split('"')[0])
    head = ID_REV.match(exact)
    if term:
        label = "the term " + term.group(1)
    elif head:
        label = "%s@%s" % (head.group("id"), head.group("rev"))
    else:
        label = "Item " + number

    need = []
    if not title:
        need.append("a title")
    moved = _out_of_order([p[0] for p in parts if p[0] in first
                           and first[p[0]] is p])
    for name in PARTS:
        part = first.get(name)
        if part is None or _empty(part) or name in moved:
            need.append(_article(name) + " part")

    if proposal and not _empty(proposal):
        if not any(WORDS_DATED.match(x) or WORDS_NONE.match(x)
                   for x in prop_lines):
            need.append("your words with a date")
        req, trm = REQ_HEAD.match(exact), TERM_HEAD.match(exact)
        ok = None
        if trm and not ID_REV.search(exact):
            ok = trm.group("source").strip().lower() in SOURCES
        elif req and not term:
            ok = (req.group("type").strip().lower() in TYPES
                  and req.group("source").strip().lower() in SOURCES)
        if not ok:
            need.append("an exact text with ID and source tag")
        elif req and not trm and req.group("type").strip().lower() == "ears":
            parsed = ears.parse(req.group("text"), systems)
            if not parsed.ok:
                code = parsed.errors[0].split(":")[0]
                need.append("EARS text that passes plugin/intent/ears.py "
                            "(%s)" % code)
        if not any(FLAGS.match(x) for x in prop_lines):
            need.append("a Flags line")

    call = first.get("Your call")
    if call and not _empty(call) and call[1] != YOUR_CALL:
        need.append('the your-call line "%s"' % YOUR_CALL)

    refs = first.get("References")
    if refs and not _empty(refs):
        ref_lines = [refs[1]] + refs[2]
        outside = [lines[0]] + [x for p in parts if p is not refs
                                for x in [p[1]] + p[2]]
        own = head.group("id") if head else ""
        for cid in _cited(outside, project, own, bead_ids):
            pat = _bounded(cid)
            is_req = "-REQ-" in cid
            if not any(pat.search(x) and (QUOTED.search(x) or not is_req)
                       for x in ref_lines):
                need.append(cid + " listed under References")

    if not need:
        return ""
    return "%s needs %s" % (label, candidates._join(need, 0))


def format_gaps(section: str, project: str, systems: set,
                bead_ids: set) -> list:
    """One gap phrase per item that skips the format, in order."""
    out = []
    for number, title, lines in _items(section):
        gap = _item_gaps(number, title, lines, project, systems, bead_ids)
        if gap:
            out.append(gap)
    return out


def gap_summary(gaps: list, cap: int = GAP_CAP) -> str:
    """The first CAP phrases joined by ". ", plus a count of the rest."""
    shown = ". ".join(gaps[:cap])
    more = len(gaps) - cap
    if more == 1:
        shown += ". 1 more item has gaps too"
    elif more > 1:
        shown += ". %d more items have gaps too" % more
    return shown


def _spec_target(payload, root):
    """The target's path under ROOT when the call writes a spec, else None."""
    if not isinstance(payload, dict) or not root \
            or payload.get("tool_name") not in EDIT_TOOLS:
        return None
    ti = payload.get("tool_input")
    fp = ti.get("file_path") if isinstance(ti, dict) else None
    if not isinstance(fp, str) or not fp:
        return None
    base = os.path.realpath(root)
    full = os.path.realpath(fp if os.path.isabs(fp) else os.path.join(base, fp))
    prefix = base.rstrip("/") + "/"
    if not full.startswith(prefix):
        return None
    if not fnmatch.fnmatch(full[len(prefix):], SPEC_GLOB):
        return None
    return full


def _bead_ids(root, memo) -> set:
    if "bead_ids" in memo:
        return memo["bead_ids"]
    ids = set()
    try:
        with open(os.path.join(root, ".beads", "issues.jsonl"),
                  encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and isinstance(row.get("id"), str) \
                        and row.get("_type") in (None, "issue"):
                    ids.add(row["id"])
    except OSError:
        pass
    memo["bead_ids"] = ids
    return ids


def _item_texts(section: str) -> set:
    return {"\n".join(lines).rstrip() for _n, _t, lines in _items(section)}


def delta_format_gap(payload, root, state, memo) -> list:
    path = _spec_target(payload, root)
    if path is None:
        return []
    kind, rec = load_record(root, memo)
    if kind != "ok":
        return []
    current = None
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            current = f.read()
    after = after_text(payload["tool_name"], payload["tool_input"], current)
    if after is None:
        return []
    new = delta.section(after)
    old = delta.section(current or "")
    if not new.strip() or new == old:
        return []
    # Only the items this call changed. An older item it left alone isn't
    # this write's gap.
    before = _item_texts(old)
    changed = "\n".join("\n".join(lines) for _n, _t, lines in _items(new)
                        if "\n".join(lines).rstrip() not in before)
    systems = {t["term"] for t in rec.get("glossary") or []
               if isinstance(t, dict) and isinstance(t.get("term"), str)
               and t.get("status") != "retired"}
    gaps = format_gaps(changed, str(rec.get("project") or ""), systems,
                       _bead_ids(root, memo))
    return [(gap_summary(gaps),)] if gaps else []
