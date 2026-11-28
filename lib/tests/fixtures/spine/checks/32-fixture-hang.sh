#!/usr/bin/env bash
# check: fixture-hang
# event: PreToolUse
# tools: Bash
# match: command loom-fixture-hang
# fail: open
# reason: Proves a hanging check hits the timeout.
# added: 2026-11-28, spine Task 3
sleep 60
