#!/usr/bin/env -S python3 -I
# check: edit-write-pwd-guard
# event: PreToolUse
# tools: Edit|Write|MultiEdit
# fail: open
# reason: A worker in an isolated worktree can write through an absolute or ../ path into the main checkout.
# added: 2026-12-09, ported from hooks/edit-write-pwd-guard.sh (loom-27ft.2)
"""Refuse an Edit, Write or MultiEdit whose target resolves outside the
linked worktree the session runs in.

Outside a linked worktree this does nothing. The cwd comes from the payload.
The target is resolved with realpath, which also handles a file that doesn't
exist yet."""
import os
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here,
# before any code that could raise.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common
except BaseException:
    sys.exit(0)


def body():
    payload = common.read_payload()
    if payload is None:
        return
    tool = payload.get("tool_name")
    if tool not in ("Edit", "Write", "MultiEdit"):
        return
    raw = common.tool_input(payload).get("file_path")
    if not isinstance(raw, str) or not raw:
        return
    cwd = common.effective_cwd(payload)
    root = common.linked_worktree_root(cwd)
    if not root:
        return
    target = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(cwd, raw))
    if (target + "/").startswith(root + "/"):
        return
    common.deny(
        "%s target %s is outside the worktree %s. Use a path under %s. "
        "Rules: the `loom:conventions` skill, dispatch path discipline."
        % (tool, target, root, root))


if __name__ == "__main__":
    sys.exit(common.run(body))
