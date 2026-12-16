"""Read a design doc's Requirements delta and compare it to the record.

Stdlib only. The intent-delta-first check calls these three functions.
"""
import os
import re
from typing import Optional

HEADING = "## Requirements delta"
SPEC_DIR = os.path.join("docs", "superpowers", "specs")
MAX_IDS = 10


def section(spec_text: str) -> str:
    lines = spec_text.splitlines()
    out = []
    inside = False
    for line in lines:
        if not inside:
            if line.rstrip() == HEADING:
                inside = True
            continue
        if line.startswith("## "):
            break
        out.append(line)
    return "\n".join(out)


def summary(missing: list, cap: int = MAX_IDS) -> str:
    """The first `cap` ids joined by commas, plus " and <k> more" when cut."""
    shown = ", ".join(missing[:cap])
    if len(missing) > cap:
        shown += " and %d more" % (len(missing) - cap)
    return shown


def error_line(e: Exception) -> str:
    """The first line of an error, cut to 150 characters."""
    return (str(e).splitlines() or ["unknown error"])[0][:150]


def delta_ids(spec_text: str, project: str) -> list:
    """IDs named in the Requirements delta section, in order, without repeats."""
    pat = re.compile(r"\b(" + re.escape(project) + r"-REQ-\d+)@\d+")
    seen = []
    for m in pat.finditer(section(spec_text)):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def unanswered(rec: dict, ids: list) -> list:
    """IDs with no active or retired item in the record."""
    answered = set()
    for item in (rec or {}).get("requirements") or []:
        if isinstance(item, dict) and item.get("status") in ("active", "retired"):
            answered.add(item.get("id"))
    return [i for i in ids if i not in answered]


def _has_delta(path: str) -> bool:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return any(line.rstrip() == HEADING for line in f)
    except OSError:
        return False


def spec_for(args, repo_root: str) -> Optional[str]:
    """The spec to check: one named in args, else the newest with a delta."""
    text = args if isinstance(args, str) else ""
    for word in text.split():
        if not word.endswith(".md"):
            continue
        norm = os.path.normpath(word)
        if not norm.startswith(SPEC_DIR + os.sep):
            continue
        path = os.path.join(repo_root, norm)
        if os.path.isfile(path):
            return path
    folder = os.path.join(repo_root, SPEC_DIR)
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".md")]
    except OSError:
        return None
    found = []
    for n in names:
        p = os.path.join(folder, n)
        if os.path.isfile(p) and _has_delta(p):
            found.append((os.path.getmtime(p), p))
    if not found:
        return None
    return max(found)[1]
