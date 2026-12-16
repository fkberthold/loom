"""The watch log: what each rule decided, beside the check it replaces (loom-myg3).

A rule in watch mode never blocks. The engine writes its decision here, one
JSON line per evaluated record, then one compare line per old check that a
forbid record replaces. Lines carry the session id and no other payload field,
so no command text reaches the log.

The file sits beside the event log as <base>.watch.jsonl, mode 0600. A write
takes the event log's <base>.seq lock, since retention rewrites the file
under that lock (F13). When the lock can't be had in LOCK_WAIT_S, the line is
dropped.

Run as a file: watch.py stats <repo-cwd> prints one line per rule.

Standard library only.
"""
import fcntl
import json
import os
import sys
import time

LOCK_WAIT_S = 0.2
LOCK_POLL_S = 0.005


def path(base):
    """The watch log beside the event log BASE."""
    return base + ".watch.jsonl"


def now():
    """A UTC time in the event log's format."""
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + (
        ".%06dZ" % int((t % 1) * 1_000_000))


def _lock(fd):
    end = time.monotonic() + LOCK_WAIT_S
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= end:
                return False
            time.sleep(LOCK_POLL_S)


def write_many(base, lines):
    """Append LINES under one hold of the seq lock. Returns False on a drop."""
    if not lines:
        return True
    os.makedirs(os.path.dirname(base) or ".", mode=0o700, exist_ok=True)
    data = b"".join((json.dumps(x, separators=(",", ":"), default=str)
                     + "\n").encode() for x in lines)
    fd = os.open(base + ".seq", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if not _lock(fd):
            return False
        out = os.open(path(base), os.O_WRONLY | os.O_APPEND | os.O_CREAT,
                      0o600)
        try:
            os.write(out, data)
        finally:
            os.close(out)
        return True
    finally:
        os.close(fd)


def write(base, line):
    """Append one LINE. It's dropped when the seq lock stays busy."""
    write_many(base, [line])


def read(base):
    """Every line of the watch log, skipping any that don't parse."""
    out = []
    try:
        f = open(path(base), encoding="utf-8", errors="replace")
    except OSError:
        return out
    with f:
        for raw in f:
            try:
                x = json.loads(raw)
            except ValueError:
                continue
            if isinstance(x, dict):
                out.append(x)
    return out


def stats(base):
    """Rule id to its counts of firings, disagreements and unknowns.

    A disagreement is a compare line with agree false. It counts against
    every rule that replaced that check in that call."""
    out = {}

    def row(rid):
        return out.setdefault(rid, {"firings": 0, "disagreements": 0,
                                    "unknown": 0})
    for x in read(base):
        if x.get("kind") == "rule" and isinstance(x.get("rule"), str):
            r = row(x["rule"])
            if x.get("fired") is True:
                r["firings"] += 1
            elif x.get("fired") is None:
                r["unknown"] += 1
        elif x.get("kind") == "compare" and x.get("agree") is False:
            for rid in x.get("rules") or []:
                if isinstance(rid, str):
                    row(rid)["disagreements"] += 1
    return out


def main(argv):
    if len(argv) != 3 or argv[1] != "stats":
        sys.stderr.write("usage: watch.py stats <repo-cwd>\n")
        return 2
    plugin = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    if plugin not in sys.path:
        sys.path.insert(0, plugin)
    from rulesys import facts
    base = facts.event_log_base(argv[2])
    if base is None:
        sys.stderr.write("%s isn't in a git repo.\n" % argv[2])
        return 1
    for rid, r in sorted(stats(base).items()):
        print("%s firings=%d disagreements=%d unknown=%d"
              % (rid, r["firings"], r["disagreements"], r["unknown"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
