#!/usr/bin/env python3
"""Overlap between the old-palace export and the Dolt export.

Matches by drawer id first, then (for the rest) by sha256 of the exact text.
"""
import hashlib, json, sys
from collections import Counter

dolt_path, chroma_path = sys.argv[1], sys.argv[2]
h = lambda t: hashlib.sha256((t or "").encode("utf-8", "surrogatepass")).hexdigest()
dolt_ids, dolt_hashes = set(), set()
for line in open(dolt_path):
    r = json.loads(line)
    dolt_ids.add(r["id"]); dolt_hashes.add(h(r["text"]))
by_id = by_text = only_old = 0
only_old_modes, only_old_wings = Counter(), Counter()
old_ids_matched = set()
total = 0
for line in open(chroma_path):
    r = json.loads(line)
    total += 1
    if r["id"] in dolt_ids:
        by_id += 1; old_ids_matched.add(r["id"])
    elif h(r["text"]) in dolt_hashes:
        by_text += 1
    else:
        only_old += 1
        only_old_modes[(r.get("extra_meta") or {}).get("ingest_mode", "<none>")] += 1
        only_old_wings[r.get("wing")] += 1
print(json.dumps({
    "old_total": total, "dolt_total": len(dolt_ids),
    "old_matched_by_id": by_id, "old_matched_by_text_hash_only": by_text,
    "old_only": only_old, "dolt_ids_not_in_old": len(dolt_ids - old_ids_matched),
    "old_only_by_ingest_mode": dict(only_old_modes),
    "old_only_top_wings": only_old_wings.most_common(10)}, indent=1))
