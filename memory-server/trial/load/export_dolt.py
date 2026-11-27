#!/usr/bin/env python3
"""Export loom's Dolt memory server to JSONL (read-only SELECTs).

Run with memory-server/.venv/bin/python. Writes dolt-drawers.jsonl (no
embeddings, tags as a list), dolt-kg.jsonl, dolt-tunnels.jsonl.
"""
import argparse, datetime as dt, json, os, time
import pymysql


def jdefault(o):
    if isinstance(o, (dt.datetime, dt.date)):
        return o.isoformat()
    if isinstance(o, (bytes, bytearray)):
        return o.decode("utf-8", "replace")
    raise TypeError(type(o))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.expanduser("~/mempalace-trial/data"))
    ap.add_argument("--port", type=int, default=3308)
    ap.add_argument("--database", default="doltdb")
    a = ap.parse_args()
    t0 = time.time()
    conn = pymysql.connect(host="127.0.0.1", port=a.port, user="root", password="",
                           database=a.database, charset="utf8mb4",
                           cursorclass=pymysql.cursors.DictCursor)
    cur = conn.cursor()
    cur.execute("SELECT drawer_id, tag FROM drawer_tags ORDER BY drawer_id, tag")
    tags = {}
    for r in cur.fetchall():
        tags.setdefault(r["drawer_id"], []).append(r["tag"])

    cur.execute("SELECT id, wing, room, title, text, filed_at, source_file, chunk_index, "
                "parent_drawer_id, added_by FROM drawers ORDER BY id")
    n = 0
    with open(os.path.join(a.out, "dolt-drawers.jsonl"), "w") as f:
        for r in cur.fetchall():
            r["tags"] = tags.get(r["id"], [])
            f.write(json.dumps(r, default=jdefault, ensure_ascii=False) + "\n")
            n += 1
    counts = {"drawers": n, "tag_rows": sum(len(v) for v in tags.values()),
              "tagged_drawers": len(tags)}
    for table, fname in (("kg_triples", "dolt-kg.jsonl"), ("tunnels", "dolt-tunnels.jsonl")):
        cur.execute(f"SELECT * FROM {table} ORDER BY id")
        rows = cur.fetchall()
        with open(os.path.join(a.out, fname), "w") as f:
            for r in rows:
                f.write(json.dumps(r, default=jdefault, ensure_ascii=False) + "\n")
        counts[table] = len(rows)
    cur.execute("SELECT COUNT(DISTINCT wing) w, COUNT(DISTINCT wing, room) r FROM drawers")
    counts.update(cur.fetchone())
    print(json.dumps(counts), f"wall={time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
