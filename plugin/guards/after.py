"""After a tool call, and at Stop: put back what a call mustn't have changed.

Three checks share this (loom-mqfw): loom-state-restore on PostToolUse,
loom-state-restore-failed on PostToolUseFailure and loom-state-stop on Stop.

- The requirements record is held to its approved baseline
  (record_guard.py), whatever the tool.
- workflow.json gets the copy loom-state-guard saved before a Bash call. At
  Stop, every copy left by a call that never reported back gets swept.

Each check prints nothing and exits 0 when all is well. Otherwise it writes
one stderr line and exits 2, which the dispatcher turns into a block or a
context line for the agent."""
import json
import os
import sys

from guards import record_guard, snapshot

SNAPSHOT = "loom-state"
STATE = ("A call changed %s, one of Loom's own state files, so Loom put back the "
         "copy it saved before the call. Changing Loom's state is the owner's move.")


def lines_for(event, payload):
    key = os.environ.get("LOOM_REPO_KEY")
    out = []
    if event == "Stop":
        back = snapshot.sweep(snapshot.root(key, SNAPSHOT))
        out += record_guard.stop(payload, key)
    else:
        back = []
        if payload.get("tool_name") == "Bash":
            back = snapshot.restore(snapshot.folder(key, SNAPSHOT, payload))
        out += record_guard.post(payload, key)
    if back:
        out.append(STATE % ", ".join(back))
    return out


def main(event):
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        return 0
    if not isinstance(payload, dict):
        return 0
    out = lines_for(event, payload)
    if out:
        sys.stderr.write(" ".join(" ".join(x.split()) for x in out) + "\n")
        return 2
    return 0
