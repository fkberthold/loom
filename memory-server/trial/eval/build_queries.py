#!/usr/bin/env python3
"""Build the trial query set from raw-searches.jsonl plus the labeled bug-family set.

Output: ~/mempalace-trial/eval/queries.jsonl

Draw order (see SUMMARY.md for why):
  1. Every distinct, non-trivial dolt-era search (all moments; the era is thin).
  2. Every distinct non-liza-base upstream search in session_start / bead_claim.
  3. Fill to TARGET with liza-base upstream searches, alternating session_start and
     bead_claim, seeded random order.
Rows in a cap-respecting subset (no project above CAP of the subset) carry
balanced_subset=true.

Run with:  python3 -I build_queries.py
"""
import collections
import json
import os
import random
import re

HOME = os.path.expanduser("~")
RAW = os.path.join(HOME, "mempalace-trial/eval/raw-searches.jsonl")
OUT = os.path.join(HOME, "mempalace-trial/eval/queries.jsonl")
LABELED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../eval/bug-family-ground-truth.jsonl")
TARGET = 150
CAP = 0.25
JACCARD = 0.6
SEED = 20261126


def toks(q):
    return re.findall(r"[a-z0-9]+", q.lower())


def trivial(q):
    t = toks(q)
    return len(t) < 3 or len(q.strip()) < 12


def jac(a, b):
    a, b = set(a), set(b)
    return len(a & b) / max(1, len(a | b))


def main():
    rows = [json.loads(l) for l in open(RAW)]
    rows = [r for r in rows if r["tool_kind"] == "search" and r["query"]]

    # Collapse exact duplicates (normalized text + wing), merging weak positives.
    groups = collections.OrderedDict()
    for r in rows:
        key = (" ".join(toks(r["query"])), r["wing"] or "", r["moment"], r["era"])
        g = groups.setdefault(key, {"rows": [], "weak": []})
        g["rows"].append(r)
        for d in r["acted_on_ids"]:
            if d not in g["weak"]:
                g["weak"].append(d)
    cands = []
    for key, g in groups.items():
        r0 = g["rows"][0]
        if trivial(r0["query"]):
            continue
        cands.append({
            "query": r0["query"].strip(),
            "wing_filter": r0["wing"],
            "room_filter": r0["room"],
            "moment": r0["moment"],
            "era": r0["era"],
            "project": r0["project"],
            "source_session": r0["session_id"],
            "source_subagent": r0["subagent_id"],
            "timestamp": r0["timestamp"],
            "tool": r0["tool"],
            "n_occurrences": len(g["rows"]),
            "weak_positive_ids": g["weak"],
            "_t": toks(r0["query"]),
        })

    rng = random.Random(SEED)
    rng.shuffle(cands)
    # Prefer a candidate with weak positives when two near-duplicates collide.
    cands.sort(key=lambda c: 0 if c["weak_positive_ids"] else 1)

    kept = []
    for c in cands:
        if any(k["wing_filter"] == c["wing_filter"] and jac(k["_t"], c["_t"]) >= JACCARD for k in kept):
            continue
        kept.append(c)

    def tier(c):
        if c["era"] == "dolt":
            return 1
        if c["project"] != "liza-base" and c["moment"] in ("session_start", "bead_claim"):
            return 2
        if c["project"] == "liza-base" and c["moment"] in ("session_start", "bead_claim"):
            return 3
        return 9

    sample = [c for c in kept if tier(c) == 1] + [c for c in kept if tier(c) == 2]
    pools = {m: [c for c in kept if tier(c) == 3 and c["moment"] == m] for m in ("session_start", "bead_claim")}
    # Balance moments across the whole sample, not only the fill.
    while len(sample) < TARGET and (pools["session_start"] or pools["bead_claim"]):
        have = collections.Counter(c["moment"] for c in sample)
        order = sorted(pools, key=lambda m: have[m])
        m = next(m for m in order if pools[m])
        sample.append(pools[m].pop(0))

    # Cap-respecting subset: the largest N where no project exceeds CAP*N. Over-cap
    # projects contribute a moment-balanced slice; the rest contribute everything.
    by_proj = collections.defaultdict(list)
    for c in sample:
        by_proj[c["project"]].append(c)
    n = len(sample)
    while n > 0 and sum(min(len(v), int(CAP * n)) for v in by_proj.values()) < n:
        n -= 1
    cap_n = int(CAP * n)
    chosen = set()
    for proj, v in by_proj.items():
        if len(v) <= cap_n:
            chosen.update(id(c) for c in v)
            continue
        per = collections.defaultdict(list)
        for c in v:
            per[c["moment"]].append(c)
        picked = []
        while len(picked) < cap_n:
            for m in sorted(per):
                if per[m] and len(picked) < cap_n:
                    picked.append(per[m].pop(0))
        chosen.update(id(c) for c in picked)

    out = []
    for i, c in enumerate(sorted(sample, key=lambda c: (c["era"], c["moment"], c["project"], c["query"])), 1):
        cid = id(c)
        c = {k: v for k, v in c.items() if not k.startswith("_")}
        out.append({"qid": "S%03d" % i, "split": "sampled", **c,
                    "balanced_subset": cid in chosen})
    for i, line in enumerate(open(LABELED), 1):
        j = json.loads(line)
        out.append({"qid": "L%03d" % i, "split": "labeled", "query": j["query"],
                    "wing_filter": None, "room_filter": None, "moment": "bead_claim",
                    "era": None, "project": "loom", "source_session": None,
                    "kind": j.get("kind"), "relevant_drawer_ids": j["relevant_drawer_ids"],
                    "weak_positive_ids": []})
    with open(OUT, "w") as fh:
        for r in out:
            fh.write(json.dumps(r) + "\n")
    print("candidates after exact-dedup+trivial:", len(cands), "after near-dup:", len(kept))
    print("sampled:", len(sample), "balanced_subset:", len(chosen), "labeled:", len(out) - len(sample))


if __name__ == "__main__":
    main()
