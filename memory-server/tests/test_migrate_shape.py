import collections
from migrate_upstream.shape import native_rows, tags_string

def rows_fixture():
    return [
        {"id": "drawer_loom_decisions_p", "wing": "loom", "room": "decisions", "text": "AB",
         "filed_at": "2026-08-01 10:00:00", "tags": ["exploration"]},
        {"id": "drawer_loom_decisions_p_chunk_000000", "wing": "loom", "room": "decisions", "text": "A",
         "parent_drawer_id": "drawer_loom_decisions_p", "chunk_index": 0, "filed_at": "2026-08-02 10:00:00"},
        {"id": "drawer_loom_decisions_p_chunk_000001", "wing": "loom", "room": "decisions", "text": "B",
         "parent_drawer_id": "drawer_loom_decisions_p", "chunk_index": 1, "filed_at": "2026-08-02 10:00:00"},
        {"id": "closet_loom_x", "wing": "loom", "room": "decisions", "text": "c"},
        {"id": "diary_opus_1", "wing": "wing_claude-opus", "room": "diary", "text": "d", "agent": "claude-opus"},
        {"id": "drawer_loom_long", "wing": "loom", "room": "findings", "text": "x" * 1700},
    ]

def test_tags_string():
    assert tags_string(["a", "b"]) == ",a,b," and tags_string([]) == ""

def test_chunked_drawer_keeps_only_chunks_with_parent_stamps():
    out = {i: (t, d, m) for t, i, d, m in native_rows(rows_fixture(), collections.Counter())}
    assert "drawer_loom_decisions_p" not in out
    t, d, m = out["drawer_loom_decisions_p_chunk_000001"]
    assert t == "drawers" and m["parent_drawer_id"] == "drawer_loom_decisions_p"
    assert m["filed_at"].startswith("2026-08-01") and m["tags"] == ",exploration,"

def test_closet_goes_to_closets():
    out = {i: t for t, i, d, m in native_rows(rows_fixture(), collections.Counter())}
    assert out["closet_loom_x"] == "closets"

def test_diary_row_carries_agent():
    out = {i: m for t, i, d, m in native_rows(rows_fixture(), collections.Counter())}
    assert out["diary_opus_1"]["agent"] == "claude-opus"

def test_long_row_split_at_800():
    out = [(i, d) for t, i, d, m in native_rows(rows_fixture(), collections.Counter()) if i.startswith("drawer_loom_long")]
    assert [i for i, _ in out] == [f"drawer_loom_long_chunk_{n:06d}" for n in range(3)]
    assert [len(d) for _, d in out] == [800, 800, 100]

def test_null_optional_fields_do_not_crash():
    row = {"id": "drawer_loom_n", "wing": "loom", "room": "r", "text": "t", "filed_at": None,
           "tags": None, "extra_meta": None, "chunk_index": None, "agent": None}
    (_, _, _, m), = native_rows([row], collections.Counter())
    assert m["filed_at"] == "" and "tags" not in m and "agent" not in m
    assert "import_source" not in m

def test_split_diary_chunks_carry_agent():
    row = {"id": "diary_a_1", "wing": "w", "room": "diary", "text": "y" * 900, "agent": "a"}
    out = list(native_rows([row], collections.Counter()))
    assert len(out) == 2 and all(m["agent"] == "a" for _, _, _, m in out)
