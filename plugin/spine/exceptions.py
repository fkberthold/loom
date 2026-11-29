"""One-call exceptions to a Loom check, granted by the owner's typed words.

The agent records a request. The owner grants it by typing `loom allow
<check>`. The dispatcher then lets one exact retry through, once.
"""
import argparse
import fcntl
import hashlib
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import log  # noqa: E402
import owner  # noqa: E402
import registry  # noqa: E402

LOCK_WAIT = 2.0


class NoDeny(Exception):
    pass


def _path(repo_key):
    return os.path.join(log.state_dir(repo_key), "exceptions.jsonl")


def _lock_path(repo_key):
    return os.path.join(log.state_dir(repo_key), "exceptions.lock")


def target_sha(target):
    return hashlib.sha256(str(target).encode("utf-8", "surrogatepass")).hexdigest()


def _denies(repo_key, check):
    return [r for r in log.read(repo_key)
            if r.get("kind") == "check" and r.get("outcome") == "deny"
            and r.get("check") == check]


def add(repo_key, check, target, session=None, sha=None):
    rec = {"kind": "request", "id": uuid.uuid4().hex[:12], "check": check,
           "target": target, "target_sha": sha or target_sha(target),
           "session": session}
    log.append(repo_key, rec, path=_path(repo_key))
    return rec


def add_from_last_deny(repo_key, check):
    denies = _denies(repo_key, check)
    if not denies:
        raise NoDeny(check)
    last = denies[-1]
    return add(repo_key, check, last.get("target"), last.get("session"),
               sha=last.get("target_sha") or target_sha(last.get("target")))


def _safe_error(repo_key, check, message):
    try:
        log.append(repo_key, {"kind": "error", "check": check, "error": message})
    except Exception:
        pass


def _lock(fd):
    end = time.monotonic() + LOCK_WAIT
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if time.monotonic() >= end:
                return False
            time.sleep(0.02)


def _newest(*stamps):
    """The latest of several ISO stamps, compared by parsed time."""
    best, best_dt = None, None
    for s in stamps:
        dt = owner.parse_ts(s)
        if dt is not None and (best_dt is None or dt > best_dt):
            best, best_dt = s, dt
    return best


def grant(repo_key, check, target, transcript, session):
    """Return the request this call may use, or None. Each owner phrase buys one."""
    path = _path(repo_key)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(_lock_path(repo_key), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        if not _lock(fd):
            _safe_error(repo_key, check, "exception lock busy, no grant")
            return None
        sha = target_sha(target)
        recs = list(log.read(repo_key, path=path))
        used = {r.get("id") for r in recs if r.get("kind") == "used"}
        pending = [r for r in recs
                   if r.get("kind") == "request" and r.get("check") == check
                   and r.get("target_sha") == sha
                   and r.get("id") not in used]
        if not pending:
            return None
        req = pending[-1]
        prev = [d.get("ts") for d in _denies(repo_key, check)
                if d.get("session") == session and d.get("target_sha") == sha
                and owner.parse_ts(d.get("ts")) is not None]
        if not prev:
            return None
        # The owner's phrase must postdate the newest block and the newest
        # grant this session spent on this check, so one phrase buys one grant.
        stamps = prev + [u.get("ts") for u in recs
                         if u.get("kind") == "used" and u.get("check") == check
                         and u.get("session") == session]
        after = _newest(*stamps)
        if not owner.format_ok(transcript):
            _safe_error(repo_key, check,
                        "verify-format: transcript has no origin/promptSource fields")
            return None
        if not owner.owner_said(transcript, "loom allow %s" % check, after):
            return None
        log.append(repo_key, {"kind": "used", "id": req["id"], "check": check,
                            "session": session}, path=path)
        return req
    finally:
        os.close(fd)


def _checks_dir():
    root = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if not root:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "checks")


def _known(check):
    for ev in registry.EVENTS:
        cs, _errs = registry.load(_checks_dir(), ev)
        if any(c.name == check for c in cs):
            return True
    return False


def main(argv):
    ap = argparse.ArgumentParser(prog="exceptions.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--repo-key", required=True)
    a.add_argument("--check", required=True)
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--target")
    g.add_argument("--last-deny", action="store_true")
    args = ap.parse_args(argv[1:])
    if not _known(args.check):
        sys.stderr.write("No Loom check named %s.\n" % args.check)
        return 2
    try:
        if args.last_deny:
            add_from_last_deny(args.repo_key, args.check)
        else:
            add(args.repo_key, args.check, args.target)
    except NoDeny:
        sys.stderr.write("Check %s hasn't blocked anything yet.\n" % args.check)
        return 1
    print("Recorded. Retry the call once.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
