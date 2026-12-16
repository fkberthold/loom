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
import re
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

# While a change is pending, Bash is denied, so the block carries only the
# owner route. A bead report goes in the agent's note to the owner
# (loom-REQ-64). OWNER_ONLY tells the spine to add no footer.
OWNER_ONLY = "Only the owner can lift this block."
PENDING_TAIL = ("If you think this block is wrong, put what you ran and this message "
                "in your note to the owner, so they can file a bead.")
BLOCK = ("The requirements record changed outside the Edit tool. Don't change the "
         "record any other way. Show the owner the diff in %s and ask them to type "
         "\"accept record change\" or \"reject record change\". The rules are in "
         "docs/reference/intent-record.md. " + OWNER_ONLY + " " + PENDING_TAIL)
BLOCK_MANY = ("The requirements record changed outside the Edit tool in several "
              "checkouts. Don't change the record any other way. Show the owner the diffs "
              "in %s and ask them to type \"accept record change\" or \"reject record "
              "change\". One reply settles all of them. The rules are in "
              "docs/reference/intent-record.md. " + OWNER_ONLY + " " + PENDING_TAIL)


def pending_line(diffs):
    """The one line every block carries while changes are pending."""
    if isinstance(diffs, str):
        diffs = [diffs]
    diffs = [d for d in diffs if d]
    if len(diffs) > 1:
        return BLOCK_MANY % ", ".join(diffs)
    return BLOCK % (diffs[0] if diffs else "the record-pending folder")
ACCEPTED = "Loom took .claude/requirements.yaml as it is now as the approved record"
REJECTED = ("Loom put back the approved .claude/requirements.yaml, with the changed "
            "text beside it in .claude/requirements.yaml.loom-displaced,")
NO_SOURCE = ("Loom has no approved copy of .claude/requirements.yaml to put back, "
             "since its baseline was deleted or edited. Owner: run "
             "`! git checkout <ref> -- .claude/requirements.yaml` with the commit you "
             "trust, then type \"accept record change\".")
NONE_PENDING = "Loom has no pending record change, so there's nothing to settle."
LATER = ("Loom saw your answer and will settle the record change at the agent's next "
         "tool call.")
# The owner's whole prompt is the phrase, with an optional trailing period.
VERB = re.compile(r"(accept|reject) record change\.?", re.I)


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
    """The witness as (sha, bytes, history, saved), None when absent, or "bad"."""
    raw = _read(p)
    if raw is None:
        return None
    try:
        w = json.loads(raw.decode("utf-8"))
        sha, copy, hist = w["sha"], w["copy"], w["history"]
        data = None if copy is None else base64.b64decode(copy)
        if _sha(data) != sha or not isinstance(hist, list):
            return "bad"
        return sha, data, [h for h in hist if isinstance(h, str)], float(w.get("saved", 0))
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
         "history": history[-HISTORY_CAP:], "saved": time.time()}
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
                       "agent": _agent(payload), "t": time.time()}).encode())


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


def _agent(payload):
    """(session, agent) for an event, or None without a session."""
    if not payload or not payload.get("session_id"):
        return None
    return "%s/%s" % (payload.get("session_id"), payload.get("agent_id") or "main")


def _calls_dir(repo_key):
    return os.path.join(_state(repo_key), "calls")


def _head_moved_onto(path, call, data):
    """True when HEAD moved during the call and the record is HEAD's, as
    after a merge, a pull or a rebase."""
    now = snapshot.head(path)
    return (now is not None and now != call.get("head")
            and snapshot.committed(path) == data)


def _current_baselines(repo, repo_key, path):
    """The baseline sha of every other checkout of the repo."""
    out = set()
    for p in _paths(repo, repo_key):
        if p == path:
            continue
        st, w = load(p, repo, repo_key)
        if st == "ok" and w[0] is not None:
            out.add(w[0])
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
    old = pending(repo_key, path) or {}
    t = old.get("t") if old.get("observed") == _sha(data) else None
    if t is None:
        # When the change happened, as near as Loom can tell: the record's
        # mtime. Owner words typed after it settle it, so an answer typed
        # before any hook noticed still counts. An mtime can be old (touch -d,
        # cp -p, mv), so the time never goes below the baseline's last save.
        # Words the owner typed before that settled the last change, not this
        # one (fourth review, 1).
        floor = ref[3] if ref else 0
        try:
            t = min(max(os.path.getmtime(path), floor), time.time())
        except OSError:
            t = time.time()
    _write(js, json.dumps({"kind": kind, "observed": _sha(data), "path": path,
                           "baseline": ref[0] if ref else None, "diff": diff,
                           "t": t}).encode())
    return diff


def status(path, repo, repo_key, who=None, own=False, call=None):
    """Check the record. Returns None when it's approved, or the block line.

    who is the payload of the event. own is True in that call's PostToolUse,
    so its note counts. call is what a Bash call's PreToolUse saw: HEAD, and
    whether a baseline existed, so finding none after it means the call
    deleted it."""
    st, w = load(path, repo, repo_key)
    data = _read(path)
    cur = _sha(data)
    if st == "none":
        # No baseline. That's tampering only when something shows one
        # existed: the hook log, a pending state, or this call's PreToolUse,
        # which saw a baseline. Otherwise it's a fresh install, and the
        # first event may well be a PostToolUse, since the call that
        # installs the gate ran its PreToolUse under the old plugin
        # (loom-1r5q). First sight adopts a record that matches HEAD, or any
        # record when HEAD holds none.
        head = snapshot.committed(path)
        if (_ever(repo_key, path) or pending(repo_key, path)
                or _had_baseline(call, path)
                or (head is not None and data != head)):
            st = "tampered"
        else:
            save(path, repo, repo_key, data, [cur] if cur else [])
            _clear(repo_key, path)
            return None
    if st == "ok":
        sha, copy, hist, _ = w
        if cur == sha:
            _clear(repo_key, path)
            return None
        tid = (who or {}).get("tool_use_id")
        me = _agent(who)
        for p, note in _notes(repo_key, path):
            if own and tid and note.get("tool_use_id") == tid:
                # The call's own PostToolUse spends its note.
                _remove(p)
                if note.get("sha") in (cur, "any"):
                    save(path, repo, repo_key, data, hist + ([cur] if cur else []))
                    _clear(repo_key, path)
                    return None
            elif me is not None and note.get("agent") == me:
                # The same agent moved on to another call, so the noted one
                # never ran, as when the owner declined its permission prompt
                # (fourth review, 3).
                _remove(p)
            elif note.get("sha") == cur:
                # Another agent's call is writing it now. Its own PostToolUse
                # takes it as the baseline.
                return None
        if cur is not None and (
                cur in _current_baselines(repo, repo_key, path)
                or (own and call and _head_moved_onto(path, call, data)
                    and cur in _history(repo, repo_key))):
            save(path, repo, repo_key, data, hist + [cur])
            _clear(repo_key, path)
            return None
    return pending_line(_flag(repo_key, path, st if st == "tampered" else "mismatch",
                              w, data))


def _had_baseline(call, path):
    """True when this call's PreToolUse saw a baseline for this record. A
    call that cds into a new worktree runs its PreToolUse in one checkout and
    its PostToolUse in another, and a baseline seen for the first record says
    nothing about the second (loom-7d78). A call file from before the record
    was saved in it counts as it always did."""
    call = call or {}
    if not call.get("had_baseline"):
        return False
    rec = call.get("record")
    return rec is None or rec == _k(path)


def pending(repo_key, path):
    """The saved pending state, or None."""
    raw = _read(_pending_paths(repo_key, path)[0])
    try:
        return json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        return None


# ------------------------------------------------------------------ events

def _paths(repo, repo_key):
    """Every record Loom has a baseline or a pending state for in this repo,
    worktrees included. The state folder is per repo, keyed by its main
    checkout."""
    out = []
    for sub in ("baseline", "record-pending"):
        d = os.path.join(_state(repo_key), sub)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".json"):
                continue
            try:
                p = json.loads(_read(os.path.join(d, n)).decode("utf-8")).get("path")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(p, str) and p not in out and os.path.isdir(os.path.dirname(
                    os.path.dirname(p))):
                r = state.find_repo(os.path.dirname(os.path.dirname(p)))
                if r is not None and r.common_dir == repo.common_dir:
                    out.append(p)
    return out


def _history(repo, repo_key):
    """Every sha an approved change made to a record in this repo."""
    seen = set()
    for p in _paths(repo, repo_key):
        st, w = load(p, repo, repo_key)
        if st == "ok":
            seen.update(w[2])
    return seen


def _verb(text):
    m = VERB.fullmatch(" ".join(text.split())) if isinstance(text, str) else None
    return m.group(1).lower() if m else None


def _owner_said(transcript, since):
    """The verb in the owner's latest typed prompt, when it came after since."""
    if not transcript:
        return None
    try:
        import owner
        last = None
        for row in owner.owner_entries(transcript):
            last = row
    except Exception:
        return None
    if last is None or last[0] is None or last[0].timestamp() <= since:
        return None
    return _verb(last[1])


def _transcript(payload):
    return os.environ.get("LOOM_TRANSCRIPT") or payload.get("transcript_path") or ""


def _settle_one(path, repo, repo_key, verb):
    st, w = load(path, repo, repo_key)
    data = _read(path)
    if verb == "accept":
        hist = w[2] if st == "ok" else []
        save(path, repo, repo_key, data, hist + ([_sha(data)] if data is not None else []))
        _clear(repo_key, path)
        _log(repo_key, {"note": "owner-accept", "record": _k(path)})
        return ACCEPTED
    if w is None:
        return NO_SOURCE
    sha, copy, hist, _ = w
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


def settle(repo, repo_key, transcript, verb=None):
    """Settle each pending record in the repo the owner answered after it was
    flagged. verb, when given, must match what the owner typed. Returns
    (lines, how many were pending)."""
    done, waiting = {}, 0
    for path in _paths(repo, repo_key):
        r = state.find_repo(os.path.dirname(os.path.dirname(path)))
        if r is None or status(path, r, repo_key) is None:
            continue
        waiting += 1
        said = _owner_said(transcript, (pending(repo_key, path) or {}).get("t", time.time()))
        if said is None or (verb is not None and said != verb):
            continue
        done.setdefault(_settle_one(path, r, repo_key, said), []).append(path)
    # Name every record settled, so the owner sees one reply covered them all.
    lines = []
    for msg, paths in done.items():
        if msg == NO_SOURCE:
            lines.append(msg + " (" + ", ".join(paths) + ")")
        else:
            lines.append("%s, for %s." % (msg, " and ".join(paths)))
    return lines, waiting


def pre(payload, repo_key):
    """Every PreToolUse. Returns ("deny" | "context", line, diff) or None.
    diff is the pending diff file, for pending_line(), or None."""
    path, repo = locate(payload.get("cwd") or os.getcwd())
    if path is None:
        return None
    if payload.get("tool_name") == "Bash" and payload.get("tool_use_id"):
        had = load(path, repo, repo_key)[0] != "none"
        _write(os.path.join(_calls_dir(repo_key), snapshot.call_key(payload) + ".json"),
               json.dumps({"head": snapshot.head_and_mains(path)[0],
                           "had_baseline": had, "record": _k(path)}).encode())
    line = status(path, repo, repo_key, who=payload)
    if line is None:
        return None
    # The owner may have answered in a prompt whose hook ran before the
    # transcript held it.
    settled, _ = settle(repo, repo_key, _transcript(payload))
    if settled:
        line = status(path, repo, repo_key, who=payload)
        if line is None:
            return "context", " ".join(settled), None
    diffs = [(pending(repo_key, p) or {}).get("diff") for p in _paths(repo, repo_key)]
    diffs = [d for d in diffs if d]
    return ("context" if payload.get("tool_name") in READ_ONLY else "deny"), line, diffs


def post(payload, repo_key):
    """PostToolUse and PostToolUseFailure. Returns report lines.

    A read can't change the record, and its PreToolUse already gave the
    pending line as context, so a read gets no block after (loom-1r5q)."""
    if payload.get("tool_name") in READ_ONLY:
        return []
    path, repo = locate(payload.get("cwd") or os.getcwd())
    if path is None:
        return []
    call = None
    if payload.get("tool_name") == "Bash" and payload.get("tool_use_id"):
        cp = os.path.join(_calls_dir(repo_key), snapshot.call_key(payload) + ".json")
        raw = _read(cp)
        _remove(cp)
        try:
            call = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            call = None
    # A call that cds into another checkout saw a different record at its
    # PreToolUse, so nothing it recorded, HEAD included, speaks for this one
    # (loom-7d78).
    if isinstance(call, dict) and call.get("record") not in (None, _k(path)):
        call = None
    line = status(path, repo, repo_key, who=payload, own=True, call=call)
    return [line] if line else []


def owner_reply(payload, repo_key):
    """UserPromptSubmit. The owner's typed words settle pending changes in
    this repo, worktrees included. Returns a context line, or None.

    Only a prompt that is exactly the phrase counts, from a payload with no
    agent_id, when the transcript's latest typed owner row says it too. A turn
    Claude Code starts on its own, like a task notification, writes no typed
    row."""
    if payload.get("agent_id"):
        return None
    verb = _verb(payload.get("prompt"))
    if verb is None:
        return None
    path, repo = locate(payload.get("cwd") or os.getcwd())
    if path is None:
        return None
    lines, waiting = settle(repo, repo_key, _transcript(payload), verb)
    if lines:
        return " ".join(lines)
    return LATER if waiting else NONE_PENDING


def _exclude(repo):
    """Keep the displaced file out of git, without touching tracked files."""
    p = os.path.join(repo.common_dir, "info", "exclude")
    line = "/" + RECORD_REL + DISPLACED
    text = (_read(p) or b"").decode("utf-8", "replace")
    if line not in text.splitlines():
        _write(p, (text + ("" if not text or text.endswith("\n") else "\n")
                   + line + "\n").encode())
