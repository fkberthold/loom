# MemPalace Upstream Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace loom's Dolt memory server with an upstream MemPalace 3.12 hub holding Dolt's non-Liza content, with everything else archived.

**Architecture:** A small Python package, `memory-server/migrate_upstream/`, does the work in three stages: export both old stores to compressed JSONL (the archive), build a fresh upstream palace from the exports (Liza filtered out, rooms remapped, native shape), and verify it. A systemd user unit runs `mempalace serve` as the single hub. Claude Code connects through the `mempalace-mcp` stdio proxy.

**Tech Stack:** Python 3.13 (memory-server `.venv`, for pure logic and the Dolt export), Python 3.14 with `mempalace==3.12.0` (uv tool env, for writing and verifying the palace), pytest, systemd user units.

**Spec:** `docs/superpowers/specs/2026-11-26-mempalace-upstream-design.md`. Evidence: `~/mempalace-trial/results/FINDINGS.md`. Starting code: `memory-server/trial/load/load_palace.py` (branch `frank/mempalace-trial`).

## Global Constraints

- MemPalace `3.12.0`, installed with `uv tool install mempalace`. Executables live in `/home/fkberthold/.local/bin/`.
- Backend `sqlite_exact`. Embedding model `minilm`. Native load shape. `chunk_size` 800.
- Live palace path: `/home/fkberthold/.mempalace/loom/palace`. It sits in its own parent dir because upstream writes `tunnels.json` and `hallways.sqlite3` beside the palace dir, and `~/.mempalace/tunnels.json` belongs to the old palace.
- Archive path: `/home/fkberthold/memory-archive/2026-11-26/`.
- Liza wings (archived, never loaded): `liza`, `liza_current`, `liza_live`, `liza-live`, `wing_liza`, `wing_liza_base`, `wing_liza_base_session_assistant`, `save_liza`, `liza_base`, `sir`, `relationships`, `jen`, `people`, `world`, `technical`, `preferences`, `temporal`, `pataphysics`.
- The old palace's `sessions` wing (mined conversations) is archived, never loaded.
- Tags are stored as one metadata string `",a,b,"` (leading and trailing comma).
- Hub: `mempalace serve --host 127.0.0.1 --port 8765`, `MEMPALACE_MCP_IDLE_HOURS=0`, backend and model set in `~/.mempalace/config.json`.
- The Claude Code MCP entry stays named `mempalace` and carries no `MEMPALACE_*` env var.
- NixOS: anything that imports numpy or onnx needs `LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib`.
- Never delete `~/.mempalace` itself. Never touch the old palace data inside it, or `~/.loom-memory-server`, until Frank says so.
- Back up `~/.claude.json`, `~/.claude/settings.json` and `~/.mempalace/config.json` before editing any of them.
- Commit messages and docs: no em dashes, no semicolons, contractions. No `Co-Authored-By` or `Claude-Session` trailers.
- Pure-logic tests run with `.venv/bin/pytest` from `memory-server/`. Tests that need mempalace call `pytest.importorskip("mempalace")` and run with:
  `LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib uv run --no-project --python 3.14 --with mempalace==3.12.0 --with pytest pytest <file> -v`

## Review Focus

1. **Writes land in Dolt between the final export and the MCP swap.** Those drawers would be lost. Task 10 records Dolt's drawer count before the export and again right before the swap, and re-exports on any change.
2. **A proxy that runs in local mode.** Any `MEMPALACE_*` env on the proxy makes searches local at about 236MB per session. Task 8's test pins the entry's env, and Task 10 checks proxy RSS stays under 60MB.
3. **The hub exits after 8 idle hours.** Every session would then fall back to local mode. Task 8's test pins `MEMPALACE_MCP_IDLE_HOURS=0` in the unit.
4. **Liza content leaks into the live palace.** That could happen through a chunk row, a KG triple or a tunnel endpoint. Task 7's verifier fails on any Liza wing or Liza-classified triple, and its test feeds it one of each.
5. **Migrated diaries read back empty.** Upstream's `diary_read` filters on `agent`. Task 7's verifier calls `diary_read` for every agent in the manifest, and its test proves a diary row without `agent` fails it.

---

### Task 1: Liza classification

**Files:**
- Create: `memory-server/migrate_upstream/__init__.py` (empty)
- Create: `memory-server/migrate_upstream/liza.py`
- Test: `memory-server/tests/test_migrate_liza.py`

**Interfaces:**
- Produces:
  - `LIZA_WINGS: frozenset[str]`, exactly the Liza wing list in Global Constraints.
  - `ARCHIVED_WINGS: frozenset[str]`, `LIZA_WINGS | {"sessions"}`.
  - `is_archived_wing(wing: str) -> bool`, an exact membership test on `ARCHIVED_WINGS`.
  - `partition_drawers(rows: Iterable[dict]) -> tuple[list[dict], list[dict]]`, returning `(live, archived)` keyed on `row["wing"]`.
  - `classify_triple(triple: dict, drawer_wings: Mapping[str, str]) -> str | None`, returning `"drawer"`, `"pipeline"`, `"entity"` or `None` (not Liza).

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_liza.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migrate_upstream'`

- [ ] **Step 3: Implement `memory-server/migrate_upstream/liza.py`**

`classify_triple` checks, in order: (a) `source_drawer_id` or `source_closet` maps to a Liza wing through `drawer_wings`, or starts with `drawer_<liza wing>_` (try longer wing names first, so `liza_base` wins over `liza`), giving `"drawer"`. (b) Either ref matches `r":liza:\d+$"`, giving `"pipeline"`. (c) The lowercased, stripped subject or object matches `r"^(sir|liza|jen)$|^liza[-_]"`, giving `"entity"`. Otherwise `None`. Note that `lizard-free` must not match.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_liza.py -v`
Expected: 8 passed

- [ ] **Step 5: Commit**

```bash
git add memory-server/migrate_upstream/__init__.py memory-server/migrate_upstream/liza.py memory-server/tests/test_migrate_liza.py
git commit -m "Add Liza classification for the upstream migration"
```

### Task 2: Native row shaping

**Files:**
- Create: `memory-server/migrate_upstream/shape.py`
- Test: `memory-server/tests/test_migrate_shape.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `CHUNK_SIZE: int = 800`
  - `norm_filed_at(v) -> str`
  - `norm_kg_time(v) -> str | None`
  - `to_meta(row: dict) -> dict`
  - `closet_meta(row: dict) -> dict`
  - `tags_string(tags: list[str]) -> str`, returning `",a,b,"`, or `""` for no tags.
  - `native_rows(rows: list[dict], stats: collections.Counter, chunk_size: int = CHUNK_SIZE) -> Iterator[tuple[str, str, str, dict]]`, yielding `(target, id, document, metadata)` with `target` in `{"drawers", "closets"}`.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_shape.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migrate_upstream.shape'`

- [ ] **Step 3: Implement `memory-server/migrate_upstream/shape.py`**

Port `norm_filed_at`, `norm_kg_time`, `to_meta`, `closet_meta` and `native_rows` from `memory-server/trial/load/load_palace.py:81-224`, with three changes:

1. Tags go through `tags_string`, so the format is `",a,b,"` instead of `"a,b"`.
2. Any row with an `agent` key gets `meta["agent"] = row["agent"]`, on chunk rows as well.
3. Drop `import_source`, which was trial-only.

Leave the trial file unchanged.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_shape.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add memory-server/migrate_upstream/shape.py memory-server/tests/test_migrate_shape.py
git commit -m "Port native row shaping, add diary agent and tag string"
```

### Task 3: Room map

**Files:**
- Create: `memory-server/migrate_upstream/rooms-map.json` (copied from `~/mempalace-trial/migration/rooms-map.json`, with `status` changed to `"adopted 2026-11-26"`)
- Create: `memory-server/migrate_upstream/rooms.py`
- Test: `memory-server/tests/test_migrate_rooms.py`

**Interfaces:**
- Produces:
  - `ROOM_MAP_PATH: pathlib.Path`, pointing at the JSON beside `rooms.py`.
  - `load_room_map(path: Path = ROOM_MAP_PATH, confirmed: Iterable[str] = ()) -> dict[str, dict]`, mapping `"wing/room"` to `{"wing": str, "room": str, "agent": str | None}`. An entry with `confirm` resolves to `to` only when its group is in `confirmed` (or in the file's `confirmed_groups`), and to `otherwise` when not.
  - `map_row(row: dict, room_map: dict[str, dict]) -> dict`, returning a copy with `wing` and `room` replaced. It sets `agent` from the map when the row has none. It raises `KeyError("no room-map entry for <wing>/<room>")` for a pair the map lacks.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_rooms.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migrate_upstream.rooms'`

- [ ] **Step 3: Copy the map and implement `memory-server/migrate_upstream/rooms.py`**

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_rooms.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add memory-server/migrate_upstream/rooms-map.json memory-server/migrate_upstream/rooms.py memory-server/tests/test_migrate_rooms.py
git commit -m "Add the room map for the upstream migration"
```

### Task 4: KG and tunnel merge

**Files:**
- Create: `memory-server/migrate_upstream/kg.py`
- Test: `memory-server/tests/test_migrate_kg.py`

**Interfaces:**
- Consumes: `classify_triple`, `is_archived_wing` from Task 1. `map_row` from Task 3.
- Produces:
  - `spo_key(t: dict) -> tuple[str, str, str]`, lowercased and stripped.
  - `merge_kg(dolt: Iterable[dict], old: Iterable[dict], drawer_wings: Mapping[str, str]) -> tuple[list[dict], list[dict]]`, returning `(live, archived)`. Dolt's version wins on an `spo_key` tie. Every archived triple gets `"archive_reason"`, set to the `classify_triple` result.
  - `normalize_old_tunnel(t: dict) -> dict`, which turns the old `{"source": {"wing", "room"}, "target": {...}}` shape into flat `source_wing`, `source_room`, `target_wing`, `target_room`, `label` fields.
  - `merge_tunnels(dolt: Iterable[dict], old: Iterable[dict], room_map: dict[str, dict], live_pairs: set[tuple[str, str]]) -> tuple[list[dict], list[dict]]`. It maps both endpoints through `room_map`. An endpoint missing from the map or from `live_pairs` gets `archive_reason="endpoint_missing"`, and an archived wing at either end gets `"liza"`. It dedupes on the sorted endpoint pair.

- [ ] **Step 1: Write the failing tests**

```python
from migrate_upstream.kg import merge_kg, merge_tunnels, normalize_old_tunnel

def T(s, p, o, **kw): return {"subject": s, "predicate": p, "object": o, **kw}

def test_dolt_wins_and_liza_archived():
    dolt = [T("loom", "decided", "x", confidence=0.9), T("sir", "likes", "tea")]
    old = [T("LOOM", "Decided", "X", confidence=0.1), T("mforth", "uses", "forth")]
    live, archived = merge_kg(dolt, old, {})
    assert [t["subject"] for t in live] == ["loom", "mforth"] and live[0]["confidence"] == 0.9
    assert [(t["subject"], t["archive_reason"]) for t in archived] == [("sir", "entity")]

def test_tunnels():
    m = {"loom/decisions": {"wing": "loom", "room": "decisions", "agent": None},
         "dreamer-engine/architecture": {"wing": "dreamer-engine", "room": "architecture", "agent": None}}
    old = [{"id": "1", "source": {"wing": "loom", "room": "decisions"},
            "target": {"wing": "dreamer-engine", "room": "architecture"}, "label": "l"},
           {"id": "2", "source": {"wing": "loom", "room": "decisions"},
            "target": {"wing": "liza_base", "room": "decisions"}, "label": "z"},
           {"id": "3", "source": {"wing": "loom", "room": "gone"},
            "target": {"wing": "dreamer-engine", "room": "architecture"}, "label": "g"}]
    live, archived = merge_tunnels([], old, m, {("loom", "decisions"), ("dreamer-engine", "architecture")})
    assert len(live) == 1 and live[0]["label"] == "l"
    assert sorted(t["archive_reason"] for t in archived) == ["endpoint_missing", "liza"]

def test_normalize_old_tunnel():
    n = normalize_old_tunnel({"source": {"wing": "a", "room": "b"}, "target": {"wing": "c", "room": "d"}, "label": "x"})
    assert (n["source_wing"], n["source_room"], n["target_wing"], n["target_room"], n["label"]) == ("a", "b", "c", "d", "x")
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_kg.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migrate_upstream.kg'`

- [ ] **Step 3: Implement `memory-server/migrate_upstream/kg.py`**

Check the Liza case in `merge_tunnels` before the room-map lookup, because Liza wings have no live room-map entries. That's why tunnel 2 archives as `"liza"`, not `"endpoint_missing"`.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_kg.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add memory-server/migrate_upstream/kg.py memory-server/tests/test_migrate_kg.py
git commit -m "Add KG and tunnel merge with the Liza filter"
```

### Task 5: Archive export

**Files:**
- Create: `memory-server/migrate_upstream/export.py`
- Test: `memory-server/tests/test_migrate_export.py`

**Interfaces:**
- Produces:
  - `write_jsonl_xz(path: Path, rows: Iterable[dict]) -> int` and `read_jsonl_xz(path: Path) -> Iterator[dict]`, using stdlib `lzma`.
  - `export_dolt(out_dir: Path, host: str = "127.0.0.1", port: int = 3308) -> dict[str, int]`. It writes `dolt-drawers.jsonl.xz` (no embeddings, `tags` as a list), `dolt-kg.jsonl.xz` and `dolt-tunnels.jsonl.xz`, and returns `{"dolt_drawers": n, "dolt_kg": n, "dolt_tunnels": n}`.
  - `export_old_palace(out_dir: Path, palace_dir: Path, kg_paths: list[Path], tunnels_json: Path) -> dict[str, int]`. It writes `old-drawers.jsonl.xz` (every row, including `sessions`), `old-kg.jsonl.xz` and `old-tunnels.jsonl.xz`. It opens SQLite only as `file:<path>?mode=ro&immutable=1`.
  - `write_manifest(out_dir: Path, counts: dict[str, int]) -> Path`, writing `MANIFEST.json` with `counts`, a `sha256` per file and `created_at`.
  - `count_dolt_drawers(host: str = "127.0.0.1", port: int = 3308) -> int`, which runs `SELECT COUNT(*) FROM drawers`.
  - CLI: `python -m migrate_upstream.export --out DIR [--dolt-port 3308] [--old-palace DIR --old-kg FILE ... --old-tunnels FILE]`, plus `python -m migrate_upstream.export --count-dolt [--dolt-port 3308]`, which prints the count and exits.

- [ ] **Step 1: Write the failing tests**

Test `export_old_palace` against a fixture built in `tmp_path`. It's a SQLite file holding the subset of Chroma's tables that `memory-server/trial/load/export_chroma.py` reads (`embeddings`, `embedding_metadata`, `segments`, `collections`), with 3 drawers. One of them is in wing `sessions`. Add one KG SQLite file with 2 triples (copy the schema reading from `trial/load/export_chroma_kg.py`) and a `tunnels.json` with 1 tunnel. Test `export_dolt` with the ephemeral Dolt server the existing `tests/test_mcp_drawers.py` starts, seeded with 2 drawers (one tagged), 1 triple and 1 tunnel.

```python
def test_old_palace_export_round_trips(tmp_path, chroma_fixture):
    counts = export_old_palace(tmp_path / "out", *chroma_fixture)
    assert counts == {"old_drawers": 3, "old_kg": 2, "old_tunnels": 1}
    rows = list(read_jsonl_xz(tmp_path / "out" / "old-drawers.jsonl.xz"))
    assert {r["wing"] for r in rows} >= {"sessions"}

def test_old_palace_export_never_writes_source(tmp_path, chroma_fixture):
    before = chroma_fixture[0].joinpath("chroma.sqlite3").stat().st_mtime_ns
    export_old_palace(tmp_path / "out", *chroma_fixture)
    assert chroma_fixture[0].joinpath("chroma.sqlite3").stat().st_mtime_ns == before

def test_manifest_hashes_every_file(tmp_path, chroma_fixture):
    out = tmp_path / "out"
    m = json.loads(write_manifest(out, export_old_palace(out, *chroma_fixture)).read_text())
    assert set(m["sha256"]) == {"old-drawers.jsonl.xz", "old-kg.jsonl.xz", "old-tunnels.jsonl.xz"}

def test_dolt_export(tmp_path, dolt_server_seeded):
    counts = export_dolt(tmp_path, port=dolt_server_seeded.port)
    assert counts == {"dolt_drawers": 2, "dolt_kg": 1, "dolt_tunnels": 1}
    tagged = [r for r in read_jsonl_xz(tmp_path / "dolt-drawers.jsonl.xz") if r["tags"]]
    assert tagged[0]["tags"] == ["exploration"]

def test_dolt_count(dolt_server_seeded):
    assert count_dolt_drawers(port=dolt_server_seeded.port) == 2
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_export.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migrate_upstream.export'`

- [ ] **Step 3: Implement `memory-server/migrate_upstream/export.py`**

Port the queries from `trial/load/export_dolt.py`, `export_chroma.py` and `export_chroma_kg.py`. Import `pymysql` inside `export_dolt` only, so the module imports cleanly without it.

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_export.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add memory-server/migrate_upstream/export.py memory-server/tests/test_migrate_export.py
git commit -m "Add archive export for Dolt and the old palace"
```

### Task 6: Palace builder

**Files:**
- Create: `memory-server/migrate_upstream/load.py`
- Create: `memory-server/tests/migrate_fixtures.py`
- Test: `memory-server/tests/test_migrate_load.py`

**Interfaces:**
- Consumes:
  - `partition_drawers`, `is_archived_wing` (Task 1)
  - `native_rows` (Task 2)
  - `load_room_map`, `map_row`, `ROOM_MAP_PATH` (Task 3)
  - `merge_kg`, `merge_tunnels` (Task 4)
  - `read_jsonl_xz` (Task 5)
- Produces:
  - `isolate_home(home: Path) -> None`. It sets `HOME` and `MEMPALACE_CONFIG_DIR=<home>/mempalace-config` and must run before mempalace is imported. Used by tests and the Task 9 rehearsal, never by the Task 10 production build.
  - `build_palace(exports: Path, palace: Path, room_map_path: Path = ROOM_MAP_PATH, backend: str = "sqlite_exact", model: str = "minilm", confirmed_groups: tuple[str, ...] = ()) -> dict`.
    - **Inputs:** reads `dolt-*.jsonl.xz` and `old-kg.jsonl.xz` / `old-tunnels.jsonl.xz` from `exports`.
    - **Drawers:** drops archived wings, maps rooms, shapes natively, then writes drawers and closets with `mempalace.palace.get_collection(...)` + `upsert` in batches of 256.
    - **KG:** writes live triples with `KnowledgeGraph.add_triple`, times normalized by `norm_kg_time`.
    - **Tunnels:** writes live tunnels with `mempalace.palace_graph.create_tunnel`.
    - **Refusals:** refuses a palace that already holds drawers, closets or triples.
    - **Manifest:** writes `<palace parent>/migration-manifest.json` and returns it as a dict with keys `drawers`, `closets`, `kg_live`, `kg_archived`, `tunnels_live`, `tunnels_archived`, `rows_archived`, `logical_ids` (sorted non-archived logical drawer ids, meaning parent ids for chunk sets and the own id otherwise) and `agents` (sorted distinct `agent` values written).
  - `write_fixture_exports(exports: Path) -> Path` in `tests/migrate_fixtures.py`. It writes a fixture export set plus a fixture room map, and returns the room map path. The set holds:
    - a `loom/decisions` drawer chunked into a parent row and 2 chunk rows
    - one short `dreamer-engine/architecture` drawer
    - one `loom/decisions` closet
    - one `liza_base/decisions` drawer
    - one diary row in `wing_claude-opus-4-7/diary`
    - one loom triple and one `sir` triple
    - one tunnel from `loom/decisions` to `dreamer-engine/architecture`

    The room map has entries for the three non-Liza pairs, with `wing_claude-opus-4-7/diary` mapping to `wing_claude-opus/diary` and `agent_if_missing: "claude-opus"`.
  - CLI: `python -m migrate_upstream.load --exports DIR --palace PATH [--isolated-home DIR]`

- [ ] **Step 1: Write the failing tests**

```python
import json, pytest
mp = pytest.importorskip("mempalace")
from migrate_upstream.load import build_palace
from migrate_fixtures import write_fixture_exports

def test_build_from_fixture(tmp_path, isolated_home):
    exports = tmp_path / "ex"; exports.mkdir()
    rmap = write_fixture_exports(exports)
    m = build_palace(exports, tmp_path / "loom" / "palace", room_map_path=rmap)
    assert m["drawers"] == 4          # 2 loom chunks + 1 dreamer drawer + 1 diary row
    assert m["closets"] == 1
    assert (m["kg_live"], m["kg_archived"]) == (1, 1)
    assert m["tunnels_live"] == 1
    assert m["rows_archived"] == 1
    assert m["agents"] == ["claude-opus"]
    assert (tmp_path / "loom" / "migration-manifest.json").exists()
    assert (tmp_path / "loom" / "tunnels.json").exists()   # sidecar beside the palace dir, not in a shared parent

def test_refuses_nonempty_palace(tmp_path, isolated_home):
    exports = tmp_path / "ex"; exports.mkdir()
    rmap = write_fixture_exports(exports)
    build_palace(exports, tmp_path / "loom" / "palace", room_map_path=rmap)
    with pytest.raises(SystemExit, match="already holds"):
        build_palace(exports, tmp_path / "loom" / "palace", room_map_path=rmap)
```

`isolated_home` is a fixture in the same file that calls `isolate_home(tmp_path / "home")` before the first mempalace import.

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd memory-server && LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib uv run --no-project --python 3.14 --with mempalace==3.12.0 --with pytest pytest tests/test_migrate_load.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migrate_upstream.load'`

- [ ] **Step 3: Implement `memory-server/migrate_upstream/load.py` and `tests/migrate_fixtures.py`**

Port the write path from `trial/load/load_palace.py:236-420` (`get_collection`, `upsert`, `load_kg`), minus the trial's own fake-home logic. `drawer_wings` for `merge_kg` maps every exported drawer id and parent id to its source wing, archived wings included, so Liza citations are recognized.

- [ ] **Step 4: Run the tests and confirm they pass**

Same command as Step 2. Expected: 2 passed. Then confirm the pure suite still skips it: `.venv/bin/pytest tests/test_migrate_load.py -v` shows `1 skipped`.

- [ ] **Step 5: Commit**

```bash
git add memory-server/migrate_upstream/load.py memory-server/tests/migrate_fixtures.py memory-server/tests/test_migrate_load.py
git commit -m "Add the upstream palace builder"
```

### Task 7: Palace verifier

**Files:**
- Create: `memory-server/migrate_upstream/verify.py`
- Test: `memory-server/tests/test_migrate_verify.py`

**Interfaces:**
- Consumes: `build_palace`, `isolate_home` (Task 6). `write_fixture_exports` (Task 6). `is_archived_wing`, `classify_triple` (Task 1).
- Produces:
  - `verify_palace(palace: Path, manifest: dict) -> list[str]`, returning failure messages (empty means pass). The checks:
    - drawer and closet counts equal the manifest's
    - the KG triple count equals `kg_live`
    - no drawer has an archived wing
    - no stored triple classifies as Liza (`classify_triple(t, {})`)
    - every id in `logical_ids` resolves through the function `mempalace_get_drawer` dispatches to (`mempalace/mcp_server/tools_write.py:1229`)
    - `diary_read` (`mempalace/mcp_server/tools_diary.py:240`) returns at least 1 entry for every agent in `agents`
    - `search_memories("decision", str(palace), n_results=5)` returns at least 1 hit
  - CLI: `python -m migrate_upstream.verify --palace PATH [--isolated-home DIR]`. It reads `<palace parent>/migration-manifest.json` and exits 1 and prints each failure if any check fails.

- [ ] **Step 1: Write the failing tests**

```python
import pytest
mp = pytest.importorskip("mempalace")
from migrate_upstream.verify import verify_palace

def test_clean_palace_passes(built_fixture_palace):
    palace, manifest = built_fixture_palace
    assert verify_palace(palace, manifest) == []

def test_liza_drawer_is_caught(built_fixture_palace):
    palace, manifest = built_fixture_palace
    inject_drawer(palace, wing="liza_base", room="decisions")   # helper: one raw upsert
    assert any("archived wing" in f for f in verify_palace(palace, manifest))

def test_liza_triple_is_caught(built_fixture_palace):
    palace, manifest = built_fixture_palace
    inject_triple(palace, "sir", "likes", "tea")
    assert any("Liza triple" in f for f in verify_palace(palace, manifest))

def test_diary_without_agent_is_caught(built_fixture_palace):
    palace, manifest = built_fixture_palace
    manifest = {**manifest, "agents": manifest["agents"] + ["nobody"]}
    assert any("diary_read" in f for f in verify_palace(palace, manifest))
```

`built_fixture_palace` builds the Task 6 fixture palace under an isolated home and yields `(palace, manifest)`. `inject_drawer` and `inject_triple` live in the test file.

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd memory-server && LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib uv run --no-project --python 3.14 --with mempalace==3.12.0 --with pytest pytest tests/test_migrate_verify.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migrate_upstream.verify'`

- [ ] **Step 3: Implement `memory-server/migrate_upstream/verify.py`**

- [ ] **Step 4: Run the tests and confirm they pass**

Same command as Step 2. Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add memory-server/migrate_upstream/verify.py memory-server/tests/test_migrate_verify.py
git commit -m "Add the upstream palace verifier"
```

### Task 8: Hub deploy files and runbook

**Files:**
- Create: `memory-server/deploy/mempalace-hub.service`
- Create: `memory-server/deploy/mempalace-config.json`
- Create: `memory-server/deploy/claude-mcp-entry.json`
- Create: `memory-server/docs/upstream-hub.md`
- Test: `memory-server/tests/test_migrate_deploy_files.py`

**Interfaces:**
- Produces: the three deploy files Task 10 installs, and the runbook Task 10 follows.

- [ ] **Step 1: Write the failing tests**

```python
import json, configparser
from pathlib import Path
D = Path(__file__).resolve().parents[1] / "deploy"

def unit():
    c = configparser.ConfigParser(strict=False, interpolation=None)
    c.optionxform = str
    c.read(D / "mempalace-hub.service")
    return c

def test_unit_runs_loopback_hub_without_idle_exit():
    s = unit()["Service"]
    assert s["ExecStart"] == "/home/fkberthold/.local/bin/mempalace serve --host 127.0.0.1 --port 8765"
    envs = [v for k, v in unit().items("Service") if k == "Environment"] or [s["Environment"]]
    joined = " ".join(envs)
    assert "MEMPALACE_MCP_IDLE_HOURS=0" in joined
    assert "LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib" in joined
    assert s["Restart"] == "on-failure"

def test_config_pins_palace_backend_model():
    c = json.loads((D / "mempalace-config.json").read_text())
    assert c == {"palace_path": "/home/fkberthold/.mempalace/loom/palace",
                 "backend": "sqlite_exact", "embedding_model": "minilm"}

def test_mcp_entry_has_no_mempalace_env():
    e = json.loads((D / "claude-mcp-entry.json").read_text())
    assert e["type"] == "stdio" and e["command"] == "/home/fkberthold/.local/bin/mempalace-mcp"
    assert not [k for k in e.get("env", {}) if k.startswith("MEMPALACE_")]
```

ConfigParser keeps only the last `Environment=` line. Put both values on one line, `Environment=MEMPALACE_MCP_IDLE_HOURS=0 LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib`, and keep the test's join.

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_deploy_files.py -v`
Expected: FAIL with `FileNotFoundError` or `KeyError: 'Service'`

- [ ] **Step 3: Write the three deploy files and `docs/upstream-hub.md`**

Model the unit on `deploy/loom-memory-server.service`: same header comment style, `After=network.target`, `WantedBy=default.target`, `RestartSec=5`. The MCP entry's `env` carries only `LD_LIBRARY_PATH`, because a proxy that falls back to local mode while the hub is down imports numpy.

The runbook is read under pressure, so it uses no contractions. It covers:
- install
- the four config traps from spec decision 4
- how to check the hub (`serverinfo.json` under `~/.mempalace/server/`, proxy RSS)
- how to roll back to Dolt

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `cd memory-server && .venv/bin/pytest tests/test_migrate_deploy_files.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add memory-server/deploy/mempalace-hub.service memory-server/deploy/mempalace-config.json memory-server/deploy/claude-mcp-entry.json memory-server/docs/upstream-hub.md memory-server/tests/test_migrate_deploy_files.py
git commit -m "Add the MemPalace hub unit, config and runbook"
```

### Task 9: Staging rehearsal

Operational. It changes nothing outside `~/memory-staging/`.

**Files:** none in the repo. Output goes under `~/memory-staging/`.

**Interfaces:**
- Consumes: the Task 5, 6 and 7 CLIs, and the Task 8 deploy files.

- [ ] **Step 1: Export both stores to staging**

Run: `cd ~/repos/loom/memory-server && .venv/bin/python -m migrate_upstream.export --out ~/memory-staging/exports --old-palace ~/.mempalace/palace --old-kg ~/.mempalace/knowledge_graph.sqlite3 --old-kg ~/.mempalace/palace/knowledge_graph.sqlite3 --old-tunnels ~/.mempalace/tunnels.json`
Expected:
- **Dolt:** `dolt_drawers` is at least 35,431, `dolt_kg` at least 2,464, `dolt_tunnels` at least 8.
- **Old palace:** `old_drawers` is 791,740 and `old_tunnels` is 53.
- **Manifest:** `MANIFEST.json` exists.

- [ ] **Step 2: Build the staging palace in an isolated home**

Run: `cd ~/repos/loom/memory-server && LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib ~/.local/share/uv/tools/mempalace/bin/python -m migrate_upstream.load --exports ~/memory-staging/exports --palace ~/memory-staging/loom/palace --isolated-home ~/memory-staging/home`
Expected:
- `rows_archived` is 12,137 or more.
- `kg_live` is about 4,150.
- `agents` isn't empty.
- It finishes in under 15 minutes.

- [ ] **Step 3: Verify the staging palace**

Run: `cd ~/repos/loom/memory-server && LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib ~/.local/share/uv/tools/mempalace/bin/python -m migrate_upstream.verify --palace ~/memory-staging/loom/palace --isolated-home ~/memory-staging/home`
Expected: exit 0, no failures printed.

- [ ] **Step 4: Smoke-test a hub and proxy on staging**

Start `HOME=~/memory-staging/home MEMPALACE_MCP_IDLE_HOURS=0 mempalace serve --host 127.0.0.1 --port 8799 --palace ~/memory-staging/loom/palace` in the background. Then run 3 queries through `memory-server/trial/harness/run_queries.py` with `-- mempalace-mcp --palace ~/memory-staging/loom/palace` and `--env HOME=~/memory-staging/home`.
Expected:
- All 3 queries return hits.
- `~/memory-staging/home/.mempalace/server/` holds a `serverinfo.json`.
- The proxy's RSS is under 60MB.

Stop the hub afterward.

- [ ] **Step 5: Record the rehearsal**

Append the counts, timings and RSS to the bead's notes with `bd update <id> --notes`. Nothing to commit.

### Task 10: Cutover

Operational and attended. Frank closes every other Claude Code session before Step 2.

**Files:** none in the repo. It edits `~/.claude.json`, `~/.claude/settings.json` and `~/.mempalace/config.json`, each after a backup.

**Interfaces:**
- Consumes: everything above.

- [ ] **Step 1: Back up the three config files**

Run: `for f in ~/.claude.json ~/.claude/settings.json ~/.mempalace/config.json; do cp -p "$f" "$f.pre-hub-2026-11-26"; done; ls -l ~/.claude.json.pre-hub-2026-11-26 ~/.claude/settings.json.pre-hub-2026-11-26 ~/.mempalace/config.json.pre-hub-2026-11-26`
Expected: all three backups listed.

- [ ] **Step 2: Record Dolt's drawer count, then take the final archive export**

Run: `cd ~/repos/loom/memory-server && .venv/bin/python -m migrate_upstream.export --count-dolt` and note the number. Then run the Task 9 Step 1 export with `--out ~/memory-archive/2026-11-26`.
Expected: `dolt_drawers` in the manifest equals the count just noted.

- [ ] **Step 3: Build and verify the production palace**

Run the Task 9 Step 2 and Step 3 commands with `--exports ~/memory-archive/2026-11-26 --palace ~/.mempalace/loom/palace` and no `--isolated-home`.
Expected: verify exits 0, and the counts match the rehearsal plus any rows written since.

- [ ] **Step 4: Point config at the new palace and start the hub**

1. Merge `deploy/mempalace-config.json` into `~/.mempalace/config.json`. Keep any other keys, and overwrite `palace_path`, `backend` and `embedding_model`.
2. Link the unit and start it: `systemctl --user link ~/repos/loom/memory-server/deploy/mempalace-hub.service && systemctl --user enable --now mempalace-hub.service`

Expected:
- `systemctl --user is-active mempalace-hub.service` prints `active`.
- A `serverinfo.json` appears under `~/.mempalace/server/`.

- [ ] **Step 5: Re-check Dolt's count, then swap the MCP entry**

Run `.venv/bin/python -m migrate_upstream.export --count-dolt` again. If it changed, stop the hub, delete `~/.mempalace/loom/`, and go back to Step 2.

Otherwise, replace `mcpServers.mempalace` in `~/.claude.json` with `deploy/claude-mcp-entry.json` and delete `mcpServers.mempalace` from `~/.claude/settings.json`. Use a short Python script that loads, edits and dumps each file and leaves every other key alone.
Expected: `python3 -c "import json;print(json.load(open('/home/fkberthold/.claude.json'))['mcpServers']['mempalace'])"` prints the new entry.

- [ ] **Step 6: Check from a fresh Claude Code session**

Frank opens a new session.
Expected:
- `mempalace_search`'s schema lists `candidate_strategy`, which only upstream has.
- A search for "loom decisions" returns hits.
- `mempalace_diary_write`'s schema takes `entry`.
- `ps -o rss= -p $(pgrep -f mempalace-mcp | head -1)` is under 60,000 KB.

- [ ] **Step 7: Uninstall the old plugin**

Run: `claude plugin uninstall mempalace@mempalace`
Expected: `claude plugin list` no longer shows `mempalace@mempalace`.

**Rollback** (if Step 6 fails): restore the three `.pre-hub-2026-11-26` backups, then `systemctl --user disable --now mempalace-hub.service`. Dolt is untouched and still running.

### Task 11: Retire Dolt

Attended. Starts only when Frank says burn-in is done.

**Files:** Modify `memory-server/docs/production-deployment.md` (add a retired notice at the top pointing to `docs/upstream-hub.md`).

- [ ] **Step 1: Stop Dolt and archive its data**

Run: `systemctl --user disable --now loom-memory-server.service && tar -C ~ -cJf ~/memory-archive/2026-11-26/loom-memory-server.tar.xz .loom-memory-server && tar -tJf ~/memory-archive/2026-11-26/loom-memory-server.tar.xz | head -3`
Expected: the service is inactive, and the tarball lists `.loom-memory-server/data/doltdb/...`.

- [ ] **Step 2: Mark the Dolt deployment doc retired, and commit**

```bash
git add memory-server/docs/production-deployment.md
git commit -m "Mark the Dolt memory server retired"
```

- [ ] **Step 3: Ask Frank about the old data**

Ask before each of these. Never delete `~/.mempalace` itself.
- `~/.loom-memory-server`
- The old palace data inside `~/.mempalace`: the `palace*` dirs, `knowledge_graph.sqlite3*`, `palace_export.json`, `tunnels.json`.
- `~/mempalace-trial` (16GB)
- `~/memory-staging`
