#!/usr/bin/env bash
# Parity test for the source/test path classifier (loom-27ft.3).
#
# lib/loom-hook-helpers.sh keeps loom_path_class because dispatch-nudge.sh
# still uses it. plugin/guards/pathclass.py is the copy the main-checkout-edit-guard
# check uses, since a marketplace install carries only plugin/. This test runs both
# on every row of lib/tests/fixtures/pathclass.tsv and checks both against the
# row's expected class. Bash is the oracle. A row where the two copies differ on
# purpose carries a fifth column with the Python class (see below). Drop this test
# when dispatch-nudge is ported or retired (loom-ltnw).
#
# Row format, tab separated, lines starting with # are comments:
#   runtime  path  expected-class
#   @body    path  expected-class  constitution-text  [python-class]
# A runtime of "-" means no constitution. Any other runtime is written as
# language.runtime. "@body" writes the fourth column as the whole constitution,
# with \n, \t and \r escapes. Bash reads a constitution with yq. The Python reader
# models plain block mappings only, and a shape it doesn't model falls back to the
# widened glob set on purpose, even when yq parses it. Those rows (flow style,
# block scalars, anchors, duplicate keys and the like) name the Python class in the
# fifth column. Nothing else may differ.
#
# Rows that need a constitution need yq on the bash side. Without yq the bash
# half of those rows is skipped and the count is printed. Python still runs.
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

HAVE_YQ=1
command -v yq >/dev/null 2>&1 || HAVE_YQ=0
skipped=0
diverged=0

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

# One start dir per runtime value or body, each with its own constitution.
dir_for() {
  local rt="$1" body="${2:-}" d
  d=$(mktemp -d "$T/d.XXXXXX")
  if [ "$rt" = "@body" ]; then
    mkdir -p "$d/.claude"
    printf '%b' "$body" > "$d/.claude/project-constitution.md"
  elif [ "$rt" != "-" ]; then
    mkdir -p "$d/.claude"
    printf -- '---\nlanguage:\n  runtime: %s\n  version: ""\n---\nbody\n' "$rt" > "$d/.claude/project-constitution.md"
  fi
  printf '%s' "$d"
}

bash_class() {
  (cd "$2" && bash -c '. "$LOOM_TEST_LIB_DIR/loom-hook-helpers.sh"; loom_path_class "$1" "$2"' _ "$1" "$2" 2>&1)
}
py_class() {
  python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
from guards import pathclass
print(pathclass.path_class(sys.argv[2], sys.argv[3]))
' "$LOOM_ROOT/plugin" "$1" "$2" 2>&1
}

rows=0
while IFS=$'\t' read -r rt path expected body pyexp; do
  case "$rt" in ''|'#'*) continue ;; esac
  rows=$((rows + 1))
  d=$(dir_for "$rt" "$body")
  p=$(py_class "$path" "$d")
  want_py="${pyexp:-$expected}"
  if [ "$p" != "$want_py" ]; then
    fail "python said '$p', fixture expects '$want_py' for runtime=$rt path=$path body=$body"
    continue
  fi
  if [ "$rt" != "-" ] && [ "$HAVE_YQ" -eq 0 ]; then
    skipped=$((skipped + 1))
    pass
    continue
  fi
  b=$(bash_class "$path" "$d")
  if [ "$b" != "$expected" ]; then
    fail "bash said '$b', fixture expects '$expected' for runtime=$rt path=$path body=$body"
  elif [ -n "$pyexp" ]; then
    diverged=$((diverged + 1))
    pass
  elif [ "$b" != "$p" ]; then
    fail "bash and python differ for runtime=$rt path=$path body=$body" "bash=$b python=$p"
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

# The walk-up is logical, like bash's cd and pwd. A symlinked start dir walks up
# its own parents, not its target's. A start dir that doesn't exist gives "".
d=$(dir_for go)
mkdir -p "$d/sub"
ln -s "$d/sub" "$T/linked"
rt_bash() { (. "$LOOM_TEST_LIB_DIR/loom-hook-helpers.sh"; loom_project_runtime "$1"); }
rt_py() {
  python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
from guards import pathclass
print(pathclass.project_runtime(sys.argv[2]))
' "$LOOM_ROOT/plugin" "$1"
}
for start in "$T/linked" "$d/sub" "$T/does-not-exist"; do
  p=$(rt_py "$start")
  if [ "$HAVE_YQ" -eq 1 ]; then
    b=$(rt_bash "$start")
    if [ "$b" = "$p" ]; then pass; else fail "project_runtime differs for $start" "bash=[$b] python=[$p]"; fi
  fi
done
if [ "$(rt_py "$T/linked")" = "" ] && [ "$(rt_py "$d/sub")" = "go" ] && [ "$(rt_py "$T/does-not-exist")" = "" ]; then
  pass
else
  fail "logical walk-up or missing start dir wrong"
fi

if [ "$rows" -lt 100 ]; then fail "fixture read only $rows rows"; fi

echo "Rows: $rows. Skipped the bash half of $skipped rows (no yq). Intentional divergences: $diverged."
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ] || exit 1
