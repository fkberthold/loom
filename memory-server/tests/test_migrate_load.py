"""Tests for migrate_upstream.load. Fixture exports under tmp_path only."""
import importlib.util
import json
import os

import pytest

# Not importorskip: that imports mempalace before isolate_home can run (R2).
if importlib.util.find_spec("mempalace") is None:
    pytest.skip("needs mempalace 3.12, run it under uv", allow_module_level=True)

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
    with pytest.raises(SystemExit, match="already holds 1 tunnels"):
        build_palace(exports, tmp_path / "shared" / "palace", room_map_path=rmap)
    assert json.loads((tmp_path / "shared" / "tunnels.json").read_text()) == [{"id": "old"}]
    assert not (tmp_path / "shared" / "palace").exists()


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
