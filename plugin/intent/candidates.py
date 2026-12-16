"""Candidates the owner hasn't answered, and the session-start message about them.

Stdlib only. An item or term is a candidate while its status is `proposed`.
An id or term name that isn't a non-empty string is skipped.
"""
from typing import Optional


def _named(entries, key: str) -> list:
    return [e.get(key) for e in (entries or [])
            if isinstance(e, dict) and e.get("status") == "proposed"
            and isinstance(e.get(key), str) and e.get(key)]


def waiting(rec: dict) -> tuple:
    return _named(rec.get("requirements"), "id"), _named(rec.get("glossary"), "term")


def _join(names: list, more: int) -> str:
    if more:
        return ", ".join(names) + f" and {more} more"
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def names_shown(ids: list, terms: list, cap: int = 10) -> str:
    """The joined names the message shows, or "" when none wait."""
    names = list(ids) + [f"the term {t}" for t in terms]
    if not names:
        return ""
    shown = names[:cap]
    return _join(shown, len(names) - len(shown))


def message(ids: list, terms: list, session_id: Optional[str] = None, cap: int = 10) -> str:
    lines = []
    if session_id:
        lines.append(f"Anchors captured in this session name it in `where` as `session {session_id}`.")
    names = names_shown(ids, terms, cap)
    if names:
        lines.append("Requirement candidates wait for the owner's yes/no: "
                     + names
                     + ". Bring them to the owner at the end of the current task, "
                       "with each one's exact text.")
    return "\n".join(lines)
