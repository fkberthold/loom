"""Loom log paths and JSONL append/read. Everything lives under ~/.loom."""
import datetime
import json
import os


ROTATE_BYTES = 2_000_000


def loom_home():
    return os.path.join(os.environ.get("HOME", os.path.expanduser("~")), ".loom")


def log_path(repo_key):
    return os.path.join(loom_home(), "logs", repo_key, "hooks.jsonl")


def state_dir(repo_key):
    return os.path.join(loom_home(), "state", repo_key)


def now():
    t = datetime.datetime.now(datetime.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (t.microsecond // 1000)


def append(repo_key, record, path=None):
    path = path or log_path(repo_key)
    rec = dict(record)
    rec["ts"] = now()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = (json.dumps(rec) + "\n").encode()
    try:
        if os.path.getsize(path) + len(line) > ROTATE_BYTES:
            os.replace(path, path + ".1")
    except OSError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def read(repo_key, path=None):
    path = path or log_path(repo_key)
    for p in (path + ".1", path):
        try:
            f = open(p)
        except OSError:
            continue
        with f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    yield rec
