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

Fails loud when the palace already holds drawers or KG rows.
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


def load_kg(palace, kg_paths):
    from mempalace.knowledge_graph import KnowledgeGraph

    # Write straight to the palace-local file. paths.knowledge_graph_path can
    # fall back to the legacy ~/.mempalace graph when the local one is empty.
    kg = KnowledgeGraph(db_path=os.path.join(palace, "knowledge_graph.sqlite3"))
    added = skipped = 0
    errors = []
    for p in kg_paths:
        with open(p) as f:
            for line in f:
                t = json.loads(line)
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
    return {"kg_input_ok": added, "kg_errors": skipped, "kg_triples_rows": rows,
            "kg_entities": ents, "kg_error_samples": errors}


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
    if existing:
        sys.exit(f"refusing: palace already holds {existing} drawers ({palace})")
    if a.kg and os.path.exists(kg_file) and os.path.getsize(kg_file) > 0:
        import sqlite3
        c = sqlite3.connect(kg_file).execute("SELECT COUNT(*) FROM triples").fetchone()[0]
        if c:
            sys.exit(f"refusing: palace KG already holds {c} triples")

    t0 = time.time()
    done = 0
    ids, docs, metas = [], [], []
    stopped_early = False

    def flush():
        nonlocal done
        if ids:
            col.upsert(ids=list(ids), documents=list(docs), metadatas=list(metas))
            done += len(ids)
            ids.clear(); docs.clear(); metas.clear()

    for row in read_jsonl(a.source, a.limit):
        ids.append(row["id"])
        docs.append(row["text"])
        metas.append(to_meta(row))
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
    drawer_wall = time.time() - t0
    out = {"palace": palace, "backend": a.backend, "model": model,
           "drawers_written": done, "palace_count": col.count(),
           "drawer_wall_s": round(drawer_wall, 1),
           "drawers_per_s": round(done / drawer_wall, 2) if drawer_wall else None,
           "stopped_early": stopped_early}
    if a.kg and not stopped_early:
        t1 = time.time()
        out.update(load_kg(palace, a.kg))
        out["kg_wall_s"] = round(time.time() - t1, 1)
    out["total_wall_s"] = round(time.time() - t0, 1)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
