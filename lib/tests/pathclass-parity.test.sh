#!/usr/bin/env bash
# Parity test for the source/test path classifier (loom-27ft.3).
#
# lib/loom-hook-helpers.sh keeps loom_path_class because dispatch-nudge.sh
# still uses it. plugin/guards/pathclass.py is the copy the main-checkout-edit-guard
# check uses, since a marketplace install carries only plugin/. This test runs both
# on every row of lib/tests/fixtures/pathclass.tsv and checks both against the
# row's expected class. Bash is the oracle. The Python reader asks yq for the
# front matter the same way bash does, so the two agree on every row. Drop this
# test when dispatch-nudge is ported or retired (loom-ltnw).
#
# Row format, tab separated, lines starting with # are comments:
#   runtime  path  expected-class
#   @body    path  expected-class  constitution-text
# A runtime of "-" means no constitution. Any other runtime is written as
# language.runtime. "@body" writes the fourth column as the whole constitution,
# with \n, \t and \r escapes. The expected class is what bash gives with yq on
# PATH. A second pass runs the constitution rows with yq off PATH. Then both
# copies fall back, and they must still agree with each other.

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export LOOM_TEST_LIB_DIR="$LOOM_ROOT/lib"
FIXTURE="$LOOM_ROOT/lib/tests/fixtures/pathclass.tsv"

passed=0
failed=0
pass() { passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

command -v yq >/dev/null 2>&1 || { echo "FAIL: yq is not on PATH, so this test has no oracle"; exit 1; }
PY=$(command -v python3)
ENV_BIN=$(command -v env)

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

# ENVPRE is empty for the normal pass. The no-yq pass sets it to run both
# classifiers with a PATH that has no yq on it.
ENVPRE=()
bash_class() {
  (cd "$2" && "${ENVPRE[@]}" "$BASH" -c '. "$LOOM_TEST_LIB_DIR/loom-hook-helpers.sh"; loom_path_class "$1" "$2"' _ "$1" "$2" 2>&1)
}
py_class() {
  "${ENVPRE[@]}" "$PY" -I -c '
import sys
sys.path.insert(0, sys.argv[1])
from guards import pathclass
print(pathclass.path_class(sys.argv[2], sys.argv[3]))
' "$LOOM_ROOT/plugin" "$1" "$2" 2>&1
}

rows=0
while IFS=$'\t' read -r rt path expected body; do
  case "$rt" in ''|'#'*) continue ;; esac
  rows=$((rows + 1))
  d=$(dir_for "$rt" "$body")
  b=$(bash_class "$path" "$d")
  p=$(py_class "$path" "$d")
  if [ "$b" != "$expected" ]; then
    fail "bash said '$b', fixture expects '$expected' for runtime=$rt path=$path body=$body"
  elif [ "$b" != "$p" ]; then
    fail "bash and python differ for runtime=$rt path=$path body=$body" "bash=$b python=$p"
  else
    pass
  fi
done < "$FIXTURE"

# Second pass: yq off PATH. Both copies fall back to the widened glob set, so a
# constitution row classifies as it would with no constitution. They must agree
# with each other and with the fallback class for the same path.
NOYQ=$(mktemp -d "$T/noyq.XXXXXX")
nofallback=$(mktemp -d "$T/nofb.XXXXXX")
noyq_rows=0
while IFS=$'\t' read -r rt path expected body; do
  case "$rt" in ''|'#'*|-) continue ;; esac
  noyq_rows=$((noyq_rows + 1))
  d=$(dir_for "$rt" "$body")
  ENVPRE=("$ENV_BIN" "PATH=$NOYQ")
  b=$(bash_class "$path" "$d")
  p=$(py_class "$path" "$d")
  ENVPRE=()
  want=$(bash_class "$path" "$nofallback")
  if [ "$b" != "$p" ] || [ "$b" != "$want" ]; then
    fail "without yq: runtime=$rt path=$path body=$body" "bash=$b python=$p fallback=$want"
  else
    pass
  fi
done < "$FIXTURE"
if [ "$noyq_rows" -lt 50 ]; then fail "no-yq pass read only $noyq_rows rows"; fi

# The constitution is found by walking up from the start dir.
d=$(dir_for python)
mkdir -p "$d/sub/deeper"
b=$(cd "$d/sub/deeper" && bash -c '. "$LOOM_TEST_LIB_DIR/loom-hook-helpers.sh"; loom_path_class "$1" "$2"' _ "pkg/test_mod.py" "$d/sub/deeper")
p=$(py_class "pkg/test_mod.py" "$d/sub/deeper")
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
  b=$(rt_bash "$start")
  if [ "$b" = "$p" ]; then pass; else fail "project_runtime differs for $start" "bash=[$b] python=[$p]"; fi
done
if [ "$(rt_py "$T/linked")" = "" ] && [ "$(rt_py "$d/sub")" = "go" ] && [ "$(rt_py "$T/does-not-exist")" = "" ]; then
  pass
else
  fail "logical walk-up or missing start dir wrong"
fi

if [ "$rows" -lt 100 ]; then fail "fixture read only $rows rows"; fi

echo "Rows: $rows with yq, $noyq_rows without yq."
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ] || exit 1
