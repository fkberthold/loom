#!/usr/bin/env -S python3 -I
# check: event-retention
# event: SessionStart
# fail: open
# reason: The event log keeps 30 active days and all open work, so it stays small and set-aside work keeps its history (loom-REQ-69).
# added: 2026-12-16, loom-myg3 rules core step 1
# priority: 95
"""Prune the event log and the watch log at session start.

It asks bd for every bead and treats each one whose status isn't closed as
open work. bd gets BEADS_DIR as the dispatcher sets it, so a personal-mode
guest's database counts. Then it runs rulesys.retention.prune on the repo's
logs. Events about open work stay however old they are. A repo with no bd
workspace by any route has no open work to protect, so it prunes by active
days alone. When bd fails, times out or prints something other than a list,
nothing is pruned that run, and a note goes to the spine log. The event log
still rotates to numbered archives, so nothing is lost and no file grows
past its cap.

It prints nothing and exits 0 on every path. The repo is LOOM_REPO_ROOT, or
the payload's cwd when the dispatcher didn't set one. It never touches the
oblige refusal counts, since a session that wrote them may still be live."""
import json
import os
import subprocess
import sys

BD_TIMEOUT_S = 3
# Every bead, closed or not. A filter by status would miss pinned, hooked and
# custom statuses, and the work they hold would lose its history.
BD_ARGS = ["bd", "list", "--all", "--include-gates", "--json", "--limit", "0"]

# Every check fails open. A missing or broken plugin/ exits 0 here.
try:
    _PLUGIN = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..")
    for _p in (_PLUGIN, os.path.join(_PLUGIN, "spine")):
        if _p not in sys.path:
            sys.path.insert(0, _p)
    from guards import common
except BaseException:
    sys.exit(0)


def note(text):
    """One line in the spine log, when the dispatcher named the repo."""
    try:
        import log
        key = os.environ.get("LOOM_REPO_KEY")
        if key:
            log.append(key, {"kind": "note", "check": "event-retention",
                             "note": text})
    except Exception:
        pass


def open_ids(root, env):
    """The ids of every bead not yet closed, or None when bd can't say."""
    try:
        r = subprocess.run(BD_ARGS, cwd=root, capture_output=True, env=env,
                           timeout=BD_TIMEOUT_S, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    try:
        rows = json.loads(r.stdout)
    except ValueError:
        return None
    if not isinstance(rows, list):
        return None
    return {x["id"] for x in rows
            if isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"]
            and x.get("status") != "closed"}


def bd_env(root):
    """bd's environment for ROOT, and whether ROOT has a bd workspace.

    A personal-mode guest's database sits under ~/.loom/guests, so BEADS_DIR
    is set as the dispatcher sets it. A repo has no workspace only when every
    route is empty. That means no BEADS_DIR, a guest mode of none or host,
    and no .beads folder in or above the checkout or the main checkout. When
    unsure it counts as having one, and a failed bd call prunes nothing."""
    import state
    env = dict(os.environ)
    st = state.resolve(root)
    bdir = state.beads_dir(st)
    if bdir:
        env["BEADS_DIR"] = bdir
    if env.get("BEADS_DIR"):
        return env, True
    if st.name == "guest":
        mode = st.guest.get("bd_mode")
        if mode not in ("host", "none"):
            return env, True
        if mode == "none":
            return env, False
    for start in {root, st.root or root, st.main_root or root}:
        cur = os.path.realpath(start)
        while True:
            if os.path.isdir(os.path.join(cur, ".beads")):
                return env, True
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
    return env, False


def body():
    payload = common.read_payload() or {}
    root = os.environ.get("LOOM_REPO_ROOT") or common.effective_cwd(payload)
    from rulesys import facts, retention
    base = facts.event_log_base(root)
    if base is None:
        return
    env, has_bd = bd_env(root)
    if has_bd:
        ids = open_ids(root, env)
        if ids is None:
            note("bd unreadable, so nothing was pruned this run")
            return
    else:
        ids = set()
    r = retention.prune(base, ids)
    if r.skipped:
        note("nothing was pruned this run (%s)" % r.why)
    elif r.dropped:
        note("pruned %d lines and kept %d" % (r.dropped, r.kept))


if __name__ == "__main__":
    sys.exit(common.run(body))
