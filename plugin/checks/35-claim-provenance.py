#!/usr/bin/env -S python3 -I
# check: claim-provenance
# event: SessionStart
# fail: open
# reason: A session learns when an earlier reply cited a command that no tool call in the transcript ran.
# added: 2026-12-09, loom-fr2i
# priority: 35
"""Nudge about unsourced command citations in central's earlier replies.

It runs at session start. On resume, compact and clear the payload names the
main transcript, and plugin/guards/provenance.py reads central's final replies
in it. Each cited command with no matching tool call becomes one "Provenance:"
line of session context, up to five. It never blocks and prints nothing when
the transcript is missing or every citation checks out. It uses only the
standard library and nothing outside plugin/. scripts/loom-claim-provenance
--central does the same reading by hand, and a test keeps the two in step."""
import os
import sys

try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common, provenance
except BaseException:
    sys.exit(0)

MAX_LINES = 5


def body():
    payload = common.read_payload() or {}
    transcript = payload.get("transcript_path")
    if not isinstance(transcript, str) or not os.path.isfile(transcript):
        return
    lines = provenance.nudge_lines(transcript)
    if not lines:
        return
    out = lines[:MAX_LINES]
    if len(lines) > MAX_LINES:
        out.append("Provenance: %d more not shown." % (len(lines) - MAX_LINES))
    print("\n".join(out))


if __name__ == "__main__":
    sys.exit(common.run(body))
