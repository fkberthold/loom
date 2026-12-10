#!/usr/bin/env bash
# Fixture tests for plugin/checks/07-edit-write-pwd-guard.py (ported from
# hooks/edit-write-pwd-guard.sh in loom-27ft.2).
#
# Closes loom-ymc (P1 bug): the recurring loom-path-leak where
# workers in isolated worktrees Edit/Write/MultiEdit a path that
# resolves OUTSIDE the worktree (into the parent repo / MAIN).
# Hits 5x in 2026-05-13 PM session.
#
# The check is PreToolUse on Edit/Write/MultiEdit. It:
#   1. Detects worktree-ness from the payload's cwd (getcwd() when the
#      payload has none): a .git file naming a gitdir under worktrees/.
#   2. Resolves tool_input.file_path against cwd (relative) or
#      treats as-is (absolute).
#   3. Canonicalizes via realpath.
#   4. Rejects (exit 2, one stderr line naming the worktree root) if the
#      resolved path is outside the worktree.
#   5. No-op outside worktrees, no-op for non-Edit tools.
#   6. LOOM_EDIT_WRITE_GUARD_SKIP is ignored. `loom allow` is the escape.
#
# Run:  bash lib/tests/edit-write-pwd-guard.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HOOK="$LOOM_ROOT/plugin/checks/07-edit-write-pwd-guard.py"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

# Run the hook in a controlled env.
#   $1 = cwd
#   $2 = tool name (Edit / Write / MultiEdit / Read / Bash / etc.)
#   $3 = file_path arg
run_hook() {
  local cwd="$1" tool="$2" path="$3"
  local payload
  payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[3], "tool_name": sys.argv[1], "tool_input": {"file_path": sys.argv[2]}}))
' "$tool" "$path" "$cwd")
  (cd "$cwd" && python3 -I "$HOOK" <<<"$payload" 2>&1)
}

# Build a main + worktree fixture.
#   echoes "main_dir worktree_dir"
mk_main_plus_worktree() {
  local root; root=$(mktemp -d)
  local main="$root/main"
  local wt="$root/wt"
  mkdir -p "$main"
  (cd "$main" && git init -q && git config user.email t@t && git config user.name t)
  echo "seed" > "$main/seed.txt"
  (cd "$main" && git add seed.txt && git commit -q -m "seed")
  (cd "$main" && git worktree add -q "$wt" -b worker 2>&1 >/dev/null)
  printf '%s\t%s\n' "$main" "$wt"
}

# Source the LOOM_ROOT's worktree-detect.sh (the hook will use the
# installed one via $HOME/.claude/lib/, but for tests we need the
# repo-local copy reachable).
export LOOM_TEST_LIB_DIR="$LOOM_ROOT/lib"

# -------------------------------------------------------------------
# 1. Worktree cwd + Edit on path INSIDE worktree → allow.
# -------------------------------------------------------------------

echo "==> 1. Worktree cwd + Edit on in-worktree path → allow"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

# Absolute path inside worktree.
out=$(run_hook "$WT" Edit "$WT/some-file.txt"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "absolute path inside worktree: allowed"
else
  fail "absolute in-worktree path blocked. rc=$rc" "$out"
fi

# Relative path that resolves to worktree.
out=$(run_hook "$WT" Edit "some-file.txt"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "relative path inside worktree: allowed"
else
  fail "relative in-worktree path blocked. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 2. Worktree cwd + Edit on absolute path in MAIN → reject.
# -------------------------------------------------------------------

echo "==> 2. Worktree cwd + Edit on absolute MAIN path → reject (Mode 1)"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

out=$(run_hook "$WT" Edit "$MAIN/seed.txt"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qi "outside"; then
  pass "absolute main path from worktree: blocked with explanation"
else
  fail "expected exit 2 + 'outside' msg. rc=$rc" "$out"
fi

# Write tool too.
out=$(run_hook "$WT" Write "$MAIN/new-file.txt"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "Write tool also blocked"
else
  fail "Write not blocked. rc=$rc" "$out"
fi

# MultiEdit too.
out=$(run_hook "$WT" MultiEdit "$MAIN/seed.txt"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "MultiEdit tool also blocked"
else
  fail "MultiEdit not blocked. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 3. Worktree cwd + relative path with .. escape → reject (Mode 4).
# -------------------------------------------------------------------

echo "==> 3. Worktree cwd + relative ../escape → reject (Mode 4)"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

# The relative path "../../main/seed.txt" from WT resolves OUT of worktree.
# WT is at ${root}/wt; ../../main/seed.txt from there hits ${root}/main/seed.txt → MAIN.
out=$(run_hook "$WT" Edit "../main/seed.txt"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qi "outside"; then
  pass "relative escape (../) blocked"
else
  fail "relative escape allowed. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 4. Main cwd + Edit on anything → allow (hook is no-op).
# -------------------------------------------------------------------

echo "==> 4. Main cwd → no-op (allow everything)"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

out=$(run_hook "$MAIN" Edit "$MAIN/seed.txt"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "main cwd + main path: allowed"
else
  fail "main cwd hook fired. rc=$rc" "$out"
fi

# Even Edit on a worktree path from main is fine — outside the bug's domain.
out=$(run_hook "$MAIN" Edit "$WT/some.txt"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "main cwd + worktree path: allowed (out of scope)"
else
  fail "main cwd + worktree path blocked. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 5. Non-Edit tools → no-op.
# -------------------------------------------------------------------

echo "==> 5. Non-Edit tools → no-op"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

for tool in Read Bash Glob Grep; do
  out=$(run_hook "$WT" "$tool" "$MAIN/seed.txt"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "$tool from worktree on main path: allowed (out of scope)"
  else
    fail "$tool blocked. rc=$rc" "$out"
  fi
done
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 6. Missing file_path → no-op (let the tool handle it).
# -------------------------------------------------------------------

echo "==> 6. Edit with empty file_path → no-op"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

out=$(run_hook "$WT" Edit ""); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "empty file_path: hook is silent (tool will reject)"
else
  fail "empty file_path triggered hook. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 7. LOOM_EDIT_WRITE_GUARD_SKIP=1 is ignored. `loom allow` is the escape.
# -------------------------------------------------------------------

echo "==> 7. SKIP=1 is ignored"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[2], "tool_name": "Edit", "tool_input": {"file_path": sys.argv[1]}}))
' "$MAIN/seed.txt" "$WT")
out=$(cd "$WT" && LOOM_EDIT_WRITE_GUARD_SKIP=1 python3 -I "$HOOK" <<<"$payload" 2>&1); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "SKIP=1 does not bypass: check still refuses"
else
  fail "SKIP=1 bypassed the check. rc=$rc" "$out"
fi
if ! echo "$out" | grep -q "SKIP"; then
  pass "deny line carries no skip-variable advice"
else
  fail "deny line advertises a skip variable" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 8. RED contract (loom-27ft.2): a Write outside the worktree exits 2
# with one stderr line naming the worktree root.
# -------------------------------------------------------------------

echo "==> 8. Deny is one line and names the worktree root"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)
WT_REAL=$(realpath "$WT")

out=$(run_hook "$WT" Write "$MAIN/new-file.txt"); rc=$?
if [ "$rc" -eq 2 ] && [ "$(echo "$out" | wc -l)" -eq 1 ] && echo "$out" | grep -qF "$WT_REAL"; then
  pass "Write outside worktree: exit 2, one line, names $WT_REAL"
else
  fail "deny is not one line naming the worktree root. rc=$rc" "$out"
fi

# -------------------------------------------------------------------
# 9. The payload's cwd decides, not the process cwd. No payload cwd
# falls back to getcwd(). Garbage fails open.
# -------------------------------------------------------------------

echo "==> 9. Payload cwd wins over getcwd()"

payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "tool_name": "Edit", "tool_input": {"file_path": sys.argv[2]}}))
' "$WT" "$MAIN/seed.txt")
out=$(cd "$MAIN" && python3 -I "$HOOK" <<<"$payload" 2>&1); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "process cwd = main, payload cwd = worktree: refuses"
else
  fail "payload cwd ignored. rc=$rc" "$out"
fi
payload=$(python3 -c '
import json, sys
print(json.dumps({"tool_name": "Edit", "tool_input": {"file_path": sys.argv[1]}}))
' "$MAIN/seed.txt")
out=$(cd "$WT" && python3 -I "$HOOK" <<<"$payload" 2>&1); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "no payload cwd: falls back to getcwd() and refuses"
else
  fail "getcwd() fallback missing. rc=$rc" "$out"
fi
out=$(cd "$WT" && python3 -I "$HOOK" <<<'{"tool_name":"Edit",' 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "malformed payload fails open"
else
  fail "malformed payload did not fail open. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 10. Through the spine dispatcher (plugin/spine/dispatch.py).
# -------------------------------------------------------------------

echo "==> 10. Spine dispatch: PreToolUse denies, exit 2, first stderr line"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)
T=$(mktemp -d)
mkdir -p "$T/home" "$T/plugin/checks" "$WT/.claude"
cp "$LOOM_ROOT/plugin/checks/07-edit-write-pwd-guard.py" "$T/plugin/checks/"
cp -r "$LOOM_ROOT/plugin/guards" "$T/plugin/guards"
# The worktree is its own repo root, so adopt it there.
echo '{"state":"adopted"}' > "$WT/.claude/workflow.json"
# A worker payload (agent_id set), as in the RED contract.
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "session_id": "s1", "agent_id": "worker-1", "tool_name": "Write", "tool_input": {"file_path": sys.argv[2]}}))
' "$WT" "$MAIN/leak.txt")
out=$(printf '%s' "$payload" | HOME="$T/home" CLAUDE_PLUGIN_ROOT="$T/plugin" python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" PreToolUse 2>&1 >/dev/null); rc=$?
WT_REAL=$(realpath "$WT")
first=$(echo "$out" | sed -n 1p)
if [ "$rc" -eq 2 ] && echo "$first" | grep -q "Loom check edit-write-pwd-guard blocked this" && echo "$first" | grep -qF "$WT_REAL"; then
  pass "dispatch.py denies a worker's Write that leaves the worktree, first line names $WT_REAL"
else
  fail "dispatch.py did not deny with the root named. rc=$rc" "$out"
fi
echo "$out" | grep -q "You're a worker" && pass "worker deny path taken" || fail "worker deny path not taken" "$out"
rm -rf "$T" "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 11. A .. escape through a folder that doesn't exist yet. realpath folds
# the .. after the missing folder, so the target lands outside the root.
# The old hook allowed this path. The check denies it on purpose.
# -------------------------------------------------------------------

echo "==> 11. newdir/../../../x escape through a missing folder"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

out=$(run_hook "$WT" Write "newdir/../../../x"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "newdir/../../../x from the worktree root: denied"
else
  fail "missing-folder .. escape allowed. rc=$rc" "$out"
fi
out=$(run_hook "$WT" Write "newdir/../ok.txt"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "newdir/../ok.txt stays inside: allowed"
else
  fail "in-root path through a missing folder denied. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 12. This repo's own layout: a worktree at <repo>/.worktrees/<slug>.
# -------------------------------------------------------------------

echo "==> 12. Nested layout <repo>/.worktrees/<slug>"

ROOT=$(mktemp -d)
MAIN="$ROOT/repo"
WT="$MAIN/.worktrees/slug"
mkdir -p "$MAIN"
(cd "$MAIN" && git init -q && git config user.email t@t && git config user.name t)
echo seed > "$MAIN/seed.txt"
(cd "$MAIN" && git add seed.txt && git commit -q -m seed)
(cd "$MAIN" && git worktree add -q "$WT" -b slug 2>&1 >/dev/null)
mkdir -p "$WT/sub/deeper"

out=$(run_hook "$WT" Write "$WT/inside.txt"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "nested worktree: Write inside it allowed"
else
  fail "nested worktree in-root Write denied. rc=$rc" "$out"
fi
out=$(run_hook "$WT" Write "$MAIN/x"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qF "$(realpath "$WT")"; then
  pass "nested worktree: Write to <repo>/x denied, names the worktree root"
else
  fail "nested worktree leak to <repo>/x not denied. rc=$rc" "$out"
fi
out=$(run_hook "$WT/sub/deeper" Write "$WT/sub/ok.txt"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "subdirectory cwd in the worktree: in-root Write allowed"
else
  fail "subdirectory cwd in-root Write denied. rc=$rc" "$out"
fi
out=$(run_hook "$WT/sub/deeper" Write "$MAIN/x"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qF "$(realpath "$WT")"; then
  pass "subdirectory cwd: Write to <repo>/x denied, names the worktree root"
else
  fail "subdirectory cwd leak not denied. rc=$rc" "$out"
fi
out=$(run_hook "$WT/sub/deeper" Write "../../../seed.txt"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "subdirectory cwd: relative escape out of the worktree denied"
else
  fail "subdirectory cwd relative escape allowed. rc=$rc" "$out"
fi
rm -rf "$ROOT"

# -------------------------------------------------------------------
echo ""
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ] || exit 1
