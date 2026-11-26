"""Apply the agreed wing/room remapping to exported rows."""
import json
from pathlib import Path
from typing import Iterable

ROOM_MAP_PATH = Path(__file__).with_name("rooms-map.json")


def _split(pair: str) -> tuple[str, str]:
    wing, _, room = pair.partition("/")
    return wing, room


def load_room_map(path: Path = ROOM_MAP_PATH, confirmed: Iterable[str] = ()) -> dict[str, dict]:
    data = json.loads(Path(path).read_text())
    groups = set(data.get("confirmed_groups", [])) | set(confirmed)
    out = {}
    for pair, entry in data["pairs"].items():
        target = entry["to"]
        if "confirm" in entry and entry["confirm"] not in groups:
            target = entry["otherwise"]
        wing, room = _split(target)
        out[pair] = {"wing": wing, "room": room, "agent": entry.get("agent_if_missing")}
    return out


def map_row(row: dict, room_map: dict[str, dict]) -> dict:
    """Return a copy with wing and room remapped.

    Works on chunk rows too, since each carries its own wing and room.
    Upstream's diary_read filters on a lowercased agent, so agent is lowercased.
    """
    key = f"{row['wing']}/{row['room']}"
    if key not in room_map:
        raise KeyError(f"no room-map entry for {key}")
    entry = room_map[key]
    out = dict(row, wing=entry["wing"], room=entry["room"])
    agent = row.get("agent") or entry["agent"]
    if agent:
        out["agent"] = agent.lower()
    return out
