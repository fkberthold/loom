#!/usr/bin/env -S python3 -I
# check: context-budget
# event: PreToolUse
# tools: Bash
# fail: open
# reason: Quality drops as context grows, so the session hears when it passes 400K and 700K tokens.
# added: 2026-12-09, ported from hooks/context-budget-sensor.sh (loom-ltnw)
"""Nudge the session to wrap up as its context grows.

The size is the last assistant row's usage in the transcript: input tokens
plus cache reads plus cache writes. At 400K and again at 700K the check
prints one plain-text line, once per tier per session. It never blocks.

A marker under ~/.loom/state/<repo key>/context-budget/ records the tiers a
session has heard. Reaching 700K first marks 400K too, so a later dip after
a compaction stays quiet. It reads only the transcript's tail, since a long
session's transcript runs to tens of MB."""
import hashlib
import json
import os
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common
except BaseException:
    sys.exit(0)

TIERS = ((700_000, "700k"), (400_000, "400k"))
WINDOWS = (256 * 1024, 4 * 1024 * 1024, 32 * 1024 * 1024)

MESSAGES = {
    "400k": ("Context is at about {k}K tokens, past 400K. Quality drops as it "
             "grows. Plan a wrap-up soon: log open work as beads, save what "
             "matters to memory, then compact or start a fresh session."),
    "700k": ("Context is at about {k}K tokens, past 700K. Wrap up now: log "
             "open work as beads, save what matters to memory, then compact "
             "or start a fresh session."),
}


def _usage_total(line):
    try:
        rec = json.loads(line)
    except ValueError:
        return None
    if not isinstance(rec, dict) or rec.get("type") != "assistant":
        return None
    msg = rec.get("message")
    usage = msg.get("usage") if isinstance(msg, dict) else None
    if not isinstance(usage, dict):
        return None
    total = 0
    for key in ("input_tokens", "cache_read_input_tokens",
                "cache_creation_input_tokens"):
        v = usage.get(key)
        if isinstance(v, int) and not isinstance(v, bool):
            total += v
    return total


def last_usage(path):
    """Token total of the last assistant usage row, or None."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            for window in WINDOWS:
                start = max(0, size - window)
                f.seek(start)
                lines = f.read().decode("utf-8", "replace").split("\n")
                if start > 0:
                    lines = lines[1:]
                for line in reversed(lines):
                    if '"usage"' not in line:
                        continue
                    total = _usage_total(line)
                    if total is not None:
                        return total
                if start == 0:
                    return None
    except OSError:
        return None
    return None


def _marker_dir():
    home = os.environ.get("HOME") or os.path.expanduser("~")
    key = os.environ.get("LOOM_REPO_KEY") or "_unknown"
    return os.path.join(home, ".loom", "state", key, "context-budget")


def _session_tag(payload, transcript):
    sid = payload.get("session_id")
    seed = sid if isinstance(sid, str) and sid else transcript
    return hashlib.sha256(seed.encode("utf-8", "replace")).hexdigest()[:24]


def body():
    payload = common.read_payload()
    if payload is None:
        return
    transcript = payload.get("transcript_path")
    if not isinstance(transcript, str) or not transcript:
        transcript = os.environ.get("LOOM_TRANSCRIPT") or ""
    if not transcript or not os.path.isfile(transcript):
        return
    total = last_usage(transcript)
    if total is None:
        return
    tier = next((name for limit, name in TIERS if total >= limit), None)
    if tier is None:
        return
    marker = os.path.join(_marker_dir(),_session_tag(payload, transcript))
    try:
        with open(marker) as f:
            heard = set(f.read().split())
    except OSError:
        heard = set()
    if tier in heard:
        return
    heard.add(tier)
    if tier == "700k":
        heard.add("400k")
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w") as f:
            f.write(" ".join(sorted(heard)) + "\n")
    except OSError:
        # Without a marker the nudge would repeat on every Bash call.
        return
    print(MESSAGES[tier].format(k=total // 1000))


if __name__ == "__main__":
    sys.exit(common.run(body))
