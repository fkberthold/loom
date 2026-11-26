from migrate_upstream.kg import merge_kg, merge_tunnels, normalize_old_tunnel, spo_key


def T(s, p, o, **kw):
    return {"subject": s, "predicate": p, "object": o, **kw}


def test_dolt_wins_and_liza_archived():
    dolt = [T("loom", "decided", "x", confidence=0.9), T("sir", "likes", "tea")]
    old = [T("LOOM", "Decided", "X", confidence=0.1), T("mforth", "uses", "forth")]
    live, archived = merge_kg(dolt, old, {})
    assert [t["subject"] for t in live] == ["loom", "mforth"] and live[0]["confidence"] == 0.9
    assert [(t["subject"], t["archive_reason"]) for t in archived] == [("sir", "entity")]


def test_dedup_within_dolt_first_wins_and_dupes_not_archived():
    dolt = [T("Loom", "uses", "Bash", confidence=0.5), T("loom", "USES", "bash", confidence=0.7)]
    live, archived = merge_kg(dolt, [], {})
    assert len(live) == 1 and live[0]["confidence"] == 0.5
    assert archived == []


def test_liza_duplicate_archived_once():
    dolt = [T("sir", "likes", "tea"), T("SIR", "likes", "Tea")]
    live, archived = merge_kg(dolt, [], {})
    assert live == [] and len(archived) == 1


def test_spo_key():
    assert spo_key(T(" A ", "B", "c ")) == ("a", "b", "c")


M = {"loom/decisions": {"wing": "loom", "room": "decisions", "agent": None},
     "dreamer-engine/architecture": {"wing": "dreamer-engine", "room": "architecture", "agent": None}}
PAIRS = {("loom", "decisions"), ("dreamer-engine", "architecture")}


def test_tunnels():
    old = [{"id": "1", "source": {"wing": "loom", "room": "decisions"},
            "target": {"wing": "dreamer-engine", "room": "architecture"}, "label": "l"},
           {"id": "2", "source": {"wing": "loom", "room": "decisions"},
            "target": {"wing": "liza_base", "room": "decisions"}, "label": "z"},
           {"id": "3", "source": {"wing": "loom", "room": "gone"},
            "target": {"wing": "dreamer-engine", "room": "architecture"}, "label": "g"}]
    live, archived = merge_tunnels([], old, M, PAIRS)
    assert len(live) == 1 and live[0]["label"] == "l"
    assert sorted(t["archive_reason"] for t in archived) == ["endpoint_missing", "liza"]


def test_tunnels_dolt_wins_dedup_and_maps_endpoints():
    m = {**M, "old/room": {"wing": "loom", "room": "decisions", "agent": None}}
    dolt = [{"id": "d", "source_wing": "old", "source_room": "room", "source_drawer_id": "x",
             "target_wing": "dreamer-engine", "target_room": "architecture",
             "target_drawer_id": None, "label": "dolt", "kind": "k", "created_at": "t"}]
    old = [{"id": "o", "source": {"wing": "dreamer-engine", "room": "architecture"},
            "target": {"wing": "loom", "room": "decisions"}, "label": "old"}]
    live, archived = merge_tunnels(dolt, old, m, PAIRS)
    assert archived == [] and len(live) == 1
    t = live[0]
    assert t["label"] == "dolt" and t["source_drawer_id"] == "x" and t["created_at"] == "t"
    assert (t["source_wing"], t["source_room"]) == ("loom", "decisions")


def test_archived_tunnel_keeps_original_endpoints():
    old = [{"id": "3", "source": {"wing": "loom", "room": "gone"},
            "target": {"wing": "dreamer-engine", "room": "architecture"}, "label": "g"}]
    _, archived = merge_tunnels([], old, M, PAIRS)
    assert archived[0]["source_room"] == "gone"


def test_normalize_old_tunnel():
    n = normalize_old_tunnel({"source": {"wing": "a", "room": "b"}, "target": {"wing": "c", "room": "d"}, "label": "x"})
    assert (n["source_wing"], n["source_room"], n["target_wing"], n["target_room"], n["label"]) == ("a", "b", "c", "d", "x")
