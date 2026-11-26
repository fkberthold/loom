#!/usr/bin/env python3
"""Extract real MemPalace search / kg_query calls from Claude Code transcripts.

Three sources, all read-only:

  1. Live transcripts      ~/.claude/projects/**/*.jsonl            (Oct-Nov 2026, dolt era)
  2. Backup-only sessions  ~/mempalace-trial/transcripts-backup/**  (extracted from the
                           2026-11-22 config tarball, sessions absent from live)
  3. Upstream palace convo ingest  ~/.mempalace/palace/chroma.sqlite3
                           Upstream MemPalace's Stop hook ingested whole transcripts as
                           'convos' chunks (wing=sessions). Raw transcripts from
                           May-July 2026 have expired, so this is the only surviving copy
                           of upstream-era tool calls. The normalizer renders a tool call
                           as "[ToolName] {json input}" and a tool result as "-> ..."
                           (U+2192) lines, often truncated.

Output: one JSON row per search call, to ~/mempalace-trial/eval/raw-searches.jsonl.

Run with:  python3 -I extract_queries.py
"""
import collections
import glob
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone

HOME = os.path.expanduser("~")
LIVE = os.path.join(HOME, ".claude/projects")
BACKUP = os.path.join(HOME, "mempalace-trial/transcripts-backup/.claude/projects")
PALACE = os.path.join(HOME, ".mempalace/palace/chroma.sqlite3")
HISTORY = os.path.join(HOME, ".claude/history.jsonl")
OUT = os.path.join(HOME, "mempalace-trial/eval/raw-searches.jsonl")

DOLT_CUTOVER = "2026-07-09"
TOOL_RE = re.compile(r"mempalace_(search|kg_query)$")
DRAWER_RE = re.compile(r"drawer_[A-Za-z0-9][A-Za-z0-9_\-]*[0-9a-f]{8,}")
AGENTID_RE = re.compile(r"agentId:\s*([0-9a-f]{8,})")
CLAIM_RE = re.compile(r"\bbd\s+update\b[^\n]*--claim|\bbd\s+update\b[^\n]*--status[= ]in_progress")
STARTUP_RE = re.compile(r"skills/session-startup|\"skill\":\s*\"session-startup\"|session-startup")
STARTUP_QUERY_RE = re.compile(
    r"START HERE|session close|next session|handoff|session onboarding|"
    r"DESIGN DOC STATE HEADER|exploration (status )?active|active (exploration|design)|cold.start",
    re.I,
)
# A search within this many tool calls of a startup anchor (and before any claim) is session_start.
STARTUP_WINDOW = 20
# A search within this many tool calls after a claim (main session) is bead_claim.
CLAIM_WINDOW = 12


def era_of(ts):
    if not ts:
        return "unknown"
    return "upstream" if ts[:10] < DOLT_CUTOVER else "dolt"


def project_of(dirname):
    p = dirname
    for pre in ("-home-frank-", "-home-fkberthold-"):
        if p.startswith(pre):
            p = p[len(pre):]
    for pre in ("repos-", "Working-", "Study-"):
        if p.startswith(pre):
            p = p[len(pre):]
    return p or "home"


def load_session_dates():
    """sessionId -> earliest prompt timestamp (ISO) from ~/.claude/history.jsonl."""
    out = {}
    try:
        for line in open(HISTORY, errors="ignore"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            sid, t = e.get("sessionId"), e.get("timestamp")
            if not sid or not t:
                continue
            iso = datetime.fromtimestamp(t / 1000, tz=timezone.utc).isoformat()
            if sid not in out or iso < out[sid]:
                out[sid] = iso
    except OSError:
        pass
    return out


# ---------------------------------------------------------------------------
# Unified event model. Each transcript becomes a list of events:
#   {"k": "call", "name", "input" (dict|None), "raw", "id", "ts"}
#   {"k": "result", "for": call index or None, "text"}
#   {"k": "text", "text"}   assistant prose
#   {"k": "user", "text"}
# ---------------------------------------------------------------------------


def events_from_jsonl(path):
    evs, by_tuid, first_ts = [], {}, None
    for line in open(path, errors="ignore"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        ts = e.get("timestamp")
        if ts and not first_ts:
            first_ts = ts
        m = e.get("message")
        if not isinstance(m, dict):
            continue
        content = m.get("content")
        role = m.get("role")
        if isinstance(content, str):
            evs.append({"k": "user" if role == "user" else "text", "text": content, "ts": ts})
            continue
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t == "tool_use":
                inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                by_tuid[b.get("id")] = len(evs)
                evs.append({"k": "call", "name": b.get("name", ""), "input": inp,
                            "raw": json.dumps(inp), "ts": ts})
            elif t == "tool_result":
                c = b.get("content")
                if isinstance(c, list):
                    c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
                evs.append({"k": "result", "for": by_tuid.get(b.get("tool_use_id")),
                            "text": c if isinstance(c, str) else str(c), "ts": ts})
            elif t == "text":
                evs.append({"k": "user" if role == "user" else "text", "text": b.get("text", ""), "ts": ts})
    return evs, first_ts


CALL_LINE = re.compile(r"^\[([A-Za-z0-9_\-]+)\] (.*)$")


def events_from_convo_text(txt):
    """Parse upstream MemPalace's normalized transcript text."""
    # Calls in one batch print first, then their results. Results whose lines all carry
    # the arrow prefix can't be split apart, so a result block in a multi-call batch is
    # also attributed to every call in that batch ("also").
    evs, pending, batch, in_result = [], [], [], False
    for line in txt.split("\n"):
        m = CALL_LINE.match(line)
        if m:
            raw = m.group(2)
            try:
                inp = json.loads(raw)
                if not isinstance(inp, dict):
                    inp = None
            except ValueError:
                inp = None
            if in_result or (evs and evs[-1]["k"] not in ("call",)):
                pending, batch = [], []
            in_result = False
            pending.append(len(evs))
            batch.append(len(evs))
            evs.append({"k": "call", "name": m.group(1), "input": inp, "raw": raw, "ts": None})
            continue
        if line.startswith("→"):
            body = line[1:].lstrip()
            # A new result block starts when the previous line was not a result line.
            if not in_result:
                target = pending.pop(0) if pending else None
                also = list(batch) if len(batch) > 1 else []
                evs.append({"k": "result", "for": target, "also": also, "text": body, "ts": None})
            else:
                evs[-1]["text"] += "\n" + body
            in_result = True
            continue
        if in_result and (line[:1] in (" ", "\t", "{", "}", "]", '"', "[") or line.startswith("...")):
            evs[-1]["text"] += "\n" + line
            continue
        in_result = False
        if line.startswith("> "):
            evs.append({"k": "user", "text": line[2:], "ts": None})
            pending = []
        elif line.strip():
            if evs and evs[-1]["k"] == "text":
                evs[-1]["text"] += "\n" + line
            else:
                evs.append({"k": "text", "text": line, "ts": None})
    return evs


def query_of(name, inp, raw):
    if inp:
        if name.endswith("kg_query"):
            return inp.get("entity") or inp.get("query") or ""
        return inp.get("query") or ""
    mm = re.search(r'"(?:query|entity)"\s*:\s*"((?:[^"\\]|\\.)*)"', raw or "")
    if mm:
        try:
            return json.loads('"' + mm.group(1) + '"')
        except ValueError:
            return mm.group(1)
    return ""


def filt(inp, raw, key):
    if inp:
        return inp.get(key)
    mm = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % key, raw or "")
    return mm.group(1) if mm else None


def returned_ids(text):
    """Result ids only. Dolt results are JSON {"result":[{"id":...}]}. Snippets cite
    other drawers, so only take top-level ids when the JSON parses."""
    if not text:
        return []
    try:
        j = json.loads(text)
        rows = j.get("result") or j.get("results") or []
        ids = [r.get("id") or r.get("drawer_id") for r in rows if isinstance(r, dict)]
        return [i for i in ids if i]
    except (ValueError, AttributeError):
        pass
    # Truncated / normalized text. Prefer explicit id keys, fall back to any drawer id.
    keyed = re.findall(r'"(?:id|drawer_id)"\s*:\s*"(drawer_[^"]+)"', text)
    seen, out = set(), []
    for i in keyed or DRAWER_RE.findall(text):
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def analyze(evs, meta):
    """Yield one row per search/kg_query call in this transcript."""
    calls = [i for i, e in enumerate(evs) if e["k"] == "call"]
    call_rank = {ei: r for r, ei in enumerate(calls)}
    # anchors
    startup_ranks, claim_ranks = [], []
    seen_startup_text = False
    for i, e in enumerate(evs):
        if e["k"] == "call":
            r = call_rank[i]
            s = e.get("raw") or ""
            if (e["name"] == "Skill" and "session-startup" in s):
                startup_ranks.append(r)
            if e["name"] == "Bash" and CLAIM_RE.search(s):
                claim_ranks.append(r)
        elif e["k"] == "user" and "skills/session-startup" in e["text"]:
            # skill body injected as a user message; anchor at the next call rank
            nxt = next((call_rank[j] for j in range(i, len(evs)) if evs[j]["k"] == "call"), None)
            if nxt is not None:
                startup_ranks.append(nxt)
                seen_startup_text = True
    if not meta["is_subagent"] and not startup_ranks and calls:
        startup_ranks = [0]  # session start itself is an anchor
    # turn number of each call = user messages seen before it. The startup routine runs
    # in one assistant turn chain, so a search in the same turn as a startup anchor is
    # session_start; once the user speaks again it is task work.
    turn_of, t = {}, 0
    for i, e in enumerate(evs):
        if e["k"] == "user" and "skills/session-startup" not in e["text"]:
            t += 1
        elif e["k"] == "call":
            turn_of[call_rank[i]] = t

    # results per call
    res = collections.defaultdict(str)
    for e in evs:
        if e["k"] == "result":
            targets = set(e.get("also") or [])
            if e["for"] is not None:
                targets.add(e["for"])
            for t in targets:
                res[t] += e["text"] + "\n"

    last_text_idx = max((i for i, e in enumerate(evs) if e["k"] == "text"), default=-1)

    for ei in calls:
        e = evs[ei]
        mt = TOOL_RE.search(e["name"])
        if not mt or "mempalace" not in e["name"]:
            continue
        r = call_rank[ei]
        q = query_of(e["name"], e["input"], e["raw"])
        rids = returned_ids(res.get(ei, ""))
        acted, how = [], {}
        if rids:
            rset = set(rids)
            for j in range(ei + 1, len(evs)):
                f = evs[j]
                if f["k"] == "call":
                    if TOOL_RE.search(f["name"]):
                        continue  # a later search echoing ids is not "acting"
                    hay, tag = f.get("raw") or "", "tool:" + f["name"].split("__")[-1]
                elif f["k"] == "text":
                    hay, tag = f["text"], ("final_report" if (meta["is_subagent"] and j == last_text_idx) else "text")
                else:
                    continue
                for d in rset:
                    if d in hay and d not in how:
                        how[d] = tag
            acted = [d for d in rids if d in how]
        # moment
        if meta["bug_family"]:
            moment = "bead_claim"
        elif meta["is_subagent"]:
            moment = "other"
        else:
            prior_claim = [c for c in claim_ranks if c <= r]
            near_claim = prior_claim and r - max(prior_claim) <= CLAIM_WINDOW
            prior_start = [s for s in startup_ranks if s <= r]
            after_start = prior_start and r - max(prior_start) <= STARTUP_WINDOW and \
                turn_of.get(r) == turn_of.get(max(prior_start)) and not (
                prior_claim and max(prior_claim) >= max(prior_start))
            if after_start or (STARTUP_QUERY_RE.search(q or "") and not near_claim):
                moment = "session_start"
            elif near_claim:
                moment = "bead_claim"
            else:
                moment = "other"
        ts = e.get("ts") or meta["session_ts"]
        era = era_of(ts)
        if meta["source"] == "palace_convos":
            # Ingested by upstream MemPalace's own Stop hook (last ingest 2026-07-08 local),
            # so every palace convo is upstream-era. history.jsonl times are UTC and can
            # read 2026-07-09 for an evening session on the 8th.
            era = "upstream"
        yield {
            "source": meta["source"],
            "session_id": meta["session_id"],
            "subagent_id": meta.get("subagent_id"),
            "is_subagent": meta["is_subagent"],
            "bug_family_researcher": meta["bug_family"],
            "project_dir": meta["project_dir"],
            "project": project_of(meta["project_dir"]),
            "timestamp": ts,
            "timestamp_basis": "event" if e.get("ts") else meta["ts_basis"],
            "era": era,
            "moment": moment,
            "call_rank": r,
            "tool": e["name"],
            "tool_kind": mt.group(1),
            "query": q,
            "wing": filt(e["input"], e["raw"], "wing"),
            "room": filt(e["input"], e["raw"], "room"),
            "limit": (e["input"] or {}).get("limit") if e["input"] else None,
            "input_parsed": e["input"] is not None,
            "result_seen": ei in res,
            "returned_ids": rids,
            "acted_on_ids": acted,
            "acted_on_how": {d: how[d] for d in acted},
        }


def bug_family_agents(evs):
    """agentIds launched by an Agent/Task call with subagent_type bug-family-researcher."""
    out = set()
    for i, e in enumerate(evs):
        if e["k"] == "call" and e["name"] in ("Agent", "Task") and "bug-family-researcher" in (e.get("raw") or ""):
            for f in evs[i + 1:i + 12]:
                if f["k"] == "result" and (f["for"] == i or f["for"] is None):
                    out.update(AGENTID_RE.findall(f["text"]))
    return out


def looks_bug_family_prompt(evs):
    first = next((e["text"] for e in evs if e["k"] == "user"), "")[:3000]
    return bool(re.search(r"bug.family|prior.art|prior bugs|similar (past )?bugs", first, re.I))


# ---------------------------------------------------------------------------


def scan_jsonl_root(root, source, dates, rows, seen_files):
    files = sorted(glob.glob(root + "/**/*.jsonl", recursive=True))
    parsed = {}
    bf_ids = set()
    for f in files:
        rel = f[len(root) + 1:]
        if rel in seen_files:
            continue
        seen_files.add(rel)
        evs, first_ts = events_from_jsonl(f)
        parsed[f] = (evs, first_ts)
        bf_ids |= bug_family_agents(evs)
    for f, (evs, first_ts) in parsed.items():
        rel = f[len(root) + 1:]
        parts = rel.split("/")
        is_sub = "subagents" in parts
        sid = parts[1] if is_sub else os.path.splitext(parts[1])[0]
        agent = os.path.splitext(parts[-1])[0].replace("agent-", "") if is_sub else None
        bf = False
        if is_sub:
            mp = os.path.splitext(f)[0] + ".meta.json"
            try:
                bf = json.load(open(mp)).get("agentType") == "bug-family-researcher"
            except (OSError, ValueError):
                pass
            bf = bf or agent in bf_ids or looks_bug_family_prompt(evs)
        meta = {"source": source, "session_id": sid, "subagent_id": agent, "is_subagent": is_sub,
                "bug_family": bf, "project_dir": parts[0],
                "session_ts": first_ts or dates.get(sid), "ts_basis": "first_event"}
        rows.extend(analyze(evs, meta))
    return len(parsed)


def scan_palace(dates, rows):
    c = sqlite3.connect("file:" + PALACE + "?immutable=1", uri=True)
    q = """select s.string_value, ci.int_value, s.id, d.string_value
           from embedding_metadata m
           join embedding_metadata s on s.id=m.id and s.key='source_file'
           join embedding_metadata d on d.id=m.id and d.key='chroma:document'
           left join embedding_metadata ci on ci.id=m.id and ci.key='chunk_index'
           where m.key='ingest_mode' and m.string_value='convos'"""
    chunks = collections.defaultdict(dict)
    for src, ci, rid, doc in c.execute(q):
        key = ci if ci is not None else 10**9 + rid
        chunks[src].setdefault(key, doc)  # re-ingests repeat a chunk_index; keep first
    filed = {}
    for src, fa in c.execute("""select s.string_value, min(f.string_value) from embedding_metadata s
            join embedding_metadata f on f.id=s.id and f.key='filed_at'
            join embedding_metadata m on m.id=s.id and m.key='ingest_mode' and m.string_value='convos'
            where s.key='source_file' group by s.string_value"""):
        filed[src] = fa
    parsed, bf_ids = {}, set()
    for src, parts in chunks.items():
        txt = "".join(parts[k] for k in sorted(parts))
        evs = events_from_convo_text(txt)
        parsed[src] = evs
        bf_ids |= bug_family_agents(evs)
    for src, evs in parsed.items():
        rel = src.split("/.claude/projects/", 1)[-1]
        parts = rel.split("/")
        is_sub = "subagents" in parts
        sid = parts[1] if is_sub else os.path.splitext(parts[1])[0]
        agent = os.path.splitext(parts[-1])[0].replace("agent-", "") if is_sub else None
        bf = is_sub and (agent in bf_ids or looks_bug_family_prompt(evs))
        ts, basis = dates.get(sid), "history_first_prompt"
        if not ts:
            ts, basis = filed.get(src), "palace_filed_at_upper_bound"
        meta = {"source": "palace_convos", "session_id": sid, "subagent_id": agent,
                "is_subagent": is_sub, "bug_family": bf, "project_dir": parts[0],
                "session_ts": ts, "ts_basis": basis}
        rows.extend(analyze(evs, meta))
    return len(parsed)


def main():
    dates = load_session_dates()
    rows, seen = [], set()
    n_live = scan_jsonl_root(LIVE, "live", dates, rows, seen)
    n_back = scan_jsonl_root(BACKUP, "backup", dates, rows, seen) if os.path.isdir(BACKUP) else 0
    n_pal = scan_palace(dates, rows) if os.path.exists(PALACE) else 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    print(f"transcript files: live={n_live} backup_only={n_back} palace_convo={n_pal}", file=sys.stderr)
    print(f"rows: {len(rows)} -> {OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
