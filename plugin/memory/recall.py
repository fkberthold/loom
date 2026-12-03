"""Build task queries, search the hub and render capped, dated recall."""
import re
import time
from typing import Optional

from .hub import HubError, Status, call_tool, search

CUT = 250
CHUNK = re.compile(r"_chunk_\d+$")
HEADER = ("Memory for {label}, from MemPalace. Each entry is dated. Check one "
          "against the code or the record before acting on it. Full text: "
          "mempalace_get_drawer with its id.")
MIN_CALL_S = 0.25
MAX_CALL_S = 1.0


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


def _line(e: dict, each: int) -> str:
    text = _collapse(e.get("text"))
    if len(text) > each:
        text = text[:each - 3] + "..."
    filed = e.get("filed_at")
    filed = filed[:10] if isinstance(filed, str) and filed else None
    filed = f"filed {filed}" if filed else "filed unknown"
    rep = e.get("replaced_by")
    marker = f" replaced by {rep}" if isinstance(rep, str) and rep else ""
    return (f"- {e.get('drawer_id')} ({e.get('wing')}/{e.get('room')}, "
            f"{filed}){marker}: {text}")


def render(entries: list, label: str, total: int = 2500, each: int = 400) -> str:
    entries = [e for e in entries if isinstance(e, dict)]
    if not entries:
        return ""
    out = HEADER.format(label=label)
    for e in entries:
        line = _line(e, each)
        if len(out) + 1 + len(line) > total:
            break
        out += "\n" + line
    return out


def recall(st: Status, query: str, label: str, total: int = 2500,
           deadline_s: float = 4.0, clock=time.monotonic) -> str:
    start = clock()
    entries = []
    for r in distinct(search(st, query, 10), 5):
        e = dict(r)
        remaining = deadline_s - (clock() - start)
        if remaining >= MIN_CALL_S:
            rep = replaced_by(st, e["drawer_id"],
                              timeout=min(MAX_CALL_S, remaining))
            if rep:
                e["replaced_by"] = rep
        entries.append(e)
    return render(entries, label, total)
