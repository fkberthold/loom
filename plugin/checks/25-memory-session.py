#!/usr/bin/env -S python3 -I
# check: memory-session
# event: SessionStart
# fail: open
# reason: A session starts with memory working, or with the steps to fix it, and with recall for any task already in flight.
# added: 2026-12-03, MemPalace in Loom
# priority: 30
"""Check MemPalace at session start and recall the tasks already in flight.

It never blocks a session start and never runs past its own time budget.
Any exception exits 0 with nothing more printed. It runs in Adopted and Guest
repos alike. The logic lives in plugin/memory/."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from memory import hub, recall, recovery  # noqa: E402

# The spine kills a check at 10 s, so this check stops itself at 9 s.
# LOOM_MEMORY_BUDGET_S overrides it. It exists only for tests.
CHECK_BUDGET_S = 9.0
RECALL_MIN_S = 3.25
BD_MAX_S = 5.0
BD_MIN_S = 1.0
INFLIGHT = 2
SKIPPED = ("Recall was skipped to stay inside the check's time limit. "
           "Run /recall <topic> to pull it in.")
NOT_SET_UP = ("Memory isn't set up on this machine (no MemPalace hub), so "
              "tasks run without it. To set it up, follow "
              "memory-server/docs/upstream-hub.md section 1 in the loom repo.")


def budget():
    try:
        return float(os.environ["LOOM_MEMORY_BUDGET_S"])
    except (KeyError, ValueError):
        return CHECK_BUDGET_S


def updated_key(b):
    """Sort key, newest first. A bead without a parsable updated_at goes last."""
    s = b.get("updated_at") if isinstance(b, dict) else None
    try:
        from datetime import datetime, timezone
        t = datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return (1, 0.0)
    return (0, -t)


def in_flight(timeout):
    root = os.environ.get("LOOM_REPO_ROOT")
    if not root:
        return None
    try:
        r = subprocess.run(
            ["bd", "list", "--status", "in_progress", "--json", "--limit", "0"],
            cwd=root, capture_output=True, text=True, timeout=timeout)
        beads = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not isinstance(beads, list):
        return None
    return sorted((b for b in beads if isinstance(b, dict)), key=updated_key)[:INFLIGHT]


def proc_dir():
    # LOOM_MEMORY_PROC points status() and recover() at a fake /proc.
    # It exists only for tests, like LOOM_MEMORY_BUDGET_S.
    return os.environ.get("LOOM_MEMORY_PROC") or "/proc"


def main():
    start = time.monotonic()
    end = start + budget()
    st = hub.status(proc=proc_dir())
    if st.state == "not_set_up":
        print(NOT_SET_UP)
        return
    if st.state == "down":
        was = st.detail
        st, restarted = recovery.recover(proc=proc_dir())
        if st.state != "ok":
            print(recovery.instructions(st))
            return
        if restarted:
            print(f"MemPalace was down ({was}). Loom restarted "
                  "mempalace-hub.service and it's back.")
    elif st.state != "ok":
        return
    if not os.environ.get("LOOM_REPO_ROOT"):
        return
    remaining = end - time.monotonic()
    bd_timeout = min(BD_MAX_S, remaining - 3.0)
    if bd_timeout < BD_MIN_S:
        print(SKIPPED)
        return
    beads = in_flight(bd_timeout)
    if not beads:
        return
    for b in beads:
        remaining = end - time.monotonic()
        if remaining < RECALL_MIN_S:
            print(SKIPPED)
            return
        label = "bead " + " ".join(str(b.get("id", "")).split())[:80]
        try:
            out = recall.recall(st, recall.bead_query(b), label, total=1250,
                                deadline_s=min(4.0, remaining))
        except hub.HubError:
            continue
        if out:
            print(out)


try:
    main()
except Exception:
    pass
sys.exit(0)
