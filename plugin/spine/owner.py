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


def _content_text(e):
    msg = e.get("message")
    return _text(msg.get("content") if isinstance(msg, dict) else None)


def _owner_row(e):
    """(timestamp, text) when the owner typed or queued the entry, else None."""
    if e.get("type") != "user":
        return None
    origin = e.get("origin")
    if not isinstance(origin, dict) or origin.get("kind") != "human":
        return None
    if e.get("promptSource") not in TYPED_SOURCES:
        return None
    if any(e.get(k) for k in SKIP_KEYS):
        return None
    return parse_ts(e.get("timestamp")), _content_text(e)


def _assistant_row(e):
    """(raw timestamp, timestamp, text) for main-session assistant text, else None."""
    if e.get("type") != "assistant" or e.get("isSidechain"):
        return None
    raw = e.get("timestamp")
    return raw, parse_ts(raw), _content_text(e)


def owner_entries(transcript_path):
    """Yield (timestamp, text) for entries the owner typed or pasted.

    The timestamp is None when missing or unparseable.
    """
    for e in _read(transcript_path):
        row = _owner_row(e)
        if row is not None:
            yield row


_PASTED = re.compile(
    r'<pasted_content id="([^"]*)">.*?</pasted_content id="\1">', re.DOTALL)


def strip_pasted(text):
    """Replace each pasted span, matched by its id, with a NUL and return the result.

    NUL isn't whitespace to str.split() and isn't a word character, so typed
    words on either side of a paste never join into one match. A quote that
    ends right at the paste still matches."""
    return _PASTED.sub("\x00", text)


def session_path(current_path, session_id):
    """The transcript for session_id, in the same folder as current_path."""
    return os.path.join(os.path.dirname(current_path), session_id + ".jsonl")


def _norm(s):
    return " ".join(s.split()).casefold()


def _matcher(text):
    """The folded text and its word-bounded matcher, or None for empty text.

    Text holding a NUL gets None too, since NUL marks where a paste was."""
    if not isinstance(text, str):
        return None
    n = _norm(text)
    if not n or "\x00" in n:
        return None
    return n, re.compile(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])")


def _hit(m, folded):
    # The plain substring test is cheap and rules out almost every entry.
    return m[0] in folded and m[1].search(folded) is not None


def _local_date(ts):
    return ts.astimezone().strftime("%Y-%m-%d")


def _said(rows, quote, after, on_date, before=None):
    """Match quote in rows of (timestamp, local date, folded text)."""
    m = _matcher(quote)
    if m is None:
        return False
    bound = parse_ts(after) if after is not None else None
    if after is not None and bound is None:
        return False
    limit = parse_ts(before) if before is not None else None
    if before is not None and limit is None:
        return False
    for ts, day, folded in rows:
        if bound is not None and (ts is None or ts <= bound):
            continue
        if limit is not None and (ts is None or ts >= limit):
            continue
        if on_date is not None and day != on_date:
            continue
        if _hit(m, folded):
            return True
    return False


def _latest(rows, needle):
    """The raw timestamp of the newest row of (raw, timestamp, folded) showing needle."""
    m = _matcher(needle)
    if m is None:
        return None
    best, best_dt = None, None
    for raw, dt, folded in rows:
        if dt is None or not _hit(m, folded):
            continue
        if best_dt is None or dt >= best_dt:
            best, best_dt = raw, dt
    return best


def _owner_rows(transcript_path, typed_only=False):
    for ts, text in owner_entries(transcript_path):
        if typed_only:
            text = strip_pasted(text)
        yield ts, _local_date(ts) if ts is not None else None, _norm(text)


def owner_said(transcript_path, quote, after, on_date=None, before=None,
               typed_only=False):
    return _said(_owner_rows(transcript_path, typed_only), quote, after,
                 on_date, before)


def latest_showing(transcript_path, needle):
    """Return the timestamp string of the newest assistant text showing needle."""
    def rows():
        for e in _read(transcript_path):
            row = _assistant_row(e)
            if row is not None:
                yield row[0], row[1], _norm(row[2])
    return _latest(rows(), needle)


def format_ok(transcript_path):
    """True when user entries carry both origin and promptSource keys."""
    users = [e for e in _read(transcript_path) if e.get("type") == "user"]
    return (any("origin" in e for e in users)
            and any("promptSource" in e for e in users))


class Transcript:
    """A transcript read once, for checking many replies against it.

    It keeps the owner's entries and the main session's assistant text, both
    folded, under the same rules as owner_said and latest_showing.
    """

    def __init__(self, transcript_path):
        self.path = transcript_path
        self.owners = []
        self.owners_typed = []
        self.owner_raws = []
        self.assistants = []
        origin = source = False
        for e in _read(transcript_path):
            if e.get("type") == "user":
                origin = origin or "origin" in e
                source = source or "promptSource" in e
            row = _owner_row(e)
            if row is not None:
                ts, text = row
                day = _local_date(ts) if ts is not None else None
                self.owners.append((ts, day, _norm(text)))
                self.owners_typed.append((ts, day, _norm(strip_pasted(text))))
                self.owner_raws.append(e.get("timestamp"))
                continue
            row = _assistant_row(e)
            if row is not None and row[1] is not None:
                folded = _norm(row[2])
                if folded:
                    self.assistants.append((row[0], row[1], folded))
        self.format_ok = origin and source

    def owner_said(self, quote, after=None, on_date=None, before=None,
                   typed_only=False):
        rows = self.owners_typed if typed_only else self.owners
        return _said(rows, quote, after, on_date, before)

    def owner_said_when(self, quote, on_date=None, typed_only=False):
        """The raw timestamp of the earliest owner row matching quote, or None."""
        m = _matcher(quote)
        if m is None:
            return None
        rows = self.owners_typed if typed_only else self.owners
        best, best_dt = None, None
        for raw, (ts, day, folded) in zip(self.owner_raws, rows):
            if ts is None or (on_date is not None and day != on_date):
                continue
            if not _hit(m, folded):
                continue
            if best_dt is None or ts < best_dt:
                best, best_dt = raw, ts
        return best

    def latest_showing(self, needle):
        return _latest(self.assistants, needle)
