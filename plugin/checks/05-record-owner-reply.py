#!/usr/bin/env -S python3 -I
# check: record-owner-reply
# event: UserPromptSubmit
# fail: open
# reason: Only the owner's typed words settle a requirements record change that came by another route.
# added: 2026-12-10, loom-mqfw
"""Settle a pending requirements record change from the owner's prompt.

The harness writes the UserPromptSubmit payload from what the owner typed,
so an agent can't put words there. "accept record change" takes the record
as it is. "reject record change" puts back the approved copy. The logic
lives in plugin/guards/record_guard.py. This check never blocks the prompt.
It prints one context line when it acted, so the agent knows."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        if not isinstance(payload, dict):
            return 0
        from guards import record_guard
        line = record_guard.owner_reply(payload, os.environ.get("LOOM_REPO_KEY"))
    except Exception:
        return 0
    if line:
        sys.stdout.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
