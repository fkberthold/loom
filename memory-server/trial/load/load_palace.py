#!/usr/bin/env python3
"""Fill an upstream MemPalace palace from trial JSONL exports.

Run with upstream's interpreter:
    ~/.local/share/uv/tools/mempalace/bin/python load_palace.py \
        --source ~/mempalace-trial/data/dolt-drawers.jsonl \
        --kg ~/mempalace-trial/data/dolt-kg.jsonl \
        --palace ~/mempalace-trial/palaces/dolt-sqlite_exact-minilm \
        --backend sqlite_exact --model minilm

Write path: ``mempalace.palace.get_collection`` (the opener MCP's
``_get_collection`` uses) followed by ``collection.upsert``, the same call
``tool_add_drawer`` makes. We skip ``tool_add_drawer`` itself because it
derives the id from content and stamps ``filed_at`` with the current time,
so it can't carry source ids or dates across. The backend wrapper embeds
with the configured model, so vectors match what a live write would get.

Isolation: HOME and MEMPALACE_CONFIG_DIR are pointed at a fake home under
the trial dir before mempalace is imported, so ``~/.mempalace`` (config,
legacy KG, default palace) is unreachable from this process.

Fails loud when the palace already holds drawers or KG rows, unless
``--append`` is given. With ``--append`` the loader adds to a filled palace:
it checks every incoming id against the collection before writing anything
and exits if one already exists, then checks the drawer count afterward.
KG triples whose (subject, predicate, object) the palace already stores are
skipped. The comparison uses upstream's own triple identity (entity ids and
the normalized predicate) against the triples present before the load.

Shapes (``--shape``):
  asis    (default) every source row becomes one drawer, ids unchanged.
          Dolt's logical parent rows land whole beside their chunks, and
          its closet rows land in the drawer collection.
  native  rows land the way upstream would have stored them itself:
          * a chunked drawer keeps only its chunk rows. ``tool_add_drawer``
            and ``tool_diary_write`` never store a row under the logical
            id once content passes ``chunk_size``; the chunks carry it as
            ``parent_drawer_id`` (diary chunks also as ``parent_entry_id``).
            Dolt's chunk ids already use upstream's ``<id>_chunk_NNNNNN``
            form, so they pass through. Chunks inherit the logical row's
            ``filed_at`` and tags, the way one write stamps every chunk.
          * an unchunked row longer than ``chunk_size`` is split the way
            ``tool_add_drawer`` splits it (fixed slices, no overlap).
          * ``closet_*`` rows go to the ``mempalace_closets`` collection,
            where upstream's miner writes them and search reads them as a
            rank boost keyed on ``source_file``. Each logical closet lands
            whole (the miner caps closets at 1500 chars and never chunks
            them), so Dolt's closet chunk rows are dropped.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

REAL_HOME = os.path.expanduser("~")
TRIAL = os.path.join(REAL_HOME, "mempalace-trial")
FAKE_HOME = os.path.join(TRIAL, "home")

MODEL_ALIASES = {"minilm": "minilm", "embeddinggemma": "embeddinggemma",
                 "embeddinggemma2": "embeddinggemma2", "gemma": "embeddinggemma"}


def isolate(model: str, backend: str, threads: str):
    os.makedirs(FAKE_HOME, exist_ok=True)
    cache = os.path.join(FAKE_HOME, ".cache")
    if not os.path.lexists(cache):
        os.symlink(os.path.join(REAL_HOME, ".cache"), cache)
    cfg = os.path.join(FAKE_HOME, "mempalace-config")
    os.makedirs(cfg, exist_ok=True)
    os.environ["HOME"] = FAKE_HOME
    os.environ["MEMPALACE_CONFIG_DIR"] = cfg
    os.environ["MEMPALACE_EMBEDDING_MODEL"] = model
    os.environ["MEMPALACE_BACKEND"] = backend
    os.environ["MEMPALACE_EMBEDDING_THREADS"] = threads
    os.environ.pop("MEMPALACE_PALACE_PATH", None)
    os.environ.pop("MEMPALACE_PALACE", None)


def norm_filed_at(v):
    """Naive Dolt DATETIME -> upstream's persisted form (UTC, micros, +00:00)."""
    if not v:
        return ""
    from datetime import datetime, timezone
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return str(v)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat(timespec="microseconds")


def norm_kg_time(v):
    """Naive datetime -> KG form: YYYY-MM-DD at midnight, else ...Z."""
    if not v:
        return None
    from datetime import datetime, timezone
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return str(v)
    if d.tzinfo is not None:
        d = d.astimezone(timezone.utc).replace(tzinfo=None)
    if (d.hour, d.minute, d.second, d.microsecond) == (0, 0, 0, 0):
        return d.strftime("%Y-%m-%d")
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def read_jsonl(paths, limit):
    seen = set()
    n = 0
    for p in paths:
        with open(p) as f:
            for line in f:
                row = json.loads(line)
                row["_source_label"] = Path(p).stem
                if row["id"] in seen:
                    continue  # first source wins on id collision
                seen.add(row["id"])
                yield row
                n += 1
                if limit and n >= limit:
                    return


def to_meta(row):
    """Mirror tool_add_drawer's base_meta, with source values preserved."""
    filed_at = norm_filed_at(row.get("filed_at"))
    meta = {
        "wing": row["wing"],
        "room": row["room"],
        "source_file": row.get("source_file") or "",
        "added_by": row.get("added_by") or "dolt-import",
        "filed_at": filed_at,
        "last_modified": norm_filed_at(row.get("last_modified")) or filed_at,
        "chunk_index": int(row.get("chunk_index") or 0),
        "import_source": row.get("_source_label", ""),
    }
    if row.get("parent_drawer_id"):
        meta["parent_drawer_id"] = row["parent_drawer_id"]
    if row.get("title"):
        meta["title"] = row["title"]
    tags = row.get("tags") or []
    if tags:
        # Upstream 3.12 has no tag store and metadata values are scalars.
        meta["tags"] = ",".join(tags)
    # Carry any extra scalar metadata (e.g. from the old Chroma palace).
    for k, v in (row.get("extra_meta") or {}).items():
        if k not in meta and isinstance(v, (str, int, float, bool)):
            meta[k] = v
    return meta


def closet_meta(row):
    """Mirror the miner's closet metadata (wing, room, source_file, filed_at)."""
    return {
        "wing": row["wing"],
        "room": row["room"],
        "source_file": row.get("source_file") or "",
        "filed_at": norm_filed_at(row.get("filed_at")),
        "import_source": row.get("_source_label", ""),
    }


def native_rows(rows, chunk_size, stats):
    """Yield ``(target, id, document, metadata)`` in upstream's native shape.

    ``target`` is "drawers" or "closets". See the module docstring.
    """
    parents = {r["parent_drawer_id"] for r in rows if r.get("parent_drawer_id")}
    parent_rows = {r["id"]: r for r in rows if r["id"] in parents}
    for row in rows:
        rid = row["id"]
        if rid.startswith("closet_"):
            # The miner packs closets whole up to CLOSET_CHAR_LIMIT (1500)
            # and never chunks them. Dolt chunked the long ones at 800 as
            # if they were drawers, so keep the logical closet and drop its
            # chunk rows.
            if row.get("parent_drawer_id"):
                stats["closet_chunk_rows_skipped"] += 1
                continue
            stats["closets"] += 1
            yield "closets", rid, row["text"], closet_meta(row)
            continue
        if rid in parents:
            stats["logical_parent_rows_skipped"] += 1
            continue
        diary = rid.startswith("diary_")
        pid = row.get("parent_drawer_id")
        if pid:
            meta = to_meta(row)
            parent = parent_rows.get(pid)
            if parent is not None:
                own = meta["filed_at"]
                meta["filed_at"] = norm_filed_at(parent.get("filed_at")) or own
                meta["last_modified"] = max(meta["filed_at"], own)
                tags = parent.get("tags") or []
                if tags:
                    meta["tags"] = ",".join(tags)
                else:
                    meta.pop("tags", None)
            if diary:
                meta["parent_entry_id"] = pid
            stats["chunk_rows"] += 1
            yield "drawers", rid, row["text"], meta
            continue
        text = row["text"]
        if len(text) > chunk_size:
            stats["long_rows_split"] += 1
            for i in range(0, len(text), chunk_size):
                idx = i // chunk_size
                meta = to_meta(row)
                meta["chunk_index"] = idx
                meta["parent_drawer_id"] = rid
                if diary:
                    meta["parent_entry_id"] = rid
                stats["split_chunks"] += 1
                yield "drawers", f"{rid}_chunk_{idx:06d}", text[i:i + chunk_size], meta
            continue
        stats["single_rows"] += 1
        yield "drawers", rid, text, to_meta(row)


def check_collisions(col, incoming, label, step=500):
    """Exit before any write if an incoming id already exists in ``col``."""
    hits = []
    for i in range(0, len(incoming), step):
        hits.extend(col.get(ids=incoming[i:i + step]).ids)
    if hits:
        sys.exit(f"refusing --append: {len(hits)} incoming {label} ids already exist, "
                 f"e.g. {hits[:5]}")


def load_kg(palace, kg_paths, append=False):
    from mempalace.knowledge_graph import KnowledgeGraph

    # Write straight to the palace-local file. paths.knowledge_graph_path can
    # fall back to the legacy ~/.mempalace graph when the local one is empty.
    kg = KnowledgeGraph(db_path=os.path.join(palace, "knowledge_graph.sqlite3"))
    added = skipped = present = 0
    errors = []
    before = set()
    if append:
        conn = kg._conn()
        before = {(r[0], r[1], r[2]) for r in
                  conn.execute("SELECT subject, predicate, object FROM triples")}
    for p in kg_paths:
        with open(p) as f:
            for line in f:
                t = json.loads(line)
                if append:
                    key = (kg._resolve_entity_id(conn, t["subject"]),
                           t["predicate"].lower().replace(" ", "_"),
                           kg._resolve_entity_id(conn, t["object"]))
                    if key in before:
                        present += 1
                        continue
                vt = norm_kg_time(t.get("valid_to"))
                if vt is None and t.get("current") in (0, False):
                    vt = norm_kg_time(t.get("created_at"))  # invalidated but no end date
                try:
                    kg.add_triple(
                        t["subject"], t["predicate"], t["object"],
                        valid_from=norm_kg_time(t.get("valid_from")), valid_to=vt,
                        confidence=t.get("confidence") if t.get("confidence") is not None else 1.0,
                        source_closet=t.get("source_closet"),
                        source_file=t.get("source_file"),
                        source_drawer_id=t.get("source_drawer_id"),
                        adapter_name=t.get("adapter_name") or "trial-import",
                    )
                    added += 1
                except Exception as e:  # noqa: BLE001
                    skipped += 1
                    if len(errors) < 5:
                        errors.append(f"{t.get('id')}: {e}")
    rows = kg._conn().execute("SELECT COUNT(*) FROM triples").fetchone()[0]
    ents = kg._conn().execute("SELECT COUNT(*) FROM entities").fetchone()[0]
    out = {"kg_input_ok": added, "kg_errors": skipped, "kg_triples_rows": rows,
           "kg_entities": ents, "kg_error_samples": errors}
    if append:
        out.update({"kg_triples_before": len(before), "kg_skipped_present": present})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", action="append", required=True)
    ap.add_argument("--palace", required=True)
    ap.add_argument("--backend", default="sqlite_exact")
    ap.add_argument("--model", default="minilm")
    ap.add_argument("--kg", action="append", default=[])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--threads", default="0", help="MEMPALACE_EMBEDDING_THREADS (0 = uncapped)")
    ap.add_argument("--max-seconds", type=float, default=0,
                    help="stop after this many seconds of drawer loading and report rate")
    ap.add_argument("--shape", choices=["asis", "native"], default="asis",
                    help="asis: one drawer per source row (default). native: upstream's "
                         "own storage shape (see module docstring)")
    ap.add_argument("--append", action="store_true",
                    help="add to a palace that already holds rows. Fails before writing on "
                         "any id collision, skips KG triples already stored")
    a = ap.parse_args()

    palace = os.path.abspath(os.path.expanduser(a.palace))
    if not palace.startswith(TRIAL + os.sep):
        sys.exit(f"refusing: palace must live under {TRIAL}")
    model = MODEL_ALIASES.get(a.model, a.model)
    isolate(model, a.backend, a.threads)

    from mempalace.palace import get_collection

    os.makedirs(palace, exist_ok=True)
    col = get_collection(palace, create=True, backend=a.backend)
    existing = col.count()
    kg_file = os.path.join(palace, "knowledge_graph.sqlite3")
    if existing and not a.append:
        sys.exit(f"refusing: palace already holds {existing} drawers ({palace})")
    closets_col = None
    chunk_size = None
    if a.shape == "native":
        from collections import Counter
        from mempalace.config import MempalaceConfig
        from mempalace.palace import get_closets_collection

        chunk_size = MempalaceConfig().chunk_size
        closets_col = get_closets_collection(palace, create=True, backend=a.backend)
        if closets_col.count() and not a.append:
            sys.exit(f"refusing: palace already holds {closets_col.count()} closets ({palace})")
    if a.kg and not a.append and os.path.exists(kg_file) and os.path.getsize(kg_file) > 0:
        import sqlite3
        c = sqlite3.connect(kg_file).execute("SELECT COUNT(*) FROM triples").fetchone()[0]
        if c:
            sys.exit(f"refusing: palace KG already holds {c} triples")

    t0 = time.time()
    done = 0
    closets_done = 0
    ids, docs, metas = [], [], []
    cids, cdocs, cmetas = [], [], []
    stopped_early = False
    shape_stats = None

    def flush():
        nonlocal done
        if ids:
            col.upsert(ids=list(ids), documents=list(docs), metadatas=list(metas))
            done += len(ids)
            ids.clear(); docs.clear(); metas.clear()

    def flush_closets():
        nonlocal closets_done
        if cids:
            closets_col.upsert(ids=list(cids), documents=list(cdocs), metadatas=list(cmetas))
            closets_done += len(cids)
            cids.clear(); cdocs.clear(); cmetas.clear()

    if a.shape == "native":
        shape_stats = Counter()
        records = native_rows(list(read_jsonl(a.source, a.limit)), chunk_size, shape_stats)
    else:
        records = (("drawers", r["id"], r["text"], to_meta(r))
                   for r in read_jsonl(a.source, a.limit))
    closets_before = closets_col.count() if closets_col is not None else None
    if a.append:
        records = list(records)
        check_collisions(col, [r[1] for r in records if r[0] == "drawers"], "drawer")
        if closets_col is not None:
            check_collisions(closets_col, [r[1] for r in records if r[0] == "closets"], "closet")

    for target, rid, doc, meta in records:
        if target == "closets":
            cids.append(rid); cdocs.append(doc); cmetas.append(meta)
            if len(cids) >= a.batch:
                flush_closets()
            continue
        ids.append(rid)
        docs.append(doc)
        metas.append(meta)
        if len(ids) >= a.batch:
            flush()
            el = time.time() - t0
            if done % (a.batch * 8) == 0:
                print(f"  {done} drawers  {el:.0f}s  {done/el:.1f}/s", flush=True)
            if a.max_seconds and el > a.max_seconds:
                stopped_early = True
                break
    if not stopped_early:
        flush()
        flush_closets()
    drawer_wall = time.time() - t0
    out = {"palace": palace, "backend": a.backend, "model": model, "shape": a.shape,
           "drawers_written": done, "palace_count": col.count(),
           "drawer_wall_s": round(drawer_wall, 1),
           "drawers_per_s": round(done / drawer_wall, 2) if drawer_wall else None,
           "stopped_early": stopped_early}
    if a.shape == "native":
        out.update({"chunk_size": chunk_size, "closets_written": closets_done,
                    "closets_count": closets_col.count(), "shape_stats": dict(shape_stats)})
    if a.append:
        out["palace_count_before"] = existing
        if out["palace_count"] != existing + done:
            print(json.dumps(out, indent=2))
            sys.exit(f"--append count mismatch: {existing} + {done} != {out['palace_count']}")
        if closets_col is not None and closets_col.count() != closets_before + closets_done:
            print(json.dumps(out, indent=2))
            sys.exit(f"--append closet count mismatch: {closets_before} + {closets_done} "
                     f"!= {closets_col.count()}")
    if a.kg and not stopped_early:
        t1 = time.time()
        out.update(load_kg(palace, a.kg, append=a.append))
        out["kg_wall_s"] = round(time.time() - t1, 1)
    out["total_wall_s"] = round(time.time() - t0, 1)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
