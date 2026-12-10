#!/usr/bin/env -S python3 -I
# check: intent-record-restore
# event: PostToolUse
# tools: Bash
# fail: closed
# reason: The requirements record changes only through Edit or Write, where the apply gate checks the owner's replies.
# added: 2026-12-09, loom-mqfw
"""Put the requirements record back when a Bash call changed it.

intent-apply-gate saves a copy of the record before each Bash call it lets
through. This check compares the record with that copy once the call has
run. When they differ, it writes the copy back and blocks with one stderr
line and exit 2. The dispatcher turns that into a PostToolUse block, which
the agent reads as the call's result. A git command that moved HEAD and left
the record as the new commit has it passes, since the commit was checked.

With no saved copy, as when the pre check denied or the owner granted an
exception, there's nothing to compare and the check allows."""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from guards import snapshot  # noqa: E402

SNAPSHOT = "intent-record"
RESTORED = ("This call changed .claude/requirements.yaml outside Edit or Write, so "
            "Loom put back the copy it saved before the call. Change the record with "
            "Edit or Write so the apply gate can check the owner's replies.")


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        return 0
    if not isinstance(payload, dict) or payload.get("tool_name") != "Bash":
        return 0
    where = snapshot.folder(os.environ.get("LOOM_REPO_KEY"), SNAPSHOT, payload)
    if snapshot.restore(where):
        sys.stderr.write(RESTORED + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
