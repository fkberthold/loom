#!/usr/bin/env bash
# Fixture tests for plugin/checks/08-main-checkout-edit-guard.py (ported from
# hooks/main-checkout-edit-guard.sh in loom-27ft.3).
#
# THE GAP THIS CLOSES. plugin/checks/07-edit-write-pwd-guard.py (loom-ymc) is inert
# from the main checkout BY DESIGN: it models the WORKER->MAIN leak, where cwd
# sits in a worktree and the target path escapes it. The INVERSE, central
# sitting in the MAIN checkout and hand-editing main when the work belongs in
# a worktree (loom-vr6k), was covered by nothing.
#
# Live instance: 2026-07-24 in liza_base, central wrote a P0 bug's RED test
# directly into the main checkout, and the user had to say "put it on a
# working tree" on the very next bead.
#
# RED contract (from the bead):
#   INVARIANT: an Edit/Write/MultiEdit whose target resolves inside the MAIN
#   checkout (not a linked worktree) while at least one bead is in_progress
#   AND whose path is source/test-eligible exits 2 with one line that names
#   the expected worktree path and the recovery command. *.md / docs/ / *.json
#   targets pass through. No in_progress bead passes through. The check runs
#   only when LOOM_STATE is adopted. LOOM_MAIN_CHECKOUT_GUARD_SKIP is ignored.
#
# Run:  bash lib/tests/main-checkout-edit-guard.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HOOK="$LOOM_ROOT/plugin/checks/08-main-checkout-edit-guard.py"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

# --------------------------------------------------------------------
# Fixture: a plain git repo (the "main checkout") plus a linked
# worktree, and a stub `bd` on PATH whose `list --status=in_progress`
# output is controlled per-case. The stub prints what real bd 1.3 prints:
# a JSON array for --json, "No issues found." (rc 0) for an empty text
# listing. BD_RC makes it exit non-zero after printing. BD_SLEEP delays it.
#
# mk_fixture <space-separated in_progress ids> [parent folder]
#   echoes "main_dir<TAB>worktree_dir<TAB>bin_dir"
#   An EMPTY id list makes the stub report no bead claimed.
# --------------------------------------------------------------------
mk_fixture() {
  local ids="${1:-}"
  local root; root=$(mktemp -d)
  local main="$root/main"
  # A second argument parks the repo under that parent folder, as proj.
  [ -n "${2:-}" ] && main="$root/$2/proj"
  local wt="$root/wt"
  local bin="$root/bin"

  mkdir -p "$main" "$bin"
  (cd "$main" && git init -q -b main && git config user.email t@t && git config user.name t)
  mkdir -p "$main/lib" "$main/lib/tests" "$main/docs" "$main/hooks"
  echo "seed" > "$main/seed.txt"
  (cd "$main" && git add seed.txt && git commit -q -m seed)
  (cd "$main" && git worktree add -q "$wt" -b worker >/dev/null 2>&1)

  # `bd` stub. Only `list --status=in_progress` matters to the check.
  {
    echo '#!/usr/bin/env bash'
    printf 'IDS=%q\n' "$ids"
    echo '[ -n "${BD_SLEEP:-}" ] && sleep "$BD_SLEEP"'
    echo 'case "$*" in'
    echo '  *"--status=in_progress"*"--json"*)'
    echo '    if [ -z "$IDS" ]; then echo "[]"; else'
    echo '      printf "["; sep=""'
    echo '      for i in $IDS; do printf "%s{\"id\":\"%s\",\"title\":\"t\",\"status\":\"in_progress\"}" "$sep" "$i"; sep=","; done'
    echo '      echo "]"'
    echo '    fi'
    echo '    exit "${BD_RC:-0}" ;;'
    echo '  *"--status=in_progress"*)'
    echo '    if [ -z "$IDS" ]; then echo "No issues found."; else for i in $IDS; do echo "◐ $i ● P1 [bug] t"; done; fi'
    echo '    exit "${BD_RC:-0}" ;;'
    echo 'esac'
    echo 'exit 0'
  } > "$bin/bd"
  chmod +x "$bin/bd"

  printf '%s\t%s\t%s\n' "$main" "$wt" "$bin"
}

# run_hook <cwd> <bin_dir> <tool> <file_path> [ENV=VAL ...]
# The payload carries cwd. LOOM_STATE=adopted unless the caller overrides it.
run_hook() {
  local cwd="$1" bin="$2" tool="$3" path="$4"; shift 4
  local payload
  payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[3], "tool_name": sys.argv[1], "tool_input": {"file_path": sys.argv[2]}}))
' "$tool" "$path" "$cwd")
  (cd "$cwd" && env PATH="$bin:$PATH" LOOM_STATE=adopted "$@" python3 -I "$HOOK" <<<"$payload" 2>&1)
}

IP="loom-vr6k"

# ====================================================================
echo "==> 1. MAIN checkout + in_progress bead + SOURCE file -> BLOCK"
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)
MAIN_REAL=$(realpath "$MAIN")

out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "Edit on a source file in main checkout: exit 2"
else
  fail "expected exit 2, got rc=$rc" "$out"
fi

if [ "$(echo "$out" | wc -l)" -eq 1 ]; then
  pass "deny is one stderr line"
else
  fail "deny is not one line" "$out"
fi

if echo "$out" | grep -qF "$MAIN_REAL/.worktrees/loom-vr6k"; then
  pass "message names the EXPECTED WORKTREE PATH"
else
  fail "message does not name the expected worktree path" "$out"
fi

if echo "$out" | grep -q 'git worktree add'; then
  pass "message names the RECOVERY COMMAND"
else
  fail "message does not name a recovery command" "$out"
fi

if echo "$out" | grep -q 'SKIP'; then
  fail "deny line advertises a skip variable" "$out"
else
  pass "deny line carries no skip-variable advice"
fi

if echo "$out" | grep -q 'loom-vr6k'; then
  pass "message names the in_progress bead"
else
  fail "message does not name the in_progress bead" "$out"
fi

# Write + MultiEdit are the same tool class.
out=$(run_hook "$MAIN" "$BIN" Write "lib/new.sh"); rc=$?
[ "$rc" -eq 2 ] && pass "Write also blocked" || fail "Write not blocked. rc=$rc" "$out"

out=$(run_hook "$MAIN" "$BIN" MultiEdit "lib/foo.sh"); rc=$?
[ "$rc" -eq 2 ] && pass "MultiEdit also blocked" || fail "MultiEdit not blocked. rc=$rc" "$out"

# Absolute in-main path resolves the same way.
out=$(run_hook "$MAIN" "$BIN" Edit "$MAIN/lib/foo.sh"); rc=$?
[ "$rc" -eq 2 ] && pass "absolute in-main source path blocked" || fail "absolute path not blocked. rc=$rc" "$out"

# TEST files are eligible too. Central hand-writing the RED test in main
# is the exact liza_base incident.
out=$(run_hook "$MAIN" "$BIN" Write "lib/tests/foo.test.sh"); rc=$?
[ "$rc" -eq 2 ] && pass "test file also blocked (the liza_base shape)" || fail "test file not blocked. rc=$rc" "$out"

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 2. Non-source/test targets pass through (*.md, docs/, *.json)"
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

for p in "README.md" "docs/reference/foo.md" "docs/anything.txt" "settings.snippet.json" "notes.md"; do
  out=$(run_hook "$MAIN" "$BIN" Edit "$p"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "non-eligible target '$p' passes through"
  else
    fail "non-eligible target '$p' blocked. rc=$rc" "$out"
  fi
done

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 3. No in_progress bead -> pass through"
# ====================================================================

FX=$(mk_fixture "")   # stub prints nothing
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "no bead in_progress: check is silent"
else
  fail "check fired with no in_progress bead. rc=$rc" "$out"
fi

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 4. cwd inside a linked worktree -> pass through"
#         (that is edit-write-pwd-guard's domain, not this check's)
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

out=$(run_hook "$WT" "$BIN" Edit "lib/foo.sh"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "worktree cwd + in-worktree source: silent"
else
  fail "check fired from a worktree cwd. rc=$rc" "$out"
fi

# A worker leaking INTO main is still edit-write-pwd-guard's job, not
# this check's. It must stay silent rather than double-block.
out=$(run_hook "$WT" "$BIN" Edit "$MAIN/lib/foo.sh"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "worktree cwd + main-path leak: silent (edit-write-pwd-guard owns it)"
else
  fail "check double-blocked a worker leak. rc=$rc" "$out"
fi

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 5. Target already inside a worktree dir -> pass through"
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

mkdir -p "$MAIN/.claude/worktrees/agent-abc/lib" "$MAIN/.worktrees/loom-vr6k/lib"

out=$(run_hook "$MAIN" "$BIN" Edit ".claude/worktrees/agent-abc/lib/foo.sh"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "target under .claude/worktrees/ passes through"
else
  fail "target under .claude/worktrees/ blocked. rc=$rc" "$out"
fi

out=$(run_hook "$MAIN" "$BIN" Edit ".worktrees/loom-vr6k/lib/foo.sh"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "target under .worktrees/ passes through"
else
  fail "target under .worktrees/ blocked. rc=$rc" "$out"
fi

# A target entirely OUTSIDE the main checkout is not this check's domain.
OUTSIDE=$(mktemp -d)
out=$(run_hook "$MAIN" "$BIN" Edit "$OUTSIDE/foo.sh"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "target outside the main checkout passes through"
else
  fail "target outside main checkout blocked. rc=$rc" "$out"
fi
rm -rf "$OUTSIDE"

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 6. LOOM_MAIN_CHECKOUT_GUARD_SKIP is ignored (loom allow is the escape)"
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

for v in 1 yes true 0 ""; do
  out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh" "LOOM_MAIN_CHECKOUT_GUARD_SKIP=$v"); rc=$?
  if [ "$rc" -eq 2 ]; then
    pass "SKIP='$v' does not bypass (still blocked)"
  else
    fail "SKIP='$v' bypassed the check. rc=$rc" "$out"
  fi
done

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 7. Out-of-scope inputs -> pass through"
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

for tool in Read Bash Glob Grep NotebookEdit; do
  out=$(run_hook "$MAIN" "$BIN" "$tool" "lib/foo.sh"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "$tool passes through (not an Edit-class tool)"
  else
    fail "$tool blocked. rc=$rc" "$out"
  fi
done

out=$(run_hook "$MAIN" "$BIN" Edit ""); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "empty file_path passes through (tool will reject)"
else
  fail "empty file_path blocked. rc=$rc" "$out"
fi

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 8. Fail-open paths: no bd on PATH, non-git cwd, bad payload"
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

# bd absent -> cannot know whether a bead is claimed -> stay silent.
# The PATH must still carry everything the check needs to REACH its bd
# lookup (git, python3), or it exits 0 earlier and this case passes for the
# wrong reason. So build a PATH dir of symlinks to those tools, without bd,
# and prove with a control (same dir + the stub bd) that the check gets that
# far and blocks.
PY=$(command -v python3)
EMPTY_BIN=$(mktemp -d)
for tool in git python3 env; do
  tp=$(command -v "$tool" 2>/dev/null) || continue
  [ -x "$tp" ] && ln -s "$tp" "$EMPTY_BIN/$tool"
done
ln -s "$BASH" "$EMPTY_BIN/bash"   # the stub bd's `#!/usr/bin/env bash` needs it
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "tool_name": "Edit", "tool_input": {"file_path": "lib/foo.sh"}}))
' "$MAIN")
ctl=$(cd "$MAIN" && env PATH="$BIN:$EMPTY_BIN" LOOM_STATE=adopted "$PY" -I "$HOOK" <<<"$payload" 2>&1); ctl_rc=$?
if [ "$ctl_rc" -eq 2 ]; then
  pass "bd-absent control: with stub bd the check reaches the bd lookup and blocks"
else
  fail "bd-absent control: check did not reach the bd lookup. rc=$ctl_rc" "$ctl"
fi
out=$(cd "$MAIN" && env PATH="$EMPTY_BIN" LOOM_STATE=adopted "$PY" -I "$HOOK" <<<"$payload" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "bd absent: check fails open, silent"
else
  fail "bd absent: check did not fail open. rc=$rc" "$out"
fi
rm -rf "$EMPTY_BIN"

# Non-git cwd -> no main checkout to protect -> stay silent.
NOGIT=$(mktemp -d)
out=$(run_hook "$NOGIT" "$BIN" Edit "lib/foo.sh"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "non-git cwd: check fails open"
else
  fail "non-git cwd: check did not fail open. rc=$rc" "$out"
fi
rm -rf "$NOGIT"

out=$(cd "$MAIN" && env PATH="$BIN:$PATH" LOOM_STATE=adopted python3 -I "$HOOK" <<<'{"tool_name":"Edit",' 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "malformed payload fails open"
else
  fail "malformed payload did not fail open. rc=$rc" "$out"
fi

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 9. The check runs only when LOOM_STATE is adopted (it calls bd)"
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

for st in guest off ""; do
  out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh" "LOOM_STATE=$st"); rc=$?
  if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
    pass "LOOM_STATE='$st': silent exit 0"
  else
    fail "LOOM_STATE='$st': check ran. rc=$rc" "$out"
  fi
done
out=$(cd "$MAIN" && env -u LOOM_STATE PATH="$BIN:$PATH" python3 -I "$HOOK" <<<"$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "tool_name": "Edit", "tool_input": {"file_path": "lib/foo.sh"}}))
' "$MAIN")" 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "LOOM_STATE unset: silent exit 0"
else
  fail "LOOM_STATE unset: check ran. rc=$rc" "$out"
fi

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 10. The payload's cwd decides, then getcwd()"
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

# Process cwd = a linked worktree, payload cwd = main -> blocks.
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "tool_name": "Edit", "tool_input": {"file_path": "lib/foo.sh"}}))
' "$MAIN")
out=$(cd "$WT" && env PATH="$BIN:$PATH" LOOM_STATE=adopted python3 -I "$HOOK" <<<"$payload" 2>&1); rc=$?
[ "$rc" -eq 2 ] && pass "process cwd = worktree, payload cwd = main: blocks" || fail "payload cwd ignored. rc=$rc" "$out"

# Process cwd = main, payload cwd = a linked worktree -> silent.
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "tool_name": "Edit", "tool_input": {"file_path": "lib/foo.sh"}}))
' "$WT")
out=$(cd "$MAIN" && env PATH="$BIN:$PATH" LOOM_STATE=adopted python3 -I "$HOOK" <<<"$payload" 2>&1); rc=$?
[ "$rc" -eq 0 ] && pass "process cwd = main, payload cwd = worktree: silent" || fail "payload cwd ignored. rc=$rc" "$out"

# No payload cwd -> getcwd().
payload=$(python3 -c '
import json
print(json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "lib/foo.sh"}}))
')
out=$(cd "$MAIN" && env PATH="$BIN:$PATH" LOOM_STATE=adopted python3 -I "$HOOK" <<<"$payload" 2>&1); rc=$?
[ "$rc" -eq 2 ] && pass "no payload cwd: falls back to getcwd() and blocks" || fail "getcwd() fallback missing. rc=$rc" "$out"

rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 11. The state bead counts only while it is in progress"
# ====================================================================

# Both beads in progress: the state bead wins over the first listed one.
FX=$(mk_fixture "loom-vr6k loom-xyz9")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)
mkdir -p "$MAIN/.claude"
echo '{"v":1,"bead":"loom-xyz9"}' > "$MAIN/.claude/workflow-state.json"
out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'loom-xyz9' && ! echo "$out" | grep -q 'loom-vr6k'; then
  pass "message names the state bead when it is in progress"
else
  fail "state bead not preferred. rc=$rc" "$out"
fi
# A state bead that isn't in progress is stale. The first listed bead is named.
echo '{"v":1,"bead":"loom-old1"}' > "$MAIN/.claude/workflow-state.json"
out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'loom-vr6k' && ! echo "$out" | grep -q 'loom-old1'; then
  pass "stale state bead is ignored, the in-progress bead is named"
else
  fail "stale state bead named. rc=$rc" "$out"
fi
echo '{"v":1,"bead":null}' > "$MAIN/.claude/workflow-state.json"
out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'loom-vr6k'; then
  pass "null state bead falls back to the in-progress list"
else
  fail "null bead did not fall back. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# A stale state bead with NOTHING in progress must allow. Real bd prints
# "No issues found." with rc 0, so nothing about the listing looks empty.
FX=$(mk_fixture "")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)
mkdir -p "$MAIN/.claude"
echo '{"v":1,"bead":"loom-old1"}' > "$MAIN/.claude/workflow-state.json"
out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh"); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "stale state bead + no bead in progress: allowed"
else
  fail "stale state bead caused a deny. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# The listed id keeps its whole prefix (liza_base-6r49, dotted children).
FX=$(mk_fixture "liza_base-6r49")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)
out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qF '.worktrees/liza_base-6r49'; then
  pass "message keeps the full liza_base-6r49 id"
else
  fail "bead id truncated. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# bd exits non-zero but prints a bead: the old hook still blocked, so does the check.
FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)
out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh" BD_RC=1); rc=$?
[ "$rc" -eq 2 ] && pass "bd rc=1 with a bead on stdout: still blocks" || fail "non-zero bd rc allowed. rc=$rc" "$out"

# bd slower than the 4 s timeout: the check allows (the old hook waited).
start=$SECONDS
out=$(run_hook "$MAIN" "$BIN" Edit "lib/foo.sh" BD_SLEEP=6); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ] && [ $((SECONDS - start)) -lt 6 ]; then
  pass "bd slower than 4 s: allowed after the timeout"
else
  fail "slow bd not cut off. rc=$rc" "$out"
fi
# bd output that isn't JSON: fail open.
rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 12. A .. escape through a missing folder resolves with realpath"
#         The old hook compared the unfolded text, so it blocked a target that
#         really sits outside main. The check folds the .. first and allows it.
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)

out=$(run_hook "$MAIN" "$BIN" Write "newdir/../../outside.sh"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "newdir/../../outside.sh resolves outside main: allowed"
else
  fail "target outside main through a missing folder blocked. rc=$rc" "$out"
fi
out=$(run_hook "$MAIN" "$BIN" Write "newdir/../lib/x.sh"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "newdir/../lib/x.sh stays in main: blocked"
else
  fail "in-main target through a missing folder allowed. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# ====================================================================
echo "==> 13. Through the spine dispatcher (plugin/spine/dispatch.py)"
# ====================================================================

FX=$(mk_fixture "$IP")
MAIN=$(echo "$FX" | cut -f1); WT=$(echo "$FX" | cut -f2); BIN=$(echo "$FX" | cut -f3)
MAIN_REAL=$(realpath "$MAIN")
T=$(mktemp -d)
mkdir -p "$T/home" "$T/plugin/checks" "$MAIN/.claude"
cp "$LOOM_ROOT/plugin/checks/08-main-checkout-edit-guard.py" "$T/plugin/checks/"
cp -r "$LOOM_ROOT/plugin/guards" "$T/plugin/guards"
echo '{"state":"adopted"}' > "$MAIN/.claude/workflow.json"
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "session_id": "s1", "tool_name": "Write", "tool_input": {"file_path": "lib/new.sh"}}))
' "$MAIN")
out=$(printf '%s' "$payload" | env PATH="$BIN:$PATH" HOME="$T/home" CLAUDE_PLUGIN_ROOT="$T/plugin" python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" PreToolUse 2>&1 >/dev/null); rc=$?
first=$(echo "$out" | sed -n 1p)
if [ "$rc" -eq 2 ] && echo "$first" | grep -q "Loom check main-checkout-edit-guard blocked this" && echo "$first" | grep -qF "$MAIN_REAL/.worktrees/loom-vr6k"; then
  pass "dispatch.py denies a main-checkout source edit, first line names the worktree"
else
  fail "dispatch.py did not deny with the worktree named. rc=$rc" "$out"
fi
rm -rf "$T" "$(dirname "$MAIN")"

# ====================================================================
echo "==> 14. Parent folders above the repo don't change the class (loom-27ft.7)"
# ====================================================================

for parent in docs tests; do
  FX=$(mk_fixture "$IP" "$parent")
  MAIN=$(echo "$FX" | cut -f1); BIN=$(echo "$FX" | cut -f3)
  mkdir -p "$MAIN/src"
  out=$(run_hook "$MAIN" "$BIN" Edit "$MAIN/src/main.py"); rc=$?
  if [ "$rc" -eq 2 ]; then
    pass "absolute source path in a repo under $parent/ is blocked"
  else
    fail "source path in a repo under $parent/ passed. rc=$rc" "$out"
  fi
  out=$(run_hook "$MAIN" "$BIN" Edit "$MAIN/README.md"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "absolute markdown path in a repo under $parent/ still passes"
  else
    fail "markdown path in a repo under $parent/ blocked. rc=$rc" "$out"
  fi
  out=$(run_hook "$MAIN" "$BIN" Edit "$MAIN/notes.txt"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "absolute other-class path in a repo under $parent/ passes"
  else
    fail "other-class path in a repo under $parent/ blocked. rc=$rc" "$out"
  fi
  out=$(run_hook "$MAIN" "$BIN" Edit "$MAIN/docs/guide.py"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "absolute docs/ path in a repo under $parent/ still passes"
  else
    fail "docs/ path in a repo under $parent/ blocked. rc=$rc" "$out"
  fi
  rm -rf "$(dirname "$(dirname "$MAIN")")"
done

# --------------------------------------------------------------------
echo ""
echo "Total: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
