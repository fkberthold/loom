#!/usr/bin/env bash
# check: fixture-crash-closed
# event: PreToolUse
# tools: Bash
# match: command loom-fixture-crash
# fail: closed
# reason: Proves a crashing closed check denies.
# added: 2026-11-28, spine Task 3
exit 7
