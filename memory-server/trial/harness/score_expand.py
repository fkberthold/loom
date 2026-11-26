#!/usr/bin/env python3
"""Summarize run_expand.py output against round-1 judgments and labels.

Throwaway trial code. For each system it reads run-<system>-expand15.jsonl
and run-<system>-plain15.jsonl and reports:
  - mean distinct ids per row, and mean ids that came from expansion
  - expansion ids absent from the same query's plain15 list ("novel")
  - how many novel ids already have a judgment, with the grade spread
  - labeled Recall@15 (relevant_drawer_ids) for expand and plain
  - the same counts split by the tool that surfaced each id
With --pool it also writes the unjudged novel (qid, id) pairs, deduped
across systems, for central to judge.

Usage:
  score_expand.py --queries Q.jsonl --judgments J.jsonl \
      --results-dir DIR --systems dolt graph-dolt-minilm ... [--pool OUT.jsonl]
"""
import argparse
import collections
import json
import os


def load(path):
    return {r["qid"]: r for r in (json.loads(l) for l in open(path) if l.strip())}


def ids_of(row):
    return list(dict.fromkeys(h["id"] for h in row["hits"] if h.get("id")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries", required=True)
    ap.add_argument("--judgments", required=True)
    ap.add_argument("--results-dir", required=True)
    ap.add_argument("--systems", nargs="+", required=True)
    ap.add_argument("--pool", default=None)
    a = ap.parse_args()

    queries = {q["qid"]: q for q in (json.loads(l) for l in open(a.queries) if l.strip())}
    grades = collections.defaultdict(dict)
    for l in open(a.judgments):
        if l.strip():
            j = json.loads(l)
            grades[j["qid"]][j["id"]] = int(j["grade"])

    pool = {}
    for system in a.systems:
        ex = load(os.path.join(a.results_dir, f"run-{system}-expand15.jsonl"))
        pl = load(os.path.join(a.results_dir, f"run-{system}-plain15.jsonl"))
        n = len(ex)
        errs = sum(1 for r in ex.values() if r.get("error")) + sum(1 for r in pl.values() if r.get("error"))
        tot_ids = tot_exp = tot_novel = 0
        novel_grades = collections.Counter()
        tool = collections.defaultdict(lambda: collections.Counter())
        rec_e, rec_p, rec_d, rec_pm, rec_p5 = [], [], [], [], []
        rel_total = 0
        rel_only_exp = collections.Counter()
        rel_union = []
        calls, lat = [], []
        for qid, r in ex.items():
            q = queries.get(qid, {})
            p_ids = set(ids_of(pl[qid])) if qid in pl else set()
            e_ids = ids_of(r)
            tot_ids += len(e_ids)
            calls.append(r.get("tool_calls", 0))
            lat.append(r.get("latency_s", 0.0))
            g = grades.get(qid, {})
            for h in r["hits"]:
                if h.get("via", "search") == "search":
                    continue
                tot_exp += 1
                t = h["via"]
                tool[t]["ids"] += 1
                if h["id"] in p_ids:
                    continue
                tot_novel += 1
                tool[t]["novel"] += 1
                if h["id"] in g:
                    novel_grades[g[h["id"]]] += 1
                    tool[t][f"g{g[h['id']]}"] += 1
                else:
                    novel_grades["unjudged"] += 1
                    tool[t]["unjudged"] += 1
                    key = (qid, h["id"])
                    ent = pool.setdefault(key, {"qid": qid, "id": h["id"], "query": q.get("query"),
                                                "wing": h.get("wing"), "room": h.get("room"),
                                                "title": h.get("title"), "text": h.get("text"),
                                                "systems": [], "via": []})
                    if system not in ent["systems"]:
                        ent["systems"].append(system)
                    for v in h.get("via_all", [t]):
                        if v not in ent["via"]:
                            ent["via"].append(v)
            rel = set(q.get("relevant_drawer_ids") or [])
            if rel:
                rel_total += len(rel)
                rec_e.append(len(rel & set(e_ids[:15])) / len(rel))
                direct = [h["id"] for h in r["hits"] if h.get("via", "search") == "search"]
                rec_d.append(len(rel & set(direct)) / len(rel))
                p_list = ids_of(pl[qid])[:15] if qid in pl else []
                rec_p.append(len(rel & set(p_list)) / len(rel))
                rec_p5.append(len(rel & set(p_list[:5])) / len(rel))
                # plain cut to the expand list's length, so both spend the same slots
                rec_pm.append(len(rel & set(p_list[:len(e_ids)])) / len(rel))
                rel_union.append(len(rel & (set(p_list) | set(e_ids))) / len(rel))
                for h in r["hits"]:
                    if h.get("via", "search") != "search" and h["id"] in rel and h["id"] not in p_ids:
                        rel_only_exp[h["via"]] += 1

        def mean(xs):
            return sum(xs) / len(xs) if xs else float("nan")

        judged = sum(v for k, v in novel_grades.items() if k != "unjudged")
        print(f"== {system}  (rows={n}, errors={errs})")
        print(f"  mean distinct ids/row: expand {tot_ids / n:.2f}  "
              f"plain {mean([len(ids_of(r)) for r in pl.values()]):.2f}")
        print(f"  mean expansion ids/row: {tot_exp / n:.2f}  (total {tot_exp})")
        print(f"  expansion ids not in plain15: {tot_novel}  ({tot_novel / n:.2f}/row)")
        print(f"  of those, judged in round 1: {judged}  grades: "
              f"0={novel_grades[0]} 1={novel_grades[1]} 2={novel_grades[2]}  unjudged={novel_grades['unjudged']}")
        print(f"  labeled Recall@15 (n={len(rec_e)}): expand {mean(rec_e):.3f}  plain {mean(rec_p):.3f}  "
              f"| expand's 5 direct {mean(rec_d):.3f}  plain top-5 {mean(rec_p5):.3f}  "
              f"plain cut to expand length {mean(rec_pm):.3f}  "
              f"plain15+expansion {mean(rel_union):.3f}")
        print(f"  labeled relevant ids found by expansion and missing from plain15: "
              f"{sum(rel_only_exp.values())} of {rel_total}  {dict(rel_only_exp)}")
        print(f"  expand tool calls/row {mean(calls):.1f}, latency/row {mean(lat):.2f}s")
        for t in ("tunnel", "kg", "hallway", "traverse"):
            c = tool.get(t)
            if c:
                print(f"    via {t:<9} ids={c['ids']:<4} novel={c['novel']:<4} "
                      f"g0={c['g0']} g1={c['g1']} g2={c['g2']} unjudged={c['unjudged']}")

    if a.pool:
        with open(a.pool, "w") as f:
            for ent in pool.values():
                f.write(json.dumps(ent) + "\n")
        print(f"\nwrote {len(pool)} unjudged (qid, id) pairs to {a.pool}")


if __name__ == "__main__":
    main()
