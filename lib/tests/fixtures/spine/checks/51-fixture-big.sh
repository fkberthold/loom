#!/usr/bin/env bash
# check: fixture-big
# event: SessionStart
# priority: 20
# fail: open
# reason: Proves oversized SessionStart output is capped.
# added: 2026-11-28, spine Task 3
printf "%012000d" 0 | tr 0 B
