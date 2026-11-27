#!/usr/bin/env python3
"""Score each system's results against pooled judgments and labels.

Throwaway trial code. Grades are 0 (irrelevant), 1 (related), 2 (what
the agent needed). Metrics per system, overall and per moment:
  nDCG@10 on graded judgments, P@5 (grade >= 1), Hit@10 of a grade-2,
  Recall@10 on the labeled split, Hit@10 of weak positives.
Unjudged hits count as irrelevant and are reported, so a system that
returns lots of unjudged drawers shows up instead of hiding.

Usage:
  score.py --queries Q.jsonl --judgments J.jsonl --results R1.jsonl ...
"""
import argparse
import collections
import json
import math
import os


def dcg(gains):
    return sum(g / math.log2(i + 2) for i, g in enumerate(gains))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries", required=True)
    ap.add_argument("--judgments", required=True)
    ap.add_argument("--results", nargs="+", required=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--k", type=int, default=10)
    a = ap.parse_args()

    queries = {}
    for l in open(a.queries):
        if l.strip():
            q = json.loads(l)
            queries[q["qid"]] = q
    grades = collections.defaultdict(dict)
    for l in open(a.judgments):
        if l.strip():
            j = json.loads(l)
            grades[j["qid"]][j["id"]] = int(j["grade"])

    rows = {}
    for path in a.results:
        per = collections.defaultdict(lambda: collections.defaultdict(list))
        # Label by filename. Two runs can carry the same "system" field
        # (a filtered and an unfiltered pass), and keying on it let the
        # second silently overwrite the first.
        system = os.path.basename(path)
        system = system[4:] if system.startswith("run-") else system
        system = system[:-6] if system.endswith(".jsonl") else system
        if system in rows:
            raise SystemExit(f"duplicate run label {system}")
        for l in open(path):
            r = json.loads(l)
            q = queries.get(r["qid"])
            if q is None:
                continue
            ids = list(dict.fromkeys(h["id"] for h in r["hits"] if h.get("id")))[: a.k]
            g = grades.get(r["qid"], {})
            buckets = ["all", q.get("moment") or "?", "era:" + (q.get("era") or "?")]
            if q.get("split") == "labeled":
                buckets = ["labeled"]
            gains = [g.get(i, 0) for i in ids]
            ideal = sorted(g.values(), reverse=True)[: a.k]
            m = {
                "ndcg10": dcg(gains) / dcg(ideal) if ideal and dcg(ideal) > 0 else 0.0,
                "p5": sum(1 for x in gains[:5] if x >= 1) / 5,
                "hit2": 1.0 if any(x == 2 for x in gains) else 0.0,
                # share of all known grade-2 drawers for this query that
                # this run reached within k (pooled recall of the 2s)
                "rec2": (sum(1 for x in gains if x == 2) / n2) if (n2 := sum(1 for v in g.values() if v == 2)) else None,
                "unjudged": sum(1 for i in ids if i not in g) / max(len(ids), 1),
                "empty": 1.0 if not ids else 0.0,
                "err": 1.0 if r.get("error") else 0.0,
                "latency": r.get("latency_s", 0.0),
            }
            rel = set(q.get("relevant_drawer_ids") or [])
            if rel:
                m["recall10"] = len(rel & set(ids)) / len(rel)
            weak = set(q.get("weak_positive_ids") or [])
            if weak:
                m["weakhit10"] = 1.0 if weak & set(ids) else 0.0
            m = {k: v for k, v in m.items() if v is not None}
            for b in buckets:
                for k, v in m.items():
                    per[b][k].append(v)
        rows[system] = {b: {k: (sum(v) / len(v), len(v)) for k, v in ms.items()}
                        for b, ms in per.items()}

    if a.json:
        print(json.dumps(rows, indent=1))
        return
    metrics = ["ndcg10", "p5", "hit2", "rec2", "recall10", "weakhit10", "unjudged", "empty", "err", "latency"]
    buckets = sorted({b for r in rows.values() for b in r}, key=lambda b: (b != "all", b))
    for b in buckets:
        print(f"\n== {b}")
        print(f"{'system':38s} " + " ".join(f"{m:>9s}" for m in metrics))
        for s, r in sorted(rows.items(), key=lambda kv: -kv[1].get(b, {}).get("ndcg10", (0, 0))[0]):
            if b not in r:
                continue
            cells = []
            for m in metrics:
                if m in r[b]:
                    v, n = r[b][m]
                    cells.append(f"{v:9.3f}")
                else:
                    cells.append(f"{'-':>9s}")
            n = r[b]["ndcg10"][1]
            print(f"{s[:32]:32s} n={n:<4d} " + " ".join(cells))


if __name__ == "__main__":
    main()
