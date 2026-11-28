#!/usr/bin/env bash
# Tests for lib/loom-bd-env.sh — BEADS_DIR resolution for guest mode.
#
# Resolution rules (Option A: bd respects BEADS_DIR env var):
#   - Non-guest:                       BEADS_DIR is NOT exported (cwd discovery wins)
#   - Guest + bd_mode=host:            BEADS_DIR is NOT exported (host's tracker via cwd)
#   - Guest + bd_mode=personal:        BEADS_DIR=$HOME/.loom/guests/<repo-key>/.beads
#   - Guest + bd_mode=none:            BEADS_DIR is NOT exported (no bd at all)
#
# The guest state is set up with workflow_config_guest_on (the helper
# below), the same lib call the old loom-guest script made. Personal mode
# also runs `bd init` against the external workspace so `BEADS_DIR`
# resolution has a populated db waiting for it.
#
# Run:  bash lib/tests/bd-resolve.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LIB="$LOOM_ROOT/lib/loom-bd-env.sh"
# shellcheck source=/dev/null
. "$LOOM_ROOT/lib/workflow-config.sh"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

# Make a tmp dir set up as a git repo with .claude/ and the workflow.json.
mk_repo() {
  local d
  d=$(mktemp -d)
  (cd "$d" && git init -q)
  mkdir -p "$d/.claude"
  printf '{"v": 1, "mode": "full"}\n' > "$d/.claude/workflow.json"
  printf '%s' "$d"
}

mk_repo_with_host_bd() {
  local d
  d=$(mk_repo)
  mkdir -p "$d/.beads"
  printf '%s' "$d"
}

# Turn guest mode on in $1 with bd mode $2 (host|personal|none).
guest_on() {
  local d="$1" mode="$2" key base sha8
  base=$(basename "$d")
  sha8=$(printf '%s' "$d" | sha1sum | cut -c1-8)
  key="$base-$sha8"
  (cd "$d" && workflow_config_guest_on "$mode" "$key" >/dev/null 2>&1)
  if [ "$mode" = personal ] && command -v bd >/dev/null 2>&1; then
    mkdir -p "$HOME/.loom/guests/$key"
    (cd "$HOME/.loom/guests/$key" && BD_NON_INTERACTIVE=1 bd init \
      --non-interactive --skip-hooks --skip-agents --role maintainer \
      --prefix "guest-$key" >/dev/null 2>&1) || true
  fi
}

# Source the lib in a subshell rooted at $1 (cwd) and echo BEADS_DIR (or
# empty). Pre-existing BEADS_DIR is cleared before sourcing.
resolve_in() {
  local cwd="$1"
  (
    cd "$cwd"
    unset BEADS_DIR
    # shellcheck source=/dev/null
    . "$LIB"
    loom_bd_env_apply
    printf '%s' "${BEADS_DIR:-}"
  )
}

# ---------------------------------------------------------------------------
# Tests for loom-bd-env.sh
# ---------------------------------------------------------------------------

# Test 1: lib file exists and is sourceable
if [ -f "$LIB" ]; then
  pass "lib/loom-bd-env.sh exists"
else
  fail "lib/loom-bd-env.sh exists" "expected at $LIB"
fi

# Test 2: non-guest mode → BEADS_DIR not set (empty)
repo=$(mk_repo_with_host_bd)
got=$(resolve_in "$repo")
if [ -z "$got" ]; then
  pass "non-guest: BEADS_DIR not exported"
else
  fail "non-guest: BEADS_DIR not exported" "got: $got"
fi
rm -rf "$repo"

# Test 3: guest + bd_mode=host → BEADS_DIR not set (cwd discovery wins)
repo=$(mk_repo_with_host_bd)
guest_on "$repo" host
got=$(resolve_in "$repo")
if [ -z "$got" ]; then
  pass "guest + host bd_mode: BEADS_DIR not exported"
else
  fail "guest + host bd_mode: BEADS_DIR not exported" "got: $got"
fi
rm -rf "$repo"

# Test 4: guest + bd_mode=personal → BEADS_DIR points at external workspace
repo=$(mk_repo)
HOME_BACKUP="$HOME"
export HOME="$(mktemp -d)"
guest_on "$repo" personal
repo_key=$(jq -r '.guest.repo_key' "$repo/.claude/workflow.json" 2>/dev/null)
expected="$HOME/.loom/guests/$repo_key/.beads"
got=$(resolve_in "$repo")
if [ "$got" = "$expected" ]; then
  pass "guest + personal bd_mode: BEADS_DIR=$expected"
else
  fail "guest + personal bd_mode: BEADS_DIR" "got=$got expected=$expected"
fi
rm -rf "$HOME"
export HOME="$HOME_BACKUP"
rm -rf "$repo"

# Test 5: guest + bd_mode=none → BEADS_DIR not set
repo=$(mk_repo)
guest_on "$repo" none
got=$(resolve_in "$repo")
if [ -z "$got" ]; then
  pass "guest + no-bd mode: BEADS_DIR not exported"
else
  fail "guest + no-bd mode: BEADS_DIR not exported" "got: $got"
fi
rm -rf "$repo"

# Test 7: end-to-end — after a personal-beads guest setup, sourcing the env lib and
# running `bd where` reports the external workspace, NOT the cwd's host
# tracker (if any). This is the load-bearing assertion of the whole bead.
if command -v bd >/dev/null 2>&1; then
  repo=$(mk_repo_with_host_bd)
  HOME_BACKUP="$HOME"
  export HOME="$(mktemp -d)"
  guest_on "$repo" personal
  repo_key=$(jq -r '.guest.repo_key' "$repo/.claude/workflow.json" 2>/dev/null)
  expected="$HOME/.loom/guests/$repo_key/.beads"
  out=$(
    cd "$repo"
    unset BEADS_DIR
    # shellcheck source=/dev/null
    . "$LIB"
    loom_bd_env_apply
    bd where 2>&1
  )
  # bd where echoes the workspace dir on the first line.
  first=$(printf '%s\n' "$out" | head -n1)
  if [ "$first" = "$expected" ]; then
    pass "end-to-end: bd where → external workspace under BEADS_DIR"
  else
    fail "end-to-end: bd where → external workspace under BEADS_DIR" \
         "first=$first expected=$expected full=$out"
  fi
  rm -rf "$HOME"
  export HOME="$HOME_BACKUP"
  rm -rf "$repo"
else
  echo "  SKIP: bd binary unavailable (end-to-end test)"
fi

# Test 8: `loom_bd_env_apply` does not clobber an externally-set BEADS_DIR
# when in non-guest mode. Caller's BEADS_DIR wins.
repo=$(mk_repo_with_host_bd)
got=$(
  cd "$repo"
  export BEADS_DIR=/tmp/explicit-from-caller
  # shellcheck source=/dev/null
  . "$LIB"
  loom_bd_env_apply
  printf '%s' "${BEADS_DIR:-}"
)
if [ "$got" = "/tmp/explicit-from-caller" ]; then
  pass "non-guest: caller's BEADS_DIR is preserved"
else
  fail "non-guest: caller's BEADS_DIR is preserved" "got=$got"
fi
rm -rf "$repo"

# ---------------------------------------------------------------------------

echo
echo "Results: $passed passed, $failed failed"
[ $failed -eq 0 ]
