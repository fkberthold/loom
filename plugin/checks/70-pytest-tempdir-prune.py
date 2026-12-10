#!/usr/bin/env -S python3 -I
# check: pytest-tempdir-prune
# event: SessionStart
# fail: open
# reason: Pytest leaves a tmp/pytest-of-* folder per run, and they pile up in the repo.
# added: 2026-12-09, replaces hooks/pytest-tempdir-prune.sh (loom-ltnw)
# priority: 70
"""Delete stale pytest temp folders in the repo at session start.

It removes <repo>/tmp/pytest-of-* folders whose mtime is more than 24 hours
old. It looks only at the top level of tmp/, never follows a symlink and
prints nothing. The repo is LOOM_REPO_ROOT, or the payload's cwd when the
dispatcher didn't set one. Any failure leaves things as they are.
LOOM_PYTEST_TEMPDIR_PRUNE_SKIP=1 (the literal 1) opts out, as it did for the
hook.

It's a check of its own rather than a step in memory-session, since pruning
has nothing to do with memory."""
import os
import shutil
import sys
import time

# Every check fails open. A missing or broken plugin/guards exits 0 here.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common
except BaseException:
    sys.exit(0)

MAX_AGE_S = 24 * 3600


def body():
    if os.environ.get("LOOM_PYTEST_TEMPDIR_PRUNE_SKIP") == "1":
        return
    payload = common.read_payload()
    if payload is None:
        return
    root = os.environ.get("LOOM_REPO_ROOT") or common.effective_cwd(payload)
    tmp = os.path.join(root, "tmp")
    if not os.path.isdir(tmp) or os.path.islink(tmp):
        return
    cutoff = time.time() - MAX_AGE_S
    for entry in os.scandir(tmp):
        if not entry.name.startswith("pytest-of-"):
            continue
        try:
            if not entry.is_dir(follow_symlinks=False):
                continue
            if entry.stat(follow_symlinks=False).st_mtime >= cutoff:
                continue
        except OSError:
            continue
        shutil.rmtree(entry.path, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(common.run(body))
