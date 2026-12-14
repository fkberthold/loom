#!/usr/bin/env python3
"""Compare what the live spine saw against the transcripts (loom-41om).

The live spine (main checkout, before loom-mqfw) registers PreToolUse and
PostToolUse only and writes one `kind: call` record per event to
~/.loom/logs/<repo-key>/hooks.jsonl, with session and agent but no
tool_use_id. This counts those records per agent over the window the log
covers and sets them beside the unique tool calls the transcripts hold for
the same window, split by how each call's result came back.

usage: live_compare.py HOOKS_DIR PROJECT_TRANSCRIPT_DIR
"""
import collections
import glob
import json
import os
import sys


def hook_records(d):
    out = []
    for name in ("hooks.jsonl.1", "hooks.jsonl"):
        try:
            f = open(os.path.join(d, name))
        except OSError:
            continue
        with f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("kind") == "call":
                    out.append(r)
    return out


def result_kind(b):
    if not b.get("is_error"):
        return "ok"
    t = b.get("content")
    if isinstance(t, list):
        t = " ".join(x.get("text", "") for x in t if isinstance(x, dict))
    t = str(t)
    if "hook error" in t or "blocked this" in t:
        return "hook-deny"
    if "doesn't want to proceed" in t or "rejected" in t:
        return "user-reject"
    if "interrupted" in t.lower():
        return "interrupt"
    return "tool-error"


def transcript_calls(d):
    """{tool_use_id: (session, agent, ts, kind)} over main and subagent files."""
    calls, results = {}, {}
    files = [(f, "main") for f in glob.glob(os.path.join(d, "*.jsonl"))]
    for f in glob.glob(os.path.join(d, "*", "subagents", "agent-*.jsonl")):
        files.append((f, os.path.basename(f)[len("agent-"):-len(".jsonl")]))
    for f, agent in files:
        with open(f, errors="replace") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                m = e.get("message")
                if not isinstance(m, dict) or not isinstance(m.get("content"), list):
                    continue
                for b in m["content"]:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use" and b.get("id") not in calls:
                        calls[b["id"]] = (e.get("sessionId"), agent,
                                          e.get("timestamp"), b.get("name"))
                    elif b.get("type") == "tool_result":
                        results[b.get("tool_use_id")] = result_kind(b)
    return calls, results


def main(argv):
    recs = hook_records(argv[1])
    t0 = min(r["ts"] for r in recs)
    t1 = max(r["ts"] for r in recs)
    calls, results = transcript_calls(argv[2])
    hooks = collections.Counter((r["agent"], r["event"]) for r in recs)
    seen = collections.Counter()
    kinds = collections.Counter()
    for tid, (_s, agent, ts, _name) in calls.items():
        if not ts or not (t0 <= ts <= t1):
            continue
        seen[agent] += 1
        kinds[results.get(tid, "no-result")] += 1
    agents = sorted(set(a for a, _e in hooks) | set(seen))
    pre = sum(hooks[(a, "PreToolUse")] for a in agents)
    post = sum(hooks[(a, "PostToolUse")] for a in agents)
    print("window %s .. %s" % (t0, t1))
    print("transcript tool calls in window: %d" % sum(seen.values()))
    print("result kinds: %s" % dict(kinds))
    print("hook PreToolUse records: %d" % pre)
    print("hook PostToolUse records: %d" % post)
    mism = [(a, seen[a], hooks[(a, "PreToolUse")], hooks[(a, "PostToolUse")])
            for a in agents if seen[a] != hooks[(a, "PreToolUse")]]
    print("agents: %d, with Pre count != transcript calls: %d" % (len(agents), len(mism)))
    for row in mism[:20]:
        print("  agent=%s calls=%d pre=%d post=%d" % row)


if __name__ == "__main__":
    main(sys.argv)
