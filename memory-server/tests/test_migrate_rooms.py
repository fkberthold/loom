import json, pytest
from migrate_upstream.rooms import load_room_map, map_row, ROOM_MAP_PATH

def write_map(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"confirmed_groups": [], "pairs": {
        "SocietyRules/decisions": {"to": "societyrules/decisions", "rule": "R"},
        "wing_claude-opus-4-7/diary": {"to": "wing_claude-opus/diary", "rule": "A", "agent_if_missing": "claude-opus"},
        "x/y": {"to": "a/b", "rule": "L", "confirm": "g1", "otherwise": "x/y"}}}))
    return p

def test_rename(tmp_path):
    m = load_room_map(write_map(tmp_path))
    r = map_row({"id": "1", "wing": "SocietyRules", "room": "decisions"}, m)
    assert (r["wing"], r["room"]) == ("societyrules", "decisions")

def test_agent_if_missing_only_when_absent(tmp_path):
    m = load_room_map(write_map(tmp_path))
    assert map_row({"wing": "wing_claude-opus-4-7", "room": "diary"}, m)["agent"] == "claude-opus"
    assert map_row({"wing": "wing_claude-opus-4-7", "room": "diary", "agent": "z"}, m)["agent"] == "z"

def test_confirm_group(tmp_path):
    p = write_map(tmp_path)
    assert map_row({"wing": "x", "room": "y"}, load_room_map(p))["wing"] == "x"
    assert map_row({"wing": "x", "room": "y"}, load_room_map(p, confirmed=["g1"]))["wing"] == "a"

def test_missing_pair_fails_loud(tmp_path):
    with pytest.raises(KeyError, match="no room-map entry for nope/none"):
        map_row({"wing": "nope", "room": "none"}, load_room_map(write_map(tmp_path)))

def test_shipped_map_keeps_decisions_rooms():
    m = load_room_map(ROOM_MAP_PATH)
    assert all(v["room"] == "decisions" for k, v in m.items() if k.endswith("/decisions"))

def test_agent_is_lowercased(tmp_path):
    m = load_room_map(write_map(tmp_path))
    assert map_row({"wing": "SocietyRules", "room": "decisions", "agent": "Claude-Opus"}, m)["agent"] == "claude-opus"

def test_missing_null_and_empty_agent_all_count_as_missing(tmp_path):
    m = load_room_map(write_map(tmp_path))
    base = {"wing": "wing_claude-opus-4-7", "room": "diary"}
    for extra in ({}, {"agent": None}, {"agent": ""}):
        assert map_row({**base, **extra}, m)["agent"] == "claude-opus"

def test_agent_if_missing_is_lowercased(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"pairs": {"a/b": {"to": "c/d", "agent_if_missing": "Claude-Opus"}}}))
    assert map_row({"wing": "a", "room": "b"}, load_room_map(p))["agent"] == "claude-opus"

def test_no_agent_stays_absent_when_map_has_none(tmp_path):
    m = load_room_map(write_map(tmp_path))
    assert "agent" not in map_row({"wing": "SocietyRules", "room": "decisions"}, m)

def test_input_row_is_not_mutated_and_chunks_keep_fields(tmp_path):
    m = load_room_map(write_map(tmp_path))
    row = {"id": "c1", "wing": "SocietyRules", "room": "decisions", "chunk_index": 3, "text": "t"}
    out = map_row(row, m)
    assert row["wing"] == "SocietyRules"
    assert (out["id"], out["chunk_index"], out["text"]) == ("c1", 3, "t")
