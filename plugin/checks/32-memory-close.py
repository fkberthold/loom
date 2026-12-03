#!/usr/bin/env -S python3 -I
# check: memory-close
# event: PreToolUse
# tools: Bash
# match: command \bbd\s+close\b
# fail: open
# reason: Closing a bead asks for its save, and memory down blocks the close.
# added: 2026-12-03, MemPalace in Loom
"""Ask for a bead's memory save before it closes.

A close passes when the transcript shows a memory write or a one-line decline
since the bead was claimed, or when its own --reason is the decline. Memory down blocks the close after Loom tries its
stock recovery. Memory not set up, or no LOOM_TRANSCRIPT, lets it through.
Any unexpected exception exits 0 with nothing more printed. The logic lives
in plugin/memory/."""
import json
import os
import re
import sys
import time

START = time.monotonic()
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "spine"))

# The spine kills a check at 10 s, so this check stops itself at 9 s.
# LOOM_MEMORY_BUDGET_S overrides it. It exists only for tests.
CHECK_BUDGET_S = 9.0
# A save or decline sent in the same message as the close reaches the
# transcript about a second after this check starts. So before denying,
# look again every RETRY_S for up to WINDOW_S.
RETRY_S = 0.25
WINDOW_S = 2.0
BEAD_ID = re.compile(r"^[A-Za-z0-9_]+-[A-Za-z0-9.]+$")
DENY = ("Save what bead {id} taught before closing it: decisions and why, "
        "what went wrong and what fixed it, standing preferences, where "
        "things live. Use mempalace_add_drawer or mempalace_kg_add (load "
        "them with ToolSearch select:mcp__mempalace__mempalace_add_drawer,"
        "mcp__mempalace__mempalace_kg_add). If nothing is worth keeping, "
        "close it with --reason \"Memory: nothing to save, <why>\".")


def budget():
    try:
        return float(os.environ["LOOM_MEMORY_BUDGET_S"])
    except (KeyError, ValueError):
        return CHECK_BUDGET_S


def proc_dir():
    # LOOM_MEMORY_PROC points status() and recover() at a fake /proc.
    # It exists only for tests, like LOOM_MEMORY_BUDGET_S.
    return os.environ.get("LOOM_MEMORY_PROC") or "/proc"


def simple_commands(command):
    try:
        import shellwords
        return [w for w, _t in shellwords.commands(
            shellwords.marked_tokens(command))]
    except Exception:
        return [[w.strip("'\"") for w in part.split()]
                for part in re.split(r"[;&|()\n`]", command)]


def closed_ids(command):
    """Return (ids, declined). declined holds the ids of every close whose
    --reason starts with the decline line."""
    from memory import save
    ids = []
    declined = set()
    for words in simple_commands(command):
        while words and "=" in words[0] and not words[0].startswith("-"):
            words = words[1:]
        if not words or words[0] != "bd":
            continue
        rest = words[1:]
        if "close" not in rest:
            continue
        skip = False
        reason = None
        these = []
        for w in rest[rest.index("close") + 1:]:
            if skip:
                skip = False
                reason = w
            elif w in ("--reason", "-r"):
                skip = True
            elif w.startswith("--reason="):
                reason = w[len("--reason="):]
            elif BEAD_ID.match(w) and w not in these:
                these.append(w)
        for w in these:
            if w not in ids:
                ids.append(w)
            if reason is not None and reason.lstrip().startswith(save.DECLINE):
                declined.add(w)
    return ids, declined


def main():
    payload = json.loads(sys.stdin.read() or "{}")
    ti = payload.get("tool_input") if isinstance(payload, dict) else None
    command = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(command, str):
        return
    ids, declined = closed_ids(command)
    if not ids:
        return
    from memory import hub, recovery, save
    end = START + budget()
    st = hub.status(proc=proc_dir())
    if st.state == "not_set_up":
        return
    if st.state == "down":
        was = st.detail
        st, restarted = recovery.recover(proc=proc_dir())
        if st.state != "ok":
            sys.stderr.write(recovery.down_line(st) + "\n")
            sys.exit(2)
        if restarted:
            print(f"MemPalace was down ({was}). Loom restarted "
                  "mempalace-hub.service and it's back.")
    elif st.state != "ok":
        return
    ids = [i for i in ids if i not in declined]
    if not ids:
        return
    t = os.environ.get("LOOM_TRANSCRIPT")
    if not t or not os.path.isfile(t):
        return
    starts = {}
    window_end = None
    while True:
        paths = save.transcripts(t)
        missing = None
        for bead_id in ids:
            if time.monotonic() >= end:
                return
            if bead_id not in starts:
                starts[bead_id] = save.task_start(t, bead_id)
            since = starts[bead_id]
            if (save.saved_since(paths, since)
                    or save.declined_since(t, since)):
                continue
            missing = bead_id
            break
        if missing is None:
            return
        now = time.monotonic()
        if window_end is None:
            window_end = now + WINDOW_S
        if now >= end:
            return
        if now >= window_end:
            sys.stderr.write(DENY.format(id=missing) + "\n")
            sys.exit(2)
        time.sleep(min(RETRY_S, end - now, window_end - now))


try:
    main()
except Exception:
    pass
sys.exit(0)
