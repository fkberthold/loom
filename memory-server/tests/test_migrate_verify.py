"""Tests for migrate_upstream.verify. Fixture palaces under tmp_path only."""
import importlib.util
import json
import os

import pytest

# Not importorskip: that imports mempalace before isolate_home can run (R2).
if importlib.util.find_spec("mempalace") is None:
    pytest.skip("needs mempalace 3.12, run it under uv", allow_module_level=True)

from migrate_upstream.load import MANIFEST_NAME, build_palace, isolate_home  # noqa: E402
from migrate_upstream.verify import verify_palace  # noqa: E402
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


@pytest.fixture
def built_fixture_palace(tmp_path, isolated_home):
    exports = tmp_path / "ex"
    exports.mkdir()
    rmap = write_fixture_exports(exports)
    palace = tmp_path / "loom" / "palace"
    build_palace(exports, palace, room_map_path=rmap)
    # The CLI reads the manifest file, so the tests do too.
    return palace, json.loads((palace.parent / MANIFEST_NAME).read_text())


def inject_drawer(palace, wing, room, closets=False, n=1):
    from mempalace.palace import get_closets_collection, get_collection

    opener = get_closets_collection if closets else get_collection
    col = opener(str(palace), create=False, backend="sqlite_exact")
    col.upsert(ids=[f"injected_{wing}_{room}_{i}" for i in range(n)],
               documents=["Injected after the build."] * n,
               metadatas=[{"wing": wing, "room": room, "source_file": "",
                           "filed_at": "2026-11-01T12:00:00.000000+00:00"}] * n)


def inject_tunnel(palace, source_wing, source_room, target_wing, target_room, **kw):
    from mempalace.config import MempalaceConfig
    from mempalace.palace_graph import create_tunnel

    # kind="topic" skips create_tunnel's room check, so no Liza drawer is needed.
    create_tunnel(source_wing, source_room, target_wing, target_room, kind="topic",
                  config=MempalaceConfig(palace_path=str(palace)), **kw)


def inject_triple(palace, subject, predicate, obj, **kw):
    from mempalace.knowledge_graph import KnowledgeGraph

    with KnowledgeGraph(db_path=str(palace / "knowledge_graph.sqlite3")) as kg:
        kg.add_triple(subject, predicate, obj, **kw)


def test_clean_palace_passes(built_fixture_palace):
    palace, manifest = built_fixture_palace
    assert verify_palace(palace, manifest) == []


def test_liza_drawer_is_caught(built_fixture_palace):
    palace, manifest = built_fixture_palace
    inject_drawer(palace, wing="liza_base", room="decisions")
    assert any("archived wing" in f for f in verify_palace(palace, manifest))


def test_liza_closet_is_caught(built_fixture_palace):
    palace, manifest = built_fixture_palace
    inject_drawer(palace, wing="sir", room="decisions", closets=True)
    failures = verify_palace(palace, manifest)
    assert any("archived wing" in f and "closet" in f for f in failures)


# The KG stores entity ids, which escape underscores (liza%5Fbase), so the
# second case only fails if the verifier classifies on entity names.
@pytest.mark.parametrize("subject", ["sir", "liza_base"])
def test_liza_triple_is_caught(built_fixture_palace, subject):
    palace, manifest = built_fixture_palace
    inject_triple(palace, subject, "likes", "tea")
    assert any("Liza triple" in f for f in verify_palace(palace, manifest))


# Liza refs without a drawer_ prefix, and a Liza drawer id used as an entity.
@pytest.mark.parametrize("subject, kw", [
    ("x", {"source_closet": "liza_base/decisions"}),
    ("x", {"source_closet": "liza_base-4tyw"}),
    ("x", {"source_closet": "drawer in wing sir / room family"}),
    ("drawer_liza_base_milestones_dc5aed9", {}),
    ("the previous Liza", {}),
    ("route_sir_touches", {}),
    ("SirPresence", {}),
])
def test_liza_ref_triple_is_caught(built_fixture_palace, subject, kw):
    palace, manifest = built_fixture_palace
    inject_triple(palace, subject, "likes", "tea", **kw)
    assert any("Liza triple" in f for f in verify_palace(palace, manifest))


def test_diary_without_agent_is_caught(built_fixture_palace):
    palace, manifest = built_fixture_palace
    manifest = {**manifest, "agents": manifest["agents"] + ["nobody"]}
    assert any("diary_read" in f for f in verify_palace(palace, manifest))


def test_agentless_diary_drawer_is_caught(built_fixture_palace):
    # The manifest's agents come from the same rows, so an agentless diary
    # never reaches that list. The metadata scan has to catch it.
    palace, manifest = built_fixture_palace
    inject_drawer(palace, wing="loom", room="diary")
    manifest = {**manifest, "drawers": manifest["drawers"] + 1}
    assert verify_palace(palace, manifest) == [
        "diary drawer injected_loom_diary_0 has no agent"]


def test_liza_tunnel_wing_is_caught(built_fixture_palace):
    palace, manifest = built_fixture_palace
    inject_tunnel(palace, "sir", "decisions", "loom", "decisions")
    failures = verify_palace(palace, manifest)
    assert any("tunnel" in f and "archived wing 'sir'" in f for f in failures)
    assert any(f.startswith("tunnels: 2 stored") for f in failures)


def test_liza_tunnel_drawer_is_caught(built_fixture_palace):
    # Same endpoints as the fixture's tunnel, so this updates it in place
    # and only the cited drawer is wrong.
    palace, manifest = built_fixture_palace
    inject_tunnel(palace, "loom", "decisions", "dreamer-engine", "architecture",
                  source_drawer_id="drawer_liza_base_decisions_0001")
    failures = verify_palace(palace, manifest)
    assert len(failures) == 1
    assert "Liza drawer drawer_liza_base_decisions_0001" in failures[0]


def test_missing_tunnels_file_counts_as_zero(built_fixture_palace):
    palace, manifest = built_fixture_palace
    (palace.parent / "tunnels.json").unlink()
    assert verify_palace(palace, manifest) == [
        "tunnels: 0 stored, manifest tunnels_live says 1"]


def test_repeated_failures_are_capped(built_fixture_palace):
    # A wholesale leak shouldn't print one line per row.
    palace, manifest = built_fixture_palace
    inject_drawer(palace, wing="liza_base", room="decisions", n=25)
    manifest = {**manifest, "drawers": manifest["drawers"] + 25}
    failures = verify_palace(palace, manifest)
    assert len(failures) == 21
    assert failures[-1] == "... and 5 more drawers with an archived wing"


@pytest.mark.parametrize("key, change, phrase", [
    ("drawers", lambda v: v + 1, "drawers"),
    ("closets", lambda v: v + 1, "closets"),
    ("kg_live", lambda v: v + 1, "triples"),
    ("logical_ids", lambda v: v + ["drawer_loom_decisions_9999"], "get_drawer"),
    ("tunnels_live", lambda v: v + 1, "tunnels"),
])
def test_manifest_mismatch_is_caught(built_fixture_palace, key, change, phrase):
    palace, manifest = built_fixture_palace
    manifest = {**manifest, key: change(manifest[key])}
    failures = verify_palace(palace, manifest)
    assert len(failures) == 1 and phrase in failures[0]


def test_reads_ignore_config_and_env(built_fixture_palace, monkeypatch):
    # The production verify runs with the real HOME, where config.json and
    # maybe the env still name the old palace. diary_read and get_drawer
    # resolve the palace from those, so a verify that didn't pin them could
    # read the old palace and pass.
    palace, manifest = built_fixture_palace
    decoy = palace.parent.parent / "old" / "palace"
    monkeypatch.setenv("MEMPALACE_PALACE_PATH", str(decoy))
    monkeypatch.setenv("MEMPALACE_BACKEND", "chroma")
    monkeypatch.setenv("MEMPALACE_EMBEDDING_MODEL", "embeddinggemm2")
    cfg = os.path.join(os.environ["MEMPALACE_CONFIG_DIR"], "config.json")
    with open(cfg, "w") as f:
        # A near-miss model name raises if read, so nothing gets downloaded.
        json.dump({"palace_path": str(decoy), "backend": "chroma",
                   "embedding_model": "embeddinggemm2"}, f)
    try:
        assert verify_palace(palace, manifest) == []
    finally:
        os.remove(cfg)
    assert os.environ["MEMPALACE_PALACE_PATH"] == str(decoy)   # restored afterward
    assert not decoy.parent.exists()


def test_verify_writes_nothing(built_fixture_palace):
    # The production verify runs against the live palace before the hub
    # starts, so it must create, remove and change nothing beside or inside
    # it. The build leaves its WAL behind, even after its process exits, so
    # upstream's read-only open still writes SQLite's -shm wal-index. That's
    # the one file allowed to change.
    palace, manifest = built_fixture_palace
    from mempalace.backends.registry import get_backend

    # A production verify runs in a fresh process, so drop the builder's
    # cached handles. They'd hide a read-write open.
    get_backend("sqlite_exact").close_palace(str(palace))

    def listing():
        return {str(p.relative_to(palace.parent)): (p.stat().st_size, p.stat().st_mtime_ns)
                for p in palace.parent.rglob("*")}

    def without_shm(files):
        return {k: v for k, v in files.items() if not k.endswith("-shm")}

    before = listing()
    assert verify_palace(palace, manifest) == []
    after = listing()
    assert after.keys() == before.keys()
    assert without_shm(after) == without_shm(before)
