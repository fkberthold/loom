"""After a tool call: check what a call mustn't have changed.

Two checks share this (loom-mqfw): loom-state-restore on PostToolUse and
loom-state-restore-failed on PostToolUseFailure, since a failed call fires
only the second.

- The requirements record is checked against its approved baseline
  (record_guard.py), whatever the tool. A mismatch writes nothing. It
  leaves a pending state that blocks until the owner settles it.
- workflow.json gets the copy loom-state-guard saved before a Bash call put
  back when the call changed it. A cancelled call fires neither event, so
  the next PreToolUse sweeps its copy.

Each check prints nothing and exits 0 when all is well. Otherwise it writes
one stderr line and exits 2, which the dispatcher turns into a block or a
context line for the agent."""
import json
import os
import sys

from guards import record_guard, snapshot

SNAPSHOT = "loom-state"
STATE = ("A call changed %s, one of Loom's own state files, so Loom put back the copy "
         "it saved before the call. Changing Loom's state is the owner's move, so ask "
         "them. See docs/reference/loom-plugin.md#loom-state-guard.")


def lines_for(payload):
    key = os.environ.get("LOOM_REPO_KEY")
    out = []
    if payload.get("tool_name") == "Bash":
        back = snapshot.restore(snapshot.folder(key, SNAPSHOT, payload))
        if back:
            out.append(STATE % ", ".join(back))
    return record_guard.post(payload, key) + out


def report(out):
    """One line from the record's pending_line() and STATE, which each name
    their route (loom-REQ-64)."""
    return " ".join(" ".join(x.split()) for x in out)


def main(event):
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        return 0
    if not isinstance(payload, dict):
        return 0
    out = lines_for(payload)
    if out:
        sys.stderr.write(report(out) + "\n")
        return 2
    return 0
