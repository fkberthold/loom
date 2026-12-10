"""Before and after copies of files a Bash call mustn't change (loom-mqfw).

Reading a Bash command to tell whether it writes a file loses to the next
spelling of the path. So a PreToolUse check saves each protected file, and a
PostToolUse check compares the file with the copy once the call has run. A
file the call changed gets its copy back.

One change isn't a write by the call: a git command that moved HEAD and left
the file as the new commit has it, like a branch switch, a merge or a pull.
That counts only when some commit outside the call already held that file,
meaning a ref tip from before the call or a remote-tracking ref after it. A
call that writes the file and commits it in one go fails that test.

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


def call_key(payload):
    """A name for one tool call that its pre and post payloads share."""
    key = payload.get("tool_use_id")
    if not isinstance(key, str) or not key:
        key = "%s-%s" % (payload.get("session_id") or "nosession",
                         payload.get("agent_id") or "main")
    return SAFE.sub("_", key)[:200]


def folder(repo_key, name, payload):
    """Where one check keeps its copies for one call, under ~/.loom/state."""
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".loom", "state", repo_key or "_unknown",
                        "snapshots", name, call_key(payload))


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
    return _git(path, "show", rev + ":./" + os.path.basename(path))


# A repo can have thousands of refs. Past this many, the rest go unread,
# which only makes a HEAD move likelier to count as a write.
MAX_TIPS = 200


def tips(path, *patterns):
    """The commits the refs under patterns point at."""
    out = _git(path, "for-each-ref", "--format=%(objectname)", *patterns)
    if not out:
        return []
    return out.decode("ascii", "replace").split()[:MAX_TIPS]


def _head_and_tips(path):
    """HEAD and every ref tip, from one git call, since this runs before
    every Bash call."""
    out = _git(path, "show-ref", "--head")
    if not out:
        return None, []
    h, revs = None, []
    for line in out.decode("ascii", "replace").splitlines():
        sha, _, name = line.partition(" ")
        if name == "HEAD":
            h = sha
        elif sha not in revs and len(revs) < MAX_TIPS:
            revs.append(sha)
    return h, revs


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
    """Save each path's bytes, or its absence, and git's HEAD beside it.

    Raises OSError when a copy can't be written."""
    _prune(os.path.dirname(where))
    os.makedirs(where, exist_ok=True)
    entries, refs = [], {}
    for i, p in enumerate(paths):
        data = _read(p)
        d = os.path.dirname(p)
        if d not in refs:
            refs[d] = _head_and_tips(p)
        h, revs = refs[d]
        e = {"path": p, "sha": _sha(data), "head": h, "copy": None, "tips": revs}
        if data is not None:
            e["copy"] = os.path.join(where, "%d.copy" % i)
            _write(e["copy"], data)
        entries.append(e)
    _write(os.path.join(where, MANIFEST), json.dumps(entries).encode())


def _moved_to(e, data):
    """True when HEAD moved during the call, the file matches the new HEAD, and
    a commit from outside the call holds the same file."""
    p = e["path"]
    now = head(p)
    if now is None or now == e.get("head") or committed(p) != data:
        return False
    seen = set()
    for rev in (e.get("tips") or []) + tips(p, "refs/remotes"):
        if rev in seen:
            continue
        seen.add(rev)
        if committed(p, rev) == data:
            return True
    return False


def restore(where):
    """Put back each saved file the call changed. Returns the paths put back.

    The saved copies are gone afterwards, so a second look finds nothing."""
    try:
        with open(os.path.join(where, MANIFEST), "rb") as f:
            entries = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        return []
    back = []
    try:
        for e in entries:
            p = e["path"]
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
