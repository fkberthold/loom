#!/usr/bin/env bash
# loom-fu1p: a missing tool refuses, it never skips green (loom-REQ-61).
#
# Covers script/test's tool preflight and the per-file refusal. Builds a
# PATH that holds every tool except jq (symlinks from `command -v` dirs,
# since NixOS keeps bash and coreutils outside /usr/bin), then checks:
#   1. script/test exits non-zero, names jq with an install command and
#      runs no test file.
#   2. A test file run directly with jq missing fails instead of SKIP.
#   3. LOOM_TEST_ALLOW_MISSING=jq turns both into a loud SKIP and lets
#      script/test run.
#   4. The docs-mkdocs-strict test refuses when mkdocs is missing.
#   5. No test file still prints a passing "SKIP: <tool> ... not
#      available/installed" for a tool the preflight covers.
#
# Run:  bash lib/tests/tool-preflight.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export LOOM_TEST_LIB_DIR="$LOOM_ROOT/lib"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# make_path <dir> <tool-to-leave-out>: symlink every tool the suite needs.
make_path() {
  local dir="$1" omit="$2" t src
  mkdir -p "$dir"
  for t in bash sh env dirname head grep sed cat mktemp rm mkdir ln \
           python3 git bd mkdocs yq jq shellcheck zsh; do
    [ "$t" = "$omit" ] && continue
    src=$(command -v "$t" 2>/dev/null) || continue
    ln -sf "$src" "$dir/$t"
  done
}

NOJQ="$TMP/nojq"
make_path "$NOJQ" jq
NOMKDOCS="$TMP/nomkdocs"
make_path "$NOMKDOCS" mkdocs

# A fixture suite dir so the allowed case never runs the real suite.
FIX="$TMP/fixture"
mkdir -p "$FIX"
printf '#!/usr/bin/env bash\necho "  PASS: fixture"\nexit 0\n' > "$FIX/ok.test.sh"

echo "==> 1. script/test with jq missing refuses before running any test"
out=$(cd "$LOOM_ROOT" && PATH="$NOJQ" LOOM_TEST_DIR="$FIX" bash script/test </dev/null 2>&1); rc=$?
if [ "$rc" -ne 0 ]; then pass "exits non-zero (rc=$rc)"; else fail "exit was 0 with jq missing" "$out"; fi
if echo "$out" | grep -q '^MISSING: jq\. Install: '; then
  pass "names jq with an install command"
else
  fail "no 'MISSING: jq. Install: ...' line" "$out"
fi
if echo "$out" | grep -q 'ran .* test file'; then
  fail "tests ran despite the missing tool" "$out"
else
  pass "no test file ran"
fi

echo "==> 2. a test file run directly refuses when its tool is missing"
out=$(cd "$LOOM_ROOT" && PATH="$NOJQ" bash lib/tests/find-hook-dups.test.sh </dev/null 2>&1); rc=$?
if [ "$rc" -ne 0 ] && echo "$out" | grep -q 'FAIL: jq is missing'; then
  pass "find-hook-dups.test.sh fails with an install hint"
else
  fail "find-hook-dups.test.sh did not refuse (rc=$rc)" "$out"
fi

echo "==> 3. LOOM_TEST_ALLOW_MISSING=jq is the explicit opt-out"
out=$(cd "$LOOM_ROOT" && PATH="$NOJQ" LOOM_TEST_ALLOW_MISSING=jq LOOM_TEST_DIR="$FIX" bash script/test </dev/null 2>&1); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -q 'SKIP (allowed by LOOM_TEST_ALLOW_MISSING): jq'; then
  pass "script/test runs, with a loud SKIP line for jq"
else
  fail "allowed jq did not run script/test (rc=$rc)" "$out"
fi
out=$(cd "$LOOM_ROOT" && PATH="$NOJQ" LOOM_TEST_ALLOW_MISSING=jq bash lib/tests/find-hook-dups.test.sh </dev/null 2>&1); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -q 'SKIP (allowed by LOOM_TEST_ALLOW_MISSING): jq'; then
  pass "direct run skips loudly and exits 0"
else
  fail "allowed jq direct run (rc=$rc)" "$out"
fi
out=$(cd "$LOOM_ROOT" && PATH="$NOJQ" LOOM_TEST_ALLOW_MISSING=yq bash lib/tests/find-hook-dups.test.sh </dev/null 2>&1); rc=$?
if [ "$rc" -ne 0 ]; then
  pass "allowing a different tool does not allow jq"
else
  fail "LOOM_TEST_ALLOW_MISSING=yq let a jq-less run pass" "$out"
fi

echo "==> 4. docs-mkdocs-strict refuses when mkdocs is missing"
out=$(cd "$LOOM_ROOT" && PATH="$NOMKDOCS" bash lib/tests/docs-mkdocs-strict.test.sh </dev/null 2>&1); rc=$?
if [ "$rc" -ne 0 ] && echo "$out" | grep -q 'uv tool install mkdocs'; then
  pass "fails and prints the mkdocs install command"
else
  fail "docs-mkdocs-strict did not refuse (rc=$rc)" "$out"
fi

echo "==> 5. no test file skips green for a missing preflight tool"
bad=$(cd "$LOOM_ROOT" && grep -nE '^\s*echo ".*SKIP: (jq|mkdocs|python3|shellcheck|zsh|bd)( binary)? (not|unavailable)' lib/tests/*.test.sh | grep -v 'lib/tests/tool-preflight.test.sh')
if [ -z "$bad" ]; then
  pass "no hard-coded SKIP-for-missing-tool lines remain"
else
  fail "SKIP-for-missing-tool paths remain" "$bad"
fi

echo ""
echo "Results: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
