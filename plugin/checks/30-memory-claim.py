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
plugin/memory/.

For a bug bead it also prints one line reminding central to dispatch the
bug-family-researcher agent. That line came from the retired
bd-claim-research hook (loom-ltnw). It prints even when memory isn't set up,
but not when memory down blocks the claim."""
import json
import os
import subprocess
import sys
import time

START = time.monotonic()
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "spine"))

BD_MAX_S = 5.0
BD_MIN_S = 0.5
BD_RESERVE_S = 3.5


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


BUG_LINE = ("Bead %s is a bug. Before you design the fix, dispatch the "
            "bug-family-researcher agent to find prior art for its family.")


def show_bead(bead_id, timeout):
    """The bead as bd show --json gives it, or None."""
    root = os.environ.get("LOOM_REPO_ROOT")
    try:
        r = subprocess.run(["bd", "show", bead_id, "--json"],
                           cwd=root if root and os.path.isdir(root) else None,
                           capture_output=True, text=True, timeout=timeout)
        data = json.loads(r.stdout)
        if isinstance(data, list):
            data = data[0] if data else None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None
    return data if isinstance(data, dict) else None


def show_query(data, bead_id, recall):
    if data and (data.get("title") or data.get("description")):
        q = recall.bead_query(data)
        if q.strip(" ."):
            return q
    return bead_id


def bug_line(data, bead_id):
    """The researcher reminder for a bug bead (merged from bd-claim-research)."""
    if data and data.get("issue_type") == "bug":
        return BUG_LINE % " ".join(bead_id.split())[:80]
    return None


def main():
    payload = json.loads(sys.stdin.read() or "{}")
    ti = payload.get("tool_input") if isinstance(payload, dict) else None
    command = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(command, str):
        return
    bead_id = claimed_id(command)
    if not bead_id:
        return
    from memory import gate, hub, recall, recovery
    end = START + gate.budget()
    st, restarted, blocked = gate.open_hub()
    if blocked:
        sys.stderr.write(recovery.down_line(st) + "\n")
        sys.exit(2)
    if st.state != "ok":
        # Memory is off, so only the bug reminder can apply.
        line = bug_line(show_bead(bead_id, BD_MAX_S), bead_id)
        if line:
            print(line)
        return
    remaining = end - time.monotonic()
    bd_timeout = min(BD_MAX_S, remaining - BD_RESERVE_S)
    data = show_bead(bead_id, bd_timeout) if bd_timeout >= BD_MIN_S else None
    query = show_query(data, bead_id, recall)
    line = bug_line(data, bead_id)
    if line:
        print(line)
    remaining = end - time.monotonic()
    if remaining < gate.RECALL_MIN_S:
        print(gate.SKIPPED)
        return
    label = "bead " + " ".join(bead_id.split())[:80]
    try:
        out = recall.recall(st, query, label, deadline_s=min(4.0, remaining))
    except hub.HubError:
        if restarted:
            # The first search after a restart can be slow, so don't block.
            print(gate.SKIPPED)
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
