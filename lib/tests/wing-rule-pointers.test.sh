#!/usr/bin/env bash
# Pins the one-line wing rule at every prose site that names or derives a
# project wing (loom-sbpi). The rule is settled in loom-rnoh and stated in
# .claude/rules/loom-process.md (Memory). An improvising agent at one of
# these sites must not pick its own rule.
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

RULE="base name in lowercase, with \`-\` turned to \`_\`"
SITES=(
  skills/explore/SKILL.md
  skills/design-a-cycle/SKILL.md
  skills/session-startup/SKILL.md
  agents/bug-family-researcher.md
  agents/drawer-author.md
  templates/design-doc/DESIGN-DOC.md.template
  templates/exploration/EXPLORATION.md.template
)

pass=0
fail=0
for f in "${SITES[@]}"; do
  if grep -qF -- "$RULE" "$f"; then
    pass=$((pass + 1))
  else
    echo "FAIL: $f lacks the wing rule text"
    fail=$((fail + 1))
  fi
  if grep -qF -- "loom-wing-resolve" "$f"; then
    echo "FAIL: $f names the resolver script path"
    fail=$((fail + 1))
  fi
done

if grep -qF -- "$RULE" .claude/rules/loom-process.md; then
  pass=$((pass + 1))
else
  echo "FAIL: loom-process.md no longer states the rule"
  fail=$((fail + 1))
fi

echo "wing-rule-pointers: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
