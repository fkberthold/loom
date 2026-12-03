#!/usr/bin/env -S python3 -I
# check: memory-brainstorm
# event: PreToolUse
# tools: Skill
# fail: open
# reason: Opening a brainstorm pulls in its memory, and memory down blocks it.
# added: 2026-12-03, MemPalace in Loom
"""Recall what memory holds about a topic when a brainstorm opens.

Every other Skill call exits 0 before this file imports the memory package.
Memory down blocks the brainstorm after Loom tries its stock recovery. Memory
not set up lets it through silently. Any unexpected exception exits 0 with
nothing more printed. The logic lives in plugin/memory/."""
import json
import os
import sys
import time

START = time.monotonic()
try:
    _payload = json.loads(sys.stdin.read() or "{}")
except ValueError:
    _payload = {}
_ti = _payload.get("tool_input") if isinstance(_payload, dict) else None
if not isinstance(_ti, dict) or _ti.get("skill") != "superpowers:brainstorming":
    sys.exit(0)
ARGS = _ti.get("args")
if not isinstance(ARGS, str):
    ARGS = ""

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

# The spine kills a check at 10 s, so this check stops itself at 9 s.
# LOOM_MEMORY_BUDGET_S overrides it. It exists only for tests.
CHECK_BUDGET_S = 9.0
RECALL_MIN_S = 3.25
SKIPPED = ("Recall was skipped to stay inside the check's time limit. "
           "Run /recall <topic> to pull it in.")


def budget():
    try:
        return float(os.environ["LOOM_MEMORY_BUDGET_S"])
    except (KeyError, ValueError):
        return CHECK_BUDGET_S


def proc_dir():
    # LOOM_MEMORY_PROC points status() and recover() at a fake /proc.
    # It exists only for tests, like LOOM_MEMORY_BUDGET_S.
    return os.environ.get("LOOM_MEMORY_PROC") or "/proc"


def owner_query(recall):
    """With no args, the latest thing the owner typed. '' when there's none."""
    path = os.environ.get("LOOM_TRANSCRIPT")
    if not path:
        return ""
    sys.path.insert(0, os.path.join(HERE, "..", "spine"))
    from owner import owner_entries
    last = ""
    for _ts, text in owner_entries(path):
        last = text
    return recall.text_query(last) if isinstance(last, str) else ""


def main():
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
    query = recall.text_query(ARGS) if ARGS.strip() else owner_query(recall)
    if not query:
        return
    remaining = end - time.monotonic()
    if remaining < RECALL_MIN_S:
        print(SKIPPED)
        return
    try:
        out = recall.recall(st, query, "this brainstorm",
                            deadline_s=min(4.0, remaining))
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
