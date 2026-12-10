#!/usr/bin/env bash
# loom-de3s: the 'BOTH the worktree and main' leak check is central-only.
# A dispatched worker can't reach main (the isolation harness refuses
# 'git -C'), so every place that says it must label it central-side and
# point at the worker-side form.
#
# Run:  bash lib/tests/leak-check-central-scope.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); }

for f in CLAUDE.md skills/bead-lifecycle-shell/SKILL.md; do
  # Flatten wrapped lines so the phrase and its label sit in one string.
  flat="$(tr '\n' ' ' < "$LOOM_ROOT/$f" | tr -s ' ')"
  # The sentence holding the phrase, plus the one after it.
  ctx="$(printf '%s' "$flat" | grep -oE '.{0,200}in BOTH the worktree and[ ]+main.{0,400}')"
  if [ -z "$ctx" ]; then
    fail "$f: phrase not found (update this test if the wording moved)"
    continue
  fi
  if printf '%s' "$ctx" | grep -qiE 'central-side'; then
    pass "$f: 'BOTH' form is labelled central-side"
  else
    fail "$f: 'BOTH' form is not labelled central-side"
  fi
  if printf '%s' "$ctx" | grep -q 'git diff --stat main HEAD' \
     && printf '%s' "$ctx" | grep -q 'git show main:<path>'; then
    pass "$f: points at the worker-side form"
  else
    fail "$f: missing worker-side pointer (git diff --stat main HEAD, git show main:<path>)"
  fi
done

echo
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
