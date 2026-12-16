"""Event-log retention by active days (loom-myg3, loom-REQ-69).

An active day is a UTC date on which the log holds any line. Idle weeks
don't count, so work set aside for months keeps its history. A line stays
when any of these hold:

- its date is among the newest KEEP_DAYS active days
- it doesn't parse, or carries no usable date
- its session also holds a line that names an open bead

An event line names a bead through its target. A watch line names one
through its bindings. A session that names an open bead in either log keeps
its lines in both.

The files are read without the lock, so a long read never makes a hook drop
an event. The swap then runs under the <base>.seq lock that the event log and
the watch log take for every write (F13). Under the lock, prune checks that
each file only grew since the read, and carries any new tail over whole. When
a file changed some other way, such as a rotation, the run is skipped. A
crash after the swap but before .1 is removed leaves lines twice, never lost.

Standard library only.
"""
import collections
import fcntl
import json
import os
import re
import time

from . import watch

KEEP_DAYS = 30
LOCK_POLL_S = 0.005
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")

PruneResult = collections.namedtuple("PruneResult", "kept dropped skipped")


def _date(x):
    t = x.get("time") if isinstance(x, dict) else None
    if isinstance(t, str) and _DATE.match(t[:10]):
        return t[:10]
    return None


def active_days(lines):
    """The distinct UTC dates in LINES, newest first."""
    return sorted({d for d in map(_date, lines) if d}, reverse=True)


def _lock(fd, wait):
    end = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= end:
                return False
            time.sleep(LOCK_POLL_S)


class _File:
    """One file as read: its whole lines and what it looked like then."""

    def __init__(self, path):
        self.path = path
        self.raw = []
        self.stat = None
        self.size = 0
        try:
            with open(path, "rb") as f:
                st = os.fstat(f.fileno())
                data = f.read()
        except FileNotFoundError:
            return
        self.stat = (st.st_dev, st.st_ino)
        # A line a writer hasn't finished is left for the tail.
        self.size = data.rfind(b"\n") + 1
        self.raw = data[:self.size].splitlines(keepends=True)

    def unchanged(self):
        """True when the file is gone as before, or only grew since the read."""
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            return self.stat is None
        return (self.stat == (st.st_dev, st.st_ino)
                and st.st_size >= self.size)

    def tail(self):
        if self.stat is None:
            return b""
        with open(self.path, "rb") as f:
            f.seek(self.size)
            return f.read()


def _parse(raw):
    try:
        x = json.loads(raw)
    except ValueError:
        return None
    return x if isinstance(x, dict) else None


def _names(ids):
    if not ids:
        return None
    alt = "|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True))
    return re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % alt)


def _event_names(x, rx):
    t = x.get("target")
    return isinstance(t, str) and bool(rx.search(t))


def _watch_names(x, rx):
    b = x.get("bindings")
    return bool(b) and bool(rx.search(json.dumps(b)))


def _keep(raw, x, days, open_sessions, names):
    if x is None:
        return True
    d = _date(x)
    if d is None or d in days:
        return True
    if names(x):
        return True
    sid = x.get("session_id")
    return isinstance(sid, str) and sid in open_sessions


def _write_temp(path, chunks):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        for c in chunks:
            os.write(fd, c)
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.close(fd)
    return tmp


def prune(base, open_ids, keep_days=KEEP_DAYS, lock_wait_s=2.0):
    """Drop lines older than the newest KEEP_DAYS active days, except open work.

    Folds <base>.jsonl.1 into <base>.jsonl and prunes the watch log the same
    way. Counts sum both logs. When the lock stays busy for LOCK_WAIT_S, or a
    file changed under the read, nothing changes and skipped is True."""
    rx = _names(set(open_ids or ()))
    ev_files = [_File(base + ".jsonl.1"), _File(base + ".jsonl")]
    w_file = _File(watch.path(base))
    ev = [(r, _parse(r)) for f in ev_files for r in f.raw]
    wl = [(r, _parse(r)) for r in w_file.raw]

    open_sessions = set()
    if rx is not None:
        for lines, test in ((ev, _event_names), (wl, _watch_names)):
            for _, x in lines:
                if x is not None and test(x, rx):
                    sid = x.get("session_id")
                    if isinstance(sid, str):
                        open_sessions.add(sid)

    def split(lines, test):
        days = set(active_days([x for _, x in lines])[:keep_days])
        names = (lambda x: test(x, rx)) if rx is not None else (lambda x: False)
        kept = [r for r, x in lines if _keep(r, x, days, open_sessions, names)]
        return kept, len(lines) - len(kept)

    ev_kept, ev_drop = split(ev, _event_names)
    w_kept, w_drop = split(wl, _watch_names)
    kept, dropped = len(ev_kept) + len(w_kept), ev_drop + w_drop
    fold = ev_files[0].stat is not None
    if not (ev_drop or fold or w_drop):
        return PruneResult(kept, 0, False)

    jobs = []   # (target path, kept lines, the read whose tail carries over)
    if ev_drop or fold:
        jobs.append((base + ".jsonl", ev_kept, ev_files[1]))
    if w_drop:
        jobs.append((w_file.path, w_kept, w_file))

    os.makedirs(os.path.dirname(base) or ".", mode=0o700, exist_ok=True)
    fd = os.open(base + ".seq", os.O_RDWR | os.O_CREAT, 0o600)
    temps = []
    try:
        if not _lock(fd, lock_wait_s):
            return PruneResult(0, 0, True)
        reads = (ev_files if fold else []) + [read for _, _, read in jobs]
        if not all(f.unchanged() for f in reads):
            return PruneResult(0, 0, True)
        for path, lines, read in jobs:
            temps.append((_write_temp(path, lines + [read.tail()]), path))
        for tmp, path in temps:
            os.replace(tmp, path)
        temps = []
        if fold:
            os.unlink(ev_files[0].path)
        return PruneResult(kept, dropped, False)
    finally:
        for tmp, _ in temps:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        os.close(fd)
