"""Build a fresh upstream MemPalace palace from the archive export.

Reads the export files, drops the archived wings (Liza and sessions), remaps
rooms, and writes drawers, closets, KG triples and tunnels, then a manifest.
Ported from trial/load/load_palace.py (isolate, load_kg and main's write loop).

mempalace is only imported inside functions. It and chromadb read HOME at
import time, so isolate_home has to run before the first import.
"""
import argparse
import json
import os
import pwd
import sys
import time
from collections import Counter
from pathlib import Path

from .export import read_jsonl_xz
from .kg import merge_kg, merge_tunnels
from .liza import partition_drawers
from .rooms import ROOM_MAP_PATH, load_room_map, map_row
from .shape import native_rows, norm_kg_time

BATCH = 256
MANIFEST_NAME = "migration-manifest.json"


def isolate_home(home: Path) -> None:
    """Point HOME and mempalace's config dir at home. Run before mempalace is imported."""
    home = Path(home).absolute()
    home.mkdir(parents=True, exist_ok=True)
    cache = home / ".cache"
    if not os.path.lexists(cache):
        # Share the real cache so the minilm model isn't downloaded again.
        os.symlink(Path(pwd.getpwuid(os.getuid()).pw_dir) / ".cache", cache)
    cfg = home / "mempalace-config"
    cfg.mkdir(exist_ok=True)
    os.environ["HOME"] = str(home)
    os.environ["MEMPALACE_CONFIG_DIR"] = str(cfg)
    os.environ.pop("MEMPALACE_PALACE_PATH", None)
    os.environ.pop("MEMPALACE_PALACE", None)


def _pin(backend: str, model: str) -> None:
    # The production build runs with the real HOME before config.json moves to
    # the new backend, and config.json beats MEMPALACE_BACKEND. The _EXPLICIT
    # variable is what upstream's own --backend flag sets. It also covers opens
    # we can't pass a backend to, like create_tunnel checking its endpoints.
    os.environ["MEMPALACE_BACKEND"] = backend
    os.environ["MEMPALACE_BACKEND_EXPLICIT"] = backend
    os.environ["MEMPALACE_EMBEDDING_MODEL"] = model


def _read(exports: Path, name: str) -> list[dict]:
    return list(read_jsonl_xz(exports / name))


def _upsert(col, records: list[tuple], label: str, t0: float) -> None:
    for i in range(0, len(records), BATCH):
        batch = records[i:i + BATCH]
        col.upsert(ids=[r[1] for r in batch], documents=[r[2] for r in batch],
                   metadatas=[r[3] for r in batch])
        done = i + len(batch)
        if done % (BATCH * 8) == 0 or done == len(records):
            print(f"  {label} {done}/{len(records)}  {time.time() - t0:.0f}s",
                  file=sys.stderr, flush=True)


def _add_triple(kg, t: dict) -> None:
    vt = norm_kg_time(t.get("valid_to"))
    if vt is None and t.get("current") in (0, False):
        # Dolt can mark a triple invalidated without giving it an end date.
        vt = norm_kg_time(t.get("created_at"))
    kg.add_triple(
        t["subject"], t["predicate"], t["object"],
        valid_from=norm_kg_time(t.get("valid_from")), valid_to=vt,
        confidence=1.0 if t.get("confidence") is None else t["confidence"],
        source_closet=t.get("source_closet"),
        source_file=t.get("source_file"),
        source_drawer_id=t.get("source_drawer_id"),
        adapter_name=t.get("adapter_name"),
    )


def _refuse_used(palace: Path) -> None:
    # Opening a palace to count it writes to it (sqlite files, KG schema
    # migrations), so refuse on what's on disk and open nothing.
    if palace.is_dir() and any(palace.iterdir()):
        names = sorted(p.name for p in palace.iterdir())
        sys.exit(f"refusing: {palace} already holds {', '.join(names)}")
    # Upstream keeps tunnels beside the palace dir, so an existing file means
    # the parent is shared with another palace (as ~/.mempalace is).
    if (palace.parent / "tunnels.json").exists():
        sys.exit(f"refusing: {palace.parent} already holds tunnels.json")


def build_palace(
    exports: Path,
    palace: Path,
    room_map_path: Path = ROOM_MAP_PATH,
    backend: str = "sqlite_exact",
    model: str = "minilm",
    confirmed_groups: tuple[str, ...] = (),
) -> dict:
    exports = Path(exports)
    palace = Path(palace).absolute()
    _pin(backend, model)
    t0 = time.time()
    _refuse_used(palace)

    # Reading, mapping and merging run before the first write, so an
    # unmapped pair fails with nothing written.
    rows = _read(exports, "dolt-drawers.jsonl.xz")
    # Archived rows stay in, so triples citing a Liza drawer get recognized.
    drawer_wings = {}
    for r in rows:
        drawer_wings[r["id"]] = r["wing"]
        if r.get("parent_drawer_id"):
            drawer_wings[r["parent_drawer_id"]] = r["wing"]
    live_rows, archived_rows = partition_drawers(rows)
    room_map = load_room_map(room_map_path, confirmed=confirmed_groups)
    # map_row raises on an unmapped pair. Skipping it would lose drawers.
    records = list(native_rows([map_row(r, room_map) for r in live_rows], Counter()))
    drawers = [r for r in records if r[0] == "drawers"]
    closets = [r for r in records if r[0] == "closets"]
    # Upstream's diary_read filters on agent, so an agentless diary row would
    # read back as nothing. Fail like an unmapped pair does.
    agentless = sorted(rid for _, rid, _, m in drawers
                       if m["room"] == "diary" and not m.get("agent"))
    if agentless:
        raise ValueError(f"{len(agentless)} diary drawers have no agent: {agentless}")
    # create_tunnel only counts a room that holds a drawer, so a tunnel to a
    # closet-only room archives here instead of raising after the writes.
    live_pairs = {(m["wing"], m["room"]) for _, _, _, m in drawers}
    kg_live, kg_archived = merge_kg(
        _read(exports, "dolt-kg.jsonl.xz"), _read(exports, "old-kg.jsonl.xz"), drawer_wings)
    # merge_tunnels flattens the old palace's nested tunnels itself.
    tunnels_live, tunnels_archived = merge_tunnels(
        _read(exports, "dolt-tunnels.jsonl.xz"), _read(exports, "old-tunnels.jsonl.xz"),
        room_map, live_pairs)

    from mempalace.config import MempalaceConfig
    from mempalace.knowledge_graph import KnowledgeGraph
    from mempalace.palace import get_closets_collection, get_collection
    from mempalace.palace_graph import create_tunnel

    # Open the palace-local graph by path. paths.knowledge_graph_path falls back
    # to the old ~/.mempalace graph while the local one is empty.
    kg_file = palace / "knowledge_graph.sqlite3"
    palace.mkdir(parents=True, exist_ok=True)
    drawers_col = get_collection(str(palace), create=True, backend=backend)
    closets_col = get_closets_collection(str(palace), create=True, backend=backend)
    # The KG goes first since it takes seconds and the drawers take minutes.
    with KnowledgeGraph(db_path=str(kg_file)) as kg:
        for t in kg_live:
            _add_triple(kg, t)
        # add_triple also merges predicates that differ only by spaces versus
        # underscores. The verifier checks the stored count, so record that.
        kg_stored = kg.stats()["triples"]
    _upsert(drawers_col, drawers, "drawers", t0)
    _upsert(closets_col, closets, "closets", t0)
    # create_tunnel checks both rooms hold a drawer, so tunnels come last.
    cfg = MempalaceConfig(palace_path=str(palace))
    for t in tunnels_live:
        create_tunnel(
            t["source_wing"], t["source_room"], t["target_wing"], t["target_room"],
            label=t.get("label") or "",
            source_drawer_id=t.get("source_drawer_id"),
            target_drawer_id=t.get("target_drawer_id"),
            kind=t.get("kind") or "explicit",
            config=cfg,
        )

    manifest = {
        "drawers": len(drawers),
        "closets": len(closets),
        "kg_live": kg_stored,
        "kg_archived": len(kg_archived),
        "kg_merged_on_write": len(kg_live) - kg_stored,
        "tunnels_live": len(tunnels_live),
        "tunnels_archived": len(tunnels_archived),
        "rows_archived": len(archived_rows),
        "logical_ids": sorted({m.get("parent_drawer_id") or rid for _, rid, _, m in drawers}),
        "agents": sorted({m["agent"] for _, _, _, m in drawers if m.get("agent")}),
    }
    (palace.parent / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"  done in {time.time() - t0:.0f}s", file=sys.stderr, flush=True)
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m migrate_upstream.load")
    ap.add_argument("--exports", type=Path, required=True)
    ap.add_argument("--palace", type=Path, required=True)
    ap.add_argument("--isolated-home", type=Path,
                    help="fake HOME for a rehearsal. Leave it off for the production build")
    a = ap.parse_args(argv)
    if a.isolated_home:
        isolate_home(a.isolated_home)
    m = build_palace(a.exports, a.palace)
    # The full id list lives in the manifest file. A count is enough here.
    print(json.dumps({**m, "logical_ids": len(m["logical_ids"])}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
