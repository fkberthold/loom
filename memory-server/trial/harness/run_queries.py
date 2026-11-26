#!/usr/bin/env python3
"""Run the trial query set against one memory server over MCP stdio.

Throwaway trial code (mempalace upstream trial, 2026-11-26). Talks to any
MCP server that exposes a `mempalace_search` tool, so the Dolt server and
upstream MemPalace go through the same path the live tools use.

Usage:
  run_queries.py --system NAME --queries Q.jsonl --out OUT.jsonl \
      [--env K=V ...] [--k 10] [--tool mempalace_search] \
      [--extra-args '{"candidate_strategy": "union"}'] -- CMD [ARGS...]

--extra-args merges a JSON object into every tool call's arguments, so a
run can exercise a tool's non-default options. Keys it sets win over the
query/limit/wing/room the harness fills in.
"""
import argparse
import json
import os
import subprocess
import sys
import time


class McpClient:
    def __init__(self, cmd, env):
        self.p = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=open(os.devnull, "w"), env=env, text=True, bufsize=1,
        )
        self.next_id = 1

    def _send(self, msg):
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()

    def request(self, method, params=None):
        rid = self.next_id
        self.next_id += 1
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError(f"server exited during {method}")
            line = line.strip()
            if not line.startswith("{"):
                continue
            msg = json.loads(line)
            if msg.get("id") == rid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg["result"]

    def notify(self, method, params=None):
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()


def extract_hits(payload):
    """Pull ordered hits out of a search result, whatever its shape."""
    if isinstance(payload, dict):
        for key in ("results", "hits", "drawers"):
            if isinstance(payload.get(key), list):
                return [normalize_hit(h) for h in payload[key] if isinstance(h, dict)]
    if isinstance(payload, list):
        return [normalize_hit(h) for h in payload if isinstance(h, dict)]
    return []


def normalize_hit(h):
    hid = h.get("drawer_id") or h.get("id")
    text = h.get("text") or h.get("content") or h.get("snippet") or h.get("document") or ""
    return {
        "id": hid,
        "wing": h.get("wing"),
        "room": h.get("room"),
        "title": h.get("title"),
        "text": text[:2000],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", required=True)
    ap.add_argument("--queries", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--tool", default="mempalace_search")
    ap.add_argument("--no-filters", action="store_true",
                    help="ignore wing/room filters from the query set")
    ap.add_argument("--extra-args", default=None,
                    help="JSON object merged into every tool call's arguments")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    env = os.environ.copy()
    for kv in a.env:
        k, v = kv.split("=", 1)
        env[k] = v

    extra = {}
    if a.extra_args:
        extra = json.loads(a.extra_args)
        if not isinstance(extra, dict):
            sys.exit("--extra-args must be a JSON object")

    queries = [json.loads(l) for l in open(a.queries) if l.strip()]
    c = McpClient(cmd, env)
    c.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                             "clientInfo": {"name": "trial-harness", "version": "0"}})
    c.notify("notifications/initialized")
    tools = {t["name"]: t for t in c.request("tools/list")["tools"]}
    if a.tool not in tools:
        sys.exit(f"{a.tool} not offered; got {sorted(tools)[:10]}")
    props = tools[a.tool].get("inputSchema", {}).get("properties", {})
    limit_key = "limit" if "limit" in props else ("n_results" if "n_results" in props else None)
    unknown = sorted(k for k in extra if k not in props)
    if unknown:
        sys.exit(f"--extra-args keys not in {a.tool} schema: {unknown}")

    with open(a.out, "w") as out:
        for q in queries:
            args = {"query": q["query"]}
            if limit_key:
                args[limit_key] = a.k
            if not a.no_filters:
                if q.get("wing_filter") and "wing" in props:
                    args["wing"] = q["wing_filter"]
                if q.get("room_filter") and "room" in props:
                    args["room"] = q["room_filter"]
            args.update(extra)
            t0 = time.time()
            err = None
            hits = []
            try:
                res = c.request("tools/call", {"name": a.tool, "arguments": args})
                # Dolt returns one hit per content block; upstream returns
                # one block holding a results list. Accept both.
                for block in res.get("content", []):
                    if block.get("type") == "text":
                        try:
                            payload = json.loads(block["text"])
                        except json.JSONDecodeError:
                            err = "non-json result"
                            continue
                        if isinstance(payload, dict) and ("drawer_id" in payload or "id" in payload) \
                                and not any(k in payload for k in ("results", "hits", "drawers")):
                            hits.append(normalize_hit(payload))
                        else:
                            hits.extend(extract_hits(payload))
                if res.get("isError"):
                    err = "tool error"
            except Exception as e:  # keep going, record it
                err = str(e)[:300]
            out.write(json.dumps({
                "system": a.system, "qid": q["qid"], "args": args,
                "latency_s": round(time.time() - t0, 3), "error": err,
                "hits": hits[: a.k],
            }) + "\n")
            out.flush()
    c.close()


if __name__ == "__main__":
    main()
