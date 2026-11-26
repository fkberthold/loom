"""Decide which drawers and triples belong to the archived Liza project."""
import re
from typing import Iterable, Mapping

LIZA_WINGS = frozenset({
    "liza", "liza_current", "liza_live", "liza-live", "wing_liza",
    "wing_liza_base", "wing_liza_base_session_assistant", "save_liza",
    "liza_base", "sir", "relationships", "jen", "people", "world",
    "technical", "preferences", "temporal", "pataphysics",
})

# Mined conversations are archived too, but they aren't Liza content.
ARCHIVED_WINGS = LIZA_WINGS | {"sessions"}

_PIPELINE_RE = re.compile(r":liza:\d+$")
_ENTITY_RE = re.compile(r"^(sir|liza|jen)$|^liza[-_]")
# Longest first, so liza_base wins over liza.
_PREFIXES = tuple(
    f"drawer_{w}_" for w in sorted(LIZA_WINGS, key=len, reverse=True)
)


def is_archived_wing(wing: str) -> bool:
    return wing in ARCHIVED_WINGS


def partition_drawers(rows: Iterable[dict]) -> tuple[list[dict], list[dict]]:
    live: list[dict] = []
    archived: list[dict] = []
    for row in rows:
        (archived if is_archived_wing(row["wing"]) else live).append(row)
    return live, archived


def classify_triple(triple: dict, drawer_wings: Mapping[str, str]) -> str | None:
    # Export rows can lack these keys or carry null, so treat both as absent.
    refs = [r for r in (triple.get("source_drawer_id"), triple.get("source_closet")) if r]
    for ref in refs:
        if drawer_wings.get(ref) in LIZA_WINGS or ref.startswith(_PREFIXES):
            return "drawer"
    if any(_PIPELINE_RE.search(ref) for ref in refs):
        return "pipeline"
    for key in ("subject", "object"):
        name = (triple.get(key) or "").strip().lower()
        if _ENTITY_RE.match(name):
            return "entity"
    return None
