"""Before and after copies of files a Bash call mustn't change (loom-mqfw).

Reading a Bash command to tell whether it writes a file loses to the next
spelling of the path. So a PreToolUse check saves each protected file, and a
PostToolUse or PostToolUseFailure check compares the file with the copy once
the call has run. A file the call changed gets its copy back. A call that
fires neither, like a cancelled one, leaves its folder behind, and the next
PreToolUse or Stop sweeps it.

One change isn't a write by the call: a git command that moved HEAD and left
the file as the new commit has it, when local main or origin/main held that
same file before the call. A call that writes the file and commits it, or
moves a ref, in one go fails that test.

Also the git helpers the record's baseline uses (record_guard.py).

Stdlib only, and nothing here reaches into hooks/, lib/ or scripts/.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time

# Copies older than this belong to calls that never ran, like one a later
# check denied, so the next save clears them out.
KEEP_SECONDS = 86400
SAFE = re.compile(r"[^A-Za-z0-9_.-]")
MANIFEST = "manifest.json"
MAINS = ("refs/heads/main", "refs/remotes/origin/main")


def call_key(payload):
    """A name for one tool call that its pre and post payloads share."""
    key = payload.get("tool_use_id")
    if not isinstance(key, str) or not key:
        key = "%s-%s" % (payload.get("session_id") or "nosession",
                         payload.get("agent_id") or "main")
    return SAFE.sub("_", key)[:200]


def root(repo_key, name):
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".loom", "state", repo_key or "_unknown", "snapshots", name)


def folder(repo_key, name, payload):
    """Where one check keeps its copies for one call, under ~/.loom/state."""
    return os.path.join(root(repo_key, name), call_key(payload))


def _sha(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _git(path, *args):
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        d = os.path.dirname(d)
    if not os.path.isdir(d):
        return None
    try:
        p = subprocess.run(["git", "-C", d] + list(args), capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 else None


def head(path):
    out = _git(path, "rev-parse", "-q", "--verify", "HEAD")
    return out.decode("ascii", "replace").strip() if out else None


def committed(path, rev="HEAD"):
    """The file as rev has it, or None when rev doesn't hold it."""
    out = _git(path, "rev-parse", "--show-toplevel")
    if not out:
        return None
    top = out.decode("utf-8", "replace").strip()
    rel = os.path.relpath(path, top)
    try:
        p = subprocess.run(["git", "-C", top, "show", "%s:%s" % (rev, rel)],
                           capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 else None


_CACHE = {}


def head_and_mains(path):
    """HEAD and the main tips, from one git call per folder, since this runs
    before every Bash call."""
    d = os.path.dirname(path)
    if d not in _CACHE:
        out = _git(path, "show-ref", "--head")
        h, mains = None, {}
        for line in (out or b"").decode("ascii", "replace").splitlines():
            sha, _, name = line.partition(" ")
            if name == "HEAD":
                h = sha
            elif name in MAINS:
                mains[name] = sha
        _CACHE[d] = (h, mains)
    return _CACHE[d]


def _prune(parent):
    try:
        names = os.listdir(parent)
    except OSError:
        return
    cutoff = time.time() - KEEP_SECONDS
    for n in names:
        p = os.path.join(parent, n)
        try:
            if os.path.getmtime(p) < cutoff:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def _write(path, data):
    tmp = "%s.loom-%d" % (path, os.getpid())
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def take(where, paths):
    """Save each path's bytes, or its absence, with HEAD and the main tips.

    Raises OSError when a copy can't be written."""
    _prune(os.path.dirname(where))
    os.makedirs(where, exist_ok=True)
    entries = []
    for i, p in enumerate(paths):
        data = _read(p)
        h, mains = head_and_mains(p)
        e = {"path": p, "sha": _sha(data), "head": h, "copy": None,
             "mains": sorted(set(mains.values()))}
        if data is not None:
            e["copy"] = os.path.join(where, "%d.copy" % i)
            _write(e["copy"], data)
        entries.append(e)
    _write(os.path.join(where, MANIFEST), json.dumps(entries).encode())


def _moved_to(e, data):
    """True when HEAD moved during the call, the file matches the new HEAD,
    and local main or origin/main held the same file before the call."""
    p = e["path"]
    now = head(p)
    if now is None or now == e.get("head") or committed(p) != data:
        return False
    return any(committed(p, rev) == data for rev in e.get("mains") or [])


def restore(where):
    """Put back each saved file the call changed. Returns the paths put back.

    The saved copies are gone afterwards, so a second look finds nothing."""
    try:
        with open(os.path.join(where, MANIFEST), "rb") as f:
            entries = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        shutil.rmtree(where, ignore_errors=True)
        return []
    back = []
    try:
        for e in entries:
            p = e["path"]
            # A checkout removed since the copy was taken, like a deleted
            # worktree, gets nothing written back into it.
            if not os.path.isdir(os.path.dirname(os.path.dirname(p))):
                continue
            data = _read(p)
            if _sha(data) == e["sha"] or _moved_to(e, data):
                continue
            if e["copy"] is None:
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
            else:
                with open(e["copy"], "rb") as f:
                    saved = f.read()
                os.makedirs(os.path.dirname(p), exist_ok=True)
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                _write(p, saved)
            back.append(p)
    finally:
        shutil.rmtree(where, ignore_errors=True)
    return back


def sweep(parent):
    """Restore from every folder left under parent, oldest first.

    A call that fired neither PostToolUse nor PostToolUseFailure, like a
    cancelled one, leaves its folder. A folder of a call still running is
    swept too. That's safe, since a legal call leaves the files unchanged
    and the restore then writes nothing."""
    try:
        names = os.listdir(parent)
    except OSError:
        return []
    found = []
    for n in names:
        p = os.path.join(parent, n)
        try:
            found.append((os.path.getmtime(p), p))
        except OSError:
            pass
    back = []
    for _, p in sorted(found):
        for f in restore(p):
            if f not in back:
                back.append(f)
    return back
