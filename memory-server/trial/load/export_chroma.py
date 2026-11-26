#!/usr/bin/env python3
"""Export an old MemPalace Chroma palace COPY to JSONL by reading chroma.sqlite3.

Reads the sqlite tables directly (embeddings + embedding_metadata), which
skips the HNSW segment entirely. Only the drawers collection is exported
(closets are a derived index). Opens the database read-only.

Output rows: id, wing, room, text, filed_at, source_file, chunk_index,
parent_drawer_id, added_by, title, tags (list), extra_meta (all other keys).
"""
import argparse
import json
import os
import sqlite3
import time

CORE = {"wing", "room", "filed_at", "source_file", "chunk_index", "parent_drawer_id",
        "added_by", "title", "tags", "chroma:document"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--palace", default=os.path.expanduser("~/mempalace-trial/old-palace-copy/palace"))
    ap.add_argument("--out", default=os.path.expanduser("~/mempalace-trial/data/chroma-drawers.jsonl"))
    ap.add_argument("--collection", default="mempalace_drawers")
    a = ap.parse_args()
    t0 = time.time()
    db = os.path.join(a.palace, "chroma.sqlite3")
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    seg = c.execute(
        "SELECT s.id FROM segments s JOIN collections col ON col.id = s.collection "
        "WHERE col.name = ? AND s.scope = 'METADATA'", (a.collection,)).fetchone()[0]
    ids = {}
    for rid, eid in c.execute("SELECT id, embedding_id FROM embeddings WHERE segment_id = ?", (seg,)):
        ids[rid] = eid
    print(f"segment {seg}: {len(ids)} rows", flush=True)

    n = 0
    cur_id, meta = None, {}

    def emit(out, rid, m):
        doc = m.pop("chroma:document", None)
        tags = m.pop("tags", None)
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        row = {"id": ids[rid], "text": doc if doc is not None else ""}
        for k in ("wing", "room", "filed_at", "source_file", "chunk_index",
                  "parent_drawer_id", "added_by", "title"):
            row[k] = m.pop(k, None)
        row["tags"] = tags or []
        row["extra_meta"] = m
        out.write(json.dumps(row, ensure_ascii=False) + "\n")

    with open(a.out, "w") as out:
        q = ("SELECT id, key, string_value, int_value, float_value, bool_value "
             "FROM embedding_metadata ORDER BY id")
        for rid, key, sv, iv, fv, bv in c.execute(q):
            if rid not in ids:
                continue
            if rid != cur_id:
                if cur_id is not None:
                    emit(out, cur_id, meta)
                    n += 1
                cur_id, meta = rid, {}
            meta[key] = sv if sv is not None else iv if iv is not None else fv if fv is not None else (
                bool(bv) if bv is not None else None)
        if cur_id is not None:
            emit(out, cur_id, meta)
            n += 1
    # Unflushed writes still sitting in embeddings_queue (operation 0=ADD,
    # 1=UPDATE, 2=UPSERT, 3=DELETE in chroma's enum). Append adds/upserts whose
    # id never reached the embeddings table; report everything else.
    have = set(ids.values())
    coll_id = c.execute("SELECT id FROM collections WHERE name = ?", (a.collection,)).fetchone()[0]
    queued = {"appended": 0, "already_present": 0, "other_ops": 0}
    with open(a.out, "a") as out:
        for op, eid, md in c.execute(
                "SELECT operation, id, metadata FROM embeddings_queue WHERE topic LIKE ? ORDER BY seq_id",
                (f"%{coll_id}",)):
            if op not in (0, 1, 2) or not md:
                queued["other_ops"] += 1
                continue
            if eid in have:
                queued["already_present"] += 1
                continue
            m = json.loads(md)
            ids[("q", eid)] = eid
            m.setdefault("_from_embeddings_queue", True)
            emit(out, ("q", eid), m)
            have.add(eid)
            queued["appended"] += 1
            n += 1
    print(json.dumps({"drawers": n, "segment_rows": len(ids), "queue": queued}),
          f"wall={time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
