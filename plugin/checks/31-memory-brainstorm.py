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

def owner_query(recall):
    """With no args, the latest thing the owner typed. '' when there's none.

    Pasted spans are dropped first, so a pasted log doesn't become the query."""
    path = os.environ.get("LOOM_TRANSCRIPT")
    if not path:
        return ""
    sys.path.insert(0, os.path.join(HERE, "..", "spine"))
    from owner import owner_entries, strip_pasted
    last = ""
    for _ts, text in owner_entries(path):
        last = text
    if not isinstance(last, str):
        return ""
    return recall.text_query(strip_pasted(last).replace("\x00", " "))


def main():
    from memory import gate, hub, recall, recovery
    end = START + gate.budget()
    st, restarted, blocked = gate.open_hub()
    if blocked:
        sys.stderr.write(recovery.down_line(st) + "\n")
        sys.exit(2)
    if st.state != "ok":
        return
    if ARGS.strip():
        query = recall.text_query(ARGS)
    else:
        # Reading the transcript can be slow, so look at the clock first.
        if not os.environ.get("LOOM_TRANSCRIPT"):
            return
        if gate.time_left(end) < gate.RECALL_MIN_S:
            print(gate.SKIPPED)
            return
        query = owner_query(recall)
    if not query:
        return
    remaining = gate.time_left(end)
    if remaining < gate.RECALL_MIN_S:
        print(gate.SKIPPED)
        return
    try:
        out = recall.recall(st, query, "this brainstorm",
                            deadline_s=min(4.0, remaining))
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
