#!/usr/bin/env -S python3 -I
# check: loom-state-stop
# event: Stop
# fail: closed
# reason: A cancelled call or a background writer can change the requirements record or Loom's own state files with no tool event after it.
# added: 2026-12-10, loom-mqfw
"""At the end of a turn, hold the requirements record to its approved
baseline and sweep the workflow.json copies of calls that never reported
back. The logic lives in plugin/guards/after.py."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))

from guards import after  # noqa: E402

if __name__ == "__main__":
    sys.exit(after.main("Stop"))
