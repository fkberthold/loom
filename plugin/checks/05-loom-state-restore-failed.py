#!/usr/bin/env -S python3 -I
# check: loom-state-restore-failed
# event: PostToolUseFailure
# tools: .*
# fail: closed
# reason: A call that fails can still have changed the requirements record or Loom's own state files.
# added: 2026-12-10, loom-mqfw
"""loom-state-restore for a call that failed. PostToolUse doesn't fire then.
The logic lives in plugin/guards/after.py."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))

from guards import after  # noqa: E402

if __name__ == "__main__":
    sys.exit(after.main("PostToolUseFailure"))
