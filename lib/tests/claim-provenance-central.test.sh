#!/usr/bin/env bash
# Tests loom-claim-provenance --central and the SessionStart check built on it
# (loom-fr2i).
#
# Frank chose a nudge, not a block. Central's final replies in the main session
# transcript get the same slot reading the worker reports get. A cited command
# absent from the session's tool calls (F2) becomes a worklist line printed as
# session context. Nothing denies, and the exit code stays 0.
#
# RED: INVARIANT: given a main-session transcript whose tool calls contain no
# invocation of command C, a final reply that cites C as run produces a nudge
# line naming C, and the run still exits 0.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$LOOM_ROOT/scripts/loom-claim-provenance"
CHECK="$LOOM_ROOT/plugin/checks/35-claim-provenance.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

# rec_text TEXT / rec_tool CMD / rec_mixed TEXT CMD: one JSONL record each.
rec_text() { jq -nc --arg t "$1" '{type:"assistant",message:{content:[{type:"text",text:$t}]}}'; }
rec_tool() { jq -nc --arg c "$1" '{type:"assistant",message:{content:[{type:"tool_use",name:"Bash",input:{command:$c}}]}}'; }
rec_mixed() { jq -nc --arg t "$1" --arg c "$2" '{type:"assistant",message:{content:[{type:"text",text:$t},{type:"tool_use",name:"Bash",input:{command:$c}}]}}'; }
rec_user() { jq -nc --arg t "$1" '{type:"user",message:{content:$t}}'; }

# Session with: a sourced citation, an unsourced one, an INFERRED claim, a
# mid-turn text with a bad citation (not a final reply), and a plain reply.
BAD="$TMP/main.jsonl"
{
  rec_user "run the thing"
  rec_mixed "Checking now. It passed [go test -run Midturn -> ok]." "bash lib/tests/a.test.sh"
  rec_tool "bash lib/tests/b.test.sh"
  rec_text "The a suite is green [bash lib/tests/a.test.sh -> 3 passed]. The mutation check held [go test -run TestScan -count=1 -> 4/4]. The cause is the cache [INFERRED]."
  rec_user "thanks"
  rec_text "Done, nothing more to say."
} > "$BAD"

CLEAN="$TMP/clean.jsonl"
{
  rec_user "go"
  rec_tool "bash lib/tests/a.test.sh"
  rec_text "It's green [bash lib/tests/a.test.sh -> 3 passed]."
} > "$CLEAN"

NOSLOT="$TMP/noslot.jsonl"
{ rec_user "hi"; rec_text "Hello, no claims here."; } > "$NOSLOT"

echo "== script --central"
out="$("$SCRIPT" --central "$BAD" 2>"$TMP/err")"; rc=$?
check "exit 0 even with an unsourced citation" "[ $rc -eq 0 ]"
check "names the missing command" "printf '%s' \"\$out\" | grep -q 'go test -run TestScan -count=1'"
check "ignores the sourced citation" "! printf '%s' \"\$out\" | grep -q 'lib/tests/a.test.sh'"
check "ignores mid-turn text that carries a tool call" "! printf '%s' \"\$out\" | grep -q Midturn"
check "does not list INFERRED claims" "! printf '%s' \"\$out\" | grep -q 'the cache'"

out="$("$SCRIPT" --central "$CLEAN" 2>&1)"; rc=$?
check "clean session prints nothing and exits 0" "[ $rc -eq 0 ] && [ -z \"\$out\" ]"
out="$("$SCRIPT" --central "$NOSLOT" 2>&1)"; rc=$?
check "a reply with no slots is not a failure" "[ $rc -eq 0 ] && [ -z \"\$out\" ]"
out="$("$SCRIPT" --central "$TMP/missing.jsonl" 2>&1)"; rc=$?
check "a missing transcript is quiet and exits 0" "[ $rc -eq 0 ] && [ -z \"\$out\" ]"

echo "== SessionStart check"
run_check() { # run_check TRANSCRIPT
  printf '{"hook_event_name":"SessionStart","source":"resume","transcript_path":"%s","cwd":"%s"}' "$1" "$TMP" \
    | CLAUDE_PLUGIN_ROOT="$LOOM_ROOT/plugin" python3 -I "$CHECK"
}
out="$(run_check "$BAD")"; rc=$?
check "check prints a Provenance line for the unsourced citation" \
  "[ $rc -eq 0 ] && printf '%s' \"\$out\" | grep -q '^Provenance:' && printf '%s' \"\$out\" | grep -q 'go test -run TestScan'"
out="$(run_check "$CLEAN")"; rc=$?
check "check is silent on a clean session" "[ $rc -eq 0 ] && [ -z \"\$out\" ]"
out="$(run_check "$TMP/none.jsonl")"; rc=$?
check "check is silent when the transcript is absent" "[ $rc -eq 0 ] && [ -z \"\$out\" ]"
out="$(printf 'not json' | CLAUDE_PLUGIN_ROOT="$LOOM_ROOT/plugin" python3 -I "$CHECK")"; rc=$?
check "check fails open on a bad payload" "[ $rc -eq 0 ] && [ -z \"\$out\" ]"
check "check header validates" \
  "python3 -I $LOOM_ROOT/plugin/spine/registry.py validate $LOOM_ROOT/plugin/checks >/dev/null 2>&1"

echo "== check and script agree"
RICH="$TMP/rich.jsonl"
{
  rec_user "go"
  rec_tool "bash lib/tests/a.test.sh 2>&1 | tail -3"
  rec_tool "grep -c ' -> ' agents/x.md"
  rec_text "$(printf '%s\n' \
    '# Heading [make lint -> ok]' \
    'Tests pass [bash lib/tests/a.test.sh → 3 passed]. Lint is clean [make lint -> ok] and `[pytest -q -> 9 passed]`.' \
    'Quoted arrow ran [grep -c '"' -> '"' agents/x.md -> 0]. Elided one [grep -c '"' → '"' <same three>].' \
    'The file says so [plugin/spine/dispatch.py:12]. Unsure [INFERRED]. Hedged [INFERRED because I skimmed -> maybe].' \
    '`[go vet ./... -> clean]`' \
    '```' \
    'fenced [rm -rf nothing -> ok]' \
    '```' \
    '1. `a` → `b` → `c`' \
    '   valid_from: 2026-12-09' \
    '   evidence: cargo test -> 4 passed' \
    '   *Why*: because')"
} > "$RICH"
s_out="$("$SCRIPT" --central "$RICH" 2>/dev/null)"
c_out="$(run_check "$RICH")"
check "fixture produces nudge lines" "[ -n \"\$s_out\" ] && [ \$(printf '%s\n' \"\$s_out\" | wc -l) -ge 4 ]"
check "check output equals script output" "[ \"\$s_out\" = \"\$c_out\" ]"

echo "== check runs with only plugin/ present"
mkdir -p "$TMP/only/plugin"
cp -r "$LOOM_ROOT/plugin/checks" "$LOOM_ROOT/plugin/guards" "$TMP/only/plugin/"
o_out="$(printf '{"transcript_path":"%s"}' "$BAD" | CLAUDE_PLUGIN_ROOT="$TMP/only/plugin" python3 -I "$TMP/only/plugin/checks/35-claim-provenance.py")"
check "check works without scripts/ beside it" "printf '%s' \"\$o_out\" | grep -q 'go test -run TestScan'"
check "check imports nothing outside plugin" \
  "! grep -nE 'import subprocess|\"(scripts|hooks|lib)\"' $LOOM_ROOT/plugin/checks/35-claim-provenance.py $LOOM_ROOT/plugin/guards/provenance.py"

echo "== bounds"
BIG="$TMP/big.jsonl"
{
  rec_text "Old claim [go test -run Ancient -> ok]."
  for n in 1 2 3 4 5 6 7 8 9 10; do rec_text "Plain reply $n."; done
} > "$BIG"
out="$(run_check "$BIG")"
check "only the last 10 final replies are read" "[ -z \"\$out\" ]"
awk 'BEGIN{for(i=0;i<20000;i++) printf "[x%d -> y] ", i}' > "$TMP/reply.txt"
jq -nc --rawfile t "$TMP/reply.txt" '{type:"assistant",message:{content:[{type:"text",text:$t}]}}' > "$TMP/slots.jsonl"
start=$SECONDS
out="$(run_check "$TMP/slots.jsonl")"; rc=$?
check "a reply with 20000 slots finishes fast and exits 0" \
  "[ $rc -eq 0 ] && [ $((SECONDS - start)) -le 5 ] && [ \$(printf '%s\n' \"\$out\" | grep -c '^Provenance:') -eq 6 ]"

echo
echo "RESULTS: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
