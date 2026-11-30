"""Owner verification: did the owner type this text in the live transcript?

Only entries with origin.kind == "human" count. Tool results, hook output,
reminders and notifications never do, even when they sit in user entries.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

TYPED_SOURCES = ("typed", "queued")
SKIP_KEYS = ("isMeta", "isCompactSummary", "isSidechain", "toolUseResult")


def main_transcript(transcript_path, session_id):
    """Map a subagent transcript path to its main session transcript."""
    if not isinstance(transcript_path, str) or not isinstance(session_id, str):
        return transcript_path if isinstance(transcript_path, str) else ""
    if not session_id:
        return transcript_path
    parent, name = os.path.split(transcript_path)
    mid, sub = os.path.split(parent)
    if sub != "subagents" or not name.endswith(".jsonl"):
        return transcript_path
    top, sid = os.path.split(mid)
    if sid != session_id:
        return transcript_path
    return os.path.join(top, session_id + ".jsonl")


def parse_ts(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _read(transcript_path):
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except (OSError, TypeError):
        return


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [b.get("text") for b in content
                 if isinstance(b, dict) and b.get("type") == "text"
                 and isinstance(b.get("text"), str)]
        return " ".join(parts)
    return ""


def owner_entries(transcript_path):
    """Yield (timestamp, text) for entries the owner typed or pasted.

    The timestamp is None when missing or unparseable.
    """
    for e in _read(transcript_path):
        if e.get("type") != "user":
            continue
        origin = e.get("origin")
        if not isinstance(origin, dict) or origin.get("kind") != "human":
            continue
        if e.get("promptSource") not in TYPED_SOURCES:
            continue
        if any(e.get(k) for k in SKIP_KEYS):
            continue
        msg = e.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        yield parse_ts(e.get("timestamp")), _text(content)


def _norm(s):
    return " ".join(s.split()).casefold()


def _pattern(text):
    """Compile the word-bounded, folded matcher, or None for empty text."""
    if not isinstance(text, str):
        return None
    n = _norm(text)
    if not n:
        return None
    return re.compile(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])")


def _local_date(ts):
    return ts.astimezone().strftime("%Y-%m-%d")


def owner_said(transcript_path, quote, after, on_date=None):
    pat = _pattern(quote)
    if pat is None:
        return False
    bound = parse_ts(after) if after is not None else None
    if after is not None and bound is None:
        return False
    for ts, text in owner_entries(transcript_path):
        if bound is not None and (ts is None or ts <= bound):
            continue
        if on_date is not None and (ts is None or _local_date(ts) != on_date):
            continue
        if pat.search(_norm(text)):
            return True
    return False


def latest_showing(transcript_path, needle):
    """Return the timestamp string of the newest assistant text showing needle."""
    pat = _pattern(needle)
    if pat is None:
        return None
    best, best_dt = None, None
    for e in _read(transcript_path):
        if e.get("type") != "assistant" or e.get("isSidechain"):
            continue
        msg = e.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not pat.search(_norm(_text(content))):
            continue
        raw = e.get("timestamp")
        dt = parse_ts(raw)
        if dt is None:
            continue
        if best_dt is None or dt >= best_dt:
            best, best_dt = raw, dt
    return best


def format_ok(transcript_path):
    """True when user entries carry both origin and promptSource keys."""
    users = [e for e in _read(transcript_path) if e.get("type") == "user"]
    return (any("origin" in e for e in users)
            and any("promptSource" in e for e in users))
