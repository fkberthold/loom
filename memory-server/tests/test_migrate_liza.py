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

def test_ref_naming_a_liza_wing_or_bead():
    # Shapes seen in the trial data's source_closet, none with a drawer_ prefix.
    for ref in ("liza_base/decisions", "liza_base", "liza_base-4tyw", "liza_base-0rt build",
                "liza_base/decisions EXPLORATION mutable expertise F8", "Sir",
                "drawer in wing sir / room family (channel boundary 2026-05-2"):
        for key in ("source_closet", "source_drawer_id"):
            t = {"subject": "x", "predicate": "p", "object": "y", key: ref}
            assert classify_triple(t, {}) == "drawer", (key, ref)

def test_liza_drawer_id_as_subject_or_object():
    # The reason names the field that matched, so a Liza drawer id there is "entity".
    t = {"subject": "drawer_liza_base_milestones_dc5aed9", "predicate": "start_here_drawer", "object": "y"}
    assert classify_triple(t, {}) == "entity"
    t = {"subject": "x", "predicate": "drawer_id", "object": "drawer_liza_base_decisions_727d6467"}
    assert classify_triple(t, {}) == "entity"
    t = {"subject": "x", "predicate": "p", "object": "drawer_liza_base_decisions filed at session-close"}
    assert classify_triple(t, {}) == "entity"

def test_near_misses_kept():
    t = {"subject": "drawer_loom_decisions_x", "predicate": "p", "object": "lizard-free",
         "source_closet": "lizard-notes"}
    assert classify_triple(t, {}) is None
    for ref in ("drawer in wing sirius / room x", "drawer in wing loom / room decisions",
                "loom/decisions", "lizardry", "sirloin"):
        assert classify_triple({"subject": "x", "predicate": "p", "object": "y", "source_closet": ref}, {}) is None, ref

def test_liza_or_sir_as_a_whole_word_in_an_entity():
    # R21: Liza and Sir show up inside longer names. Jen stays exact-match.
    for name in ("the previous Liza", "Liza v2 personality attractor", "Sir-loop",
                 "${LIZA_HOME}/config/liza.yaml", "Liza's personal palace"):
        for key in ("subject", "object"):
            t = {"subject": "x", "predicate": "p", "object": "y", key: name}
            assert classify_triple(t, {}) == "entity", (key, name)

def test_word_rule_near_misses_kept():
    # route_sir_touches moved to the token test under R22.
    for name in ("lizard", "sirloin", "Jen live playthrough"):
        for key in ("subject", "object"):
            t = {"subject": "x", "predicate": "p", "object": "y", key: name}
            assert classify_triple(t, {}) is None, (key, name)

def test_liza_or_sir_token_in_an_entity():
    # R22: underscores and CamelCase split a name into tokens too.
    for name in ("route_sir_touches", "touch_routing.route_sir_touches", "bd liza_base-2g2j.1",
                 "SirPresence", "SirPresence_v2", "liza_home", "LIZA_HOME",
                 "1.8_between_sir_just_arrived", "getSirState"):
        for key in ("subject", "object"):
            t = {"subject": "x", "predicate": "p", "object": "y", key: name}
            assert classify_triple(t, {}) == "entity", (key, name)

def test_token_rule_near_misses_kept():
    # A token has to be exactly liza or sir. sirs_day is pinned so that taking
    # plurals is a ruling, not an accident. Sirène checks é isn't a separator.
    for name in ("serialization", "desire", "sirloin", "lizard", "Jen live playthrough",
                 "DEFAULT_DESIRED_FOCAL", "parallelizability", "Sirène", "sirs_day_wake_surface"):
        for key in ("subject", "object"):
            t = {"subject": "x", "predicate": "p", "object": "y", key: name}
            assert classify_triple(t, {}) is None, (key, name)
