#!/usr/bin/env bash
# Regression test for the recurring "broken-link-in-docs" bug class.
#
# Symptom: a markdown link in docs/ points at a target outside the
# docs tree (or at a stale filename). mkdocs --strict promotes the
# warning to an error and Deploy docs CI goes red.
#
# Family lineage:
#   - loom-59w (2026-05-15): bd-remember-guest-guard.md → loom-guest.md
#     (stale filename, target file existed under different name)
#   - loom-tx7 (2026-05-19, this bead): edit-after-failure-guard.md
#     → ../../../skills/bead-lifecycle-shell/SKILL.md (target outside
#     docs/ tree, mkdocs can't resolve)
#
# This test runs `mkdocs build --strict` and asserts rc=0. Any future
# instance of the family fails this test before reaching CI.
#
# Run:  bash lib/tests/docs-mkdocs-strict.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

passed=0
failed=0

. "$LOOM_ROOT/lib/tests/tool-preflight.sh"
# A missing mkdocs fails the run. It no longer skips green (loom-fu1p).
loom_test_require mkdocs || exit 0
loom_test_require mkdocs-material || exit 0
loom_test_require mkdocs-include-markdown-plugin || exit 0

cd "$LOOM_ROOT"

build_output=$(mkdocs build --strict 2>&1)
rc=$?

if [ "$rc" -eq 0 ]; then
  echo "  PASS: mkdocs build --strict exits 0"
  passed=$((passed + 1))
else
  echo "  FAIL: mkdocs build --strict exited $rc"
  echo "$build_output" | grep -E 'WARNING|ERROR|Aborted' | sed 's/^/    /'
  failed=$((failed + 1))
fi

# The loom-tx7 instance assertion went with edit-after-failure-guard.md,
# which loom-ltnw retired. The strict build above still covers the family.

echo ""
echo "Results: $passed passed, $failed failed"

[ "$failed" -eq 0 ]
