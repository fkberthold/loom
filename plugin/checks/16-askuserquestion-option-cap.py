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

# Every check fails open. A missing or broken plugin/guards or rulebook
# exits 0 here, before any code that could raise.
try:
    _PLUGIN = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..")
    sys.path.insert(0, _PLUGIN)
    from guards import common
except BaseException:
    sys.exit(0)

try:
    from intent import rulebook
except BaseException as _e:
    # The cap check vanishes without its text, so leave one error row.
    try:
        sys.path.insert(0, os.path.join(_PLUGIN, "spine"))
        import log
        _key = os.environ.get("LOOM_REPO_KEY")
        if _key:
            log.append(_key, {"kind": "error",
                              "check": "askuserquestion-option-cap",
                              "error": "rulebook failed to load: %s: %s"
                              % (type(_e).__name__, _e)})
    except BaseException:
        pass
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
    common.deny(rulebook.text("ask-two-options", Most=most, Cap=CAP))


if __name__ == "__main__":
    sys.exit(common.run(body))
