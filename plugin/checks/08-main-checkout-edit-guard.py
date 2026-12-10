#!/usr/bin/env -S python3 -I
# check: main-checkout-edit-guard
# event: PreToolUse
# tools: Edit|Write|MultiEdit
# fail: open
# reason: Central can hand-edit a source or test file in the main checkout while a bead is in progress, when the work belongs in a worktree.
# added: 2026-12-09, ported from hooks/main-checkout-edit-guard.sh (loom-27ft.3)
"""Refuse an Edit, Write or MultiEdit on a source or test file in the main
checkout while a bead is in progress.

It runs only when LOOM_STATE is adopted, since it calls bd. A linked worktree
cwd passes (the edit-write-pwd-guard check owns that side). So do docs,
markdown and JSON targets, targets outside the main checkout or under a
worktree folder, and a repo with no bead in progress. The cwd comes from the
payload. The bead comes from .claude/workflow-state.json, else the first line
of `bd list --status=in_progress`."""
import json
import os
import re
import shutil
import subprocess
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here,
# before any code that could raise.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common, pathclass
except BaseException:
    sys.exit(0)

# The class admits _ and - inside the prefix (liza_base-6r49) and a dotted tail.
BEAD_ID = re.compile(r"[a-z][a-z0-9_-]*-[a-z0-9]+(\.[a-z0-9]+)*")


def _run(cmd, cwd):
    try:
        res = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout if res.returncode == 0 else None


def _project_root(cwd):
    """Nearest folder with .beads/ above cwd, else the git toplevel, else cwd."""
    d = os.path.realpath(cwd)
    while d != "/":
        if os.path.isdir(os.path.join(d, ".beads")):
            return d
        d = os.path.dirname(d)
    top = _run(["git", "rev-parse", "--show-toplevel"], cwd)
    return top.strip() if top and top.strip() else cwd


def _state_bead(cwd):
    try:
        with open(os.path.join(_project_root(cwd), ".claude", "workflow-state.json")) as f:
            bead = json.load(f).get("bead")
    except (OSError, ValueError, AttributeError):
        return ""
    return bead if isinstance(bead, str) and bead != "null" else ""


def body():
    if os.environ.get("LOOM_STATE") != "adopted":
        return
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
    if common.linked_worktree_root(cwd):
        return
    top = _run(["git", "rev-parse", "--show-toplevel"], cwd)
    if not top or not top.strip():
        return
    main = os.path.realpath(top.strip())
    if not pathclass.is_source_or_test(raw, cwd):
        return
    target = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(cwd, raw))
    if not (target + "/").startswith(main + "/"):
        return
    if "/.claude/worktrees/" in target or "/.worktrees/" in target:
        return
    if not shutil.which("bd"):
        return
    listing = _run(["bd", "list", "--status=in_progress"], cwd)
    first = listing.splitlines()[0] if listing and listing.strip() else ""
    if not first:
        return
    bead = _state_bead(cwd)
    if not bead:
        m = BEAD_ID.search(first)
        bead = m.group(0) if m else ""
    if not bead:
        return
    wt = "%s/.worktrees/%s" % (main, bead)
    common.deny(
        "%s on %s edits the main checkout while %s is in progress. Run "
        "`git worktree add %s -b frank/%s`, then edit there, or run /dispatch-middle %s."
        % (tool, target, bead, wt, bead, bead))


if __name__ == "__main__":
    sys.exit(common.run(body))
