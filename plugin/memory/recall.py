"""Build task queries, search the hub and render capped, dated recall."""
import os
import re
import subprocess
import time
from datetime import date, timedelta
from typing import Optional

from .hub import HubError, Status, call_tool, search

CUT = 250
CHUNK = re.compile(r"_chunk_\d+$")
HEADER = ("Memory for {label}, from MemPalace. Each entry is dated. Check one "
          "against the code or the record before acting on it. Full text: "
          "mempalace_get_drawer with its id.")
FIELD_MAX = 80
MIN_CALL_S = 0.25
MAX_CALL_S = 1.0
# The wing pass needs this much of the deadline left, or it's skipped.
WING_MIN_S = 2.0
# A date query shows this many window hits ahead of the merged results.
DATED_LEAD = 3
# Dates in one query that get a window pass each.
MAX_DATES = 2
# The hub's vector window drops drawers a date query names. A filed_at
# window finds them. Pad a day before for timezones and two after because
# a drawer filed that evening can carry the next UTC day.
DATE = re.compile(r"(?<![\d-])(\d{4}-\d{2}-\d{2})(?![\d-])")


def _collapse(text) -> str:
    if not isinstance(text, str):
        return ""
    return " ".join(text.split())


def text_query(text: str) -> str:
    return _collapse(text)[:CUT]


def bead_query(bead: dict) -> str:
    title = _collapse(bead.get("title"))
    desc = _collapse(bead.get("description"))
    return f"{title}. {desc}".strip()[:CUT]


def distinct(results: list, n: int = 5) -> list:
    seen = set()
    out = []
    for r in results:
        if not isinstance(r, dict) or not isinstance(r.get("drawer_id"), str):
            continue
        key = CHUNK.sub("", r["drawer_id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
        if len(out) >= n:
            break
    return out


def query_dates(query: str) -> list:
    """The valid YYYY-MM-DD dates in a query, sorted and unique."""
    found = set()
    for m in DATE.findall(query or ""):
        try:
            date.fromisoformat(m)
        except ValueError:
            continue
        found.add(m)
    return sorted(found)


def date_window(day: str) -> Optional[tuple]:
    """(since, before) around one date, before exclusive. None at the calendar edge."""
    try:
        d = date.fromisoformat(day)
        return ((d - timedelta(days=1)).isoformat(),
                (d + timedelta(days=2)).isoformat())
    except (ValueError, OverflowError):
        return None


def wing_name(repo_root) -> Optional[str]:
    """The wing rule: the repo's base name, lowercased, with - turned to _."""
    base = os.path.basename(os.path.normpath(repo_root)) if repo_root else ""
    return base.lower().replace("-", "_") or None


def _yaml_wing(lines) -> Optional[str]:
    """The top-level `wing:` value, as lib/loom-wing-resolve.sh reads it.

    Column 0 only, since an indented `wing:` belongs to something nested.
    A trailing comment and matching quotes are stripped.
    """
    for line in lines:
        if not line.startswith("wing:"):
            continue
        val = re.sub(r"\s+#.*$", "", line[len("wing:"):]).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        return val or None
    return None


def _read_lines(path: str) -> Optional[list]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return None


def wing_for_root(root: str) -> Optional[str]:
    """The repo's wing: mempalace.yaml, then the constitution, then the name.

    The same order as lib/loom-wing-resolve.sh. Only the constitution's
    front matter counts, and only when both fences are there.
    """
    lines = _read_lines(os.path.join(root, "mempalace.yaml"))
    wing = _yaml_wing(lines) if lines else None
    if wing:
        return wing
    lines = _read_lines(os.path.join(root, ".claude", "project-constitution.md"))
    if lines and lines[0] == "---":
        for end in range(1, len(lines)):
            if lines[end].rstrip() == "---":
                wing = _yaml_wing(lines[1:end])
                break
    return wing or wing_name(root)


def home_wing(cwd: Optional[str] = None) -> Optional[str]:
    """The session repo's wing, read from the main checkout, not a worktree.

    git's common dir is <main checkout>/.git from a linked worktree too.
    Returns None outside a git repo or when git isn't there.
    """
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=cwd, capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    common = out.stdout.strip()
    if out.returncode != 0 or not common:
        return None
    return wing_for_root(os.path.dirname(os.path.normpath(common)))


def merge(first: list, second: list) -> list:
    """Alternate two result lists, ``first`` leading, one hit per drawer.

    A drawer in both lists shows once, at its earliest slot. This is the
    merge memory-server/eval/recall_eval.py measured.
    """
    seen = set()
    out = []
    for i in range(max(len(first), len(second))):
        for rs in (first, second):
            if i >= len(rs) or not isinstance(rs[i], dict):
                continue
            rid = rs[i].get("drawer_id")
            key = CHUNK.sub("", rid) if isinstance(rid, str) else None
            if key is None or key in seen:
                continue
            seen.add(key)
            out.append(rs[i])
    return out


def replaced_by(st: Status, drawer_id: str, timeout: float = 1.0) -> Optional[str]:
    try:
        res = call_tool(st, "mempalace_kg_query",
                        {"entity": drawer_id, "direction": "incoming"},
                        timeout=timeout)
    except HubError:
        return None
    facts = res.get("facts") if isinstance(res, dict) else None
    if not isinstance(facts, list):
        return None
    for f in facts:
        if (isinstance(f, dict) and f.get("predicate") == "supersedes"
                and f.get("current") is True and f.get("object") == drawer_id):
            subject = f.get("subject")
            return subject if isinstance(subject, str) and subject else None
    return None


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n - 3] + "..."


def _field(value) -> str:
    """One-line, length-capped metadata. Newlines can't forge an entry line."""
    return _cut(_collapse(value if isinstance(value, str) else str(value)),
                FIELD_MAX)


def _line(e: dict, each: int) -> str:
    text = _cut(_collapse(e.get("text")), each)
    filed = e.get("filed_at")
    filed = _field(filed[:10]) if isinstance(filed, str) else ""
    filed = f"filed {filed}" if filed else "filed unknown"
    rep = e.get("replaced_by")
    rep = _field(rep) if isinstance(rep, str) else ""
    marker = f" replaced by {rep}" if rep else ""
    return (f"- {_field(e.get('drawer_id'))} ({_field(e.get('wing'))}/"
            f"{_field(e.get('room'))}, {filed}){marker}: {text}")


def render(entries: list, label: str, total: int = 2500, each: int = 400) -> str:
    entries = [e for e in entries if isinstance(e, dict)]
    if not entries:
        return ""
    out = HEADER.format(label=label)
    shown = 0
    for e in entries:
        line = _line(e, each)
        if len(out) + 1 + len(line) > total:
            break
        out += "\n" + line
        shown += 1
    # A header with no entry under it, or one that passes the total alone,
    # tells the reader nothing.
    return out if shown else ""


def recall(st: Status, query: str, label: str, total: int = 2500,
           deadline_s: float = 4.0, clock=time.monotonic,
           wing: Optional[str] = None) -> str:
    """Search the whole palace, then the session's own wing, and merge.

    A query with a YYYY-MM-DD date also gets a filed_at window pass, whose
    top DATED_LEAD hits come first. It runs after the wing pass,
    one window per date, up to MAX_DATES. It runs with WING_MIN_S left, like the wing pass.

    ``wing`` None means the session repo's wing (home_wing). An empty
    string skips the wing pass. The wing pass is extra: it runs only with
    WING_MIN_S left and a failure there keeps the global results.
    """
    start = clock()
    results = search(st, query, 10, timeout=max(MIN_CALL_S, min(3.0, deadline_s)))
    if wing is None:
        wing = home_wing()
    remaining = deadline_s - (clock() - start)
    if wing and remaining >= WING_MIN_S:
        try:
            results = merge(results, search(st, query, 10, wing=wing,
                                            timeout=min(3.0, remaining - MIN_CALL_S)))
        except HubError:
            pass
    # Window passes run last, so a slow hub can't starve the wing pass.
    dated = []
    for day in query_dates(query)[:MAX_DATES]:
        remaining = deadline_s - (clock() - start)
        window = date_window(day)
        if not window or remaining < WING_MIN_S:
            continue
        try:
            dated += search(st, query, 10, since=window[0], before=window[1],
                            timeout=min(3.0, remaining - MIN_CALL_S))
        except HubError:
            pass
    dated = dated[:DATED_LEAD]
    # Distinct keeps the first copy, so a window hit also in the merge shows once.
    entries = []
    for r in distinct(dated + results, 5):
        e = dict(r)
        remaining = deadline_s - (clock() - start)
        if remaining >= MIN_CALL_S:
            rep = replaced_by(st, e["drawer_id"],
                              timeout=min(MAX_CALL_S, remaining))
            if rep:
                e["replaced_by"] = rep
        entries.append(e)
    return render(entries, label, total)
