#!/usr/bin/env bash
# check: fixture-deny-two
# event: PreToolUse
# tools: Bash
# match: command ^echo loom-fixture-deny
# fail: closed
# reason: Proves two denying checks both run and both lines reach the agent.
# added: 2026-11-28, spine Task 3
echo "Use echo loom-fixture-ok instead." >&2
exit 2
