#!/usr/bin/env -S python3 -I
# check: claim-provenance
# event: SessionStart
# fail: open
# reason: A session learns when an earlier reply cited a command that no tool call in the transcript ran.
# added: 2026-12-09, loom-fr2i
# priority: 35
"""Nudge about unsourced command citations in central's earlier replies.

It runs at session start. On resume, compact and clear the payload names the
main transcript, and scripts/loom-claim-provenance --central reads central's
final replies in it. Each cited command with no matching tool call becomes one
"Provenance:" line of session context. It never blocks and prints nothing when
the transcript is missing, the script is absent or every citation checks out.
The script lives in the loom repo, so a plugin install without it stays silent."""
import os
import subprocess
import sys

try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common
except BaseException:
    sys.exit(0)

MAX_LINES = 5
TIMEOUT_S = 10


def script_path():
    here = os.path.dirname(os.path.realpath(__file__))
    for root in (os.environ.get("CLAUDE_PLUGIN_ROOT"), os.path.join(here, "..")):
        if root:
            p = os.path.realpath(os.path.join(root, "..", "scripts", "loom-claim-provenance"))
            if os.access(p, os.X_OK):
                return p
    return None


def body():
    payload = common.read_payload() or {}
    transcript = payload.get("transcript_path")
    if not isinstance(transcript, str) or not os.path.isfile(transcript):
        return
    script = script_path()
    if not script:
        return
    r = subprocess.run([script, "--central", transcript], capture_output=True,
                       text=True, timeout=TIMEOUT_S)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("Provenance:")]
    if not lines:
        return
    extra = len(lines) - MAX_LINES
    out = lines[:MAX_LINES]
    if extra > 0:
        out.append("Provenance: %d more not shown." % extra)
    print("\n".join(out))


if __name__ == "__main__":
    sys.exit(common.run(body))
