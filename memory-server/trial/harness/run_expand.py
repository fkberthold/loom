#!/usr/bin/env python3
"""Connection-following retrieval runs for the MemPalace trial.

Throwaway trial code (mempalace upstream trial, 2026-11-26). Round 1 only
scored a single search's top-10 ranking. This script measures what an
agent gets by following the palace's connections from its first hits.

For each query it writes two rows, one per output file:

  plain15   search for 15 distinct drawers (same filters as round 1).
  expand15  search for 5 distinct drawers, then for each of the top 3 it calls the
            neighbor tools the server offers:
              tunnel    follow_tunnels(hit wing, hit room). A tunnel end that
                        names a drawer is taken as is. A room-only end is
                        searched with the query, top unseen drawer.
              kg        kg_query on entity names read from the hit: bead-id
                        shaped tokens in its text, then its `entities`
                        metadata when the server exposes it. Each fact's
                        source_closet that is a drawer id is a neighbor.
              hallway   (upstream only) the hit's `entities` metadata, the
                        wing's hallways touching them (strongest first), and
                        a search for "<entity> <neighbor entity>" in the
                        wing, top unseen drawer. No tool maps an entity to drawers, so a
                        search is the only way from a hallway to a drawer.
              traverse  traverse from the hit's room, max_hops=1, kept to
                        rooms in the hit's own wing, then a search of each
                        neighbor room with the query, top unseen drawer.
            "Unseen" means not among the 5 direct hits: a scoped search
            fetches 3 distinct drawers and takes the first new one.
            Output: the 5 direct hits, then expansion hits merged round-robin
            over (hit, tool) buckets, deduped, capped at 15. Every hit has a
            `via` field. `expansion_all` keeps the uncapped candidate list.

Both runs count distinct drawer ids. Upstream returns one hit per chunk
under the logical drawer id, so a raw k=15 can hold 6 drawers; search_distinct
refetches with a larger limit until it has k distinct ids, which keeps the two
runs on the same 15-drawer budget.

Identical tool calls inside one query are answered from a per-query cache,
and hallway listings are cached per wing for the whole run, so latency_s
understates a naive agent's cost.

Usage:
  run_expand.py --system NAME --kind {dolt,upstream} --queries Q.jsonl \
      --out-expand E.jsonl --out-plain P.jsonl [--env K=V ...] \
      [--search-args '{"candidate_strategy": "union"}'] -- CMD [ARGS...]

--search-args applies to every search the run makes (plain, direct and the
scoped searches inside expansion), so both rows share one search config.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

EXPAND_K = 5
EXPAND_FROM = 3
CAP = 15
PLAIN_K = 15
PER_TOOL = {"tunnel": 3, "kg": 2, "hallway": 2, "traverse": 2}
TOOL_ORDER = ["tunnel", "kg", "hallway", "traverse"]
KG_MAX_ENTITIES = 5

# Bead ids look like loom-tag, liza_base-da0, mforth-10t.19, sv-lds.8.
BEAD_RE = re.compile(r"\b[a-z][a-z0-9_]*(?:-[a-z][a-z0-9_]*)*-[a-z0-9]{2,4}(?:\.\d+)*\b")


class McpClient:
    """Same JSON-RPC stdio client as run_queries.py, vendored so a
    concurrent edit to that file cannot break this run."""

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


def normalize_hit(h):
    hid = h.get("drawer_id") or h.get("id")
    text = h.get("text") or h.get("content") or h.get("snippet") or h.get("document") or ""
    meta = h.get("metadata") if isinstance(h.get("metadata"), dict) else {}
    return {
        "id": hid,
        "wing": h.get("wing") or meta.get("wing"),
        "room": h.get("room") or meta.get("room"),
        "title": h.get("title") or meta.get("title"),
        "text": text[:2000],
    }


class Server:
    def __init__(self, cmd, env, kind):
        self.kind = kind
        self.c = McpClient(cmd, env)
        self.c.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                      "clientInfo": {"name": "trial-expand", "version": "0"}})
        self.c.notify("notifications/initialized")
        self.tools = {t["name"]: t for t in self.c.request("tools/list")["tools"]}
        self.calls = 0
        self.search_extra = {}
        self.qcache = {}
        self.hallway_index = {}

    def has(self, name):
        return name in self.tools

    def props(self, name):
        return self.tools[name].get("inputSchema", {}).get("properties", {})

    def call(self, name, args, cache=True):
        key = (name, json.dumps(args, sort_keys=True))
        if cache and key in self.qcache:
            return self.qcache[key]
        self.calls += 1
        res = self.c.request("tools/call", {"name": name, "arguments": args})
        sc = res.get("structuredContent")
        if isinstance(sc, dict) and "result" in sc:
            payload = sc["result"]
        else:
            parsed = []
            for b in res.get("content", []):
                if b.get("type") == "text":
                    try:
                        parsed.append(json.loads(b["text"]))
                    except json.JSONDecodeError:
                        parsed.append({"_text": b["text"]})
            payload = parsed[0] if len(parsed) == 1 else parsed
        if res.get("isError"):
            payload = {"error": payload}
        if cache:
            self.qcache[key] = payload
        return payload

    # ---- tool wrappers -------------------------------------------------

    def search(self, query, k, wing=None, room=None):
        args = {"query": query[:250], "limit": k}
        if wing:
            args["wing"] = wing
        if room:
            args["room"] = room
        args.update(self.search_extra)
        p = self.call("mempalace_search", args)
        if isinstance(p, dict):
            for key in ("results", "hits", "drawers"):
                if isinstance(p.get(key), list):
                    p = p[key]
                    break
        if isinstance(p, dict) and ("drawer_id" in p or "id" in p):
            p = [p]
        if not isinstance(p, list):
            return []
        return [normalize_hit(h) for h in p if isinstance(h, dict)][:k]

    def search_distinct(self, query, k, wing=None, room=None):
        """First k distinct drawer ids. Upstream returns one hit per chunk
        under the logical id, so k raw hits can hold far fewer than k
        drawers. Refetch with a larger limit until k distinct ids or the
        result set runs out. Returns (hits, limit_used)."""
        limit = k
        while True:
            raw = self.search(query, limit, wing=wing, room=room)
            seen, out = set(), []
            for h in raw:
                if h["id"] and h["id"] not in seen:
                    seen.add(h["id"])
                    out.append(h)
            if len(out) >= k or len(raw) < limit or limit >= 100:
                return out[:k], limit
            limit = min(100, limit * 2)

    def get_drawer(self, drawer_id):
        p = self.call("mempalace_get_drawer", {"drawer_id": drawer_id})
        if not isinstance(p, dict) or p.get("error") or not (p.get("drawer_id") or p.get("id")):
            return None, {}
        meta = p.get("metadata") if isinstance(p.get("metadata"), dict) else {}
        return normalize_hit(p), meta

    def follow_tunnels(self, wing, room):
        if not self.has("mempalace_follow_tunnels"):
            return []
        p = self.call("mempalace_follow_tunnels", {"wing": wing, "room": room})
        return [x for x in p if isinstance(x, dict)] if isinstance(p, list) else []

    def traverse_neighbors(self, wing, room):
        name = "mempalace_traverse" if self.has("mempalace_traverse") else (
            "mempalace_traverse_graph" if self.has("mempalace_traverse_graph") else None)
        if not name:
            return []
        p = self.call(name, {"start_room": room, "max_hops": 1})
        if not isinstance(p, list):
            return []
        out = []
        for x in p:
            if not isinstance(x, dict) or x.get("room") == room:
                continue
            hop = x.get("hop", x.get("hops"))
            if hop != 1:
                continue
            wings = x.get("connected_via") or ([x["wing"]] if x.get("wing") else [])
            if wing in wings:
                out.append(x["room"])
        return out

    def kg_query(self, entity):
        if not self.has("mempalace_kg_query"):
            return []
        p = self.call("mempalace_kg_query", {"entity": entity})
        if isinstance(p, dict):
            p = p.get("facts") or []
        return [x for x in p if isinstance(x, dict)] if isinstance(p, list) else []

    def hallways_for(self, wing):
        """{entity: [(count, other_entity, rooms)]} for one wing, cached per run."""
        if wing in self.hallway_index:
            return self.hallway_index[wing]
        idx = {}
        if self.has("mempalace_list_hallways"):
            offset = 0
            while True:
                p = self.call("mempalace_list_hallways",
                              {"wing": wing, "limit": 500, "offset": offset}, cache=False)
                page = p.get("hallways", []) if isinstance(p, dict) else []
                for h in page:
                    a, b = h.get("entity_a"), h.get("entity_b")
                    n = int(h.get("co_occurrence_count") or 0)
                    rooms = h.get("rooms") or []
                    if a and b:
                        idx.setdefault(a, []).append((n, b, rooms))
                        idx.setdefault(b, []).append((n, a, rooms))
                if len(page) < 500:
                    break
                offset += 500
        for v in idx.values():
            v.sort(key=lambda t: (-t[0], t[1]))
        self.hallway_index[wing] = idx
        return idx


def drawer_like(s):
    return isinstance(s, str) and s.startswith("drawer_")


def first_new(srv, query, exclude, wing=None, room=None, k=3):
    """The top drawer of a scoped search that the agent hasn't seen yet,
    the way an agent skips a result it already holds and reads the next."""
    hits, _ = srv.search_distinct(query, k, wing=wing, room=room)
    for h in hits:
        if h["id"] not in exclude:
            return [h]
    return []


def expand_one(srv, hit, query, direct_ids):
    """Neighbor candidates for one hit, per tool, in tool order."""
    out = {t: [] for t in TOOL_ORDER}
    wing, room = hit.get("wing"), hit.get("room")
    full, meta = srv.get_drawer(hit["id"])
    text = (full or {}).get("text") or hit.get("text") or ""
    if full is not None:
        # get_drawer's text is capped at 2000 by normalize_hit, so re-read
        # untruncated content for entity tokens.
        p = srv.call("mempalace_get_drawer", {"drawer_id": hit["id"]})
        if isinstance(p, dict):
            text = p.get("content") or p.get("text") or text

    # tunnel
    if wing and room:
        for t in srv.follow_tunnels(wing, room)[: PER_TOOL["tunnel"]]:
            did = t.get("drawer_id")
            if drawer_like(did):
                h, _ = srv.get_drawer(did)
                if h:
                    out["tunnel"].append(h)
                    continue
            cw, cr = t.get("connected_wing"), t.get("connected_room")
            if cw and cr:
                out["tunnel"].extend(first_new(srv, query, direct_ids, wing=cw, room=cr))

    # kg
    ents = []
    for tok in BEAD_RE.findall(text):
        if tok not in ents:
            ents.append(tok)
    for e in str(meta.get("entities") or "").split(";"):
        e = e.strip()
        if e and e not in ents:
            ents.append(e)
    kg_ids = []
    for e in ents[:KG_MAX_ENTITIES]:
        for f in srv.kg_query(e):
            sc = f.get("source_closet")
            if drawer_like(sc) and sc not in direct_ids and sc not in kg_ids:
                kg_ids.append(sc)
    for did in kg_ids:
        if len(out["kg"]) >= PER_TOOL["kg"]:
            break
        h, _ = srv.get_drawer(did)
        if h:
            out["kg"].append(h)

    # hallway
    hents = [e.strip() for e in str(meta.get("entities") or "").split(";") if e.strip()]
    if wing and hents and srv.has("mempalace_list_hallways"):
        idx = srv.hallways_for(wing)
        pairs = []
        for e in hents:
            for n, other, rooms in idx.get(e, []):
                pairs.append((n, e, other, rooms))
        pairs.sort(key=lambda t: (-t[0], t[1], t[2]))
        seen = set()
        for n, e, other, rooms in pairs:
            if len(seen) >= PER_TOOL["hallway"]:
                break
            if other in seen or other in hents:
                continue
            seen.add(other)
            r = rooms[0] if len(rooms) == 1 else None
            out["hallway"].extend(first_new(srv, f"{e} {other}", direct_ids, wing=wing, room=r))

    # traverse
    if wing and room:
        for nroom in srv.traverse_neighbors(wing, room)[: PER_TOOL["traverse"]]:
            out["traverse"].extend(first_new(srv, query, direct_ids, wing=wing, room=nroom))
    return out


def run_query(srv, q, use_filters=True):
    wing = q.get("wing_filter") if use_filters else None
    room = q.get("room_filter") if use_filters else None
    srv.qcache = {}

    t0 = time.time()
    err = None
    plain = []
    try:
        plain, plain_limit = srv.search_distinct(q["query"], PLAIN_K, wing=wing, room=room)
    except Exception as e:
        err = str(e)[:300]
        plain_limit = PLAIN_K
    plain_row = {"system": None, "qid": q["qid"],
                 "args": {"query": q["query"], "limit": plain_limit, "distinct": PLAIN_K,
                          "wing": wing, "room": room},
                 "latency_s": round(time.time() - t0, 3), "error": err,
                 "hits": [dict(h, via="search") for h in plain]}

    srv.qcache = {}
    calls0 = srv.calls
    t0 = time.time()
    err = None
    hits, all_exp = [], []
    try:
        direct, _ = srv.search_distinct(q["query"], EXPAND_K, wing=wing, room=room)
        hits = [dict(h, via="search", rank=i + 1) for i, h in enumerate(direct)]
        direct_ids = {h["id"] for h in direct}
        buckets = []
        for i, h in enumerate(direct[:EXPAND_FROM]):
            per = expand_one(srv, h, q["query"], direct_ids)
            for tool in TOOL_ORDER:
                bucket = [dict(x, via=tool, from_id=h["id"], from_rank=i + 1) for x in per[tool]]
                buckets.append(bucket)
                all_exp.extend(bucket)
        seen = set(direct_ids)
        depth = 0
        while len(hits) < CAP and any(depth < len(b) for b in buckets):
            for b in buckets:
                if depth < len(b) and len(hits) < CAP:
                    x = b[depth]
                    if x["id"] and x["id"] not in seen:
                        seen.add(x["id"])
                        hits.append(x)
            depth += 1
        via_all = {}
        for x in all_exp:
            via_all.setdefault(x["id"], [])
            if x["via"] not in via_all[x["id"]]:
                via_all[x["id"]].append(x["via"])
        for x in hits:
            if x["via"] != "search":
                x["via_all"] = via_all.get(x["id"], [x["via"]])
    except Exception as e:
        err = str(e)[:300]
    expand_row = {"system": None, "qid": q["qid"],
                  "args": {"query": q["query"], "limit": EXPAND_K, "wing": wing, "room": room,
                           "expand_from": EXPAND_FROM, "cap": CAP, "per_tool": PER_TOOL},
                  "latency_s": round(time.time() - t0, 3), "error": err,
                  "tool_calls": srv.calls - calls0,
                  "hits": hits,
                  "expansion_all": [{k: x[k] for k in ("id", "via", "from_id", "from_rank", "wing", "room")}
                                    for x in all_exp]}
    return plain_row, expand_row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", required=True)
    ap.add_argument("--kind", choices=["dolt", "upstream"], required=True)
    ap.add_argument("--queries", required=True)
    ap.add_argument("--out-expand", required=True)
    ap.add_argument("--out-plain", required=True)
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--no-filters", action="store_true")
    ap.add_argument("--limit-queries", type=int, default=0)
    ap.add_argument("--search-args", default=None,
                    help="JSON object merged into every mempalace_search call, "
                         "e.g. '{\"candidate_strategy\": \"union\"}'")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    env = os.environ.copy()
    for kv in a.env:
        k, v = kv.split("=", 1)
        env[k] = v

    queries = [json.loads(l) for l in open(a.queries) if l.strip()]
    if a.limit_queries:
        queries = queries[: a.limit_queries]
    srv = Server(cmd, env, a.kind)
    if a.search_args:
        srv.search_extra = json.loads(a.search_args)
        unknown = sorted(k for k in srv.search_extra if k not in srv.props("mempalace_search"))
        if unknown:
            sys.exit(f"--search-args keys not in mempalace_search schema: {unknown}")
    offered = [t for t in ("mempalace_follow_tunnels", "mempalace_kg_query", "mempalace_list_hallways",
                           "mempalace_traverse", "mempalace_traverse_graph", "mempalace_get_drawer")
               if srv.has(t)]
    print(f"{a.system}: neighbor tools offered: {offered}", file=sys.stderr)
    with open(a.out_plain, "w") as fp, open(a.out_expand, "w") as fe:
        for n, q in enumerate(queries, 1):
            p, e = run_query(srv, q, use_filters=not a.no_filters)
            p["system"] = f"{a.system}-plain15"
            e["system"] = f"{a.system}-expand15"
            if srv.search_extra:
                p["args"].update(srv.search_extra)
                e["args"].update(srv.search_extra)
            fp.write(json.dumps(p) + "\n")
            fe.write(json.dumps(e) + "\n")
            fp.flush()
            fe.flush()
            if n % 20 == 0:
                print(f"{a.system}: {n}/{len(queries)}", file=sys.stderr)
    srv.c.close()


if __name__ == "__main__":
    main()
