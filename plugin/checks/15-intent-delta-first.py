#!/usr/bin/env -S python3 -I
# check: intent-delta-first
# event: PreToolUse
# tools: Skill
# fail: closed
# reason: A design's Requirements delta gets the owner's yes/no before any plan is written from it.
# added: 2026-12-03, loom-6518.8
"""Refuse superpowers:writing-plans while the design's delta is unanswered.

Every other Skill call exits 0 before this file imports anything past json,
os and sys. The logic lives in plugin/intent/delta.py."""
import json
import os
import sys

try:
    payload = json.loads(sys.stdin.read() or "{}")
except ValueError:
    payload = {}
tool_input = payload.get("tool_input") if isinstance(payload, dict) else None
if not isinstance(tool_input, dict) or tool_input.get("skill") != "superpowers:writing-plans":
    sys.exit(0)

MAX_IDS = 10
root = os.environ.get("LOOM_REPO_ROOT") or ""
rec_path = os.path.join(root, ".claude", "requirements.yaml")
if not root or not os.path.isfile(rec_path):
    sys.exit(0)

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "intent"))

import delta  # noqa: E402
import record  # noqa: E402

try:
    rec = record.load_path(rec_path)
except record.RecordError as e:
    sys.stderr.write(
        "The requirements record can't be read: %s. Fix .claude/requirements.yaml "
        "so it loads, then retry. Its fields are in docs/reference/intent-record.md "
        "in the loom repo.\n" % (str(e).splitlines() or ["unknown error"])[0][:150])
    sys.exit(2)
if not isinstance(rec, dict):
    sys.exit(0)

spec = delta.spec_for(tool_input.get("args"), root)
if spec is None:
    sys.exit(0)
with open(spec, encoding="utf-8", errors="replace") as f:
    text = f.read()
ids = delta.delta_ids(text, str(rec.get("project") or ""))
missing = delta.unanswered(rec, ids)
if not missing:
    sys.exit(0)

shown = ", ".join(missing[:MAX_IDS])
if len(missing) > MAX_IDS:
    shown += " and %d more" % (len(missing) - MAX_IDS)
sys.stderr.write(
    "Take the yes/no on %s's Requirements delta before writing the plan. "
    "Bring each item to the owner in chat, apply the answers to the record "
    "with Edit, then retry. Rules: .claude/rules/loom-process.md, The "
    "Requirements delta. Not in the record yet: %s.\n"
    % (os.path.relpath(spec, root), shown))
sys.exit(2)
