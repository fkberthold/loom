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
# Jen only counts exactly, since Hundred Acre Woods names her too.
_ENTITY_RE = re.compile(r"^jen$|^liza[-_]")
# Liza and Sir count as any token of a name (R22). Code names like
# route_sir_touches and SirPresence join words with _ or CamelCase.
_LIZA_TOKENS = frozenset({"liza", "sir"})
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
# Many refs name a Liza wing or bead with no drawer id, like liza_base/decisions,
# liza_base-4tyw or "drawer in wing sir / room family". Words like lizard pass.
_REF_RE = re.compile(r"^liza[-_/ ]|^(sir|liza|jen)$|\bwing (sir|jen|liza[\w-]*)\b", re.I)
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


def _tokens(name: str) -> set[str]:
    # [\W_] is any non-alphanumeric, so letters like é stay inside a token.
    return {t.lower() for piece in re.split(r"[\W_]+", name)
            for t in _CAMEL_RE.split(piece) if t}


def is_liza_ref(ref: str, drawer_wings: Mapping[str, str]) -> bool:
    """True when a drawer id or closet ref points at Liza content."""
    return (drawer_wings.get(ref) in LIZA_WINGS or ref.startswith(_PREFIXES)
            or bool(_REF_RE.search(ref.strip())))


def classify_triple(triple: dict, drawer_wings: Mapping[str, str]) -> str | None:
    # Export rows can lack these keys or carry null, so treat both as absent.
    refs = [r for r in (triple.get("source_drawer_id"), triple.get("source_closet")) if r]
    if any(is_liza_ref(ref, drawer_wings) for ref in refs):
        return "drawer"
    if any(_PIPELINE_RE.search(ref) for ref in refs):
        return "pipeline"
    for key in ("subject", "object"):
        raw = (triple.get(key) or "").strip()
        name = raw.lower()
        # The reason names the field that matched, so a Liza drawer id used as
        # an entity is "entity", not "drawer". Tokens need the raw case.
        if (_ENTITY_RE.match(name) or name.startswith(_PREFIXES)
                or _tokens(raw) & _LIZA_TOKENS):
            return "entity"
    return None
