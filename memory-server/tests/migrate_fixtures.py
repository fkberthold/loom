"""A small export set in the real export format, for the palace builder tests."""
import json
from pathlib import Path

from migrate_upstream.export import write_jsonl_xz

FILED = "2026-11-01T12:00:00"


def _drawer(rid, wing, room, text, **extra):
    row = {"id": rid, "wing": wing, "room": room, "title": None, "text": text,
           "filed_at": FILED, "source_file": None, "chunk_index": 0,
           "parent_drawer_id": None, "added_by": "fixture", "tags": []}
    row.update(extra)
    return row


def _triple(tid, subject, predicate, obj, **extra):
    row = {"id": tid, "subject": subject, "predicate": predicate, "object": obj,
           "confidence": 1.0, "valid_from": None, "valid_to": None,
           "source_closet": None}
    row.update(extra)
    return row


def write_fixture_exports(exports: Path) -> Path:
    """Write the fixture export set and room map into exports. Return the map path."""
    exports = Path(exports)
    parent = "drawer_loom_decisions_0001"
    drawers = [
        _drawer(parent, "loom", "decisions", "Use beads. " * 80, tags=["decision"]),
        _drawer(f"{parent}_chunk_000000", "loom", "decisions", "Use beads. " * 40,
                parent_drawer_id=parent),
        _drawer(f"{parent}_chunk_000001", "loom", "decisions", "Use beads. " * 40,
                parent_drawer_id=parent, chunk_index=1),
        _drawer("drawer_dreamer-engine_architecture_0001", "dreamer-engine",
                "architecture", "The dreamer engine runs offline."),
        _drawer("closet_loom_decisions_0001", "loom", "decisions",
                "beads, decisions", source_file="loom.md"),
        _drawer("drawer_liza_base_decisions_0001", "liza_base", "decisions",
                "Archived Liza content."),
        _drawer("diary_wing_claude-opus-4-7_0001", "wing_claude-opus-4-7", "diary",
                "Finished the palace builder."),
    ]
    write_jsonl_xz(exports / "dolt-drawers.jsonl.xz", drawers)
    write_jsonl_xz(exports / "dolt-kg.jsonl.xz", [
        _triple("t-loom", "loom", "uses", "beads", current=1, created_at=FILED),
    ])
    write_jsonl_xz(exports / "dolt-tunnels.jsonl.xz", [])
    # Old-palace rows keep their nested tunnel shape and named KG entities.
    write_jsonl_xz(exports / "old-kg.jsonl.xz", [
        _triple("t-sir", "sir", "likes", "tea", source_file=None,
                subject_id="sir", object_id="tea", current=True,
                kg_file="knowledge_graph.sqlite3"),
    ])
    write_jsonl_xz(exports / "old-tunnels.jsonl.xz", [
        {"id": "tun-1", "source": {"wing": "loom", "room": "decisions",
                                   "drawer_id": "drawer_loom_decisions_0001"},
         "target": {"wing": "dreamer-engine", "room": "architecture"},
         "label": "fixture link", "kind": "explicit",
         "created_at": "2026-11-01T12:00:00+00:00"},
    ])
    room_map = exports / "rooms-map.json"
    room_map.write_text(json.dumps({
        "confirmed_groups": [],
        "pairs": {
            "loom/decisions": {"to": "loom/decisions"},
            "dreamer-engine/architecture": {"to": "dreamer-engine/architecture"},
            "wing_claude-opus-4-7/diary": {"to": "wing_claude-opus/diary",
                                           "agent_if_missing": "claude-opus"},
        },
    }, indent=1))
    return room_map
