"""Candidates the owner hasn't answered, and the session-start message about them.

Stdlib only. An item or term is a candidate while its status is `proposed`.
"""
from typing import Optional


def waiting(rec: dict) -> tuple:
    ids = [i.get("id") for i in (rec.get("requirements") or [])
           if isinstance(i, dict) and i.get("status") == "proposed" and i.get("id")]
    terms = [t.get("term") for t in (rec.get("glossary") or [])
             if isinstance(t, dict) and t.get("status") == "proposed" and t.get("term")]
    return ids, terms


def _join(names: list, more: int) -> str:
    if more:
        return ", ".join(names) + f", and {more} more"
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + ", and " + names[-1]


def message(ids: list, terms: list, session_id: Optional[str] = None, cap: int = 10) -> str:
    lines = []
    if session_id:
        lines.append(f"Anchors captured in this session name it in `where` as `session {session_id}`.")
    names = list(ids) + [f"the term {t}" for t in terms]
    if names:
        shown = names[:cap]
        lines.append("Requirement candidates wait for the owner's yes/no: "
                     + _join(shown, len(names) - len(shown))
                     + ". Bring them to the owner at the end of the current task, "
                       "with each one's exact text.")
    return "\n".join(lines)
