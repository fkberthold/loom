#!/usr/bin/env python3
"""Export the old palace's KG sqlite files (COPIES) to one JSONL.

Both files are read: the root ~/.mempalace graph and the palace-local one.
Rows are deduped by triple id; the first file listed wins. Each row records
which file it came from in ``kg_file``.
"""
import argparse, json, os, sqlite3

ap = argparse.ArgumentParser()
ap.add_argument("--kg", action="append", required=True)
ap.add_argument("--out", default=os.path.expanduser("~/mempalace-trial/data/chroma-kg.jsonl"))
a = ap.parse_args()
seen, stats = set(), {}
with open(a.out, "w") as out:
    for p in a.kg:
        c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        names = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM entities")}
        new = dup = 0
        for r in c.execute("SELECT * FROM triples ORDER BY id"):
            if r["id"] in seen:
                dup += 1
                continue
            seen.add(r["id"])
            row = dict(r)
            # triples.subject/object hold entity ids; carry the display names.
            row["subject_id"], row["object_id"] = row["subject"], row["object"]
            row["subject"] = names.get(row["subject"], row["subject"])
            row["object"] = names.get(row["object"], row["object"])
            row["current"] = row["valid_to"] is None
            row["kg_file"] = os.path.basename(p)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            new += 1
        stats[os.path.basename(p)] = {"written": new, "dup_ids": dup}
print(json.dumps({"triples": len(seen), "per_file": stats}))
