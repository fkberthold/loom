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

BD_MAX_S = 5.0
BD_MIN_S = 1.0
INFLIGHT = 2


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


def label_for(b):
    """The recall label. A bead with no id reads as a bead in flight."""
    bead_id = " ".join(str(b.get("id") or "").split())[:80]
    return f"bead {bead_id}" if bead_id else "a bead in flight"


def main():
    # The import is here, inside the try below, so a broken memory module
    # fails open instead of printing a traceback.
    from memory import gate, hub, recall, recovery
    start = time.monotonic()
    end = start + gate.budget()
    st, _restarted, blocked = gate.open_hub()
    if blocked:
        print(recovery.instructions(st))
        return
    if st.state == "not_set_up":
        print(gate.NOT_SET_UP)
        return
    if st.state != "ok":
        return
    if not os.environ.get("LOOM_REPO_ROOT"):
        return
    remaining = end - time.monotonic()
    bd_timeout = min(BD_MAX_S, remaining - 3.0)
    if bd_timeout < BD_MIN_S:
        # No bead is known yet, since only bd can say. The hint is cheap, so
        # it prints anyway.
        print(gate.SKIPPED)
        return
    beads = in_flight(bd_timeout)
    if not beads:
        return
    for b in beads:
        remaining = end - time.monotonic()
        if remaining < gate.RECALL_MIN_S:
            print(gate.SKIPPED)
            return
        label = label_for(b)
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
