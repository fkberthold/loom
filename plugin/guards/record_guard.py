"""The requirements record's approved baseline (loom-mqfw).

Reading Bash commands to spot writes to .claude/requirements.yaml lost to
each new spelling of the path. So Loom keeps the record's approved baseline,
its sha256 and bytes as of the last approved change, and compares the record
with it at every PreToolUse, PostToolUse and PostToolUseFailure.

On a mismatch Loom writes nothing to the working tree. It saves a diff under
the state folder and blocks every tool but Read, Grep and Glob until the owner
types "accept record change" or "reject record change". Only the owner's
prompt, read from the UserPromptSubmit payload the harness writes, settles
it. Accept takes the record as it is. Reject puts back the approved copy from
the baseline and keeps the displaced bytes beside the record.

The owner's rule (2026-12-10): agents take the shortest route, they aren't
malicious, so every block says what the right route is.

The baseline sits in two witnesses, the Loom state folder and the repo's git
folder. One missing, unreadable or different from the other counts as
tampering, and so do both missing after Loom has set a baseline here. Reject
then restores from the one witness left, if exactly one is left and it reads.
Otherwise there's no source, and the owner restores with git.

Approved changes need no owner reply:
- An Edit, Write or MultiEdit the apply gate approved. The gate leaves a note
  with the sha it expects, and any event that sees the record at that sha
  takes it as the new baseline. Any event, so another agent's hook landing
  between the Edit and its PostToolUse doesn't flag it.
- A denied Bash call the owner granted with `loom allow`. Its note says
  "any", and only that call's own PostToolUse may use it.

Stdlib only, and nothing here reaches into hooks/, lib/ or scripts/.
"""
import base64
import difflib
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "spine"))

import state  # noqa: E402

from guards import snapshot  # noqa: E402

RECORD_REL = os.path.join(".claude", "requirements.yaml")
DISPLACED = ".loom-displaced"
HISTORY_CAP = 500
NOTE_TTL = 3600
ACCEPT = "accept record change"
REJECT = "reject record change"
READ_ONLY = ("Read", "Grep", "Glob")

# Every block says the route and ends with this (loom-REQ-64).
TAIL = ("If you think this block is wrong, file a bead with what you ran and this "
        "message (bd create ...).")
BLOCK = ("The requirements record changed outside the Edit tool. Don't change the "
         "record any other way. Show the owner the diff in %s and ask them to type "
         "\"accept record change\" or \"reject record change\". " + TAIL)
ACCEPTED = "Loom took .claude/requirements.yaml as it is now as the approved record."
REJECTED = ("Loom put back the approved .claude/requirements.yaml. The changed text "
            "is in .claude/requirements.yaml.loom-displaced.")
NO_SOURCE = ("Loom has no approved copy of .claude/requirements.yaml to put back, "
             "since its baseline was deleted or edited. Restore the record with git "
             "yourself, then type \"accept record change\".")
BOTH = ("The prompt says both \"accept record change\" and \"reject record change\", "
        "so Loom changed nothing. Type one of them.")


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


def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _k(path):
    return hashlib.sha1(os.path.realpath(path).encode()).hexdigest()[:16]


def witnesses(path, repo, repo_key):
    k = _k(path) + ".json"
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
    """("ok", w), ("none", None) or ("tampered", survivor or None)."""
    got = [_load_one(p) for p in witnesses(path, repo, repo_key)]
    if all(g is None for g in got):
        return "none", None
    good = [g for g in got if g not in (None, "bad")]
    if len(good) == 2 and good[0] == good[1]:
        return "ok", good[0]
    # Reject restores from the one witness left, only when the other is gone.
    if len(good) == 1 and None in got:
        return "tampered", good[0]
    return "tampered", None


def _log(repo_key, rec):
    try:
        import log
        log.append(repo_key or "_unknown", dict(rec, kind="note", check="record-guard"))
    except Exception:
        pass


def _ever(repo_key, path):
    """True when the hook log shows Loom set a baseline for this record."""
    try:
        import log
        k = _k(path)
        return any(r.get("note") == "baseline" and r.get("record") == k
                   for r in log.read(repo_key or "_unknown"))
    except Exception:
        return False


def save(path, repo, repo_key, data, history):
    w = {"path": path, "sha": _sha(data),
         "copy": None if data is None else base64.b64encode(data).decode("ascii"),
         "history": history[-HISTORY_CAP:]}
    blob = json.dumps(w).encode()
    for p in witnesses(path, repo, repo_key):
        _write(p, blob)
    _log(repo_key, {"note": "baseline", "record": _k(path), "sha": w["sha"]})


# ------------------------------------------------------------------- notes

def _notes_dir(repo_key):
    return os.path.join(_state(repo_key), "approved")


def approve(repo_key, payload, sha, path):
    """The apply gate's note for one call: the sha it expects the record to
    hold after it, or "any" for a Bash call the owner may grant. Only a call
    with a tool_use_id gets one."""
    tid = payload.get("tool_use_id")
    if not tid or not path:
        return
    _write(os.path.join(_notes_dir(repo_key), snapshot.call_key(payload) + ".json"),
           json.dumps({"sha": sha, "record": _k(path), "tool_use_id": tid,
                       "t": time.time()}).encode())


def _notes(repo_key, path):
    d = _notes_dir(repo_key)
    try:
        names = os.listdir(d)
    except OSError:
        return []
    out, k, now = [], _k(path), time.time()
    for n in names:
        p = os.path.join(d, n)
        try:
            note = json.loads(_read(p).decode("utf-8"))
        except (OSError, ValueError, AttributeError):
            continue
        if now - note.get("t", 0) > NOTE_TTL:
            _remove(p)
        elif note.get("record") == k:
            out.append((p, note))
    return out


# ----------------------------------------------------------------- pending

def _pending_paths(repo_key, path):
    d = os.path.join(_state(repo_key), "record-pending")
    return os.path.join(d, _k(path) + ".json"), os.path.join(d, _k(path) + ".diff")


def _clear(repo_key, path):
    for p in _pending_paths(repo_key, path):
        _remove(p)


def _text(data):
    if data is None:
        return []
    return data.decode("utf-8", "replace").splitlines(keepends=True)


def _flag(repo_key, path, kind, ref, data):
    """Save the pending state and its diff. Returns the diff file's path."""
    js, diff = _pending_paths(repo_key, path)
    head = ""
    if kind == "tampered":
        head = ("# Loom's baseline for this record was deleted or edited, so this diff\n"
                "# compares against %s.\n" % (
                    "the one witness left" if ref is not None else "nothing"))
    body = "".join(difflib.unified_diff(
        _text(ref[1] if ref else None), _text(data),
        "approved/.claude/requirements.yaml", "now/.claude/requirements.yaml"))
    _write(diff, (head + (body or "# The record is now missing.\n")).encode())
    _write(js, json.dumps({"kind": kind, "observed": _sha(data),
                           "baseline": ref[0] if ref else None, "diff": diff}).encode())
    return diff


def status(path, repo, repo_key, own=None, after_call=False):
    """Check the record. Returns None when it's approved, or the block line.

    own is the payload of a call whose PostToolUse this is, so its "any" note
    counts. after_call is True after a tool call, whose PreToolUse set the
    witnesses, so finding none then means the call deleted them."""
    st, w = load(path, repo, repo_key)
    data = _read(path)
    cur = _sha(data)
    if st == "none":
        if (after_call or _ever(repo_key, path)
                or data != snapshot.committed(path)):
            st = "tampered"
        else:
            # First sight takes the record as the last commit has it.
            save(path, repo, repo_key, data, [cur] if cur else [])
            _clear(repo_key, path)
            return None
    if st == "ok":
        sha, copy, hist = w
        if cur == sha:
            _clear(repo_key, path)
            return None
        tid = (own or {}).get("tool_use_id")
        for p, note in _notes(repo_key, path):
            if note.get("sha") == cur or (
                    note.get("sha") == "any" and tid and note.get("tool_use_id") == tid):
                save(path, repo, repo_key, data, hist + ([cur] if cur else []))
                _remove(p)
                _clear(repo_key, path)
                return None
    return BLOCK % _flag(repo_key, path, st if st == "tampered" else "mismatch", w, data)


def pending(repo_key, path):
    """The saved pending state, or None."""
    raw = _read(_pending_paths(repo_key, path)[0])
    try:
        return json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        return None


# ------------------------------------------------------------------ events

def pre(payload, repo_key):
    """Every PreToolUse. Returns ("deny" | "context", line) or None."""
    path, repo = locate(payload.get("cwd") or os.getcwd())
    if path is None:
        return None
    line = status(path, repo, repo_key)
    if line is None:
        return None
    return ("context" if payload.get("tool_name") in READ_ONLY else "deny"), line


def post(payload, repo_key):
    """PostToolUse and PostToolUseFailure. Returns report lines."""
    path, repo = locate(payload.get("cwd") or os.getcwd())
    if path is None:
        return []
    line = status(path, repo, repo_key, own=payload, after_call=True)
    return [line] if line else []


def owner_reply(payload, repo_key):
    """UserPromptSubmit. The owner's typed words settle a pending change.
    Returns a context line, or None."""
    prompt = payload.get("prompt")
    if not isinstance(prompt, str):
        return None
    low = " ".join(prompt.lower().split())
    has_a, has_r = ACCEPT in low, REJECT in low
    if not (has_a or has_r):
        return None
    path, repo = locate(payload.get("cwd") or os.getcwd())
    if path is None or status(path, repo, repo_key) is None:
        return None
    if has_a and has_r:
        return BOTH
    st, w = load(path, repo, repo_key)
    data = _read(path)
    if has_a:
        hist = w[2] if st == "ok" else []
        save(path, repo, repo_key, data, hist + ([_sha(data)] if data is not None else []))
        _clear(repo_key, path)
        _log(repo_key, {"note": "owner-accept", "record": _k(path)})
        return ACCEPTED
    if w is None:
        return NO_SOURCE
    sha, copy, hist = w
    if data is not None:
        _write(path + DISPLACED, data)
        _exclude(repo)
    if copy is None:
        _remove(path)
    else:
        _write(path, copy)
    save(path, repo, repo_key, copy, hist)
    _clear(repo_key, path)
    _log(repo_key, {"note": "owner-reject", "record": _k(path)})
    return REJECTED


def _exclude(repo):
    """Keep the displaced file out of git, without touching tracked files."""
    p = os.path.join(repo.common_dir, "info", "exclude")
    line = "/" + RECORD_REL + DISPLACED
    text = (_read(p) or b"").decode("utf-8", "replace")
    if line not in text.splitlines():
        _write(p, (text + ("" if not text or text.endswith("\n") else "\n")
                   + line + "\n").encode())
