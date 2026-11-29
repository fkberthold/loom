#!/usr/bin/env bash
# Tests rules assembly, the name gate and rules drift in the status line (loom-4xuv).
# shellcheck disable=SC2034  # variables are read inside eval strings
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RULES="$LOOM_ROOT/plugin/spine/rules.py"
DISPATCH="$LOOM_ROOT/plugin/spine/dispatch.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

echo "check_gate"
python3 -I "$RULES" check > "$TMP/out" 2> "$TMP/err"; RC=$?
check "check exits 0 on shipped sections" '[ "$RC" = 0 ]'
python3 -I "$RULES" assemble > "$TMP/asm"; RC=$?
check "assembled rules teach no marker only a missing detector reads" '! grep -q AUTOFAN "$TMP/asm"'
check "header names the bootstrap page" 'grep -q "loom-plugin.md#adopted-repos-travel" "$TMP/asm"'
check "assemble prints the header" '[ "$RC" = 0 ] && head -1 "$TMP/asm" | grep -qx "# Loom process rules"'
mkdir -p "$TMP/bad/rules/sections"
printf '<!-- piece: x -->\nRun /explore and scripts/loom-fanout-detect.\n' > "$TMP/bad/rules/sections/10-x.md"
python3 -I "$RULES" check --plugin-root "$TMP/bad" > "$TMP/out" 2> "$TMP/err"; RC=$?
check "check exits 1 on unreturned names" '[ "$RC" = 1 ]'
check "check lists both names" "cat \"\$TMP/out\" \"\$TMP/err\" | grep -q explore && cat \"\$TMP/out\" \"\$TMP/err\" | grep -q loom-fanout-detect"

echo "drift"
export HOME="$TMP/home"
unset CLAUDE_ENV_FILE
mkdir -p "$HOME" "$TMP/repo/.git" "$TMP/repo/.claude" "$TMP/plugin/checks"
REPO="$(cd "$TMP/repo" && pwd -P)"
echo '{"state":"adopted"}' > "$REPO/.claude/workflow.json"
export CLAUDE_PLUGIN_ROOT="$TMP/plugin"
ss() { printf '{"cwd":"%s","session_id":"s1"}' "$REPO" | python3 -I "$DISPATCH" SessionStart; }
MSG="Loom's rules file is out of date. Ask the owner to run loom adopt."
OUT="$(ss)"
check "missing rules file counts as out of date" 'printf "%s" "$OUT" | grep -qF "$MSG"'
mkdir -p "$REPO/.claude/rules"
python3 -I "$RULES" assemble > "$REPO/.claude/rules/loom-process.md"
OUT="$(ss)"
check "current rules file adds no drift issue" '! printf "%s" "$OUT" | grep -q "out of date"'
sed -i '0,/Planning/s//Planninh/' "$REPO/.claude/rules/loom-process.md"
OUT="$(ss)"
check "one changed byte adds the drift issue" 'printf "%s" "$OUT" | grep -qF "$MSG"'

echo ""
echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
