#!/usr/bin/env -S python3 -I
# check: memory-claim
# event: PreToolUse
# tools: Bash
# match: command \bbd\s+update\b[^\n]*--claim
# fail: open
# reason: Claiming a bead pulls in its memory, and memory down blocks the claim.
# added: 2026-12-03, MemPalace in Loom
"""Recall what memory holds about a bead when it is claimed.

Memory down blocks the claim after Loom tries its stock recovery. Memory not
set up lets it through silently. Any unexpected exception exits 0 with nothing
more printed. It runs in Adopted and Guest repos alike. The logic lives in
plugin/memory/."""
import json
import os
import subprocess
import sys
import time

START = time.monotonic()
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "spine"))

# The spine kills a check at 10 s, so this check stops itself at 9 s.
# LOOM_MEMORY_BUDGET_S overrides it. It exists only for tests.
CHECK_BUDGET_S = 9.0
RECALL_MIN_S = 3.25
BD_MAX_S = 5.0
BD_MIN_S = 0.5
BD_RESERVE_S = 3.5
SKIPPED = ("Recall was skipped to stay inside the check's time limit. "
           "Run /recall <topic> to pull it in.")


def budget():
    try:
        return float(os.environ["LOOM_MEMORY_BUDGET_S"])
    except (KeyError, ValueError):
        return CHECK_BUDGET_S


def simple_commands(command):
    try:
        import shellwords
        return [w for w, _t in shellwords.commands(
            shellwords.marked_tokens(command))]
    except Exception:
        import re
        return [[w.strip("'\"") for w in part.split()]
                for part in re.split(r"[;&|()\n`]", command)]


def claimed_id(command):
    for words in simple_commands(command):
        while words and "=" in words[0] and not words[0].startswith("-"):
            words = words[1:]
        if not words or words[0] != "bd":
            continue
        rest = words[1:]
        if "update" not in rest or "--claim" not in rest:
            continue
        for w in rest[rest.index("update") + 1:]:
            if not w.startswith("-"):
                return w
    return None


def show_query(bead_id, timeout, recall):
    root = os.environ.get("LOOM_REPO_ROOT")
    try:
        r = subprocess.run(["bd", "show", bead_id, "--json"],
                           cwd=root if root and os.path.isdir(root) else None,
                           capture_output=True, text=True, timeout=timeout)
        data = json.loads(r.stdout)
        if isinstance(data, list):
            data = data[0] if data else None
        if isinstance(data, dict) and (data.get("title") or data.get("description")):
            q = recall.bead_query(data)
            if q.strip(" ."):
                return q
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return bead_id


def proc_dir():
    # LOOM_MEMORY_PROC points status() and recover() at a fake /proc.
    # It exists only for tests, like LOOM_MEMORY_BUDGET_S.
    return os.environ.get("LOOM_MEMORY_PROC") or "/proc"


def main():
    payload = json.loads(sys.stdin.read() or "{}")
    ti = payload.get("tool_input") if isinstance(payload, dict) else None
    command = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(command, str):
        return
    bead_id = claimed_id(command)
    if not bead_id:
        return
    from memory import hub, recall, recovery
    end = START + budget()
    st = hub.status(proc=proc_dir())
    if st.state == "not_set_up":
        return
    restarted = False
    if st.state == "down":
        was = st.detail
        st, restarted = recovery.recover(proc=proc_dir())
        if st.state != "ok":
            sys.stderr.write(recovery.down_line(st) + "\n")
            sys.exit(2)
        if restarted:
            print(f"MemPalace was down ({was}). Loom restarted "
                  "mempalace-hub.service and it's back.")
    elif st.state != "ok":
        return
    remaining = end - time.monotonic()
    bd_timeout = min(BD_MAX_S, remaining - BD_RESERVE_S)
    query = show_query(bead_id, bd_timeout, recall) if bd_timeout >= BD_MIN_S else bead_id
    remaining = end - time.monotonic()
    if remaining < RECALL_MIN_S:
        print(SKIPPED)
        return
    label = "bead " + " ".join(bead_id.split())[:80]
    try:
        out = recall.recall(st, query, label, deadline_s=min(4.0, remaining))
    except hub.HubError:
        if restarted:
            # The first search after a restart can be slow, so don't block.
            print(SKIPPED)
            return
        sys.stderr.write(recovery.down_line(
            hub.Status("down", "the search failed")) + "\n")
        sys.exit(2)
    if out:
        print(out)


try:
    main()
except Exception:
    pass
sys.exit(0)
