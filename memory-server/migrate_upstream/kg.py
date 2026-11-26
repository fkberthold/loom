"""Merge KG triples and tunnels from Dolt and the old palace."""
from typing import Iterable, Mapping

from .liza import classify_triple, is_archived_wing


def spo_key(t: dict) -> tuple[str, str, str]:
    return tuple((t.get(k) or "").strip().lower() for k in ("subject", "predicate", "object"))


def merge_kg(
    dolt: Iterable[dict], old: Iterable[dict], drawer_wings: Mapping[str, str]
) -> tuple[list[dict], list[dict]]:
    live: list[dict] = []
    archived: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    # Dolt goes first so it wins ties. Upstream lowercases entities, so Dolt
    # collides with itself too. Duplicates are dropped, never archived.
    for t in [*dolt, *old]:
        key = spo_key(t)
        if key in seen:
            continue
        seen.add(key)
        reason = classify_triple(t, drawer_wings)
        if reason:
            archived.append({**t, "archive_reason": reason})
        else:
            live.append(t)
    return live, archived


def normalize_old_tunnel(t: dict) -> dict:
    out = {k: v for k, v in t.items() if k not in ("source", "target")}
    out["source_wing"] = t["source"]["wing"]
    out["source_room"] = t["source"]["room"]
    out["target_wing"] = t["target"]["wing"]
    out["target_room"] = t["target"]["room"]
    return out


def merge_tunnels(
    dolt: Iterable[dict],
    old: Iterable[dict],
    room_map: dict[str, dict],
    live_pairs: set[tuple[str, str]],
) -> tuple[list[dict], list[dict]]:
    live: list[dict] = []
    archived: list[dict] = []
    seen: set[tuple] = set()
    flat = [*dolt, *(normalize_old_tunnel(t) for t in old)]
    for t in flat:
        # Liza wings have no live room-map entries, so check them first.
        if is_archived_wing(t["source_wing"]) or is_archived_wing(t["target_wing"]):
            archived.append({**t, "archive_reason": "liza"})
            continue
        src = room_map.get(f"{t['source_wing']}/{t['source_room']}")
        dst = room_map.get(f"{t['target_wing']}/{t['target_room']}")
        if not src or not dst:
            archived.append({**t, "archive_reason": "endpoint_missing"})
            continue
        ends = ((src["wing"], src["room"]), (dst["wing"], dst["room"]))
        if not set(ends) <= live_pairs:
            archived.append({**t, "archive_reason": "endpoint_missing"})
            continue
        key = tuple(sorted(ends))
        if key in seen:
            continue
        seen.add(key)
        live.append({**t, "source_wing": ends[0][0], "source_room": ends[0][1],
                     "target_wing": ends[1][0], "target_room": ends[1][1]})
    return live, archived
