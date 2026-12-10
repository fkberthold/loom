#!/usr/bin/env -S python3 -I
# check: loom-state-restore
# event: PostToolUse
# tools: .*
# fail: closed
# reason: The requirements record and Loom's own state files change only by approved means, and a path the shell builds can hide from a command scan.
# added: 2026-12-09, loom-mqfw
"""After a tool call, put back the requirements record when it no longer
matches its approved baseline, and workflow.json when a Bash call changed
it. The logic lives in plugin/guards/after.py."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))

from guards import after  # noqa: E402

if __name__ == "__main__":
    sys.exit(after.main("PostToolUse"))
