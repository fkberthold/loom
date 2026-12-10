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

INTENT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "intent")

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
        with open(os.path.join(base, ".claude", "rules", "loom-process.md"),
                  encoding="utf-8") as f:
            have = f.read()
    except OSError:
        have = None
    if have == rules.assemble():
        return None
    return "Loom's rules file is out of date. Ask the owner to run %s." % cmd


YQ_MISSING = ("This repo has a requirements record, and yq v4 (mikefarah) is missing. "
              "Install it from https://github.com/mikefarah/yq.")


def yq_ok():
    """A mikefarah v4 yq runs. Returns False otherwise.

    The intent module loads here, not at import, so a broken one can't take
    down the SessionStart line. A failed import counts as no yq."""
    try:
        if INTENT not in sys.path:
            sys.path.insert(0, INTENT)
        import record
        record._yq()
    except Exception:
        return False
    return True


def _yq_missing(state):
    if not state.root:
        return None
    if not os.path.exists(os.path.join(state.root, ".claude", "requirements.yaml")):
        return None
    return None if yq_ok() else YQ_MISSING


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
    try:
        noyq = _yq_missing(state)
    except Exception:
        noyq = None
    if noyq:
        out.append(noyq)
    n = _error_count(state)
    if n:
        out.append("%d hook %s since the last session. Run loom-hook-report."
                   % (n, "error" if n == 1 else "errors"))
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


if __name__ == "__main__":
    # Read-only queries for `loom status`. They never move the marker.
    try:
        import state as _state_mod
        _st = _state_mod.resolve(sys.argv[2] if len(sys.argv) > 2 else os.getcwd())
    except Exception:
        sys.exit(1)
    _cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if _cmd == "rules":
        print(_rules_drift(_st) or "")
    elif _cmd == "yq":
        print(_yq_missing(_st) or "")
    elif _cmd == "errors":
        print(_error_count(_st) if _st.repo_key else 0)
    elif _cmd == "last-session":
        _last = ""
        for _rec in log.read(_st.repo_key) if _st.repo_key else ():
            if _rec.get("kind") == "call" and _rec.get("event") == "SessionStart":
                _last = _rec.get("ts") or _last
        print(_last or "never")
    else:
        sys.exit(2)
