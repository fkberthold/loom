#!/usr/bin/env python3
"""Pair each PreToolUse in an event log with its PostToolUse or failure.

loom-41om spike. Also checks that seq is strictly increasing in file order.
usage: completeness.py EVENTS_JSONL
"""
import collections
import json
import sys


def main(path):
    with open(path) as f:
        ev = [json.loads(line) for line in f]
    seqs = [e["seq"] for e in ev]
    print("lines: %d, seq strictly increasing: %s, gaps: %d"
          % (len(ev), all(b > a for a, b in zip(seqs, seqs[1:])),
             sum(1 for a, b in zip(seqs, seqs[1:]) if b != a + 1)))
    pre, post = {}, collections.defaultdict(list)
    for e in ev:
        if e["event"] == "PreToolUse":
            pre[e["tool_use_id"]] = e
        elif e["event"] in ("PostToolUse", "PostToolUseFailure"):
            post[e["tool_use_id"]].append(e)
    paired = sum(1 for t in pre if len(post.get(t, [])) == 1)
    print("PreToolUse: %d, paired once: %d, unpaired: %d, paired twice: %d"
          % (len(pre), paired, sum(1 for t in pre if t not in post),
             sum(1 for t in pre if len(post.get(t, [])) > 1)))
    print("Post with no Pre: %d" % sum(1 for t in post if t not in pre))
    by = collections.Counter(e["event"] + (" interrupt" if e.get("interrupt") else "")
                             for v in post.values() for e in v)
    print("post kinds: %s" % dict(by))
    print("agents with events: %d" % len({e.get("agent_id") for e in ev if e.get("agent_id")}))
    bad = sum(1 for t, e in pre.items() for p in post.get(t, []) if p["seq"] < e["seq"])
    print("Post logged before its Pre: %d" % bad)


if __name__ == "__main__":
    main(sys.argv[1])
