"""Measure Recall@5, Recall@10 and MRR for /recall against the live hub.

Usage: python3 memory-server/eval/recall_eval.py [--out results.json]

Each query in recall-queries.jsonl names one expected drawer. Results are
folded to distinct drawers (chunk ids map to their parent) in hub order,
the way /recall shows them. A query's rank is the 1-based position of the
expected drawer among the distinct drawers, or None.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "plugin"))

CHUNK = re.compile(r"_chunk_\d+$")

# name -> (search arguments beyond the query, use the query's wing hint)
MODES = {
    "recall": ({"limit": 10}, False),
    "union": ({"limit": 10, "candidate_strategy": "union"}, False),
    "recall_wing": ({"limit": 10}, True),
    "union_wing": ({"limit": 10, "candidate_strategy": "union"}, True),
}


def load_queries(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def distinct_ids(results):
    seen, out = set(), []
    for r in results:
        rid = r.get("drawer_id") if isinstance(r, dict) else None
        if not isinstance(rid, str):
            continue
        key = CHUNK.sub("", rid)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def rank_of(expected, ids):
    return ids.index(expected) + 1 if expected in ids else None


def score(ranks):
    n = len(ranks)
    if not n:
        return {"n": 0, "recall@5": 0.0, "recall@10": 0.0, "mrr": 0.0}
    return {
        "n": n,
        "recall@5": round(sum(1 for r in ranks if r and r <= 5) / n, 3),
        "recall@10": round(sum(1 for r in ranks if r and r <= 10) / n, 3),
        "mrr": round(sum(1.0 / r for r in ranks if r) / n, 3),
    }


def interleave(first, second):
    """Alternate two id lists, first list leading, dropping repeats."""
    out = []
    for i in range(max(len(first), len(second))):
        for ids in (first, second):
            if i < len(ids) and ids[i] not in out:
                out.append(ids[i])
    return out


# The session's own wing. Frank's failing /recall ran from the loom repo,
# so every query gets the same home wing, which is fair to the queries
# whose answer lives in another project.
HOME_WING = "loom"


def run(queries, search, modes=MODES, home_wing=HOME_WING):
    """search(arguments) -> list of result dicts. Returns the report dict."""
    report = {"modes": {}, "per_query": {}}
    modes = dict(modes, home_merge=({"limit": 10}, "home"),
                 home_dated=({"limit": 10}, "dated"))
    for name, (args, use_wing) in modes.items():
        ranks = []
        for q in queries:
            a = dict(args, query=q["query"])
            if use_wing == "dated":
                # home_merge plus the date window pass /recall adds (loom-y7on).
                from memory import recall as rc
                dates = rc.query_dates(q["query"])
                ids = interleave(distinct_ids(search(a)),
                                 distinct_ids(search(dict(a, wing=home_wing))))
                win = []
                for day in dates[:rc.MAX_DATES]:
                    w = rc.date_window(day)
                    if w:
                        win += distinct_ids(search(dict(a, since=w[0], before=w[1])))
                win = win[:rc.DATED_LEAD]
                ids = win + [i for i in ids if i not in win]
                r = rank_of(q["expected"], ids)
                ranks.append(r)
                report["per_query"].setdefault(q["id"], {})[name] = {
                    "rank": r, "top3": ids[:3]}
                continue
            if use_wing == "home":
                # Global first, then the home wing, as plugin/memory/recall.py merges.
                ids = interleave(distinct_ids(search(a)),
                                 distinct_ids(search(dict(a, wing=home_wing))))
                r = rank_of(q["expected"], ids)
                ranks.append(r)
                report["per_query"].setdefault(q["id"], {})[name] = {
                    "rank": r, "top3": ids[:3]}
                continue
            if use_wing and q.get("wing"):
                a["wing"] = q["wing"]
            ids = distinct_ids(search(a))
            r = rank_of(q["expected"], ids)
            ranks.append(r)
            report["per_query"].setdefault(q["id"], {})[name] = {
                "rank": r, "top3": ids[:3]}
        report["modes"][name] = score(ranks)
    return report


def hub_search():
    from memory import hub
    st = hub.status()
    if st.state != "ok":
        raise SystemExit(f"hub not ok: {st}")

    def search(args):
        res = hub.call_tool(st, "mempalace_search", args, timeout=60)
        if "error" in res:
            raise SystemExit(f"search error: {res}")
        return res.get("results") or []
    return search


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--queries", default=os.path.join(HERE, "recall-queries.jsonl"))
    p.add_argument("--out")
    a = p.parse_args()
    report = run(load_queries(a.queries), hub_search())
    text = json.dumps(report, indent=1, sort_keys=True)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text + "\n")
    print(json.dumps(report["modes"], indent=1))


if __name__ == "__main__":
    main()
