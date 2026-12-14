#!/usr/bin/env python3
"""Derive "memory saved since the claim" from the event log (loom-41om).

saved_since_claim() is the derivation, stdlib only, over the line format
plugin/checks/01-event-log.py writes. It follows check 32's rules so that a
disagreement points at the data source, not at a rule change:

  - The task starts at the last main-thread claim of the bead in this
    session (`bd update ... <id> ... --claim`), else at the session's first
    event.
  - A save is a PreToolUse of mempalace_add_drawer, mempalace_kg_add or
    mempalace_kg_supersede after the start, from any agent in the session,
    whose result didn't fail. A save whose result hasn't come back counts.
  - The close's own --reason "Memory: nothing to save..." declines.

What the log can't carry is a decline written as assistant text. Check 32
reads that from the transcript. The derivation returns "text?" when the log
alone can't settle a close that the text rule might.

compare() runs it beside check 32's own functions for every `bd close` in the
replayed history and counts agreement. Check 32 is replayed with each
transcript cut at the close's time plus its 2 s retry window.

usage: derive.py EVENTS_JSONL TRANSCRIPT_DIR [--full]
--full puts each Bash call's whole command in place of the 80-char target,
to measure what the truncation costs.
"""
import datetime
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
WRITE_TOOLS = ("mempalace_add_drawer", "mempalace_kg_add",
               "mempalace_kg_supersede")
DECLINE = re.compile(r"""--reason[= ]+["']?Memory: nothing to save(?!\w)""")
WINDOW_S = 2.0


def is_write(tool):
    return isinstance(tool, str) and any(
        tool == t or tool.endswith("__" + t) for t in WRITE_TOOLS)


def claims(target, bead):
    if not isinstance(target, str):
        return False
    for part in re.split(r"&&|\|\||;|\|", target):
        w = part.split()
        if "bd" in w and "update" in w and bead in w and "--claim" in w:
            return True
    return False


def saved_since_claim(events, bead, close_seq, session):
    """Return "saved", "declined", "missing" or "text?" for BEAD's close.

    EVENTS is the log as a list of dicts, in seq order."""
    mine = [e for e in events if e.get("session_id") == session
            and e.get("seq", 0) < close_seq]
    close = next((e for e in events if e.get("seq") == close_seq), {})
    if DECLINE.search(close.get("target") or ""):
        return "declined"
    start = mine[0]["seq"] if mine else 0
    for e in mine:
        if (e.get("event") == "PreToolUse" and e.get("tool") == "Bash"
                and not e.get("agent_id") and claims(e.get("target"), bead)):
            start = e["seq"]
    outcome = {}
    for e in mine:
        if e["seq"] <= start:
            continue
        tid = e.get("tool_use_id")
        if e.get("event") == "PreToolUse" and is_write(e.get("tool")):
            outcome.setdefault(tid, "pending")
        elif e.get("event") == "PostToolUse" and tid in outcome:
            outcome[tid] = "failed" if e.get("failed") else "ok"
        elif e.get("event") == "PostToolUseFailure" and tid in outcome:
            outcome[tid] = "failed"
    if any(v in ("ok", "pending") for v in outcome.values()):
        return "saved"
    return "text?"


def load_events(path):
    out = []
    for p in (path + ".1", path):
        if os.path.exists(p):
            with open(p) as f:
                out.extend(json.loads(line) for line in f)
    return out


def check32():
    """Load check 32's closed_ids and the save module without running main."""
    sys.path.insert(0, os.path.join(REPO, "plugin"))
    sys.path.insert(0, os.path.join(REPO, "plugin", "spine"))
    from memory import save
    src = open(os.path.join(REPO, "plugin", "checks", "32-memory-close.py")).read()
    src = src.split("\ntry:\n    main()")[0]
    ns = {"__file__": os.path.join(REPO, "plugin", "checks", "32-memory-close.py")}
    exec(compile(src, "32-memory-close.py", "exec"), ns)
    return ns["closed_ids"], save


def check32_verdict(save, transcript, bead, cutoff, declined):
    """Check 32's transcript verdict with every transcript cut at CUTOFF."""
    real = save._entries

    def cut(path, *a, **kw):
        for dt, raw, e in real(path, *a, **kw):
            if dt > cutoff:
                return
            yield dt, raw, e
    save._entries = cut
    try:
        if bead in declined:
            return "declined"
        since = save.task_start(transcript, bead)
        if save.saved_since(save.transcripts(transcript), since):
            return "saved"
        if save.declined_since(transcript, since):
            return "declined-text"
        return "missing"
    finally:
        save._entries = real


def full_commands(tdir):
    """{tool_use_id: full Bash command} from the transcripts."""
    out = {}
    files = glob.glob(os.path.join(tdir, "*.jsonl")) + glob.glob(
        os.path.join(tdir, "*", "subagents", "agent-*.jsonl"))
    for f in files:
        with open(f, errors="replace") as fh:
            for line in fh:
                if '"Bash"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                for b in (e.get("message") or {}).get("content") or []:
                    if (isinstance(b, dict) and b.get("type") == "tool_use"
                            and b.get("name") == "Bash"):
                        out[b["id"]] = (b.get("input") or {}).get("command")
    return out


def compare(events_path, tdir, full=False):
    closed_ids, save = check32()
    events = load_events(events_path)
    if full:
        # What the derivation would say if the log kept whole commands.
        cmds = full_commands(tdir)
        for e in events:
            if e.get("tool") == "Bash" and e.get("tool_use_id") in cmds:
                e["target"] = cmds[e["tool_use_id"]]
    by_tid = {}
    for e in events:
        if e.get("event") == "PreToolUse" and e.get("tool") == "Bash":
            by_tid[e.get("tool_use_id")] = e
    # The close commands in full, with their times, from the transcripts.
    closes = []
    files = glob.glob(os.path.join(tdir, "*.jsonl")) + glob.glob(
        os.path.join(tdir, "*", "subagents", "agent-*.jsonl"))
    seen = set()
    for f in files:
        with open(f, errors="replace") as fh:
            for line in fh:
                if "bd" not in line or "close" not in line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                for b in (e.get("message") or {}).get("content") or []:
                    if not (isinstance(b, dict) and b.get("type") == "tool_use"
                            and b.get("name") == "Bash"):
                        continue
                    cmd = (b.get("input") or {}).get("command")
                    if (not isinstance(cmd, str) or b["id"] in seen
                            or not re.search(r"\bbd\s+close\b", cmd)):
                        continue
                    seen.add(b["id"])
                    closes.append((e["timestamp"], e.get("sessionId"), b["id"], cmd))
    rows = []
    for ts, sid, tid, cmd in sorted(closes):
        ids, declined = closed_ids(cmd)
        ev = by_tid.get(tid)
        if not ids or ev is None:
            continue
        cutoff = save._parse(ts) + datetime.timedelta(seconds=WINDOW_S)
        transcript = os.path.join(tdir, sid + ".jsonl")
        for bead in ids:
            a = check32_verdict(save, transcript, bead, cutoff, declined)
            b = saved_since_claim(events, bead, ev["seq"], sid)
            rows.append((ts, bead, a, b, len(cmd) > 80))
    return rows


def agrees(a, b):
    if a == b:
        return True
    # "text?" means the log found no save and no reason decline. That matches
    # a deny. Check 32's text decline is a fact the log can't see, so it
    # counts as a disagreement and is listed as one.
    return a == "missing" and b == "text?"


def main(argv):
    full = "--full" in argv
    argv = [a for a in argv if a != "--full"]
    rows = compare(argv[1], argv[2], full)
    agree = sum(1 for r in rows if agrees(r[2], r[3]))
    print("closes judged: %d, agree: %d, disagree: %d"
          % (len(rows), agree, len(rows) - agree))
    tally = {}
    for r in rows:
        tally[(r[2], r[3])] = tally.get((r[2], r[3]), 0) + 1
    for k, v in sorted(tally.items()):
        print("  check32=%-13s log=%-8s %d" % (k[0], k[1], v))
    for r in rows:
        if not agrees(r[2], r[3]):
            print("  DISAGREE %s %s check32=%s log=%s long_cmd=%s" % r)


if __name__ == "__main__":
    main(sys.argv)
