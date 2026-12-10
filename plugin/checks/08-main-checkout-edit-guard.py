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
worktree folder and a repo with no bead in progress. The cwd comes from the
payload. The bead list comes from `bd list --status=in_progress --json
--limit 0`. A non-zero bd exit still counts when stdout parses. A bd that takes
longer than 4 seconds, or prints something that isn't a JSON list, allows the
call. The named bead is the one in .claude/workflow-state.json when it's in that
list, else the first bead in the list."""
import json
import os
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

BD_TIMEOUT = 4
GIT_TIMEOUT = 1  # two git calls, yq at 3 s and bd at 4 s stay under the spine's 10 s kill


def _run(cmd, cwd, timeout=BD_TIMEOUT):
    """Stdout of cmd, or None when it can't run. The exit code is ignored."""
    try:
        res = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout


def _in_progress(cwd):
    """Ids of the beads in progress, in bd's order. [] when none or unreadable."""
    out = _run(["bd", "list", "--status=in_progress", "--json", "--limit", "0"], cwd)
    try:
        items = json.loads(out) if out else []
    except ValueError:
        return []
    if not isinstance(items, list):
        return []
    return [i["id"] for i in items
            if isinstance(i, dict) and isinstance(i.get("id"), str) and i["id"]]


def _project_root(cwd):
    """Nearest folder with .beads/ above cwd, else the git toplevel, else cwd."""
    d = os.path.realpath(cwd)
    while d != "/":
        if os.path.isdir(os.path.join(d, ".beads")):
            return d
        d = os.path.dirname(d)
    top = _run(["git", "rev-parse", "--show-toplevel"], cwd, GIT_TIMEOUT)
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
    top = _run(["git", "rev-parse", "--show-toplevel"], cwd, GIT_TIMEOUT)
    if not top or not top.strip():
        return
    main = os.path.realpath(top.strip())
    target = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(cwd, raw))
    if not (target + "/").startswith(main + "/"):
        return
    # Classify the path inside the repo, so folders above it (a repo under
    # docs/ or tests/) can't change the class.
    if not pathclass.is_source_or_test(os.path.relpath(target, main), cwd):
        return
    if "/.claude/worktrees/" in target or "/.worktrees/" in target:
        return
    if not shutil.which("bd"):
        return
    beads = _in_progress(cwd)
    if not beads:
        return
    bead = _state_bead(cwd)
    if bead not in beads:
        bead = beads[0]
    wt = "%s/.worktrees/%s" % (main, bead)
    common.deny(
        "%s on %s edits the main checkout while %s is in progress. Run "
        "`git worktree add %s -b frank/%s`, then edit there, or run /dispatch-middle %s. "
        "Rules: the `loom:conventions` skill, dispatch path discipline."
        % (tool, target, bead, wt, bead, bead))


if __name__ == "__main__":
    sys.exit(common.run(body))
