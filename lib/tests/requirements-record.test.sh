#!/usr/bin/env bash
# Checks loom's requirements record and its generated rules file (loom-luvy.5).
# With no record yet there's nothing to check.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$LOOM_ROOT" || exit 1
REC=.claude/requirements.yaml
RULES=.claude/rules/requirements.md
if [ ! -f "$REC" ]; then
  echo "PASS: no record yet"
  exit 0
fi
out="$(python3 -I plugin/intent/check.py "$REC" --rules "$RULES" 2>&1)"
rc=$?
if [ "$rc" -ne 0 ]; then
  echo "FAIL: requirements record"
  echo "$out"
  exit 1
fi
echo "PASS: requirements record is clean and the rules file is current"
exit 0
