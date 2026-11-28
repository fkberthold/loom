"""SessionStart status line and its issue sources (loom-4xuv)."""
import calendar
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import log  # noqa: E402
import report  # noqa: E402
import rules  # noqa: E402

MAX_ISSUES = 3


def _marker(state):
    return os.path.join(log.state_dir(state.repo_key), "last-session-start")


def _epoch(ts):
    try:
        return calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")) + \
            int(ts[20:23] or 0) / 1000.0
    except (TypeError, ValueError, IndexError):
        return 0.0


def touch_marker(state):
    path = _marker(state)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w"):
        pass
    now = time.time()
    os.utime(path, (now, now))


def _error_count(state):
    try:
        since = os.stat(_marker(state)).st_mtime
    except OSError:
        since = 0.0
    n = 0
    for rec in log.read(state.repo_key) or ():
        if rec.get("kind") == "error" and _epoch(rec.get("ts")) > since:
            n += 1
    return n


def _rules_drift(state):
    """An Adopted or Guest repo's rules file differs from the assembled one."""
    if state.name == "guest":
        base, cmd = state.main_root, "loom guest"
    elif state.name == "adopted":
        base, cmd = state.root, "loom adopt"
    else:
        return None
    try:
        with open(os.path.join(base, ".claude", "rules", "loom-process.md")) as f:
            have = f.read()
    except OSError:
        have = None
    if have == rules.assemble():
        return None
    return "Loom's rules file is out of date. Ask the owner to run %s." % cmd


EXPECTED_HOOKS = {
    "guest": ("pre-commit", "commit-msg", "pre-push"),
    "adopted": ("pre-commit",),
}


def _hooks_missing(state):
    """An expected git hook file is absent or isn't a Loom shim."""
    names = EXPECTED_HOOKS.get(state.name)
    if not names or not state.root:
        return None
    out = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks"],
        cwd=state.root, capture_output=True, text=True, timeout=5)
    if out.returncode != 0 or not out.stdout.strip():
        return None
    hooks_dir = out.stdout.strip()
    for name in names:
        try:
            with open(os.path.join(hooks_dir, name)) as f:
                if "loom-shim v1" in f.read():
                    continue
        except OSError:
            pass
        cmd = "loom guest" if state.name == "guest" else "loom adopt"
        return "Loom's git hooks aren't installed here. Ask the owner to run %s." % cmd
    return None


def issues(state):
    out = []
    try:
        drift = _rules_drift(state)
    except Exception:
        drift = None
    if drift:
        out.append(drift)
    try:
        missing = _hooks_missing(state)
    except Exception:
        missing = None
    if missing:
        out.append(missing)
    n = _error_count(state)
    if n:
        out.append("%d hook errors since the last session. Run loom-hook-report." % n)
    try:
        out.extend(report.nudges(list(log.read(state.repo_key) or ()), time.time()))
    except Exception:
        pass
    return out


def line(state, n_checks):
    parts = ["Loom: %s. Checks: %d." % (state.name, n_checks)]
    found = issues(state)
    parts.extend(found[:MAX_ISSUES])
    if len(found) > MAX_ISSUES:
        parts.append("Run loom status for more.")
    return " ".join(parts)
