#!/usr/bin/env -S python3 -I
# check: loom-state-restore
# event: PostToolUse
# tools: Bash
# fail: closed
# reason: An agent can't rewrite the files Loom trusts, and a path the shell builds can hide from the command scan.
# added: 2026-12-09, loom-mqfw
"""Put workflow.json back when a Bash call changed it.

loom-state-guard saves a copy of the repo's .claude/workflow.json, and the
main checkout's, before each Bash call it lets through. This check compares
each with its copy once the call has run. When one differs, it writes the
copy back and blocks with one stderr line and exit 2, which the dispatcher
turns into a PostToolUse block. A git command that moved HEAD and left the
file as the new commit has it passes. With no saved copy it allows."""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from guards import snapshot  # noqa: E402

SNAPSHOT = "loom-state"
RESTORED = ("This call changed %s, one of Loom's own state files, so Loom put back "
            "the copy it saved before the call. Changing Loom's state is the owner's move.")


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        return 0
    if not isinstance(payload, dict) or payload.get("tool_name") != "Bash":
        return 0
    where = snapshot.folder(os.environ.get("LOOM_REPO_KEY"), SNAPSHOT, payload)
    back = snapshot.restore(where)
    if back:
        sys.stderr.write(RESTORED % ", ".join(back) + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
