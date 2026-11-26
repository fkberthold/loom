from migrate_upstream.liza import LIZA_WINGS, is_archived_wing, partition_drawers, classify_triple

def test_wing_list_is_exact():
    assert len(LIZA_WINGS) == 18
    assert {"liza_base", "sir", "pataphysics", "liza-live"} <= LIZA_WINGS
    assert "loom" not in LIZA_WINGS

def test_sessions_is_archived_but_not_liza():
    assert is_archived_wing("sessions") and "sessions" not in LIZA_WINGS

def test_partition_keeps_order_and_splits_on_wing():
    rows = [{"id": "a", "wing": "loom"}, {"id": "b", "wing": "liza_base"}, {"id": "c", "wing": "tla_puzzles"}]
    live, archived = partition_drawers(rows)
    assert [r["id"] for r in live] == ["a", "c"] and [r["id"] for r in archived] == ["b"]

def test_triple_citing_liza_drawer_by_lookup():
    t = {"subject": "x", "predicate": "p", "object": "y", "source_closet": "d1"}
    assert classify_triple(t, {"d1": "liza_base"}) == "drawer"

def test_triple_citing_liza_drawer_by_id_prefix():
    t = {"subject": "x", "predicate": "p", "object": "y", "source_drawer_id": "drawer_liza_base_decisions_abc"}
    assert classify_triple(t, {}) == "drawer"

def test_triple_from_liza_pipeline():
    t = {"subject": "x", "predicate": "p", "object": "y", "source_closet": "2026-07-22T17:54:13.976501+00:00:liza:15"}
    assert classify_triple(t, {}) == "pipeline"

def test_triple_with_liza_entity():
    for s in ("Sir", "liza", "JEN", "liza_base-pdx", "liza-v2"):
        assert classify_triple({"subject": s, "predicate": "p", "object": "y"}, {}) == "entity"

def test_non_liza_triple_kept():
    t = {"subject": "loom", "predicate": "decided", "object": "lizard-free", "source_closet": "drawer_loom_decisions_x"}
    assert classify_triple(t, {"drawer_loom_decisions_x": "loom"}) is None

def test_triple_with_missing_or_null_fields():
    assert classify_triple({}, {}) is None
    t = {"subject": None, "object": None, "source_closet": None, "source_drawer_id": None}
    assert classify_triple(t, {}) is None
    assert classify_triple({"subject": None, "object": "Sir"}, {}) == "entity"
