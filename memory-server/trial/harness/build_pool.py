#!/usr/bin/env python3
"""Pool top-k hits from every system per query into blind judge batches.

Throwaway trial code. Hits from all systems are merged per query,
deduped by drawer id, shuffled, and stripped of system names so the
judge can't tell which system returned what. Full drawer text comes
from the corpus exports, since Dolt only returns a snippet.

Usage:
  build_pool.py --queries Q.jsonl --results R1.jsonl [R2.jsonl ...] \
      --corpus D1.jsonl [D2.jsonl ...] --outdir DIR --batches N \
      [--skip-judged JUDGMENTS.jsonl]
"""
import argparse
import hashlib
import json
import os
import random

TEXT_CAP = 900
TOP_N = 10


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries", required=True)
    ap.add_argument("--results", nargs="+", required=True)
    ap.add_argument("--corpus", nargs="+", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--batches", type=int, default=8)
    ap.add_argument("--skip-judged")
    ap.add_argument("--top-n", type=int, default=TOP_N)
    a = ap.parse_args()

    queries = {}
    for l in open(a.queries):
        if l.strip():
            q = json.loads(l)
            queries[q["qid"]] = q

    # Collect the ids we need first, then stream the corpora keeping only
    # those. The old palace export is ~900MB, too big to hold whole.
    needed = set()
    for path in a.results:
        for l in open(path):
            for h in json.loads(l)["hits"]:
                if h.get("id"):
                    needed.add(h["id"])  # superset, fine
    text = {}
    for path in a.corpus:
        for l in open(path):
            if not l.strip():
                continue
            d = json.loads(l)
            did = d.get("id") or d.get("drawer_id")
            if did not in needed or did in text:
                continue
            body = d.get("text") or d.get("content") or d.get("document") or ""
            text[did] = {"wing": d.get("wing"), "room": d.get("room"),
                         "title": d.get("title"), "text": body}

    judged = set()
    if a.skip_judged and os.path.exists(a.skip_judged):
        for l in open(a.skip_judged):
            if l.strip():
                j = json.loads(l)
                judged.add((j["qid"], j["id"]))

    pool = {}
    missing = 0
    for path in a.results:
        for l in open(path):
            r = json.loads(l)
            # Only the first 10 unique ids per run are ever scored.
            seen, top = set(), []
            for h in r["hits"]:
                if h.get("id") and h["id"] not in seen:
                    seen.add(h["id"])
                    top.append(h)
                if len(top) == a.top_n:
                    break
            for h in top:
                if (r["qid"], h["id"]) in judged:
                    continue
                entry = pool.setdefault(r["qid"], {})
                if h["id"] in entry:
                    continue
                src = text.get(h["id"])
                if src is None:
                    missing += 1
                    src = {"wing": h.get("wing"), "room": h.get("room"),
                           "title": h.get("title"), "text": h.get("text") or ""}
                entry[h["id"]] = src

    qids = sorted(pool)
    rng = random.Random(20261126)
    rng.shuffle(qids)
    os.makedirs(a.outdir, exist_ok=True)
    batches = [qids[i::a.batches] for i in range(a.batches)]
    total = 0
    for bi, bq in enumerate(batches):
        items = []
        for qid in bq:
            cands = list(pool[qid].items())
            rng.shuffle(cands)
            items.append({
                "qid": qid,
                "query": queries[qid]["query"],
                "moment": queries[qid].get("moment"),
                "candidates": [
                    {"id": did, "wing": c["wing"], "room": c["room"],
                     "title": c["title"],
                     "text": (c["text"] or "")[:TEXT_CAP]}
                    for did, c in cands
                ],
            })
            total += len(cands)
        with open(os.path.join(a.outdir, f"batch-{bi:02d}.json"), "w") as f:
            json.dump(items, f, indent=1)
    print(f"queries={len(qids)} pairs={total} batches={len(batches)} "
          f"missing_text={missing}")


if __name__ == "__main__":
    main()
