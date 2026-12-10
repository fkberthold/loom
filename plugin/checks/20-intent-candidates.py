#!/usr/bin/env -S python3 -I
# check: intent-candidates
# event: SessionStart
# fail: open
# reason: Candidates the owner hasn't answered come back when the next session starts.
# added: 2026-12-02, intent capture
# priority: 50
"""Tell Claude this session's id and list requirement candidates still waiting.

It never blocks a session start. A repo that isn't Adopted, no record, an
unreadable record or a missing yq all mean no output and exit 0. Guest repos
never capture. The logic lives in plugin/intent/candidates.py."""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "intent"))


def main():
    # Imported here so a missing module stays inside the fail-open guard.
    import candidates
    import record
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    if os.environ.get("LOOM_STATE") != "adopted":
        return
    session_id = payload.get("session_id") if isinstance(payload, dict) else None
    if not isinstance(session_id, str) or not session_id:
        session_id = None
    root = os.environ.get("LOOM_REPO_ROOT")
    if not root:
        return
    path = os.path.join(root, ".claude", "requirements.yaml")
    if not os.path.isfile(path):
        return
    try:
        rec = record.load_path(path)
    except record.RecordError:
        return
    if not isinstance(rec, dict):
        return
    ids, terms = candidates.waiting(rec)
    out = candidates.message(ids, terms, session_id=session_id)
    if out:
        print(out)


try:
    main()
except Exception:
    pass
sys.exit(0)
