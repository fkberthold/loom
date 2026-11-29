#!/usr/bin/env bash
# check: fixture-deny
# event: PreToolUse
# tools: Bash
# match: command ^echo loom-fixture-deny
# fail: closed
# reason: Proves a closed check can deny with exit 2 and a stderr line.
# added: 2026-11-28, spine Task 3
echo "Use echo loom-fixture-ok instead." >&2
exit 2
