#!/usr/bin/env bash
# Docs must not describe confirm-gates the loom-42cw epic removed (loom-262e).
# Each case greps one page for the stale phrase and fails if it is still there.
#
# Run:  bash lib/tests/docs-confirm-gates.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
passed=0
failed=0

assert_absent() {
  local name="$1" file="$2" pattern="$3"
  if grep -n -E "$pattern" "$LOOM_ROOT/$file" >/dev/null 2>&1; then
    echo "  FAIL: $name"
    grep -n -E "$pattern" "$LOOM_ROOT/$file" | sed 's/^/    /'
    failed=$((failed + 1))
  else
    echo "  PASS: $name"
    passed=$((passed + 1))
  fi
}

assert_absent "loom-adopt reference has no confirm beat" \
  docs/reference/loom-adopt.md 'announce → confirm|\*\*Confirm\.\*\*|yes / skip / stop|announce/confirm beat|`confirm` beat|per-phase checkpoint requires'
assert_absent "brownfield how-to has no per-phase confirmation" \
  docs/how-to/adopt-a-brownfield-project.md 'pausing for your confirmation|yes / skip / stop|per-phase confirm|Answer `yes`'
assert_absent "resync how-to does not promise a per-file approve prompt from the skill" \
  docs/how-to/resync-managed-project.md 'Approve, skip, or quit'
assert_absent "getting-started does not say you approve drafts" \
  docs/tutorials/getting-started.md 'Approve drafts'
assert_absent "run-dispatch-middle does not say the detector proposes a wave to you" \
  docs/how-to/run-dispatch-middle.md 'proposes a wave'

echo "RESULTS: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
