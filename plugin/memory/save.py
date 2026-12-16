"""Find a task's memory save, or its decline, in session transcripts.

Reads transcript files only. Never touches the network.
"""
import glob
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from typing import Iterator, List, Optional, Tuple

WRITE_TOOLS = ("mempalace_add_drawer", "mempalace_kg_add",
               "mempalace_kg_supersede")
DECLINE = "Memory: nothing to save"

SPLIT = re.compile(r"\|\||&&|;|\||\n")
DECLINE_RE = re.compile(re.escape(DECLINE) + r"(?!\w)")
FENCE = re.compile(r"(`{3,}|~{3,})")


class Expired(Exception):
    """The caller's deadline passed while a transcript was being read."""


def is_decline(text: str) -> bool:
    """True when text, ignoring leading whitespace, starts with the decline."""
    return DECLINE_RE.match(text.lstrip()) is not None


def _parse(ts) -> Optional[datetime]:
    if not isinstance(ts, str):
        return None
    s = ts.strip()
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _entries(path: str, assistant_only: bool = False, line_ok=None,
             deadline: Optional[float] = None
             ) -> Iterator[Tuple[datetime, str, dict]]:
    """Yield (time, raw timestamp, entry) for entries with a usable timestamp.

    With assistant_only, skip lines without the text "assistant" before
    parsing them. Only assistant entries carry claims, saves and declines,
    and the skip is about 4 times faster on a big transcript. A line that
    line_ok(line) accepts is parsed anyway. A deadline is a time.monotonic()
    value. Reading past it raises Expired."""
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return
    with f:
        for line in f:
            if deadline is not None and time.monotonic() > deadline:
                raise Expired()
            if (assistant_only and '"assistant"' not in line
                    and not (line_ok and line_ok(line))):
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            dt = _parse(e.get("timestamp"))
            if dt is None:
                continue
            yield dt, e["timestamp"], e


def _blocks(entry: dict) -> list:
    msg = entry.get("message")
    if not isinstance(msg, dict):
        return []
    content = msg.get("content")
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict)]


def _simple_commands(command: str) -> list:
    """Split a command into simple commands, as the checks' parser does."""
    try:
        sys.path.insert(0, os.path.join(
            os.path.dirname(os.path.realpath(__file__)), "..", "spine"))
        import shellwords
        return [w for w, _t in shellwords.commands(
            shellwords.marked_tokens(command))]
    except Exception:
        return [[w.strip("'\"") for w in part.split()]
                for part in SPLIT.split(command)]


def _claims(command, bead_id: str) -> bool:
    if not isinstance(command, str):
        return False
    for words in _simple_commands(command):
        while words and "=" in words[0] and not words[0].startswith("-"):
            words = words[1:]
        if not words or words[0] != "bd":
            continue
        rest = words[1:]
        if "update" in rest and bead_id in rest and "--claim" in rest:
            return True
    return False


def _is_write_tool(name) -> bool:
    if not isinstance(name, str):
        return False
    return any(name == t or name.endswith("__" + t) for t in WRITE_TOOLS)


def _first_timestamp(path: str, deadline: Optional[float] = None
                     ) -> Optional[str]:
    for _dt, raw, _e in _entries(path, deadline=deadline):
        return raw
    return None


def task_start(transcript_path: str, bead_id: str,
               deadline: Optional[float] = None) -> Optional[str]:
    best = None
    for dt, raw, e in _entries(transcript_path, assistant_only=True,
                               deadline=deadline):
        if e.get("type") != "assistant":
            continue
        for b in _blocks(e):
            if (b.get("type") == "tool_use" and b.get("name") == "Bash"
                    and isinstance(b.get("input"), dict)
                    and _claims(b["input"].get("command"), bead_id)):
                if best is None or dt >= best[0]:
                    best = (dt, raw)
    if best:
        return best[1]
    return _first_timestamp(transcript_path, deadline)


def transcripts(transcript_path: str) -> List[str]:
    base = os.path.dirname(transcript_path)
    session_id = os.path.basename(transcript_path)
    if session_id.endswith(".jsonl"):
        session_id = session_id[:-len(".jsonl")]
    subs = sorted(glob.glob(os.path.join(
        glob.escape(base), glob.escape(session_id), "subagents", "*.jsonl")))
    return [transcript_path] + subs


def _failed(block: dict) -> bool:
    """True when a tool_result reports that its call failed."""
    if block.get("is_error") is True:
        return True
    content = block.get("content")
    if isinstance(content, list):
        texts = [b.get("text") for b in content
                 if isinstance(b, dict) and isinstance(b.get("text"), str)]
        content = " ".join(texts)
    if not isinstance(content, str) or not content.lstrip().startswith("{"):
        return False
    try:
        body = json.loads(content)
    except ValueError:
        return False
    return isinstance(body, dict) and (
        body.get("success") is False
        or (body.get("error") and body.get("success") is not True))


def saved_since(paths: List[str], since: Optional[str],
                deadline: Optional[float] = None) -> bool:
    """True when a write tool ran since the task started and didn't fail.

    A write whose result isn't in the transcript yet, or can't be read, counts
    as saved, so a result Loom can't read never blocks a close."""
    cutoff = _parse(since)
    for path in paths:
        pending = {}  # tool_use id -> None, for writes whose result is unseen
        unnamed = False  # a write with no id, so no result can name it

        def wants(line):
            return '"tool_result"' in line and any(i in line for i in pending)

        for dt, _raw, e in _entries(path, assistant_only=True, line_ok=wants,
                                    deadline=deadline):
            if e.get("type") == "user":
                for b in _blocks(e):
                    tid = b.get("tool_use_id")
                    if b.get("type") == "tool_result" and tid in pending:
                        if not _failed(b):
                            return True
                        del pending[tid]
                continue
            if e.get("type") != "assistant":
                continue
            if cutoff is not None and dt < cutoff:
                continue
            for b in _blocks(e):
                if b.get("type") == "tool_use" and _is_write_tool(b.get("name")):
                    tid = b.get("id")
                    if isinstance(tid, str) and tid:
                        pending[tid] = None
                    else:
                        unnamed = True
        if unnamed or pending:
            return True
    return False


def _declines(text: str) -> bool:
    """True when a line of text is the decline, outside any code fence.

    A line indented 4 columns or by a tab is a code block, so it doesn't count."""
    fence = None
    for line in text.splitlines():
        m = FENCE.match(line.lstrip(" "))
        if m and len(line) - len(line.lstrip(" ")) <= 3:
            if fence is None:
                fence = m.group(1)[0]
            elif m.group(1)[0] == fence:
                fence = None
            continue
        if fence is not None:
            continue
        if line.startswith("\t") or len(line) - len(line.lstrip(" ")) >= 4:
            continue
        if is_decline(line):
            return True
    return False


def declined_since(transcript_path: str, since: Optional[str],
                   deadline: Optional[float] = None) -> bool:
    cutoff = _parse(since)
    for dt, _raw, e in _entries(transcript_path, assistant_only=True,
                                deadline=deadline):
        if e.get("type") != "assistant" or e.get("isSidechain") is not False:
            continue
        if cutoff is not None and dt < cutoff:
            continue
        for b in _blocks(e):
            t = b.get("text")
            if b.get("type") != "text" or not isinstance(t, str):
                continue
            if _declines(t):
                return True
    return False


def decline_times(transcript_path: str,
                  deadline: Optional[float] = None) -> List[str]:
    """The raw timestamps of assistant entries that type the decline.

    It reads what declined_since reads: main-thread assistant text, outside
    code fences. An entry counts once, however many blocks decline. A
    deadline is a time.monotonic() value. Reading past it raises Expired."""
    times = []
    for _dt, raw, e in _entries(transcript_path, assistant_only=True,
                                deadline=deadline):
        if e.get("type") != "assistant" or e.get("isSidechain") is not False:
            continue
        for b in _blocks(e):
            t = b.get("text")
            if b.get("type") == "text" and isinstance(t, str) and _declines(t):
                times.append(raw)
                break
    return times
