#!/usr/bin/env bash
# Tests the spine dispatcher run loop, log and status line (loom-4xuv).
# shellcheck disable=SC2034  # variables are read inside eval strings
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DISPATCH="$LOOM_ROOT/plugin/spine/dispatch.py"
FIX="$LOOM_ROOT/lib/tests/fixtures/spine/checks"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0
ALL_STDOUT="$TMP/all-stdout"
: > "$ALL_STDOUT"

ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

# setup NAME STATE FIXTURE... -> sets HOME, repo, PLUGIN, KEY
setup() {
  local name="$1" st="$2"
  shift 2
  T="$TMP/$name"
  mkdir -p "$T/home" "$T/repo/.git" "$T/plugin/checks"
  export HOME="$T/home"
  unset CLAUDE_ENV_FILE
  REPO="$(cd "$T/repo" && pwd -P)"
  if [ "$st" = "adopted" ]; then
    mkdir -p "$REPO/.claude"
    echo '{"state":"adopted"}' > "$REPO/.claude/workflow.json"
  fi
  local f
  for f in "$@"; do cp "$FIX/$f"-*.sh "$T/plugin/checks/"; done
  export CLAUDE_PLUGIN_ROOT="$T/plugin"
  KEY="$(python3 -I "$LOOM_ROOT/plugin/spine/state.py" "$REPO" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["repo_key"] or "")')"
  LOG="$HOME/.loom/logs/$KEY/hooks.jsonl"
}

# run EVENT JSON -> RC, OUT, ERR
run() {
  printf '%s' "$2" | python3 -I "$DISPATCH" "$1" > "$T/out" 2> "$T/err"
  RC=$?
  OUT="$(cat "$T/out")"
  ERR="$(cat "$T/err")"
  cat "$T/out" >> "$ALL_STDOUT"
}

# jq-free helpers over the log. count FIELD VALUE... via python
logcount() { # logcount kind=check outcome=deny
  python3 -I - "$LOG" "$@" <<'PY'
import json, sys
path, conds = sys.argv[1], [a.split("=", 1) for a in sys.argv[2:]]
n = 0
try:
    for line in open(path):
        r = json.loads(line)
        if all(str(r.get(k)) == v for k, v in conds):
            n += 1
except OSError:
    pass
print(n)
PY
}

payload() { # payload TOOL KEY VALUE [extra-json-members]
  python3 -I - "$@" <<PY
import json, sys
tool, key, val = sys.argv[1:4]
p = {"cwd": "$REPO", "session_id": "s1", "tool_name": tool, "tool_input": {key: val}}
if len(sys.argv) > 4:
    p.update(json.loads(sys.argv[4]))
print(json.dumps(p))
PY
}

echo "off_repo_silent"
setup off off 10 11
OFFDIR="$T/notarepo"; mkdir -p "$OFFDIR"
run PreToolUse "{\"cwd\":\"$OFFDIR\",\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"echo loom-fixture-deny\"}}"
check "off exit 0" '[ "$RC" = 0 ]'
check "off silent" '[ -z "$OUT" ] && [ -z "$ERR" ]'
check "off writes no ~/.loom" '[ ! -e "$HOME/.loom" ]'
run PreToolUse "$(payload Bash command 'echo loom-fixture-deny')"
check "unadopted repo silent" '[ "$RC" = 0 ] && [ -z "$OUT" ] && [ -z "$ERR" ] && [ ! -e "$HOME/.loom" ]'

echo "first_deny_wins"
setup deny adopted 10 11
run PreToolUse "$(payload Bash command 'echo loom-fixture-deny')"
check "exit 2" '[ "$RC" = 2 ]'
check "names fixture-deny" 'echo "$ERR" | grep -q "Loom check fixture-deny blocked this. Use echo loom-fixture-ok instead."'
check "does not name deny-two" '! echo "$ERR" | grep -q fixture-deny-two'
check "main deny text" 'echo "$ERR" | grep -q "If you think the check is wrong here, ask the owner. Name the check and say why. If they agree, they type \`loom allow fixture-deny\`. Then run \`loom exception fixture-deny --last-deny\` and retry once."'
check "one deny record" '[ "$(logcount kind=check outcome=deny)" = 1 ]'
check "no deny-two record" '[ "$(logcount check=fixture-deny-two)" = 0 ]'
check "call record deny" '[ "$(logcount kind=call outcome=deny)" = 1 ]'

echo "worker_deny_text"
setup worker adopted 10
run PreToolUse "$(payload Bash command 'echo loom-fixture-deny' '{"agent_id":"a1"}')"
check "worker text" 'echo "$ERR" | grep -q "You'"'"'re a worker"'
check "worker not asked to run exception" '! echo "$ERR" | grep -q "loom exception"'
check "agent logged" '[ "$(logcount kind=call agent=a1)" = 1 ]'

echo "context_merged"
setup ctx adopted 20 21
run PreToolUse "$(payload Edit file_path "$REPO/notes/a.md")"
check "exit 0" '[ "$RC" = 0 ]'
check "both texts" 'printf "%s" "$OUT" | python3 -I -c "
import json,sys
o=json.load(sys.stdin)[\"hookSpecificOutput\"]
assert o[\"hookEventName\"]==\"PreToolUse\"
c=o[\"additionalContext\"]
assert c==\"fixture context one\n\nfixture context two\", repr(c)"'

echo "no_match_one_record"
setup nomatch adopted 10 20
run PreToolUse "$(payload Bash command 'ls')"
check "exit 0 silent" '[ "$RC" = 0 ] && [ -z "$OUT" ]'
check "one call pass" '[ "$(logcount kind=call outcome=pass)" = 1 ]'
check "zero check records" '[ "$(logcount kind=check)" = 0 ]'
check "one record total" '[ "$(wc -l < "$LOG")" = 1 ]'

echo "crash_closed_denies"
setup crashc adopted 30
run PreToolUse "$(payload Bash command 'echo loom-fixture-crash')"
check "exit 2" '[ "$RC" = 2 ]'
check "crash text" 'echo "$ERR" | grep -q "Check fixture-crash-closed crashed, so this call is blocked. Retry once, then report it with the command and the last lines of the Loom log."'
check "error record" '[ "$(logcount kind=error check=fixture-crash-closed)" = 1 ]'

echo "crash_open_allows_logs_error"
setup crasho adopted 31
run PreToolUse "$(payload Bash command 'echo loom-fixture-crash')"
check "exit 0" '[ "$RC" = 0 ]'
check "error record" '[ "$(logcount kind=error check=fixture-crash-open)" = 1 ]'
check "check outcome error" '[ "$(logcount kind=check outcome=error)" = 1 ]'
check "call outcome error" '[ "$(logcount kind=call outcome=error)" = 1 ]'

echo "sessionstart_budget"
setup budget adopted 50 51
run SessionStart "{\"cwd\":\"$REPO\",\"session_id\":\"s1\",\"source\":\"startup\"}"
check "exit 0" '[ "$RC" = 0 ]'
CTX="$(printf '%s' "$OUT" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["hookSpecificOutput"]["additionalContext"], end="")')"
check "under 9000" '[ "${#CTX}" -le 9000 ]'
check "starts with status" '[ "${CTX#Loom: adopted. Checks: 2.}" != "$CTX" ]'
B200="$(printf '%0200d' 0 | tr 0 b)"
check "50 whole" '[[ "$CTX" == *"$B200"* ]]'
check "cut pointer" '[[ "$CTX" == *"[cut, full text in "* ]]'
SAVED="$HOME/.loom/state/$KEY/session-start/fixture-big.txt"
check "saved 12000" '[ -f "$SAVED" ] && [ "$(wc -c < "$SAVED")" -ge 12000 ] && [ "$(wc -c < "$SAVED")" -le 12001 ]'
check "50 saved" '[ -f "$HOME/.loom/state/$KEY/session-start/fixture-banner.txt" ]'
check "marker written" '[ -f "$HOME/.loom/state/$KEY/last-session-start" ]'

echo "sessionstart_reports_errors"
setup errs adopted 50
mkdir -p "$HOME/.loom/state/$KEY" "$(dirname "$LOG")"
: > "$HOME/.loom/state/$KEY/last-session-start"
sleep 1.1
echo "{\"kind\":\"error\",\"check\":\"x\",\"error\":\"boom\",\"ts\":\"$(date -u +%Y-%m-%dT%H:%M:%S.000Z)\"}" >> "$LOG"
sleep 0.05
run SessionStart "{\"cwd\":\"$REPO\",\"session_id\":\"s1\"}"
check "1 hook error in line" 'printf "%s" "$OUT" | grep -q "1 hook error since the last session. Run loom-hook-report."'
run SessionStart "{\"cwd\":\"$REPO\",\"session_id\":\"s1\"}"
check "marker rewritten, errors gone" '! printf "%s" "$OUT" | grep -q "hook errors* since"'

echo "guest_personal_env_file"
setup guest off
mkdir -p "$REPO/.claude"
echo '{"guest":{"active":true,"bd_mode":"personal"}}' > "$REPO/.claude/workflow.json"
KEY="$(python3 -I "$LOOM_ROOT/plugin/spine/state.py" "$REPO" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["repo_key"])')"
export CLAUDE_ENV_FILE="$T/envfile"
run SessionStart "{\"cwd\":\"$REPO\",\"session_id\":\"s1\"}"
check "env file export" 'grep -qxF "export BEADS_DIR=$HOME/.loom/guests/$KEY/.beads" "$T/envfile"'
check "status says guest" 'printf "%s" "$OUT" | grep -q "Loom: guest."'
unset CLAUDE_ENV_FILE

echo "non_json_stdin_fails_open"
setup nonjson adopted 10
(cd "$REPO" && printf 'nope' | python3 -I "$DISPATCH" PreToolUse > "$T/out" 2> "$T/err"); RC=$?
check "exit 0 silent" '[ "$RC" = 0 ] && [ ! -s "$T/out" ] && [ ! -s "$T/err" ]'
check "one error under the repo key" '[ "$(logcount kind=error check=_dispatcher)" = 1 ]'
check "nothing under _unknown" '[ ! -e "$HOME/.loom/logs/_unknown" ]'
setup nonjsonoff off 10
mkdir -p "$T/plain"
(cd "$T/plain" && printf 'nope' | python3 -I "$DISPATCH" PreToolUse > "$T/out" 2> "$T/err"); RC=$?
check "off dir: exit 0 silent, writes nothing" '[ "$RC" = 0 ] && [ ! -s "$T/out" ] && [ ! -s "$T/err" ] && [ ! -e "$HOME/.loom" ]'

echo "crash_closed_worker_text"
setup crashw adopted 30
run PreToolUse "$(payload Bash command 'echo loom-fixture-crash' '{"agent_id":"a1"}')"
check "exit 2" '[ "$RC" = 2 ]'
check "worker version and crashed" 'echo "$ERR" | grep -q "You'"'"'re a worker" && echo "$ERR" | grep -q "crashed"'

echo "log_write_failure_keeps_deny"
setup nolog adopted 10
mkdir -p "$HOME/.loom/logs"
: > "$HOME/.loom/logs/$KEY"
run PreToolUse "$(payload Bash command 'echo loom-fixture-deny')"
check "deny survives unwritable log" '[ "$RC" = 2 ] && echo "$ERR" | grep -q "Loom check fixture-deny blocked this."'
setup nolog2 adopted 30
mkdir -p "$HOME/.loom/logs"
: > "$HOME/.loom/logs/$KEY"
run PreToolUse "$(payload Bash command 'echo loom-fixture-crash')"
check "crash deny survives unwritable log" '[ "$RC" = 2 ] && echo "$ERR" | grep -q "crashed"'
setup nolog3 adopted 50
mkdir -p "$HOME/.loom/logs" "$HOME/.loom/state"
: > "$HOME/.loom/logs/$KEY"
: > "$HOME/.loom/state/$KEY"
run SessionStart "{\"cwd\":\"$REPO\",\"session_id\":\"s1\"}"
check "status line survives unwritable log and state" '[ "$RC" = 0 ] && printf "%s" "$OUT" | grep -q "Loom: adopted. Checks: 1."'

echo "huge_payload"
setup huge adopted 10
python3 -I - "$REPO" > "$T/huge.json" <<'PY'
import json, sys
print(json.dumps({"cwd": sys.argv[1], "session_id": "s1", "tool_name": "Bash",
                  "tool_input": {"command": "ls"}, "tool_response": {"stdout": "x" * (5 * 1024 * 1024)}}))
PY
START=$(date +%s)
python3 -I "$DISPATCH" PostToolUse < "$T/huge.json" > "$T/out" 2> "$T/err"
RC=$?
cat "$T/out" >> "$ALL_STDOUT"
END=$(date +%s)
check "huge exit 0" '[ "$RC" = 0 ]'
check "huge under 5s" '[ $((END - START)) -lt 5 ]'
check "huge no stdout" '[ ! -s "$T/out" ]'

echo "odd_payload_shapes"
setup odd adopted 10
run PreToolUse "{\"cwd\":\"$REPO\",\"tool_name\":7,\"tool_input\":\"str\"}"
check "non-str tool_name fails open without error" '[ "$RC" = 0 ] && [ "$(logcount kind=error)" = 0 ]'
run PreToolUse "[1,2]"
check "array payload is non-JSON error path" '[ "$RC" = 0 ] && [ -z "$OUT" ]'

echo "post_deny_blocks"
setup post adopted
cat > "$T/plugin/checks/10-post-deny.sh" <<'CHK'
#!/usr/bin/env bash
# check: post-deny
# event: PostToolUse
# tools: Bash
# fail: open
# reason: Proves a PostToolUse deny becomes a block decision.
# added: 2026-11-28, spine Task 4
echo "Too noisy." >&2
exit 2
CHK
chmod +x "$T/plugin/checks/10-post-deny.sh"
run PostToolUse "$(payload Bash command ls)"
check "post exit 0" '[ "$RC" = 0 ]'
check "post block json" 'printf "%s" "$OUT" | python3 -I -c "
import json,sys
o=json.load(sys.stdin)
assert o[\"decision\"]==\"block\" and o[\"reason\"].startswith(\"Too noisy. If you think\") and \"file a bead\" in o[\"reason\"], o"'

echo "exception_allows_once"
setup exc adopted 10
EXC_TR="$T/s1.jsonl"
printf '%s\n' '{"type":"user","origin":{"kind":"human"},"promptSource":"typed","timestamp":"2000-01-01T00:00:00.000Z","message":{"role":"user","content":"hello"}}' > "$EXC_TR"
EXC_P="$(payload Bash command 'echo loom-fixture-deny' "{\"transcript_path\":\"$EXC_TR\"}")"
run PreToolUse "$EXC_P"
check "first try denied" '[ "$RC" = 2 ]'
OUTCLI="$(CLAUDE_CODE_SESSION_ID=s1 python3 -I "$LOOM_ROOT/plugin/spine/exceptions.py" add --repo-key "$KEY" --check fixture-deny --last-deny)"
check "cli prints recorded" '[ "$OUTCLI" = "Recorded. Retry the call once." ]'
sleep 0.05
python3 -I - "$EXC_TR" >> "$EXC_TR" <<'PY'
import json, datetime
t = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
print(json.dumps({"type":"user","origin":{"kind":"human"},"promptSource":"typed","timestamp":t,"message":{"role":"user","content":"loom allow fixture-deny"}}))
PY
run PreToolUse "$EXC_P"
check "retry exits 0" '[ "$RC" = 0 ] && [ -z "$ERR" ]'
check "exception record" '[ "$(logcount kind=check outcome=exception check=fixture-deny)" = 1 ]'
run PreToolUse "$EXC_P"
check "third try denied" '[ "$RC" = 2 ]'
python3 -I "$LOOM_ROOT/plugin/spine/exceptions.py" add --repo-key "$KEY" --check no-such --last-deny 2> "$T/cliurr"; CRC=$?
check "unknown check exits 2" '[ "$CRC" = 2 ] && grep -qx "No Loom check named no-such." "$T/cliurr"'

echo "worker_exception_uses_main_transcript"
setup wex adopted 10
mkdir -p "$T/tr/s1/subagents"
MAIN_TR="$T/tr/s1.jsonl"
WTR="$T/tr/s1/subagents/agent-x.jsonl"
printf '%s\n' '{"type":"user","origin":{"kind":"human"},"promptSource":"typed","timestamp":"2000-01-01T00:00:00.000Z","message":{"role":"user","content":"hello"}}' > "$MAIN_TR"
: > "$WTR"
WP="$(payload Bash command 'echo loom-fixture-deny' "{\"agent_id\":\"a1\",\"transcript_path\":\"$WTR\"}")"
run PreToolUse "$WP"
check "worker denied" '[ "$RC" = 2 ]'
CLAUDE_CODE_SESSION_ID=s1 python3 -I "$LOOM_ROOT/plugin/spine/exceptions.py" add --repo-key "$KEY" --check fixture-deny --last-deny > /dev/null
sleep 0.05
python3 -I - >> "$MAIN_TR" <<'PY'
import json, datetime
t = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
print(json.dumps({"type":"user","origin":{"kind":"human"},"promptSource":"typed","timestamp":t,"message":{"role":"user","content":"loom allow fixture-deny"}}))
PY
run PreToolUse "$WP"
check "worker retry exits 0" '[ "$RC" = 0 ]'

echo "env_skip_ignored"
setup envskip adopted 10
LOOM_EDIT_WRITE_GUARD_SKIP=1 LOOM_FIXTURE_DENY_SKIP=1 run PreToolUse "$(payload Bash command 'echo loom-fixture-deny')"
check "still denied" '[ "$RC" = 2 ]'

echo "never_allow_decision"
check "no permissionDecision in any stdout" '! grep -q permissionDecision "$ALL_STDOUT"'

echo
echo "Results: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
