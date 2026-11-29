#!/usr/bin/env bash
# check: fixture-banner
# event: SessionStart
# priority: 10
# fail: open
# reason: Proves SessionStart output is collected in priority order.
# added: 2026-11-28, spine Task 3
printf "%0200d" 0 | tr 0 b
