#!/usr/bin/env bash
# Fixture tests for hooks/bd-close-capture.sh prefix-regex coverage.
#
# Bead: loom-z3m.8 (retroactive filing for loom-2t7 — widen prefix class
# from [a-z][a-z0-9_]*- to [a-z][a-z0-9_-]*- so HAW-style multi-hyphen
# prefixes like `hundred-acre-woods` no longer require --force bypass).
#
# This file is intentionally narrow: prefix-shape acceptance + rejection
# of malformed bead-ID shapes. The broader matcher / bypass coverage
# lives in lib/tests/bd-close-capture.test.sh.
#
# STORE FIXTURE (loom-gp78). This file needs no palace at all. The
# bead-ID parser sits entirely UPSTREAM of the palace, so the hook is
# pointed at a palace dir that doesn't exist (LOOM_PALACE_PATH) and the
# UNVERIFIABLE report it prints names each bead it couldn't verify.
# MEMPALACE_CONFIG_DIR points at an empty temp dir too, so nothing here
# can fall through to the real config. Acceptance and rejection each keep
# a distinct observation channel:
#
#   accepted  → exit 0, "<id>: capture UNVERIFIABLE"
#   rejected  → exit 2, "Could not parse bead ID"
#
# Earlier versions pointed the hook at a dead Dolt port (loom-b76s) and
# before that at an empty ChromaDB sqlite. Both stores are retired.
#
# Gate liveness (a readable but empty palace still BLOCKS) is pinned in
# lib/tests/bd-close-capture.test.sh section 3, which is where the
# fixture palace lives.
#
# Run:  bash lib/tests/bd-close-capture-prefix.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HOOK="$LOOM_ROOT/hooks/bd-close-capture.sh"

# Lib ladder (loom-8ztk): make the hook under test load THIS checkout's
# lib/, not the installed symlinks into MAIN.
export LOOM_TEST_LIB_DIR="$LOOM_ROOT/lib"

passed=0
failed=0

pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

# A palace dir that doesn't exist, and a config dir with no config.json.
TMP_ROOT=$(mktemp -d)
MISSING_PALACE="$TMP_ROOT/no-such-palace"
export MEMPALACE_CONFIG_DIR="$TMP_ROOT/no-config"

run_hook() {
  local proj="$1" cmd="$2"
  local bdb="${3:-$NULL_BD}"
  local payload
  payload=$(printf '{"tool_name":"Bash","tool_input":{"command":%s}}' \
    "$(printf '%s' "$cmd" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')")
  (cd "$proj" && BD_BIN="$bdb" LOOM_PALACE_PATH="$MISSING_PALACE" \
    bash "$HOOK" <<<"$payload" 2>&1)
}

# ---------------------------------------------------------------------------
# Fixtures (empty bd stub + full-mode project)
# ---------------------------------------------------------------------------

mk_bd_stub() {
  local memories_text="$1"
  local f; f=$(mktemp)
  cat > "$f" <<EOF
#!/usr/bin/env bash
if [ "\$1" = "memories" ]; then
  printf '%s\n' "$memories_text"
  exit 0
fi
exit 0
EOF
  chmod +x "$f"
  echo "$f"
}

mk_proj_full() {
  local dir; dir=$(mktemp -d)
  mkdir -p "$dir/.claude"
  echo '{"v":1,"mode":"full"}' > "$dir/.claude/workflow.json"
  echo "$dir"
}

NULL_BD=$(mk_bd_stub "No memories matching")
PROJ=$(mk_proj_full)

trap 'rm -rf "$PROJ" "$NULL_BD" "$TMP_ROOT"' EXIT

# ---------------------------------------------------------------------------
# 1. Accept — prefix shapes the regex MUST tolerate
# ---------------------------------------------------------------------------
#
# "Accept" here means: the bead-ID regex parses the token and the hook
# carries it through to the matcher report. Grepping the report for the
# bead ID confirms the regex accepted it.

echo "==> 1. Accepted prefix shapes (regex MUST tolerate)"

# Underscore prefix — liza_base-style projects.
out=$(run_hook "$PROJ" 'bd close liza_base-xxx'); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qE 'liza_base-xxx: capture UNVERIFIABLE'; then
  pass "underscore prefix (liza_base-xxx) accepted by regex"
else
  fail "underscore prefix rejected" "$out"
fi

# Hyphen prefix — HAW-style projects (hundred-acre-woods). The regression
# loom-z3m.8 / loom-2t7 fixes: prior regex [a-z][a-z0-9_]*- rejected
# hyphens in the prefix class.
out=$(run_hook "$PROJ" 'bd close hundred-acre-woods-xxx'); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qE 'hundred-acre-woods-xxx: capture UNVERIFIABLE'; then
  pass "hyphen prefix (hundred-acre-woods-xxx) accepted by regex (loom-z3m.8)"
else
  fail "hyphen prefix still rejected — regex regression" "$out"
fi

# Single-letter prefix — minimal prefix the regex must still allow
# (`[a-z][a-z0-9_-]*-` permits the leading [a-z] alone).
out=$(run_hook "$PROJ" 'bd close a-xxx'); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qE 'a-xxx: capture UNVERIFIABLE'; then
  pass "single-letter prefix (a-xxx) accepted by regex"
else
  fail "single-letter prefix rejected" "$out"
fi

# ---------------------------------------------------------------------------
# 2. Reject — malformed bead-ID shapes the regex MUST refuse
# ---------------------------------------------------------------------------
#
# When no token matches the bead-ID regex, the hook hits the "bare
# `bd close`" branch and emits the "Could not parse bead ID" header.
# That branch runs before the palace is ever consulted, so it hard-blocks
# whether or not a palace is readable.

echo "==> 2. Rejected shapes (regex MUST refuse)"

# No suffix at all — `foo-` has no hash-suffix component.
out=$(run_hook "$PROJ" 'bd close foo-'); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'Could not parse bead ID'; then
  pass "no-suffix shape (foo-) rejected — distinct parse-error block"
else
  fail "no-suffix shape (foo-) leaked through" "$out"
fi

# Suffix too short — `foo-ab` has only 2 chars after the final hyphen
# but the regex requires {3,}.
out=$(run_hook "$PROJ" 'bd close foo-ab'); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'Could not parse bead ID'; then
  pass "suffix-too-short shape (foo-ab, 2 chars) rejected — {3,} guard"
else
  fail "2-char suffix passed regex (suffix-length guard regressed)" "$out"
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
