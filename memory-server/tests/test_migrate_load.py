"""Tests for migrate_upstream.load. Fixture exports under tmp_path only."""
import importlib.util
import json
import os

import pytest

# Not importorskip: that imports mempalace before isolate_home can run (R2).
if importlib.util.find_spec("mempalace") is None:
    pytest.skip("needs mempalace 3.12, run it under uv", allow_module_level=True)

import migrate_upstream.load as load  # noqa: E402
from migrate_upstream.export import read_jsonl_xz, write_jsonl_xz  # noqa: E402
from migrate_upstream.load import build_palace, isolate_home  # noqa: E402
from migrate_fixtures import write_fixture_exports  # noqa: E402


@pytest.fixture(scope="module")
def isolated_home(tmp_path_factory):
    # mempalace and chromadb read HOME at import time, so isolate once per
    # module, before the first import. Each test gets its own palace path.
    saved = dict(os.environ)
    isolate_home(tmp_path_factory.mktemp("home"))
    yield
    os.environ.clear()
    os.environ.update(saved)


def test_build_from_fixture(tmp_path, isolated_home):
    exports = tmp_path / "ex"
    exports.mkdir()
    rmap = write_fixture_exports(exports)
    m = build_palace(exports, tmp_path / "loom" / "palace", room_map_path=rmap)
    assert m["drawers"] == 4          # 2 loom chunks + 1 dreamer drawer + 1 diary row
    assert m["closets"] == 1
    assert (m["kg_live"], m["kg_archived"]) == (1, 1)
    assert m["kg_merged_on_write"] == 0
    assert m["tunnels_live"] == 1
    assert m["rows_archived"] == 1
    assert m["agents"] == ["claude-opus"]
    assert m["logical_ids"] == [
        "diary_wing_claude-opus-4-7_0001",
        "drawer_dreamer-engine_architecture_0001",
        "drawer_loom_decisions_0001",
    ]
    assert (tmp_path / "loom" / "migration-manifest.json").exists()
    assert (tmp_path / "loom" / "tunnels.json").exists()   # sidecar beside the palace dir, not in a shared parent
    # The old palace nests a tunnel's drawer ids, and they must survive the build.
    [tunnel] = json.loads((tmp_path / "loom" / "tunnels.json").read_text())
    assert tunnel["source"]["drawer_id"] == "drawer_loom_decisions_0001"
    assert "drawer_id" not in tunnel["target"]


def test_tunnel_to_closet_only_room_is_archived(tmp_path, isolated_home, monkeypatch):
    # create_tunnel only counts drawers as a room, so a closet-only endpoint
    # must archive before the write instead of raising after it.
    exports = tmp_path / "ex"
    exports.mkdir()
    rmap = write_fixture_exports(exports)
    rows = list(read_jsonl_xz(exports / "dolt-drawers.jsonl.xz"))
    closet = next(r for r in rows if r["id"].startswith("closet_"))
    write_jsonl_xz(exports / "dolt-drawers.jsonl.xz",
                   [*rows, {**closet, "id": "closet_loom_notes_0001", "room": "notes"}])
    room_map = json.loads(rmap.read_text())
    room_map["pairs"]["loom/notes"] = {"to": "loom/notes"}
    rmap.write_text(json.dumps(room_map))
    write_jsonl_xz(exports / "dolt-tunnels.jsonl.xz", [
        {"id": "tun-closet", "source_wing": "loom", "source_room": "decisions",
         "source_drawer_id": None, "target_wing": "loom", "target_room": "notes",
         "target_drawer_id": None, "label": "closet only", "kind": "explicit",
         "created_at": "2026-11-01T12:00:00"},
    ])
    seen = {}
    real = load.merge_tunnels

    def spy(*args):
        seen["live"], seen["archived"] = real(*args)
        return seen["live"], seen["archived"]

    monkeypatch.setattr(load, "merge_tunnels", spy)
    m = build_palace(exports, tmp_path / "loom" / "palace", room_map_path=rmap)
    assert (m["closets"], m["tunnels_live"], m["tunnels_archived"]) == (2, 1, 1)
    assert [(t["id"], t["archive_reason"]) for t in seen["archived"]] == [
        ("tun-closet", "endpoint_missing")]


def test_kg_live_counts_stored_triples(tmp_path, isolated_home):
    # merge_kg only lowercases its key. Upstream also turns spaces in a
    # predicate into underscores, so these two land as one stored triple.
    exports = tmp_path / "ex"
    exports.mkdir()
    rmap = write_fixture_exports(exports)
    kg = list(read_jsonl_xz(exports / "dolt-kg.jsonl.xz"))
    kg += [{**kg[0], "id": "t-a", "predicate": "depends on", "object": "dolt"},
           {**kg[0], "id": "t-b", "predicate": "depends_on", "object": "dolt"}]
    write_jsonl_xz(exports / "dolt-kg.jsonl.xz", kg)
    m = build_palace(exports, tmp_path / "loom" / "palace", room_map_path=rmap)
    assert (m["kg_live"], m["kg_merged_on_write"], m["kg_archived"]) == (2, 1, 1)


def test_refuses_nonempty_palace(tmp_path, isolated_home):
    exports = tmp_path / "ex"
    exports.mkdir()
    rmap = write_fixture_exports(exports)
    build_palace(exports, tmp_path / "loom" / "palace", room_map_path=rmap)
    with pytest.raises(SystemExit, match="already holds"):
        build_palace(exports, tmp_path / "loom" / "palace", room_map_path=rmap)


def test_refuses_parent_with_tunnels(tmp_path, isolated_home):
    # A tunnels.json beside the palace dir means the parent is shared, as
    # ~/.mempalace is with the old palace.
    exports = tmp_path / "ex"
    exports.mkdir()
    rmap = write_fixture_exports(exports)
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "tunnels.json").write_text('[{"id": "old"}]')
    with pytest.raises(SystemExit, match="already holds tunnels.json"):
        build_palace(exports, tmp_path / "shared" / "palace", room_map_path=rmap)
    assert json.loads((tmp_path / "shared" / "tunnels.json").read_text()) == [{"id": "old"}]
    assert not (tmp_path / "shared" / "palace").exists()


def test_refusal_leaves_target_untouched(tmp_path, isolated_home):
    # A typo like --palace ~/.mempalace must refuse before opening anything.
    exports = tmp_path / "ex"
    exports.mkdir()
    rmap = write_fixture_exports(exports)
    palace = tmp_path / "loom" / "palace"
    palace.mkdir(parents=True)
    (palace / "knowledge_graph.sqlite3").write_bytes(b"dummy")
    past = 1_700_000_000_000_000_000
    for p in (palace / "knowledge_graph.sqlite3", palace):
        os.utime(p, ns=(past, past))

    def listing():
        return {p.name: (p.stat().st_mtime_ns, p.stat().st_size)
                for p in palace.iterdir()}, palace.stat().st_mtime_ns

    before = listing()
    with pytest.raises(SystemExit, match="already holds knowledge_graph.sqlite3"):
        build_palace(exports, palace, room_map_path=rmap)
    assert listing() == before


def test_agentless_diary_fails_before_writing(tmp_path, isolated_home):
    # Upstream's diary_read filters on agent, so this row would read back empty.
    exports = tmp_path / "ex"
    exports.mkdir()
    rmap = write_fixture_exports(exports)
    room_map = json.loads(rmap.read_text())
    del room_map["pairs"]["wing_claude-opus-4-7/diary"]["agent_if_missing"]
    rmap.write_text(json.dumps(room_map))
    with pytest.raises(ValueError, match="diary_wing_claude-opus-4-7_0001"):
        build_palace(exports, tmp_path / "loom" / "palace", room_map_path=rmap)
    assert not (tmp_path / "loom").exists()


def test_config_json_cannot_change_backend_or_model(tmp_path, isolated_home):
    # The production build runs with the real HOME before config.json moves to
    # the new backend, so config.json must not steer the build.
    exports = tmp_path / "ex"
    exports.mkdir()
    rmap = write_fixture_exports(exports)
    palace = tmp_path / "loom" / "palace"
    cfg = os.path.join(os.environ["MEMPALACE_CONFIG_DIR"], "config.json")
    with open(cfg, "w") as f:
        # A near-miss model name raises if read, so nothing gets downloaded.
        json.dump({"palace_path": str(palace), "backend": "chroma",
                   "embedding_model": "embeddinggemm2"}, f)
    try:
        build_palace(exports, palace, room_map_path=rmap)
    finally:
        os.remove(cfg)
    assert (palace / "sqlite_exact.sqlite3").exists()
    assert not (palace / "chroma.sqlite3").exists()
    from mempalace.palace import get_collection

    col = get_collection(str(palace), create=False, backend="sqlite_exact")
    assert col.get_stored_embedder_identity().model_name == "minilm"
