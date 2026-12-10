#!/usr/bin/env bash
# Parity test for the source/test path classifier (loom-27ft.3).
#
# lib/loom-hook-helpers.sh keeps loom_path_class because dispatch-nudge.sh
# still uses it. plugin/guards/pathclass.py is the copy the main-checkout-edit-guard
# check uses, since a marketplace install carries only plugin/. This test runs both
# on every row of lib/tests/fixtures/pathclass.tsv and fails on any difference. It
# also checks both against the row's expected class. Drop it when dispatch-nudge is
# ported or retired (loom-ltnw).
#
# Run:  bash lib/tests/pathclass-parity.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export LOOM_TEST_LIB_DIR="$LOOM_ROOT/lib"
FIXTURE="$LOOM_ROOT/lib/tests/fixtures/pathclass.tsv"

passed=0
failed=0
pass() { passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

if ! command -v yq >/dev/null 2>&1; then
  echo "SKIP: yq is not on PATH, so the bash classifier can't read a constitution"
  exit 0
fi

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

# One start dir per runtime value, each with its own constitution.
dir_for() {
  local rt="$1" d
  if [ "$rt" = "-" ]; then
    d="$T/none"
    mkdir -p "$d"
  else
    d="$T/rt-$(printf '%s' "$rt" | tr -c 'A-Za-z0-9\n' '_')"
    mkdir -p "$d/.claude"
    printf -- '---\nlanguage:\n  runtime: %s\n  version: ""\n---\nbody\n' "$rt" > "$d/.claude/project-constitution.md"
  fi
  printf '%s' "$d"
}

rows=0
while IFS=$'\t' read -r rt path expected; do
  case "$rt" in ''|'#'*) continue ;; esac
  rows=$((rows + 1))
  d=$(dir_for "$rt")
  b=$(cd "$d" && bash -c '. "$LOOM_TEST_LIB_DIR/loom-hook-helpers.sh"; loom_path_class "$1" "$2"' _ "$path" "$d" 2>&1)
  p=$(cd "$d" && python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
from guards import pathclass
print(pathclass.path_class(sys.argv[2], sys.argv[3]))
' "$LOOM_ROOT/plugin" "$path" "$d" 2>&1)
  if [ "$b" != "$p" ]; then
    fail "bash and python differ for runtime=$rt path=$path" "bash=$b python=$p"
  elif [ "$b" != "$expected" ]; then
    fail "both said '$b', fixture expects '$expected' for runtime=$rt path=$path"
  else
    pass
  fi
done < "$FIXTURE"

# The constitution is found by walking up from the start dir.
d=$(dir_for python)
mkdir -p "$d/sub/deeper"
b=$(cd "$d/sub/deeper" && bash -c '. "$LOOM_TEST_LIB_DIR/loom-hook-helpers.sh"; loom_path_class "$1" "$2"' _ "pkg/test_mod.py" "$d/sub/deeper")
p=$(python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
from guards import pathclass
print(pathclass.path_class(sys.argv[2], sys.argv[3]))
' "$LOOM_ROOT/plugin" "pkg/test_mod.py" "$d/sub/deeper" 2>&1)
if [ "$b" = "$p" ] && [ "$b" = "test" ]; then pass; else fail "walk-up differs" "bash=$b python=$p"; fi

if [ "$rows" -lt 50 ]; then fail "fixture read only $rows rows"; fi

echo "Rows: $rows. Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ] || exit 1
