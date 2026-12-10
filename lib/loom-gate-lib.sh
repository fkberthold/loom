#!/usr/bin/env bash
# lib/loom-gate-lib.sh (loom-66ye)
#
# Shared helper for the downstream-path drift gates. Sourced by
# lib/tests/downstream-script-invocation.test.sh (canonical owner) and
# lib/tests/convention-drift-gates.test.sh (gates 1 and 3), so the list
# and the matcher live in one place and can't drift apart.
#
# Provides:
#   GLOBAL_ONLY            space-separated helper basenames that must use
#                          the installed global path (~/.claude/scripts/X)
#   GLOBAL_ALT             the same names joined with `|` for a regex
#   loom_gate_bare_scan F  prints "<file>:<lineno>:<line>" per bare
#                          `scripts/<GLOBAL_ONLY>` reference in file F.
#                          Empty output means clean.
#
# loom-docs-catalogue and loom-docs-gen are deliberately NOT in
# GLOBAL_ONLY. They are loom-repo-scoped (the pre-push hook guards them
# behind `[ -x scripts/... ]`, nothing scaffolds them downstream), so the
# bare repo-relative form is correct for them.

GLOBAL_ONLY="loom-fanout-detect loom-stage-spend loom-preflight loom-guest loom-mine-history loom-audit-resolve loom-rebase-worktree loom-worktree-python loom-seam-scan loom-retro-prescan loom-doctor loom-docs-serving-check loom-print-deploy-hint loom-claim-provenance loom-drift-resolve"

GLOBAL_ALT="$(echo "$GLOBAL_ONLY" | tr ' ' '|')"

# The `[^/.~]` negated class matches the bare form and skips every
# accepted prefixed form. Each puts a `/`, `.` or `~` right before
# `scripts/`: `~/.claude/scripts/X`, `$HOME/.claude/scripts/X`,
# `.claude/scripts/X` and `loom/scripts/X`. The two `grep -v` filters
# are belt-and-suspenders for lines carrying an accepted form anywhere.
# `[~]` is a bracketed literal tilde, so shellcheck SC2088 doesn't apply.
# shellcheck disable=SC2016  # grep pattern, not an expansion
loom_gate_bare_scan() {
  local f="$1"
  grep -nE "(^|[^/.~])scripts/($GLOBAL_ALT)" "$f" 2>/dev/null \
    | grep -vE '\.claude/scripts' \
    | grep -vE '[~]/\.claude|\$HOME/\.claude' \
    | sed "s#^#$f:#"
}
