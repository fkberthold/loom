"""The requirements record's approved baseline (loom-mqfw).

Reading Bash commands to spot writes to .claude/requirements.yaml lost to
each new spelling of the path. So Loom keeps the record's approved baseline,
its sha256 and bytes as of the last approved write, and compares the record
with it at every hook event. A change no approved Edit or Write made gets
the baseline put back. The displaced bytes go to
.claude/requirements.yaml.loom-displaced, which git ignores.

The baseline sits in two witnesses: the Loom state folder and the repo's git
folder. They must agree. One missing, unreadable or different from the other
means someone edited the store, so neither is trusted. The record goes back
to the last commit's copy and both witnesses restart from it. Both missing
is first sight, and the record as found becomes the baseline.

Approved changes:
- An Edit, Write or MultiEdit the apply gate approved. The gate leaves a
  pending note with the sha it expects, and the PostToolUse for that call
  takes the record as the new baseline when it matches.
- A Bash call the owner granted past the gate. Its note accepts any result.
- A Bash call that moved HEAD and left the record as the new commit has it,
  when that record is one the baseline approved before, or the one
  origin/main held before the call.

Stdlib only, and nothing here reaches into hooks/, lib/ or scripts/.
"""
import base64
import hashlib
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "spine"))

import state  # noqa: E402

from guards import snapshot  # noqa: E402

RECORD_REL = os.path.join(".claude", "requirements.yaml")
DISPLACED = ".loom-displaced"
HISTORY_CAP = 500
SNAPSHOT = "intent-record"

RESTORED = ("Something changed .claude/requirements.yaml outside an approved Edit or "
            "Write, so Loom put back its approved copy.")
TAMPERED = ("Loom's baseline for .claude/requirements.yaml was deleted or edited, so "
            "Loom put back its approved copy from the last commit.")
KEPT = " The changed text is in .claude/requirements.yaml.loom-displaced."
PULL = " If this came from a pull, fetch first and merge in a separate call."
MISSING = "Loom's saved state for this call was deleted."


def _home():
    return os.environ.get("HOME") or os.path.expanduser("~")


def _state(repo_key):
    return os.path.join(_home(), ".loom", "state", repo_key or "_unknown")


def locate(cwd):
    """(record path, repo) for the repo cwd sits in, or (None, None)."""
    repo = state.find_repo(cwd)
    if repo is None:
        return None, None
    return os.path.join(repo.toplevel, RECORD_REL), repo


def _sha(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.loom-%d" % (path, os.getpid())
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _put(path, data):
    if data is None:
        if os.path.lexists(path):
            os.remove(path)
    else:
        _write(path, data)


def witnesses(path, repo, repo_key):
    k = hashlib.sha1(path.encode()).hexdigest()[:16] + ".json"
    return [os.path.join(_state(repo_key), "baseline", k),
            os.path.join(repo.common_dir, "loom", "baseline", k)]


def _load_one(p):
    """The witness as (sha, bytes, history), None when absent, or "bad"."""
    raw = _read(p)
    if raw is None:
        return None
    try:
        w = json.loads(raw.decode("utf-8"))
        sha, copy, hist = w["sha"], w["copy"], w["history"]
        data = None if copy is None else base64.b64decode(copy)
        if _sha(data) != sha or not isinstance(hist, list):
            return "bad"
        return sha, data, [h for h in hist if isinstance(h, str)]
    except (ValueError, KeyError, TypeError):
        return "bad"


def load(path, repo, repo_key):
    """("ok", (sha, bytes, history)), ("first", None) or ("tampered", None)."""
    got = [_load_one(p) for p in witnesses(path, repo, repo_key)]
    if all(g is None for g in got):
        return "first", None
    if any(g is None or g == "bad" for g in got) or got[0] != got[1]:
        return "tampered", None
    return "ok", got[0]


def save(path, repo, repo_key, data, history):
    w = {"path": path, "sha": _sha(data),
         "copy": None if data is None else base64.b64encode(data).decode("ascii"),
         "history": history[-HISTORY_CAP:]}
    blob = json.dumps(w).encode()
    for p in witnesses(path, repo, repo_key):
        _write(p, blob)


def _exclude(repo):
    """Keep the displaced file out of git, without touching tracked files."""
    p = os.path.join(repo.common_dir, "info", "exclude")
    line = "/" + RECORD_REL + DISPLACED
    text = (_read(p) or b"").decode("utf-8", "replace")
    if line not in text.splitlines():
        _write(p, (text + ("" if not text or text.endswith("\n") else "\n")
                   + line + "\n").encode())


def _displace(path, repo, data):
    if data is None:
        return ""
    _write(path + DISPLACED, data)
    _exclude(repo)
    return KEPT


def compare(path, repo, repo_key, accept=None, after_call=False):
    """Hold the record to its baseline. Returns the report line, or None.

    accept(data, history) may approve a change, which becomes the baseline.
    after_call is True after a tool call. Its PreToolUse wrote the
    witnesses, so finding none then means the call deleted them."""
    st, w = load(path, repo, repo_key)
    data = _read(path)
    if st == "first" and not after_call:
        # First sight takes the record as the last commit has it. A record
        # that differs from it may be a write that wiped the store first.
        if data == snapshot.committed(path):
            save(path, repo, repo_key, data, [_sha(data)] if data is not None else [])
            return None
        st = "tampered"
    if st != "ok":
        head = snapshot.committed(path)
        kept = ""
        if data != head:
            kept = _displace(path, repo, data)
            _put(path, head)
        save(path, repo, repo_key, head, [_sha(head)] if head is not None else [])
        return TAMPERED + kept
    sha, copy, hist = w
    cur = _sha(data)
    if cur == sha:
        return None
    if accept is not None and accept(data, hist):
        if cur is not None and cur not in hist:
            hist = hist + [cur]
        save(path, repo, repo_key, data, hist)
        return None
    kept = _displace(path, repo, data)
    _put(path, copy)
    return RESTORED + kept


# ------------------------------------------------------------ per call notes

def _call_dir(repo_key, payload):
    return snapshot.folder(repo_key, SNAPSHOT, payload)


def _pending(repo_key, payload):
    return os.path.join(_state(repo_key), "pending", snapshot.call_key(payload) + ".json")


def approve(repo_key, payload, expected):
    """The apply gate's note for one call: the sha it expects the record to
    hold after it, or "any" for a Bash call the owner may grant.

    Only a call with a tool_use_id gets one. A shared fallback key would let
    a denied call's "any" approve a later call."""
    if not payload.get("tool_use_id"):
        return
    _write(_pending(repo_key, payload), json.dumps({"sha": expected}).encode())


def _take_pending(repo_key, payload):
    if not payload.get("tool_use_id"):
        return None
    p = _pending(repo_key, payload)
    raw = _read(p)
    if raw is None:
        return None
    try:
        os.remove(p)
        return json.loads(raw.decode("utf-8")).get("sha")
    except (OSError, ValueError, AttributeError):
        return None


def _log(repo_key, note, payload):
    try:
        import log
        log.append(repo_key or "_unknown", {
            "kind": "note", "check": "record-guard", "note": note,
            "tool_use_id": payload.get("tool_use_id")})
    except Exception:
        pass


def _saved_note(repo_key, payload):
    """True when the hook log says the pre check saved this call's notes."""
    tid = payload.get("tool_use_id")
    if not tid:
        return False
    try:
        import log
        return any(r.get("note") == "saved" and r.get("tool_use_id") == tid
                   for r in log.read(repo_key or "_unknown"))
    except Exception:
        return False


def before_bash(path, repo, repo_key, payload):
    """Note HEAD and origin/main before a Bash call, for the HEAD-move rule."""
    head, mains = snapshot.head_and_mains(path)
    where = _call_dir(repo_key, payload)
    _write(os.path.join(where, "call.json"),
           json.dumps({"head": head, "origin": mains.get("refs/remotes/origin/main")}).encode())
    _log(repo_key, "saved", payload)


def pre(payload, repo_key):
    """Every PreToolUse. Returns report lines."""
    cwd = payload.get("cwd") or os.getcwd()
    path, repo = locate(cwd)
    if path is None:
        return []
    line = compare(path, repo, repo_key)
    if payload.get("tool_name") == "Bash":
        before_bash(path, repo, repo_key, payload)
    return [line] if line else []


def post(payload, repo_key):
    """PostToolUse and PostToolUseFailure. Returns report lines."""
    cwd = payload.get("cwd") or os.getcwd()
    path, repo = locate(cwd)
    if path is None:
        return []
    lines = []
    expected = _take_pending(repo_key, payload)
    info = None
    if payload.get("tool_name") == "Bash":
        where = _call_dir(repo_key, payload)
        raw = _read(os.path.join(where, "call.json"))
        shutil.rmtree(where, ignore_errors=True)
        if raw is None:
            if _saved_note(repo_key, payload):
                _log(repo_key, "snapshot-missing", payload)
                lines.append(MISSING)
        else:
            try:
                info = json.loads(raw.decode("utf-8"))
            except ValueError:
                info = None

    def accept(data, hist):
        if expected == "any" or (expected is not None and expected == _sha(data)):
            return True
        return info is not None and _head_move_ok(path, info, data, hist)

    line = compare(path, repo, repo_key, accept, after_call=True)
    if line:
        if info is not None and snapshot.head(path) != info.get("head"):
            line += PULL
        lines.append(line)
    return lines


def _head_move_ok(path, info, data, hist):
    now = snapshot.head(path)
    if now is None or now == info.get("head") or snapshot.committed(path) != data:
        return False
    if _sha(data) in hist:
        return True
    origin = info.get("origin")
    return bool(origin) and snapshot.committed(path, origin) == data


def stop(payload, repo_key):
    cwd = payload.get("cwd") or os.getcwd()
    path, repo = locate(cwd)
    if path is None:
        return []
    line = compare(path, repo, repo_key)
    return [line] if line else []
