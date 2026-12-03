"""Find a task's memory save, or its decline, in session transcripts.

Reads transcript files only. Never touches the network.
"""
import glob
import json
import os
import re
import sys
from datetime import datetime, timezone
from typing import Iterator, List, Optional, Tuple

WRITE_TOOLS = ("mempalace_add_drawer", "mempalace_kg_add",
               "mempalace_kg_supersede")
DECLINE = "Memory: nothing to save"

SPLIT = re.compile(r"\|\||&&|;|\||\n")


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


def _entries(path: str, assistant_only: bool = False
             ) -> Iterator[Tuple[datetime, str, dict]]:
    """Yield (time, raw timestamp, entry) for entries with a usable timestamp.

    With assistant_only, skip lines without the text "assistant" before
    parsing them. Only assistant entries carry claims, saves and declines,
    and the skip is about 4 times faster on a big transcript."""
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return
    with f:
        for line in f:
            if assistant_only and '"assistant"' not in line:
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


def _first_timestamp(path: str) -> Optional[str]:
    for _dt, raw, _e in _entries(path):
        return raw
    return None


def task_start(transcript_path: str, bead_id: str) -> Optional[str]:
    best = None
    for dt, raw, e in _entries(transcript_path, assistant_only=True):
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
    return _first_timestamp(transcript_path)


def transcripts(transcript_path: str) -> List[str]:
    base = os.path.dirname(transcript_path)
    session_id = os.path.basename(transcript_path)
    if session_id.endswith(".jsonl"):
        session_id = session_id[:-len(".jsonl")]
    subs = sorted(glob.glob(os.path.join(
        glob.escape(base), glob.escape(session_id), "subagents", "*.jsonl")))
    return [transcript_path] + subs


def saved_since(paths: List[str], since: Optional[str]) -> bool:
    cutoff = _parse(since)
    for path in paths:
        for dt, _raw, e in _entries(path, assistant_only=True):
            if e.get("type") != "assistant":
                continue
            if cutoff is not None and dt < cutoff:
                continue
            for b in _blocks(e):
                if b.get("type") == "tool_use" and _is_write_tool(b.get("name")):
                    return True
    return False


def declined_since(transcript_path: str, since: Optional[str]) -> bool:
    cutoff = _parse(since)
    for dt, _raw, e in _entries(transcript_path, assistant_only=True):
        if e.get("type") != "assistant" or e.get("isSidechain") is not False:
            continue
        if cutoff is not None and dt < cutoff:
            continue
        for b in _blocks(e):
            t = b.get("text")
            if b.get("type") != "text" or not isinstance(t, str):
                continue
            if any(line.lstrip().startswith(DECLINE) for line in t.splitlines()):
                return True
    return False
