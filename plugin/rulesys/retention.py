"""Event-log retention by active days (loom-myg3, loom-REQ-69).

An active day is a UTC date on which the log holds any line. Idle weeks
don't count, so work set aside for months keeps its history. A line stays
when any of these hold:

- its date is among the newest KEEP_DAYS active days
- it doesn't parse, or carries no usable date
- its session also holds a line that names an open bead

A line names a bead through its target or its bindings, as a whole word. A
session that names an open bead in any file keeps its lines in every file.

The event log is the live <base>.jsonl plus archives <base>.jsonl.N, where a
higher N is newer. A run reads the live file, the watch log and at most two
archives, so it takes bounded time however much history piled up:

- Each archive's days and sessions sit in a cached index, <base>.index.json.
  A run builds at most one missing index. Until every archive has one, it
  prunes nothing, since it can't yet tell which sessions hold open work.
- A run prunes at most one archive, the oldest with anything to drop, in
  place. An archive left empty is removed.

Files are read without the lock, so a long read never makes a hook drop an
event. The kept lines go to a temp file first. Then, under the <base>.seq
lock that the event log and the watch log take for every write (F13), prune
checks that each file it touches is as read, or only grew, carries any new
tail over and swaps the files in. When a file changed some other way, the run
is skipped.

Standard library only.
"""
import collections
import fcntl
import json
import os
import re
import time

from . import facts, watch

KEEP_DAYS = 30
LOCK_POLL_S = 0.005
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
# A word with at least one hyphen and an optional .N child suffix. A bead id
# like loom-myg3 or loom-myg3.9 is one. A word glued to it by - or _ is not.
_TOKEN = re.compile(r"(?<![\w-])[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)+(?:\.[0-9]+)*")

PruneResult = collections.namedtuple("PruneResult", "kept dropped skipped why",
                                     defaults=("",))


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


def _key(st):
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


class _File:
    """One file as read: its whole lines and what it looked like then."""

    def __init__(self, path):
        self.path = path
        self.raw = []
        self.lines = None
        self.key = None
        self.size = 0
        try:
            with open(path, "rb") as f:
                st = os.fstat(f.fileno())
                data = f.read()
        except FileNotFoundError:
            return
        self.key = _key(st)
        # A line a writer hasn't finished is left for the tail.
        self.size = data.rfind(b"\n") + 1
        self.raw = data[:self.size].splitlines(keepends=True)

    def parsed(self):
        if self.lines is None:
            self.lines = [(r, _parse(r)) for r in self.raw]
        return self.lines

    def same(self):
        """True when the file is exactly as read, or gone as before."""
        try:
            return _key(os.stat(self.path)) == self.key
        except FileNotFoundError:
            return self.key is None

    def grew(self):
        """True when the file is as read, or only grew since."""
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            return self.key is None
        return (self.key is not None and self.key[:2] == [st.st_dev, st.st_ino]
                and st.st_size >= self.size)

    def tail(self):
        if self.key is None:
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


def _group(x):
    sid = x.get("session_id")
    return sid if isinstance(sid, str) else ""


def _tokens(x):
    out = set()
    t = x.get("target")
    if isinstance(t, str):
        out.update(_TOKEN.findall(t))
    b = x.get("bindings")
    if b:
        out.update(_TOKEN.findall(json.dumps(b)))
    return out


def names_open(tokens, open_ids):
    """True when a token is an open id, or a child id like <open>.N of one."""
    for t in tokens:
        while True:
            if t in open_ids:
                return True
            i = t.rfind(".")
            if i < 0 or not t[i + 1:].isdigit():
                break
            t = t[:i]
    return False


def index(lines):
    """Days and per-session days and tokens of the dated lines in LINES."""
    days, groups = set(), {}
    for _, x in lines:
        d = _date(x)
        if d is None:
            continue
        days.add(d)
        g = groups.setdefault(_group(x), {"days": set(), "tokens": set()})
        g["days"].add(d)
        g["tokens"] |= _tokens(x)
    return {"days": sorted(days),
            "groups": {k: {"days": sorted(v["days"]),
                           "tokens": sorted(v["tokens"])}
                       for k, v in groups.items()}}


def _open_groups(idx, open_ids):
    return {k for k, g in idx["groups"].items()
            if names_open(g["tokens"], open_ids)}


def _droppable(idx, days, open_groups):
    return any(k not in open_groups and any(d not in days for d in g["days"])
               for k, g in idx["groups"].items())


def _keep(x, days, open_groups):
    if x is None:
        return True
    d = _date(x)
    return d is None or d in days or _group(x) in open_groups


def _cache_path(base):
    return base + ".index.json"


def _load_cache(base):
    try:
        with open(_cache_path(base), encoding="utf-8") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(base, cache):
    try:
        tmp = _write_temp(_cache_path(base), [json.dumps(
            cache, separators=(",", ":")).encode()], sync=False)
        os.replace(tmp, _cache_path(base))
    except OSError:
        pass


def _write_temp(path, chunks, sync=True):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        for c in chunks:
            os.write(fd, c)
        if sync:
            os.fsync(fd)
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.close(fd)
    return tmp


def _append_sync(tmp, data):
    fd = os.open(tmp, os.O_WRONLY | os.O_APPEND)
    try:
        if data:
            os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def _sweep_temps(base, max_age_s=86400):
    """Remove temp files a crashed run left beside BASE over a day ago."""
    d, name = os.path.split(base)
    cutoff = time.time() - max_age_s
    try:
        for e in os.scandir(d or "."):
            if (e.name.startswith(name + ".") and e.name.endswith(".tmp")
                    and e.is_file(follow_symlinks=False)
                    and e.stat(follow_symlinks=False).st_mtime < cutoff):
                os.unlink(e.path)
    except OSError:
        pass


def prune(base, open_ids, keep_days=KEEP_DAYS, lock_wait_s=2.0):
    """Drop lines older than the newest KEEP_DAYS active days, except open work.

    Prunes the live event log, the watch log and at most one archive. Counts
    sum the files it rewrote. When the lock stays busy for LOCK_WAIT_S, a file
    changed under the read, or an archive still lacks its index, nothing
    changes and skipped is True."""
    open_ids = set(open_ids or ())
    _sweep_temps(base)
    cache = _load_cache(base)
    old = cache.get("files") if isinstance(cache.get("files"), dict) else {}
    files, built, missing = {}, False, False
    arch = facts.archives(base)
    for path in arch:
        name = os.path.basename(path)
        ent = old.get(name)
        try:
            k = _key(os.stat(path))
        except OSError:
            missing = True
            continue
        if isinstance(ent, dict) and ent.get("key") == k:
            files[name] = ent
        elif not built:
            f = _File(path)
            built = True
            if f.key is None:
                missing = True
                continue
            files[name] = dict(index(f.parsed()), key=f.key)
        else:
            missing = True
    if files != old or built:
        _save_cache(base, {"files": files})
    if missing:
        return PruneResult(0, 0, True, "indexing")

    live = _File(base + ".jsonl")
    wf = _File(watch.path(base))
    live_idx = index(live.parsed())
    w_idx = index(wf.parsed())

    open_groups = set()
    for idx in list(files.values()) + [live_idx, w_idx]:
        open_groups |= _open_groups(idx, open_ids)
    ev_days = set()
    for idx in list(files.values()) + [live_idx]:
        ev_days.update(idx["days"])
    ev_keep = set(sorted(ev_days, reverse=True)[:keep_days])
    w_keep = set(w_idx["days"][::-1][:keep_days])

    target = next((p for p in arch if _droppable(
        files[os.path.basename(p)], ev_keep, open_groups)), None)

    # (read, kept lines, live) for each file to rewrite.
    jobs = []
    kept = dropped = 0
    for f, idx, keep, is_live in (
            (_File(target) if target else None, None, ev_keep, False),
            (live, live_idx, ev_keep, True), (wf, w_idx, w_keep, True)):
        if f is None or f.key is None:
            continue
        if idx is not None and not _droppable(idx, keep, open_groups):
            continue
        if idx is None and f.key != files[os.path.basename(f.path)]["key"]:
            return PruneResult(0, 0, True, "changed")
        lines = f.parsed()
        k = [(r, x) for r, x in lines if _keep(x, keep, open_groups)]
        if len(k) == len(lines):
            continue
        kept += len(k)
        dropped += len(lines) - len(k)
        jobs.append((f, k, is_live))
    if not jobs:
        return PruneResult(len(live.raw) + len(wf.raw), 0, False)

    temps = []
    os.makedirs(os.path.dirname(base) or ".", mode=0o700, exist_ok=True)
    fd = os.open(base + ".seq", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        for f, k, is_live in jobs:
            if k or is_live:
                temps.append((f, _write_temp(f.path, [r for r, _ in k])))
            else:
                temps.append((f, None))
        if not _lock(fd, lock_wait_s):
            return PruneResult(0, 0, True, "busy")
        if not all(f.grew() if is_live else f.same() for f, _, is_live in jobs):
            return PruneResult(0, 0, True, "changed")
        for (f, tmp), (_, _, is_live) in zip(temps, jobs):
            if is_live:
                _append_sync(tmp, f.tail())
        for f, tmp in temps:
            if tmp is None:
                os.unlink(f.path)
            else:
                os.replace(tmp, f.path)
        new_keys = {f.path: (_key(os.stat(f.path)) if tmp else None)
                    for f, tmp in temps}
        temps = []
    finally:
        for _, tmp in temps:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        os.close(fd)
    for f, k, is_live in jobs:
        if not is_live:
            name = os.path.basename(f.path)
            if new_keys[f.path]:
                files[name] = dict(index(k), key=new_keys[f.path])
            else:
                files.pop(name, None)
            _save_cache(base, {"files": files})
    return PruneResult(kept, dropped, False)
