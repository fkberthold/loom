#!/usr/bin/env -S python3 -I
# check: git-push-bd-sync
# event: PreToolUse
# tools: Bash
# match: command (?m)(^|[;&|])\s*git\s+push(\s|$)
# fail: open
# reason: A push with uncommitted .beads/ changes leaves the git remote and the Dolt remote out of step.
# added: 2026-12-09, ported from hooks/git-push-bd-sync.sh (loom-27ft.2)
"""Remind the agent to commit .beads/ before a git push.

This adds plain-text context and never denies. It runs only in an adopted
repo and only when bd is on PATH. A chain that commits before it pushes, a
--dry-run push and a push into a folder with no .beads/ stay quiet. The push
target is the last `cd` in the command, else the payload's cwd."""
import os
import re
import shutil
import subprocess
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here,
# before any code that could raise.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common
except BaseException:
    sys.exit(0)

PUSH = re.compile(r"(?m)(^|[;&|])\s*git\s+push(\s|$)")
COMMIT_THEN_PUSH = re.compile(r"(^|[;&|])\s*git\s+commit\b.*(&&|;)\s*.*git\s+push\b")
CD = re.compile(r"(?m)(?:^|[;&|])\s*cd\s+([^\s;&|]+)")
CD_THEN_PUSH = re.compile(r"(?m)(?:^|[;&|])\s*cd\s+[^\s;&|]+\s*(&&|;)\s*git\s+push")

MESSAGE = (
    "[git-push-bd-sync check] About to push, but .beads/ has uncommitted "
    "modifications. If beads state changed this session (claims, closes, deps), "
    "commit them BEFORE pushing so git remote and Dolt remote stay aligned. Run: "
    "git add .beads/issues.jsonl .beads/interactions.jsonl && git commit -m '...' "
    "&& bd dolt push")


def body():
    if os.environ.get("LOOM_STATE") != "adopted":
        return
    if not shutil.which("bd"):
        return
    payload = common.read_payload()
    if payload is None or payload.get("tool_name") != "Bash":
        return
    cmd = common.tool_input(payload).get("command")
    if not isinstance(cmd, str) or not PUSH.search(cmd):
        return
    if "--dry-run" in cmd:
        return
    if COMMIT_THEN_PUSH.search(cmd.replace("\n", ";")):
        return
    cwd = common.effective_cwd(payload)
    target = cwd
    if CD_THEN_PUSH.search(cmd):
        found = CD.findall(cmd)
        if found:
            d = found[-1]
            target = d if d.startswith("/") else os.path.join(cwd, d)
    if not os.path.isdir(os.path.join(target, ".beads")):
        return
    res = subprocess.run(["git", "status", "--porcelain", ".beads/"], cwd=target,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         timeout=5)
    if res.stdout.strip():
        sys.stdout.write(MESSAGE + "\n")


if __name__ == "__main__":
    sys.exit(common.run(body))
