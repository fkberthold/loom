#!/usr/bin/env bash
# check: fixture-crash-open
# event: PreToolUse
# tools: Bash
# match: command loom-fixture-crash
# fail: open
# reason: Proves a crashing open check is logged and allowed.
# added: 2026-11-28, spine Task 3
exit 7
