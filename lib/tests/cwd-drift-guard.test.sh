#!/usr/bin/env bash
# Fixture tests for plugin/checks/06-cwd-drift-guard.py (ported from
# hooks/cwd-drift-guard.sh in loom-27ft.2).
#
# Closes loom-d2o (P3 bug): central-side cwd-drift under parallel
# dispatch. When central's persistent-bash cwd silently resolves
# into a `.claude/worktrees/agent-*/` after a worker dispatch
# returns, central-context ops (git merge, git push, bd close,
# bd update, bd dolt push) mis-route — observed 2026-05-27 during
# loom-7p6/cuk parallel completion.
#
# The check is PreToolUse on Bash. It:
#   1. Parses tool_input.command from stdin JSON.
#   2. Skips unless tool_name == "Bash".
#   3. Takes the cwd from the payload (getcwd() when the payload has none)
#      and resolves it with realpath.
#   4. Checks if cwd is under any .claude/worktrees/agent-*/ path.
#   5. Matches command against the central-op allowlist regex:
#      git merge, git push, bd close, bd update, bd dolt push.
#   6. Refuses (exit 2) with a one-line recovery message when BOTH match.
#   7. LOOM_CWD_DRIFT_GUARD_SKIP is ignored. `loom allow` is the escape.
#
# Run:  bash lib/tests/cwd-drift-guard.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HOOK="$LOOM_ROOT/plugin/checks/06-cwd-drift-guard.py"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

# Run the check in a controlled env. The payload carries the cwd, as the
# harness sends it.
#   $1 = cwd
#   $2 = tool name (Bash / Edit / etc.)
#   $3 = command string
#   $4 = optional extra env (string like "FOO=bar BAZ=qux")
run_hook() {
  local cwd="$1" tool="$2" cmd="$3" extra="${4:-}"
  local payload
  payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[3], "tool_name": sys.argv[1], "tool_input": {"command": sys.argv[2]}}))
' "$tool" "$cmd" "$cwd")
  if [ -n "$extra" ]; then
    (cd "$cwd" && env $extra python3 -I "$HOOK" <<<"$payload" 2>&1)
  else
    (cd "$cwd" && python3 -I "$HOOK" <<<"$payload" 2>&1)
  fi
}

# Like run_hook but injects extra top-level keys into the JSON payload
# (e.g. `agent_id`, `agent_type`) to simulate Claude Code's PreToolUse
# payload shape inside a subagent. Per
# https://code.claude.com/docs/en/hooks the PreToolUse payload carries
# optional `agent_id` / `agent_type` when fired inside a subagent —
# the worker-context signal we use to suppress this hook.
#   $1 = cwd
#   $2 = tool name
#   $3 = command string
#   $4 = JSON snippet inserted at top level (e.g. '"agent_id":"abc"')
run_hook_with_extra_payload() {
  local cwd="$1" tool="$2" cmd="$3" extra_json="$4"
  local payload
  payload=$(python3 -c '
import json, sys
d = {"cwd": sys.argv[4], "tool_name": sys.argv[1], "tool_input": {"command": sys.argv[2]}}
extra = json.loads("{" + sys.argv[3] + "}")
d.update(extra)
print(json.dumps(d))
' "$tool" "$cmd" "$extra_json" "$cwd")
  (cd "$cwd" && python3 -I "$HOOK" <<<"$payload" 2>&1)
}

# Build a main + worktree fixture.
# Note: the worktree path must contain ".claude/worktrees/agent-<id>"
# because the hook keys off that path pattern.
#   echoes "main_dir worktree_dir"
mk_main_plus_worktree() {
  local root; root=$(mktemp -d)
  local main="$root/main"
  local wt_parent="$main/.claude/worktrees"
  local wt="$wt_parent/agent-test123"
  mkdir -p "$main" "$wt_parent"
  (cd "$main" && git init -q && git config user.email t@t && git config user.name t)
  echo "seed" > "$main/seed.txt"
  (cd "$main" && git add seed.txt && git commit -q -m "seed")
  (cd "$main" && git worktree add -q "$wt" -b worker-test 2>&1 >/dev/null)
  printf '%s\t%s\n' "$main" "$wt"
}

export LOOM_TEST_LIB_DIR="$LOOM_ROOT/lib"

# -------------------------------------------------------------------
# 1. Worktree cwd + `git merge --no-ff frank/foo` → refuse.
# -------------------------------------------------------------------

echo "==> 1. Worktree cwd + git merge → refuse (exit 2)"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

out=$(run_hook "$WT" Bash "git merge --no-ff frank/foo"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qi "worktree" && echo "$out" | grep -qi "cd "; then
  pass "git merge from worktree: blocked with recovery hint"
else
  fail "git merge not blocked or missing hint. rc=$rc" "$out"
fi

# -------------------------------------------------------------------
# 2. Worktree cwd + `git push` → refuse.
# -------------------------------------------------------------------

echo "==> 2. Worktree cwd + git push → refuse"

out=$(run_hook "$WT" Bash "git push"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "git push from worktree: blocked"
else
  fail "git push not blocked. rc=$rc" "$out"
fi

# -------------------------------------------------------------------
# 3. Worktree cwd + `bd close` → refuse.
# -------------------------------------------------------------------

echo "==> 3. Worktree cwd + bd close → refuse"

out=$(run_hook "$WT" Bash "bd close loom-foo"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "bd close from worktree: blocked"
else
  fail "bd close not blocked. rc=$rc" "$out"
fi

# -------------------------------------------------------------------
# 4. Worktree cwd + `bd update` → refuse.
# -------------------------------------------------------------------

echo "==> 4. Worktree cwd + bd update → refuse"

out=$(run_hook "$WT" Bash "bd update loom-foo --notes=\"x\""); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "bd update from worktree: blocked"
else
  fail "bd update not blocked. rc=$rc" "$out"
fi

# -------------------------------------------------------------------
# 5. Worktree cwd + `bd dolt push` → refuse.
# -------------------------------------------------------------------

echo "==> 5. Worktree cwd + bd dolt push → refuse"

out=$(run_hook "$WT" Bash "bd dolt push"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "bd dolt push from worktree: blocked"
else
  fail "bd dolt push not blocked. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 6. Main cwd + central ops → allow (hook is no-op outside worktree).
# -------------------------------------------------------------------

echo "==> 6. Main cwd + central ops → allow"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

for cmd in "git merge --no-ff frank/foo" "git push" "bd close loom-foo" "bd update loom-foo --notes=x" "bd dolt push"; do
  out=$(run_hook "$MAIN" Bash "$cmd"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "main cwd + '$cmd': allowed"
  else
    fail "main cwd hook fired. rc=$rc cmd=$cmd" "$out"
  fi
done

# -------------------------------------------------------------------
# 7. Worktree cwd + read-only git → allow.
# -------------------------------------------------------------------

echo "==> 7. Worktree cwd + read-only ops → allow"

for cmd in "git status" "git log" "git diff" "git branch --show-current"; do
  out=$(run_hook "$WT" Bash "$cmd"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "worktree cwd + '$cmd': allowed"
  else
    fail "read-only blocked. rc=$rc cmd=$cmd" "$out"
  fi
done

# -------------------------------------------------------------------
# 8. LOOM_CWD_DRIFT_GUARD_SKIP=1 bypass.
# -------------------------------------------------------------------

echo "==> 8. SKIP=1 is ignored (loom allow is the escape)"

out=$(run_hook "$WT" Bash "git merge --no-ff frank/foo" "LOOM_CWD_DRIFT_GUARD_SKIP=1"); rc=$?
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

# -------------------------------------------------------------------
# 9. Other SKIP values are ignored too.
# -------------------------------------------------------------------

echo "==> 9. SKIP with any value still refuses"

for val in yes true 0 ""; do
  out=$(run_hook "$WT" Bash "git merge --no-ff frank/foo" "LOOM_CWD_DRIFT_GUARD_SKIP=$val"); rc=$?
  if [ "$rc" -eq 2 ]; then
    pass "SKIP='$val': refuses"
  else
    fail "SKIP='$val' bypassed. rc=$rc" "$out"
  fi
done

# -------------------------------------------------------------------
# 10. Worktree cwd + `bd list` (read-class bd) → allow.
# -------------------------------------------------------------------

echo "==> 10. Worktree cwd + bd list (read-only) → allow"

out=$(run_hook "$WT" Bash "bd list"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "bd list from worktree: allowed (not in allowlist)"
else
  fail "bd list incorrectly blocked. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 11. Class shape — whitespace variants must still match.
# -------------------------------------------------------------------

echo "==> 11. Whitespace variants — git  merge (double space), bd  close"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

out=$(run_hook "$WT" Bash "git  merge --no-ff frank/foo"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "git<spaces>merge: blocked (whitespace-tolerant)"
else
  fail "git<spaces>merge not blocked. rc=$rc" "$out"
fi

out=$(run_hook "$WT" Bash "bd  close loom-foo"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "bd<spaces>close: blocked (whitespace-tolerant)"
else
  fail "bd<spaces>close not blocked. rc=$rc" "$out"
fi

# -------------------------------------------------------------------
# 12. Class shape — git --no-pager merge should still match
#     (git options between git and the subcommand).
# -------------------------------------------------------------------

echo "==> 12. git --no-pager merge variant"

out=$(run_hook "$WT" Bash "git --no-pager merge --no-ff frank/foo"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "git --no-pager merge: blocked (option-tolerant)"
else
  fail "git --no-pager merge not blocked. rc=$rc" "$out"
fi

# -------------------------------------------------------------------
# 13. Tool-name guard — Edit/Read/Write tool payloads must be ignored.
# -------------------------------------------------------------------

echo "==> 13. Non-Bash tool payloads → no-op"

for tool in Edit Read Write MultiEdit Glob Grep; do
  payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[2], "tool_name": sys.argv[1], "tool_input": {"file_path": "/tmp/foo"}}))
' "$tool" "$WT")
  out=$(cd "$WT" && python3 -I "$HOOK" <<<"$payload" 2>&1); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "$tool tool payload: ignored"
  else
    fail "$tool blocked. rc=$rc" "$out"
  fi
done
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 14. Empty command → no-op.
# -------------------------------------------------------------------

echo "==> 14. Empty command → no-op"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

out=$(run_hook "$WT" Bash ""); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "empty command: hook silent"
else
  fail "empty command triggered hook. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 15. loom-ehv — worker-context payload should be allowed.
# Claude Code's PreToolUse payload carries optional top-level
# `agent_id` / `agent_type` fields when the hook fires inside a
# subagent (Task-tool spawn). Workers legitimately operate from
# their own `.claude/worktrees/agent-*/` worktree — the central-
# drift assumption does not apply to them. With either marker
# present, the hook must short-circuit (exit 0) even when cwd is
# a worktree and the command is in the central-op allowlist.
# -------------------------------------------------------------------

echo "==> 15. Worker-context payload (agent_id / agent_type) → allow"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

# 15a. agent_id present alone → allow.
out=$(run_hook_with_extra_payload "$WT" Bash "bd update loom-foo --claim" '"agent_id":"worker-abc"'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "agent_id present + bd update --claim from worktree: allowed (worker context)"
else
  fail "agent_id-present payload still blocked. rc=$rc" "$out"
fi

# 15b. agent_type present alone → allow.
out=$(run_hook_with_extra_payload "$WT" Bash "git merge --no-ff frank/foo" '"agent_type":"general-purpose"'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "agent_type present + git merge from worktree: allowed (worker context)"
else
  fail "agent_type-present payload still blocked. rc=$rc" "$out"
fi

# 15c. both markers present → allow.
out=$(run_hook_with_extra_payload "$WT" Bash "bd close loom-foo" '"agent_id":"x","agent_type":"y"'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "agent_id + agent_type both present + bd close from worktree: allowed"
else
  fail "both markers payload still blocked. rc=$rc" "$out"
fi

# 15d. empty-string agent_id → treat as ABSENT (central context),
# so the central-drift block still fires. Defensive: only non-empty
# string values count as a subagent marker.
out=$(run_hook_with_extra_payload "$WT" Bash "bd update loom-foo --claim" '"agent_id":""'); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "empty-string agent_id treated as absent: central-drift still blocks"
else
  fail "empty agent_id incorrectly bypassed. rc=$rc" "$out"
fi

# 15e. agent_id present + main cwd → allow (hook is no-op outside
# worktree anyway; documents that the new check composes harmlessly).
out=$(run_hook_with_extra_payload "$MAIN" Bash "bd update loom-foo --claim" '"agent_id":"worker-abc"'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "agent_id present + main cwd: allowed (no-op anyway)"
else
  fail "agent_id-present + main cwd unexpectedly blocked. rc=$rc" "$out"
fi

# 15f. agent_id present + worktree cwd + read-only op → allow
# (would be allowed anyway; documents marker doesn't change anything).
out=$(run_hook_with_extra_payload "$WT" Bash "git status" '"agent_id":"worker-abc"'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "agent_id present + read-only op: allowed (already-allowed path)"
else
  fail "agent_id-present + read-only blocked. rc=$rc" "$out"
fi

# 15g. Regression guard for loom-d2o's original behavior:
# NO agent markers + worktree cwd + central op → still blocks. This
# is the central-drift case the original hook was built for; the
# worker-context exemption must not weaken it.
out=$(run_hook "$WT" Bash "bd update loom-foo --claim"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "no agent markers + central op + worktree cwd: still blocks (loom-d2o regression guard)"
else
  fail "central-drift case incorrectly allowed. rc=$rc" "$out"
fi

# 15h. Any non-null, non-empty marker counts, not only strings. A numeric
# agent_id from an agent worktree must pass, as it did with the old hook.
out=$(run_hook_with_extra_payload "$WT" Bash "git push" '"agent_id":5'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "numeric agent_id + git push from worktree: allowed (worker context)"
else
  fail "numeric agent_id treated as absent. rc=$rc" "$out"
fi
out=$(run_hook_with_extra_payload "$WT" Bash "git push" '"agent_id":null'); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "null agent_id treated as absent: central-drift still blocks"
else
  fail "null agent_id incorrectly bypassed. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 16. SUBSTRING OVER-MATCH guard (loom-s9ko). The central-op allowlist
# anchors each refused verb on `(\s|$)`, so a `-`-suffixed LONGER word
# that merely STARTS with the verb must NOT trip the guard. This pins
# the substring-over-match bug class (siblings loom-2y6x AUTOFAN-EXCLUDE
# self-exclude + loom-skxj `pytest`-in-`pytest-of-*`) for this detector.
#
# The lead case is `git merge-base` — run in EVERY dispatched-worker
# smoke battery (.claude/rules/dispatched-agents.md step 4) and by
# central. If the guard fired on it from a worktree cwd, it would BLOCK
# a legitimate read-only op (live false-positive). The guard was AUDITED
# already-safe (the `merge(\s|$)` anchor rejects the `-` in `merge-base`);
# these tests are the regression pin that keeps it that way.
# -------------------------------------------------------------------

echo "==> 16. Substring over-match — verb-prefixed LONGER words must NOT block (loom-s9ko)"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)

# 16a. git merge-base — the smoke-battery read-only op — must NOT block.
out=$(run_hook "$WT" Bash "git merge-base HEAD main"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "git merge-base from worktree: allowed (does NOT over-match 'git merge')"
else
  fail "git merge-base incorrectly blocked — substring over-match on 'merge'. rc=$rc" "$out"
fi

# 16b. git merge-base inside a command-substitution (the literal smoke
# battery form: mb=\$(git merge-base HEAD main)) — must NOT block.
out=$(run_hook "$WT" Bash "mb=\$(git merge-base HEAD main); echo \$mb"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "mb=\$(git merge-base ...) from worktree: allowed (smoke-battery form)"
else
  fail "smoke-battery 'git merge-base' subshell incorrectly blocked. rc=$rc" "$out"
fi

# 16c. git push-cache (hypothetical `-`-suffixed push subcommand) must NOT
# over-match the `push` arm.
out=$(run_hook "$WT" Bash "git push-cache foo"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "git push-cache from worktree: allowed (does NOT over-match 'git push')"
else
  fail "git push-cache incorrectly blocked — substring over-match on 'push'. rc=$rc" "$out"
fi

# 16d. bd update-config (a `-`-suffixed longer subcommand) must NOT
# over-match the `bd update` arm.
out=$(run_hook "$WT" Bash "bd update-config foo"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "bd update-config from worktree: allowed (does NOT over-match 'bd update')"
else
  fail "bd update-config incorrectly blocked — substring over-match on 'update'. rc=$rc" "$out"
fi

# 16e. bd close-all (hypothetical `-`-suffixed close subcommand) must NOT
# over-match the `bd close` arm.
out=$(run_hook "$WT" Bash "bd close-all"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "bd close-all from worktree: allowed (does NOT over-match 'bd close')"
else
  fail "bd close-all incorrectly blocked — substring over-match on 'close'. rc=$rc" "$out"
fi

# 16f. bd dolt push-mirror (a `-`-suffixed longer push subcommand) must
# NOT over-match the `bd dolt push` arm.
out=$(run_hook "$WT" Bash "bd dolt push-mirror"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "bd dolt push-mirror from worktree: allowed (does NOT over-match 'bd dolt push')"
else
  fail "bd dolt push-mirror incorrectly blocked — substring over-match. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 17. The deny is one line. It names the main root and says the cd must
# be its own Bash call, because the check sees the cwd from before the
# command runs, so `cd <main> && retry` is denied again.
# -------------------------------------------------------------------

echo "==> 17. Deny line: one line, main root, 'as its own'"

FX=$(mk_main_plus_worktree)
MAIN=$(echo "$FX" | cut -f1)
WT=$(echo "$FX" | cut -f2)
MAIN_REAL=$(realpath "$MAIN")

out=$(run_hook "$WT" Bash "git merge --no-ff frank/foo"); rc=$?
if [ "$rc" -eq 2 ] && [ "$(echo "$out" | wc -l)" -eq 1 ]; then
  pass "deny is a single stderr line"
else
  fail "deny is not one line. rc=$rc" "$out"
fi
if echo "$out" | grep -qF "cd $MAIN_REAL" && echo "$out" | grep -q "as its own"; then
  pass "deny names the main root and says to cd as its own call"
else
  fail "deny misses the main root or 'as its own'" "$out"
fi
if ! echo "$out" | grep -q "&&"; then
  pass "deny doesn't offer a chained cd that would be denied again"
else
  fail "deny offers a chained cd" "$out"
fi

# -------------------------------------------------------------------
# 18. The payload's cwd decides, not the process cwd.
# -------------------------------------------------------------------

echo "==> 18. Payload cwd wins over getcwd()"

payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "tool_name": "Bash", "tool_input": {"command": "git push"}}))
' "$WT")
out=$(cd "$MAIN" && python3 -I "$HOOK" <<<"$payload" 2>&1); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "process cwd = main, payload cwd = worktree: refuses"
else
  fail "payload cwd ignored. rc=$rc" "$out"
fi
payload='{"tool_name":"Bash","tool_input":{"command":"git push"}}'
out=$(cd "$WT" && python3 -I "$HOOK" <<<"$payload" 2>&1); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "no payload cwd: falls back to getcwd() and refuses"
else
  fail "getcwd() fallback missing. rc=$rc" "$out"
fi
out=$(cd "$WT" && python3 -I "$HOOK" <<<'{"tool_name":"Bash",' 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "malformed payload fails open"
else
  fail "malformed payload did not fail open. rc=$rc" "$out"
fi
rm -rf "$(dirname "$MAIN")"

# -------------------------------------------------------------------
# 19. Through the spine dispatcher (plugin/spine/dispatch.py).
# -------------------------------------------------------------------

echo "==> 19. Spine dispatch: PreToolUse denies, exit 2, first stderr line"

T=$(mktemp -d)
mkdir -p "$T/home" "$T/plugin/checks" "$T/repo/.git" "$T/repo/.claude/worktrees/agent-x"
echo '{"state":"adopted"}' > "$T/repo/.claude/workflow.json"
cp "$LOOM_ROOT/plugin/checks/06-cwd-drift-guard.py" "$T/plugin/checks/"
cp -r "$LOOM_ROOT/plugin/guards" "$T/plugin/guards"
REPO_REAL=$(realpath "$T/repo")
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "bd close loom-foo"}}))
' "$REPO_REAL/.claude/worktrees/agent-x")
out=$(printf '%s' "$payload" | HOME="$T/home" CLAUDE_PLUGIN_ROOT="$T/plugin" python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" PreToolUse 2>&1 >/dev/null); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q "Loom check cwd-drift-guard blocked this" && echo "$out" | grep -q "as its own"; then
  pass "dispatch.py denies bd close from a worker worktree"
else
  fail "dispatch.py did not deny. rc=$rc" "$out"
fi
rm -rf "$T"

# -------------------------------------------------------------------
# 20. Every guard check fails open when plugin/guards is missing, with no
# traceback and exit 0 (the import sits outside common.run()).
# -------------------------------------------------------------------

echo "==> 20. Missing plugin/guards fails open"

NG=$(mktemp -d)
mkdir -p "$NG/checks"
for c in 06-cwd-drift-guard 07-edit-write-pwd-guard 16-askuserquestion-option-cap 45-git-push-bd-sync; do
  cp "$LOOM_ROOT/plugin/checks/$c.py" "$NG/checks/"
  out=$(cd "$NG" && echo '{"tool_name":"Bash","tool_input":{"command":"git push"}}' | python3 -I "$NG/checks/$c.py" 2>&1); rc=$?
  if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
    pass "$c: no plugin/guards, exit 0 and silent"
  else
    fail "$c: did not fail open without plugin/guards. rc=$rc" "$out"
  fi
done
rm -rf "$NG"

# -------------------------------------------------------------------
# 21. Any linked worktree counts for the main session (loom-27ft.6).
# Bead worktrees live at <repo>/.worktrees/<slug>, and a worktree can sit
# anywhere. The check finds the main root from the worktree's .git file.
# -------------------------------------------------------------------

echo "==> 21. Bead worktree at <repo>/.worktrees/<slug> → refuse (loom-27ft.6)"

R=$(mktemp -d)
MAIN="$R/main"
mkdir -p "$MAIN"
(cd "$MAIN" && git init -q && git config user.email t@t && git config user.name t)
echo seed > "$MAIN/seed.txt"
(cd "$MAIN" && git add seed.txt && git commit -q -m seed)
MAIN_REAL=$(realpath "$MAIN")
BWT="$MAIN/.worktrees/bead-x"
(cd "$MAIN" && git worktree add -q "$BWT" -b frank/bead-x >/dev/null 2>&1)
mkdir -p "$BWT/sub/deeper"
OUTWT="$R/elsewhere-wt"
(cd "$MAIN" && git worktree add -q "$OUTWT" -b frank/out-x >/dev/null 2>&1)

out=$(run_hook "$BWT" Bash "git merge --no-ff frank/foo"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qF "$(realpath "$BWT")" && echo "$out" | grep -qF "cd $MAIN_REAL" && echo "$out" | grep -q "as its own"; then
  pass ".worktrees/<slug> cwd + git merge: refused, names worktree and main root"
else
  fail ".worktrees/<slug> cwd not refused or message wrong. rc=$rc" "$out"
fi
if [ "$(echo "$out" | wc -l)" -eq 1 ] && ! echo "$out" | grep -q "&&"; then
  pass "deny is one line with no chained cd"
else
  fail "deny shape wrong" "$out"
fi

for cmd in "git push" "bd close loom-foo" "bd update loom-foo --claim" "bd dolt push"; do
  out=$(run_hook "$BWT" Bash "$cmd"); rc=$?
  if [ "$rc" -eq 2 ]; then
    pass ".worktrees/<slug> + '$cmd': refused"
  else
    fail ".worktrees/<slug> + '$cmd' not refused. rc=$rc" "$out"
  fi
done

echo "==> 21b. Subdirectory of a bead worktree → refuse"

out=$(run_hook "$BWT/sub/deeper" Bash "git push"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qF "$(realpath "$BWT")" && ! echo "$out" | grep -qF "sub/deeper"; then
  pass "subdirectory cwd: refused, deny names the worktree root"
else
  fail "subdirectory cwd not handled. rc=$rc" "$out"
fi

echo "==> 21c. Worktree outside the repo folder → refuse"

out=$(run_hook "$OUTWT" Bash "git merge --no-ff frank/foo"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qF "cd $MAIN_REAL"; then
  pass "worktree beside the repo: refused, names the main root"
else
  fail "outside worktree not handled. rc=$rc" "$out"
fi

echo "==> 21d. Main checkout → allow"

for cmd in "git merge --no-ff frank/foo" "git push" "bd close loom-foo" "bd update loom-foo --claim" "bd dolt push"; do
  out=$(run_hook "$MAIN" Bash "$cmd"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "main checkout + '$cmd': allowed"
  else
    fail "main checkout refused. rc=$rc cmd=$cmd" "$out"
  fi
done

echo "==> 21e. Subagent in a bead worktree → allow (unchanged)"

out=$(run_hook_with_extra_payload "$BWT" Bash "git merge --no-ff frank/foo" '"agent_id":"w1"'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "agent_id + bead worktree: allowed"
else
  fail "subagent refused in bead worktree. rc=$rc" "$out"
fi
out=$(run_hook_with_extra_payload "$BWT" Bash "git push" '"agent_type":"general-purpose"'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "agent_type + bead worktree: allowed"
else
  fail "agent_type subagent refused in bead worktree. rc=$rc" "$out"
fi

echo "==> 21f. Read-only op in a bead worktree → allow"

out=$(run_hook "$BWT" Bash "git merge-base HEAD main"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "git merge-base in bead worktree: allowed"
else
  fail "read-only op refused. rc=$rc" "$out"
fi

echo "==> 21g. Submodule of a main checkout is not a linked worktree → allow"

SUBSRC="$R/subsrc"
mkdir -p "$SUBSRC"
(cd "$SUBSRC" && git init -q && git config user.email t@t && git config user.name t && echo s > s.txt && git add s.txt && git commit -q -m s)
(cd "$MAIN" && git -c protocol.file.allow=always submodule add -q "$SUBSRC" vendor/sub >/dev/null 2>&1)
if [ -f "$MAIN/vendor/sub/.git" ]; then
  out=$(run_hook "$MAIN/vendor/sub" Bash "git push"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "submodule cwd + git push: allowed"
  else
    fail "submodule treated as a linked worktree. rc=$rc" "$out"
  fi
else
  fail "submodule fixture not built (no .git file in vendor/sub)"
fi
echo "==> 21h. Clone with --separate-git-dir under a worktrees/ folder → allow"

SG=$(mktemp -d)
mkdir -p "$SG/worktrees"
(cd "$SG" && git clone -q --separate-git-dir "$SG/worktrees/clone.git" "$MAIN" "$SG/clone" >/dev/null 2>&1)
if [ -f "$SG/clone/.git" ] && grep -q "/worktrees/" "$SG/clone/.git"; then
  out=$(run_hook "$SG/clone" Bash "git push"); rc=$?
  if [ "$rc" -eq 0 ]; then
    pass "separate-git-dir clone + git push: allowed (no /.git/worktrees/ in gitdir)"
  else
    fail "separate-git-dir clone treated as a linked worktree. rc=$rc" "$out"
  fi
else
  fail "separate-git-dir fixture not built"
fi
rm -rf "$SG" "$R"

# -------------------------------------------------------------------
echo ""
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ] || exit 1
