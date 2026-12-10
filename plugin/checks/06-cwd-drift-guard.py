#!/usr/bin/env -S python3 -I
# check: cwd-drift-guard
# event: PreToolUse
# tools: Bash
# match: command (^|[;&|\s])(git\s+(--?\S+\s+)*(merge|push)|bd\s+(--?\S+\s+)*(close|update|dolt\s+push))(\s|$)
# fail: open
# reason: Central's shell can drift into a worker's worktree, where merge, push and bd writes land in the wrong tree.
# added: 2026-12-09, ported from hooks/cwd-drift-guard.sh (loom-27ft.2)
"""Refuse central-context git and bd writes from inside a worker worktree.

The dispatcher already filtered on the header's match regex. The same regex
runs again here so a direct call behaves the same. Calls that carry a
non-empty, non-null agent_id or agent_type come from a subagent. A worker
is meant to run from its own worktree, so those pass. The cwd comes from the payload, which
is the directory before the command runs. A `cd <main> && git merge` still
reports the old cwd, so the fix has to be its own Bash call."""
import os
import re
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here,
# before any code that could raise.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common
except BaseException:
    sys.exit(0)

CENTRAL_OP = re.compile(
    r"(^|[;&|\s])(git\s+(--?\S+\s+)*(merge|push)"
    r"|bd\s+(--?\S+\s+)*(close|update|dolt\s+push))(\s|$)")


def body():
    payload = common.read_payload()
    if payload is None or payload.get("tool_name") != "Bash":
        return
    cmd = common.tool_input(payload).get("command")
    if not isinstance(cmd, str) or not CENTRAL_OP.search(cmd):
        return
    for key in ("agent_id", "agent_type"):
        if payload.get(key) not in (None, ""):
            return
    found = common.agent_worktree(common.effective_cwd(payload))
    if not found:
        return
    wt, main = found
    common.deny(
        "This shell sits in the worker worktree %s, so the command would hit "
        "the wrong tree. Run `cd %s` as its own Bash call, then retry." % (wt, main))


if __name__ == "__main__":
    sys.exit(common.run(body))
