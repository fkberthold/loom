#!/usr/bin/env -S python3 -I
# check: constitution-enforce
# event: PreToolUse
# tools: Bash|Edit|Write|MultiEdit
# fail: open
# reason: A tool call can break the tooling profile or an architectural invariant the project pinned in its constitution.
# added: 2026-12-09, ported from hooks/constitution-enforce.sh (loom-27ft.4)
"""Deny a tool call that breaks the project's constitution.

It reads .claude/project-constitution.md, found by walking up from the
payload's cwd (the process cwd when the payload has none). Bash is checked
against the tooling profile (forbidden phrases, a competing package manager,
a bare runtime without the shell run_prefix) and against Bash-scoped
invariants. Edit, Write and MultiEdit are checked against invariants only.

It denies only on a positive match. With no constitution, no yq, front-matter
yq can't read or any error, it allows the call."""
import os
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here,
# before any code that could raise.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common, constitution
except BaseException:
    sys.exit(0)


def body():
    payload = common.read_payload()
    if payload is None:
        return
    tool = payload.get("tool_name")
    if tool not in ("Bash", "Edit", "Write", "MultiEdit"):
        return
    ti = common.tool_input(payload)
    cmd = ti.get("command") if isinstance(ti.get("command"), str) else ""
    if tool == "Bash" and not cmd:
        return
    path = constitution.find(common.effective_cwd(payload))
    if not path or constitution.yq_missing():
        return
    profile = constitution.load_profile(path)
    if not profile:
        return
    iv = constitution.violated_invariant(
        profile, tool, constitution.invariant_text(tool, ti))
    if iv:
        msg = iv.get("message", "").strip()
        if msg and msg[-1] not in ".!?":
            msg += "."
        if not msg:
            msg = "Read that invariant in the Source file and change the call to keep it."
        label = " (%s)" % iv["id"] if iv.get("id") else ""
        common.deny("This %s call violates a project invariant%s. %sSource: %s"
                    % (tool, label, msg + " " if msg else "", path))
    if tool != "Bash":
        return
    why = constitution.tooling_violation(cmd, profile)
    if why:
        common.deny("%s Source: %s" % (why, path))


if __name__ == "__main__":
    sys.exit(common.run(body))
