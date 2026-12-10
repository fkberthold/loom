#!/usr/bin/env -S python3 -I
# check: askuserquestion-option-cap
# event: PreToolUse
# tools: AskUserQuestion
# fail: open
# reason: A question with three or more authored options hides a research gap or a second problem (decision-routing D3 and D7).
# added: 2026-12-09, ported from hooks/askuserquestion-option-cap.sh (loom-27ft.2)
"""Refuse an AskUserQuestion call with more than two authored options in one
question. The cap is per question, so two questions of two options each pass.
The free-form escape the harness adds for the user isn't in tool_input and
isn't counted."""
import os
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here,
# before any code that could raise.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common
except BaseException:
    sys.exit(0)

CAP = 2


def body():
    payload = common.read_payload()
    if payload is None or payload.get("tool_name") != "AskUserQuestion":
        return
    questions = common.tool_input(payload).get("questions")
    if not isinstance(questions, list):
        return
    counts = [len(q["options"]) for q in questions
              if isinstance(q, dict) and isinstance(q.get("options"), list)]
    most = max(counts) if counts else 0
    if most <= CAP:
        return
    common.deny(
        "This question carries %d authored options and the cap is %d. A third "
        "means it needs research or holds more than one problem, so research "
        "more or split it, then ask again with %d at most. Rules: "
        ".claude/rules/loom-conventions.md, The ask contract." % (most, CAP, CAP))


if __name__ == "__main__":
    sys.exit(common.run(body))
