#!/usr/bin/env bash
# The live-state guard lists only rules-cache entries a test run could have
# written: those whose area path sits in a temp dir or in this checkout
# (loom-myg3). A live session's entry for another repo must not trip it.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
export LOOM_LIVE_HOME="$T/home"
mkdir -p "$LOOM_LIVE_HOME/.loom/cache/rules"
# shellcheck source=live-state-guard.sh
. "$LOOM_ROOT/lib/tests/live-state-guard.sh"
PASS=0; FAIL=0
ok() { PASS=$((PASS+1)); echo "  PASS: $1"; }
no() { FAIL=$((FAIL+1)); echo "  FAIL: $1"; }
entry() { printf '{"deps": [["%s", [1, 2]]], "data": {}}' "$2" >"$LOOM_LIVE_HOME/.loom/cache/rules/$1.json"; }

before="$(live_witness_snapshot "$LOOM_ROOT")"
entry live1 "/home/someone/other-repo/rules/memory.json"
after="$(live_witness_snapshot "$LOOM_ROOT")"
if [ "$before" = "$after" ]; then ok "an entry for another repo is ignored"; else no "an entry for another repo is ignored"; fi

entry test1 "$(python3 -I -c 'import tempfile;print(tempfile.gettempdir())')/x/rules/fixture.json"
after="$(live_witness_snapshot "$LOOM_ROOT")"
if [ "$before" != "$after" ]; then ok "an entry keyed to a temp dir is caught"; else no "an entry keyed to a temp dir is caught"; fi

before="$after"
entry here1 "$LOOM_ROOT/plugin/rules/memory.json"
after="$(live_witness_snapshot "$LOOM_ROOT")"
if [ "$before" != "$after" ]; then ok "an entry keyed into this checkout is caught"; else no "an entry keyed into this checkout is caught"; fi
echo "Tests: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
