#!/usr/bin/env bash
# Fixture tests for plugin/checks/16-askuserquestion-option-cap.py (loom-42cw.9,
# ported from hooks/askuserquestion-option-cap.sh in loom-27ft.2).
#
# The gate half of D7, from the decision-routing design cycle
# (drawer_loom_decisions_97b8a01aa8d18d7a32e86c2d). D3 caps an ask at two
# authored options and reads a third as a diagnosis rather than a style
# problem, so the check has nothing for a human to weigh in on and gates
# instead of nudging (docs/explanation/gate-dont-advise.md).
#
# RED contract, D7's L3 spec verbatim:
#   Given an AskUserQuestion call carrying three or more authored options
#   When  the PreToolUse check evaluates it
#   Then  the call is refused with exit 2 and the diagnosis is named
#
# The cap is PER QUESTION, not per call. D3 rests on choice-set findings
# (the attraction effect in numeric attribute matrices, and the repulsion
# result in Frederick, Lee and Baskin 2014), and a set is one question's
# option list. Two questions of two options each are two decisions, so
# they pass.
#
# Run:  bash lib/tests/askuserquestion-option-cap.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export LOOM_TEST_LIB_DIR="$LOOM_ROOT/lib"

HOOK="$LOOM_ROOT/plugin/checks/16-askuserquestion-option-cap.py"
SNIPPET="$LOOM_ROOT/settings.snippet.json"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

if [ ! -e "$HOOK" ]; then
  fail "plugin/checks/16-askuserquestion-option-cap.py exists" "not found at $HOOK"
  echo ""
  echo "Tests: $passed passed, $failed failed"
  exit 1
fi

TMP="$(mktemp -d)"
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT
# The check loads the rule records, which keep a cache under HOME. Point HOME
# at the temp dir so the run never writes the live ~/.loom.
export HOME="$TMP/home"
mkdir -p "$HOME"

ERR="$TMP/stderr"

# ---------------------------------------------------------------------
# Payload builders. `ask N [N...]` builds an AskUserQuestion payload with
# one question per argument, carrying that many authored options.
# ---------------------------------------------------------------------
ask() {
  local qs="" q n i opts
  for n in "$@"; do
    opts=""
    for ((i = 1; i <= n; i++)); do
      [ -n "$opts" ] && opts="$opts,"
      opts="$opts{\"label\":\"opt$i\",\"description\":\"option $i\"}"
    done
    q="{\"question\":\"which one\",\"header\":\"Pick\",\"multiSelect\":false,\"options\":[$opts]}"
    [ -n "$qs" ] && qs="$qs,"
    qs="$qs$q"
  done
  printf '{"tool_name":"AskUserQuestion","tool_input":{"questions":[%s]}}' "$qs"
}

# run <payload> [VAR=VAL ...] — feed the payload on stdin, capture stderr
# in $ERR, echo nothing, return the check's exit code.
run() {
  local payload="$1"; shift
  : > "$ERR"
  printf '%s' "$payload" | env "$@" python3 -I "$HOOK" 2>"$ERR" >/dev/null
}

expect_rc() {
  local want="$1" desc="$2" payload="$3"; shift 3
  run "$payload" "$@"
  local rc=$?
  if [ "$rc" -eq "$want" ]; then
    pass "$desc (rc=$rc)"
  else
    fail "$desc: expected rc=$want, got rc=$rc" "$(cat "$ERR")"
  fi
}

# ---------------------------------------------------------------------
echo "==> 1. RED contract: three or more authored options are refused"
# ---------------------------------------------------------------------

expect_rc 2 "three options refused" "$(ask 3)"

run "$(ask 3)"
msg="$(cat "$ERR")"

if echo "$msg" | grep -qi "research"; then
  pass "refusal names the research branch of the diagnosis"
else
  fail "refusal does not name the research branch" "$msg"
fi

if echo "$msg" | grep -qi "more than one problem"; then
  pass "refusal names the more-than-one-problem branch of the diagnosis"
else
  fail "refusal does not name the more-than-one-problem branch" "$msg"
fi

if echo "$msg" | grep -qE '3 (authored )?options'; then
  pass "refusal reports the count it counted"
else
  fail "refusal does not report the option count" "$msg"
fi

# The count is read off the payload, not hardcoded at the cap.
run "$(ask 6)"
if grep -qE '6 (authored )?options' "$ERR"; then
  pass "refusal reports 6 for a six-option call"
else
  fail "refusal does not report the real count for a six-option call" "$(cat "$ERR")"
fi

expect_rc 2 "four options refused"  "$(ask 4)"
expect_rc 2 "six options refused"   "$(ask 6)"

# ---------------------------------------------------------------------
echo "==> 2. At or under the cap, the call passes through"
# ---------------------------------------------------------------------

expect_rc 0 "two options allowed" "$(ask 2)"
expect_rc 0 "one option allowed"  "$(ask 1)"
expect_rc 0 "empty options array allowed" "$(ask 0)"
expect_rc 0 "options key absent allowed" \
  '{"tool_name":"AskUserQuestion","tool_input":{"questions":[{"question":"q"}]}}'
expect_rc 0 "questions key absent allowed" \
  '{"tool_name":"AskUserQuestion","tool_input":{}}'

# ---------------------------------------------------------------------
echo "==> 3. The cap is per question, not per call"
# ---------------------------------------------------------------------

expect_rc 0 "two questions of two options each allowed" "$(ask 2 2)"
expect_rc 2 "two questions, one carrying three, refused" "$(ask 2 3)"
expect_rc 2 "three questions, the last carrying five, refused" "$(ask 1 2 5)"

# ---------------------------------------------------------------------
echo "==> 4. Passthrough and fail-open"
# ---------------------------------------------------------------------

expect_rc 0 "a Bash call carrying the same shape is not this check's business" \
  '{"tool_name":"Bash","tool_input":{"questions":[{"options":[1,2,3,4]}]}}'
expect_rc 0 "an Edit call passes through" \
  '{"tool_name":"Edit","tool_input":{"file_path":"/tmp/x"}}'
expect_rc 0 "malformed JSON fails open" '{"tool_name":"AskUserQuestion",'
expect_rc 0 "empty stdin fails open" ''
expect_rc 0 "a JSON array rather than an object fails open" '[1,2,3]'
expect_rc 0 "a questions value that isn't a list fails open" \
  '{"tool_name":"AskUserQuestion","tool_input":{"questions":"x"}}'
expect_rc 0 "an options value that isn't a list is not counted" \
  '{"tool_name":"AskUserQuestion","tool_input":{"questions":[{"options":"abcd"}]}}'

# ---------------------------------------------------------------------
echo "==> 5. The deny is one line"
# ---------------------------------------------------------------------

run "$(ask 3)"
if [ "$(wc -l < "$ERR")" -eq 1 ]; then
  pass "deny is a single stderr line"
else
  fail "deny is not one line" "$(cat "$ERR")"
fi

# ---------------------------------------------------------------------
echo "==> 6. LOOM_ASKUSERQUESTION_OPTION_CAP_SKIP is ignored"
# ---------------------------------------------------------------------

# `loom allow` is the escape, so no value of the variable lets a call through.
for val in 1 yes true 0 ""; do
  expect_rc 2 "SKIP=[$val] does not bypass" \
    "$(ask 3)" "LOOM_ASKUSERQUESTION_OPTION_CAP_SKIP=$val"
done
if ! grep -q "SKIP" "$ERR"; then
  pass "deny line carries no skip-variable advice"
else
  fail "deny line advertises a skip variable" "$(cat "$ERR")"
fi

# ---------------------------------------------------------------------
echo "==> 7. Shipping surface"
# ---------------------------------------------------------------------

if [ -x "$HOOK" ]; then
  pass "check file carries the executable bit"
else
  fail "check file is not executable" "$(ls -l "$HOOK")"
fi

if python3 -I "$LOOM_ROOT/plugin/spine/registry.py" validate "$LOOM_ROOT/plugin/checks"; then
  pass "plugin/checks headers validate"
else
  fail "a check header in plugin/checks is invalid"
fi

if ! grep -q 'askuserquestion-option-cap' "$SNIPPET"; then
  pass "settings.snippet.json no longer registers the retired bash hook"
else
  fail "settings.snippet.json still names the retired bash hook" \
    "$(grep -n 'askuserquestion-option-cap' "$SNIPPET")"
fi

if [ ! -e "$LOOM_ROOT/hooks/askuserquestion-option-cap.sh" ]; then
  pass "hooks/askuserquestion-option-cap.sh is gone"
else
  fail "hooks/askuserquestion-option-cap.sh still exists"
fi

# ---------------------------------------------------------------------
echo "==> 8. Through the spine dispatcher (plugin/spine/dispatch.py)"
# ---------------------------------------------------------------------

T="$TMP/dispatch"
mkdir -p "$T/home" "$T/plugin/checks" "$T/repo/.git" "$T/repo/.claude"
echo '{"state":"adopted"}' > "$T/repo/.claude/workflow.json"
cp "$LOOM_ROOT/plugin/checks/16-askuserquestion-option-cap.py" "$T/plugin/checks/"
cp -r "$LOOM_ROOT/plugin/guards" "$T/plugin/guards"
# The check takes its text from the intent records, so it needs the rulebook
# and the rules core beside it. Without them it fails open.
for d in intent rules rulesys; do cp -r "$LOOM_ROOT/plugin/$d" "$T/plugin/$d"; done
payload=$(python3 -c '
import json, sys
d = json.loads(sys.argv[1])
d.update({"cwd": sys.argv[2], "session_id": "s1"})
print(json.dumps(d))
' "$(ask 3)" "$(realpath "$T/repo")")
out=$(printf '%s' "$payload" | HOME="$T/home" CLAUDE_PLUGIN_ROOT="$T/plugin" python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" PreToolUse 2>&1 >/dev/null); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q "Loom check askuserquestion-option-cap blocked this"; then
  pass "dispatch.py denies a three-option AskUserQuestion"
else
  fail "dispatch.py did not deny. rc=$rc" "$out"
fi

# ---------------------------------------------------------------------
echo "==> 9. A rulebook that can't load fails open and says so in the log"
# ---------------------------------------------------------------------

B="$TMP/broken"
mkdir -p "$B/home" "$B/plugin/checks"
cp "$LOOM_ROOT/plugin/checks/16-askuserquestion-option-cap.py" "$B/plugin/checks/"
cp -r "$LOOM_ROOT/plugin/guards" "$B/plugin/guards"
cp -r "$LOOM_ROOT/plugin/spine" "$B/plugin/spine"
# No intent/, rules/ or rulesys/ beside the check, so the rulebook can't load.
printf '%s' "$(ask 3)" | HOME="$B/home" LOOM_REPO_KEY=brokenkey \
  python3 -I "$B/plugin/checks/16-askuserquestion-option-cap.py" 2>/dev/null >/dev/null
rc=$?
logf="$B/home/.loom/logs/brokenkey/hooks.jsonl"
if [ "$rc" -eq 0 ] && grep -q '"check": "askuserquestion-option-cap"' "$logf" 2>/dev/null \
   && grep -q '"kind": "error"' "$logf" 2>/dev/null; then
  pass "an unloadable rulebook exits 0 and logs one error row"
else
  fail "no fail-open error row. rc=$rc" "$(cat "$logf" 2>&1)"
fi

# ---------------------------------------------------------------------
echo ""
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
