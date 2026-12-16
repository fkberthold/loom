#!/usr/bin/env -S python3 -I -S
# check: event-log
# event: PreToolUse PostToolUse PostToolUseFailure UserPromptSubmit SessionStart Stop SubagentStop PreCompact
# tools: .*
# fail: open
# reason: A spike that logs every hook event in order, to learn whether process facts can come from one log (loom-41om).
# added: 2026-12-13, loom-41om event-log spike
# priority: 1
# listen: yes
"""Append one JSON line per hook event to ~/.loom/events/<repo>.jsonl.

It listens only. It never blocks, never prints and exits 0 on every path.
The spine imports it and calls handle(payload) in-process, since a process of
its own costs about 18 ms and the budget is 10. Run as a file, it does the
same from stdin.
<repo> is a hash of the git common dir, so a repo's worktrees share one log.
Each line carries a seq taken under flock, so lines from parallel hooks get a
strict order even when their wall times tie. The lock is never waited on for
more than LOCK_WAIT_S. When it can't be had, the event is dropped and one line
is appended to <repo>.dropped, so drops are counted and a stuck holder can't
hang a hook.

A prompt's text is never logged (owner decision, 2026-12-14). Nor is the
text typed after /compact, so a PreCompact line names only its trigger. A
UserPromptSubmit line has the prompt's length and record_reply, which is
"accept" or "reject" when the prompt is exactly the owner's reply to a pending
record change, else null. Bash commands and file paths are logged whole.

LOOM_EVENT_LOG=0 turns it off. LOOM_EVENT_LOG_MAX_BYTES sets the size at which
the log rotates (default 20 MB). It rotates to <repo>.jsonl.N, one more than
the highest archive there, so it never overwrites one. Check 03 prunes the
archives at session start. LOOM_EVENT_LOG_DIR moves
the log folder, for tests. Every file it makes is mode 0600."""
import os
import re
import sys

MAX_BYTES = 20_000_000
TARGET_CAP = 80
LOCK_WAIT_S = 0.2
LOCK_POLL_S = 0.005
# Tool inputs that name what a call acts on, in the order tried. The first
# two are logged whole; the rest are cut to TARGET_CAP.
WHOLE_KEYS = ("file_path", "notebook_path")
TARGET_KEYS = WHOLE_KEYS + ("path", "pattern", "url", "skill",
                            "subagent_type", "description")
# A copy of plugin/guards/record_guard.py VERB, so the log needn't import the
# guard. lib/tests/spine/test_event_log.py holds the two to the same answers.
VERB = re.compile(r"(accept|reject) record change\.?", re.I)


def record_reply(text):
    """ "accept" or "reject" when text is exactly the record reply, else None."""
    m = VERB.fullmatch(" ".join(text.split())) if isinstance(text, str) else None
    return m.group(1).lower() if m else None


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def common_dir(cwd):
    """The git common dir for cwd, or None outside a repo. Reads files only."""
    cur = os.path.realpath(cwd)
    while True:
        dot = os.path.join(cur, ".git")
        if os.path.isdir(dot):
            return os.path.realpath(dot)
        if os.path.isfile(dot):
            text = _read(dot) or ""
            if not text.startswith("gitdir:"):
                return None
            gitdir = os.path.realpath(
                os.path.join(cur, text[len("gitdir:"):].strip()))
            cd = _read(os.path.join(gitdir, "commondir"))
            return (os.path.realpath(os.path.join(gitdir, cd.strip()))
                    if cd else gitdir)
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def target(payload, event):
    """What the event acts on. Never the text of a prompt."""
    whole = False
    if event == "UserPromptSubmit":
        return None
    if event == "SessionStart":
        t = payload.get("source")
    elif event == "SubagentStop":
        t = payload.get("agent_type")
    elif event == "PreCompact":
        # Only the trigger. custom_instructions is text the owner typed.
        t = payload.get("trigger")
    else:
        ti = payload.get("tool_input")
        ti = ti if isinstance(ti, dict) else {}
        t = ti.get("command") if payload.get("tool_name") == "Bash" else None
        whole = isinstance(t, str)
        if not whole:
            key = next((k for k in TARGET_KEYS
                        if isinstance(ti.get(k), str) and ti[k]), None)
            t = ti[key] if key else None
            whole = key in WHOLE_KEYS
    if not isinstance(t, str):
        return None
    t = t.strip()
    if not t:
        return None
    return t if whole else t[:TARGET_CAP]


def failed(resp):
    """True when a tool response reports failure as data, as MemPalace does."""
    import json
    if isinstance(resp, list):
        resp = " ".join(b.get("text", "") for b in resp
                        if isinstance(b, dict) and isinstance(b.get("text"), str))
    if isinstance(resp, str) and resp.lstrip().startswith("{"):
        try:
            resp = json.loads(resp)
        except ValueError:
            return False
    return isinstance(resp, dict) and (
        resp.get("success") is False
        or bool(resp.get("error") and resp.get("success") is not True))


def record(payload, now):
    event = payload.get("hook_event_name")
    rec = {"event": event if isinstance(event, str) else None,
           "time": now,
           "session_id": payload.get("session_id"),
           "agent_id": payload.get("agent_id"),
           "tool_use_id": payload.get("tool_use_id"),
           "tool": payload.get("tool_name") or None,
           "target": target(payload, event),
           "cwd": payload.get("cwd")}
    if event == "UserPromptSubmit":
        prompt = payload.get("prompt")
        rec["prompt_len"] = len(prompt) if isinstance(prompt, str) else None
        rec["record_reply"] = record_reply(prompt)
    if payload.get("agent_type"):
        rec["agent_type"] = payload["agent_type"]
    if event == "PostToolUseFailure" and payload.get("is_interrupt"):
        rec["interrupt"] = True
    if event == "PostToolUse" and failed(payload.get("tool_response")):
        rec["failed"] = True
    return rec


def log_dir():
    d = os.environ.get("LOOM_EVENT_LOG_DIR")
    if d:
        return d
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".loom", "events")


def max_bytes():
    try:
        return max(1, int(os.environ.get("LOOM_EVENT_LOG_MAX_BYTES", "")))
    except ValueError:
        return MAX_BYTES


def _lock(fd):
    """Take the lock within LOCK_WAIT_S, never longer. True when held."""
    import fcntl
    import time
    end = time.monotonic() + LOCK_WAIT_S
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= end:
                return False
            time.sleep(LOCK_POLL_S)


def _count_drop(base):
    """Append one line per dropped event. O_APPEND keeps it whole, lock-free."""
    fd = os.open(base + ".dropped", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, b"1\n")
    finally:
        os.close(fd)


def next_archive(base):
    """One more than the highest N of any <base>.jsonl.N, or 1."""
    d, name = os.path.split(base)
    pre = name + ".jsonl."
    nums = [int(n[len(pre):]) for n in os.listdir(d)
            if n.startswith(pre) and n[len(pre):].isdigit()]
    return max(nums, default=0) + 1


def append(rec, base):
    """Take the next seq under flock and append REC to BASE.jsonl."""
    import json
    os.makedirs(os.path.dirname(base), mode=0o700, exist_ok=True)
    fd = os.open(base + ".seq", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if not _lock(fd):
            _count_drop(base)
            return
        raw = os.pread(fd, 32, 0).strip()
        seq = (int(raw) if raw.isdigit() else 0) + 1
        rec = dict(rec, seq=seq)
        line = (json.dumps(rec, separators=(",", ":")) + "\n").encode()
        path = base + ".jsonl"
        # Rotate to the next free archive number, so no archive is ever
        # overwritten and no file grows past the cap (loom-REQ-69).
        try:
            if os.path.getsize(path) + len(line) > max_bytes():
                os.replace(path, "%s.%d" % (path, next_archive(base)))
        except OSError:
            pass
        out = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(out, line)
        finally:
            os.close(out)
        os.ftruncate(fd, 0)
        os.pwrite(fd, b"%d\n" % seq, 0)
    finally:
        os.close(fd)


def handle(payload):
    """Log one event. The spine calls this in-process for a listen check."""
    if os.environ.get("LOOM_EVENT_LOG", "1").strip() == "0":
        return
    if not isinstance(payload, dict):
        return
    # The harness always sends both. Without them this isn't a hook event,
    # and falling back to the process cwd once logged an all-null line into
    # the live log.
    event, cwd = payload.get("hook_event_name"), payload.get("cwd")
    if not (isinstance(event, str) and event and isinstance(cwd, str) and cwd):
        return
    import hashlib
    import time
    cdir = common_dir(cwd)
    if cdir is None:
        return
    t = time.time()
    now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + (
        ".%06dZ" % int((t % 1) * 1_000_000))
    key = hashlib.sha1(cdir.encode()).hexdigest()[:16]
    append(record(payload, now), os.path.join(log_dir(), key))


def main():
    if os.environ.get("LOOM_EVENT_LOG", "1").strip() == "0":
        return
    import json
    handle(json.loads(sys.stdin.buffer.read() or b"{}"))


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    os._exit(0)
