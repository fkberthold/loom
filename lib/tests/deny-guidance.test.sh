#!/usr/bin/env bash
# Every deny guides, never flatly refuses (loom-1n9g, loom-REQ-64).
#
# Owner rule: a block gives the route to what the agent was trying, or the
# rules file to read, plus a way to report a block it thinks is wrong. The
# spine owns the report line (a file-a-bead footer on every deny). Each
# check owns its route.
#
#   1. Footer. A fixture check that exits 2 with a bare "no" must still
#      reach the agent with the file-a-bead line, for a main session, a
#      worker and a crashed fail-closed check. PostToolUse too, and
#      PostToolUseFailure once the spine handles that event. A main session
#      in a repo with no .beads is told to report to the owner. A check line
#      that already says "file a bead" gets no second one.
#   2. Guidance. lib/tests/fixtures/deny-guidance/scan.py reads every deny
#      in plugin/checks and plugin/guards (deny(), stderr.write, print to
#      stderr, message builders, names resolved through assignments). Each
#      carries a route marker or a rules pointer and stays under 300
#      characters. A raw exception or a silent exit 2 fails. Fixture checks
#      prove the scanner catches each shape.
#   3. Legacy. Any hooks/*.sh that exits 2 carries the file-a-bead line,
#      since the spine footer never reaches it.
#
# The scanner's ALLOW set holds 3 files another bead is rewriting:
# plugin/checks/05-loom-state-guard.py, plugin/checks/10-intent-apply-gate.py
# and plugin/guards/record_guard.py. The spine footer still covers them.
# Drop them from ALLOW once that rewrite lands.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DISPATCH="$LOOM_ROOT/plugin/spine/dispatch.py"
FIX="$LOOM_ROOT/lib/tests/fixtures/spine/checks"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

# setup NAME -> fresh HOME, adopted REPO, empty plugin/checks
setup() {
  T="$TMP/$1"
  mkdir -p "$T/home" "$T/repo/.git" "$T/repo/.claude" "$T/plugin/checks"
  export HOME="$T/home"
  unset CLAUDE_ENV_FILE
  REPO="$(cd "$T/repo" && pwd -P)"
  echo '{"state":"adopted"}' > "$REPO/.claude/workflow.json"
  export CLAUDE_PLUGIN_ROOT="$T/plugin"
}

# bare_check EVENT [LINE] -> a check that denies with a bare "no" (or LINE)
bare_check() {
  local line="${2:-no}"
  cat > "$T/plugin/checks/10-bare-no.sh" <<CHK
#!/usr/bin/env bash
# check: bare-no
# event: $1
# tools: Bash
# match: command ^echo bare-no
# fail: closed
# reason: Proves the spine adds the file-a-bead footer to a flat refusal.
# added: 2026-12-10, loom-1n9g
echo "$line" >&2
exit 2
CHK
  chmod +x "$T/plugin/checks/10-bare-no.sh"
}

payload() { # payload COMMAND [extra-json-members]
  python3 -I - "$@" <<PY
import json, sys
p = {"cwd": "$REPO", "session_id": "s1", "tool_name": "Bash",
     "tool_input": {"command": sys.argv[1]}}
if len(sys.argv) > 2:
    p.update(json.loads(sys.argv[2]))
print(json.dumps(p))
PY
}

run() { # run EVENT JSON -> RC, OUT, ERR
  printf '%s' "$2" | python3 -I "$DISPATCH" "$1" > "$T/out" 2> "$T/err"
  RC=$?
  OUT="$(cat "$T/out")"
  ERR="$(cat "$T/err")"
}

echo "1. spine footer"
setup main
mkdir -p "$REPO/.beads"
bare_check PreToolUse
run PreToolUse "$(payload 'echo bare-no')"
check "main: denied" '[ "$RC" = 2 ]'
check "main: file-a-bead line" 'printf "%s" "$ERR" | grep -q "file a bead"'
check "main: names bd create" 'printf "%s" "$ERR" | grep -q "bd create"'
check "main: keeps loom allow" 'printf "%s" "$ERR" | grep -q "loom allow bare-no"'

setup worker
bare_check PreToolUse
run PreToolUse "$(payload 'echo bare-no' '{"agent_id":"a1"}')"
check "worker: denied" '[ "$RC" = 2 ]'
check "worker: file-a-bead line" 'printf "%s" "$ERR" | grep -q "file a bead"'
check "worker: the main session files it" 'printf "%s" "$ERR" | grep -q "main session can file a bead"'
check "worker: not told to run bd create" '! printf "%s" "$ERR" | grep -q "bd create"'

setup crash
cp "$FIX"/30-fixture-crash-closed.sh "$T/plugin/checks/"
run PreToolUse "$(payload 'echo loom-fixture-crash')"
check "crash main: denied" '[ "$RC" = 2 ]'
check "crash main: file-a-bead line" 'printf "%s" "$ERR" | grep -q "file a bead"'
check "crash main: says retry once" 'printf "%s" "$ERR" | grep -q "Retry once"'
run PreToolUse "$(payload 'echo loom-fixture-crash' '{"agent_id":"a1"}')"
check "crash worker: file-a-bead line" 'printf "%s" "$ERR" | grep -q "file a bead"'

setup post
bare_check PostToolUse
run PostToolUse "$(payload 'echo bare-no')"
check "post: reason carries the footer" 'printf "%s" "$OUT" | python3 -I -c "
import json,sys
r=json.load(sys.stdin)[\"reason\"]
assert r.startswith(\"no\") and \"file a bead\" in r, r"'

setup nobeads
bare_check PreToolUse
run PreToolUse "$(payload 'echo bare-no')"
check "no .beads: file-a-bead line" 'printf "%s" "$ERR" | grep -q "file a bead"'
check "no .beads: reports to the owner" 'printf "%s" "$ERR" | grep -q "report it to the owner"'
check "no .beads: no bd create" '! printf "%s" "$ERR" | grep -q "bd create"'

setup once
mkdir -p "$REPO/.beads"
bare_check PreToolUse "Run x. If this is wrong, file a bead about it."
run PreToolUse "$(payload 'echo bare-no')"
check "line with its own bead line: denied" '[ "$RC" = 2 ]'
check "line with its own bead line: no second footer" '[ "$(printf "%s" "$ERR" | grep -o "file a bead" | wc -l)" = 1 ]'

if grep -q PostToolUseFailure "$DISPATCH"; then
  setup failure
  bare_check PostToolUseFailure
  run PostToolUseFailure "$(payload 'echo bare-no')"
  check "post-failure: context carries the footer" 'printf "%s" "$OUT" | grep -q "file a bead"'
else
  echo "  SKIP: post-failure (the spine has no PostToolUseFailure branch yet)"
fi

echo "2. every check's deny text guides"
SCAN="$LOOM_ROOT/lib/tests/fixtures/deny-guidance/scan.py"
FX="$TMP/scanfix"
mkdir -p "$FX/plugin/checks"
printf 'import sys\nprint("no", file=sys.stderr)\nsys.exit(2)\n' > "$FX/plugin/checks/a-print.py"
printf 'import sys\nmsg = "no"\nsys.stderr.write(msg + "\\n")\nsys.exit(2)\n' > "$FX/plugin/checks/b-var.py"
printf 'import sys\nif True:\n    sys.exit(2)\n' > "$FX/plugin/checks/c-silent.py"
printf 'import sys\ndef go():\n    msg = "Run `x` instead."\n    print(msg, file=sys.stderr)\n    sys.exit(2)\n' > "$FX/plugin/checks/d-good.py"
FX_OUT="$(python3 -I "$SCAN" "$FX")"
check "fixture: print to stderr with a bare no is caught" 'echo "$FX_OUT" | grep -q "^BAD plugin/checks/a-print.py:2: no route"'
check "fixture: message built in a variable is caught" 'echo "$FX_OUT" | grep -q "^BAD plugin/checks/b-var.py:3: no route"'
check "fixture: silent exit 2 is caught" 'echo "$FX_OUT" | grep -q "^BAD plugin/checks/c-silent.py:3: exit 2 with no message"'
check "fixture: a route in a variable passes" '! echo "$FX_OUT" | grep -q "d-good"'

SCAN_OUT="$(python3 -I "$SCAN" "$LOOM_ROOT")"
echo "$SCAN_OUT" | grep '^BAD' | sed 's/^BAD /    /'
SEEN="$(echo "$SCAN_OUT" | sed -n 's/^SEEN //p')"
check "scanner found the deny sites (saw ${SEEN:-0})" '[ "${SEEN:-0}" -ge 12 ]'
check "every deny literal names a route or rules file" '! echo "$SCAN_OUT" | grep -q "^BAD"'

echo "3. legacy hooks that exit 2 carry the bead line"
for h in "$LOOM_ROOT"/hooks/*.sh; do
  grep -Eq '^[[:space:]]*exit 2([[:space:];]|$)' "$h" || continue
  check "$(basename "$h") has the bead line" 'grep -q "file a bead" "$h"'
done

echo
echo "Results: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
