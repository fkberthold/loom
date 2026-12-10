#!/usr/bin/env bash
# Fixture tests for plugin/checks/45-git-push-bd-sync.py (ported from
# hooks/git-push-bd-sync.sh in loom-27ft.2).
#
# Covers the loom-u9v false-positive: when cwd has dirty .beads/ but the
# `git push` command is for a different repo (`cd /other && git push`),
# the hook must stay silent.
#
# Run:  bash lib/tests/git-push-bd-sync.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CHECK="$LOOM_ROOT/plugin/checks/45-git-push-bd-sync.py"
# The dispatcher sets LOOM_STATE for a check. The check runs in adopted repos only.
export LOOM_STATE=adopted

passed=0
failed=0

# The payload carries the cwd, as the harness sends it. $2 is the payload
# without its cwd, so splice the directory in.
run_hook() {
  local dir="$1" input="$2" payload
  payload=$(python3 -c '
import json, sys
d = json.loads(sys.argv[1])
d["cwd"] = sys.argv[2]
print(json.dumps(d))
' "$input" "$dir")
  (cd "$dir" && printf '%s' "$payload" | python3 -I "$CHECK" 2>&1)
}

assert_warns() {
  local name="$1" output="$2"
  if echo "$output" | grep -q 'git-push-bd-sync check'; then
    echo "  PASS: $name"
    passed=$((passed + 1))
  else
    echo "  FAIL: $name (expected warning, got:)"
    echo "$output" | sed 's/^/    /'
    failed=$((failed + 1))
  fi
}

assert_silent() {
  local name="$1" output="$2"
  if echo "$output" | grep -q 'git-push-bd-sync check'; then
    echo "  FAIL: $name (expected silent, got:)"
    echo "$output" | sed 's/^/    /'
    failed=$((failed + 1))
  else
    echo "  PASS: $name"
    passed=$((passed + 1))
  fi
}

mk_dirty_beads_repo() {
  local dir
  dir=$(mktemp -d)
  (cd "$dir" \
    && git init -q \
    && git config user.email t@e.x \
    && git config user.name t \
    && git config core.excludesFile /dev/null \
    && mkdir .beads \
    && printf '{"id":"a"}\n' > .beads/issues.jsonl \
    && git add . \
    && git commit -qm init) >/dev/null
  printf '{"id":"b"}\n' > "$dir/.beads/issues.jsonl"
  echo "$dir"
}

mk_clean_repo() {
  local dir
  dir=$(mktemp -d)
  (cd "$dir" \
    && git init -q \
    && git config user.email t@e.x \
    && git config user.name t \
    && touch README \
    && git add . \
    && git commit -qm init) >/dev/null
  echo "$dir"
}

mk_no_beads_repo() {
  mk_clean_repo
}

DIRTY=$(mk_dirty_beads_repo)
CLEAN=$(mk_dirty_beads_repo)  # second dirty repo
NOBEADS=$(mk_no_beads_repo)

# 1. Same-cwd push from a dirty-beads repo → WARN (regression)
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git push"}}')
assert_warns "same-cwd push warns when .beads/ is dirty" "$out"

# 2. `cd /clean && git push` from dirty cwd → SILENT (the loom-u9v bug)
out=$(run_hook "$DIRTY" "{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"cd $NOBEADS && git push\"}}")
assert_silent "cd-elsewhere-then-push is silent when target has no .beads/" "$out"

# 3. `cd /clean-with-no-beads ; git push` from dirty cwd → SILENT
out=$(run_hook "$DIRTY" "{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"cd $NOBEADS ; git push\"}}")
assert_silent "cd-elsewhere-with-semicolon is silent" "$out"

# 4. `cd /dirty-target && git push` from clean cwd → WARN about target
out=$(run_hook "$NOBEADS" "{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"cd $DIRTY && git push\"}}")
assert_warns "cd-to-dirty-target then push warns about target" "$out"

# 5. cwd has no .beads/, plain `git push` → SILENT (control)
out=$(run_hook "$NOBEADS" '{"tool_name":"Bash","tool_input":{"command":"git push"}}')
assert_silent "no-.beads/ cwd is silent" "$out"

# 6. --dry-run is always silent
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git push --dry-run"}}')
assert_silent "--dry-run is silent" "$out"

# 7. Non-Bash tool calls are ignored
out=$(run_hook "$DIRTY" '{"tool_name":"Edit","tool_input":{"command":"git push"}}')
assert_silent "non-Bash tools are ignored" "$out"

# Bug-class: chain shapes that resolve effective cwd correctly.

# 8. Multiple chained `cd`s — last cd before push wins
out=$(run_hook "$DIRTY" "{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"cd $DIRTY && cd $NOBEADS && git push\"}}")
assert_silent "chained cd's pick last (push target = no-beads)" "$out"

# 9. Relative cd path resolved against cwd
# The process cwd is a clean repo. The payload cwd is a parent that holds a
# repo with a dirty .beads/. Only a `cd ./dirty` resolved against the payload
# cwd reaches that repo, so the warning proves the resolution.
PARENT=$(mktemp -d)
mkdir "$PARENT/dirty"
(cd "$PARENT/dirty" \
  && git init -q \
  && git config user.email t@e.x \
  && git config user.name t \
  && git config core.excludesFile /dev/null \
  && mkdir .beads \
  && printf '{"id":"a"}\n' > .beads/issues.jsonl \
  && git add . \
  && git commit -qm init) >/dev/null
printf '{"id":"b"}\n' > "$PARENT/dirty/.beads/issues.jsonl"
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "tool_name": "Bash", "tool_input": {"command": "cd ./dirty && git push"}}))
' "$PARENT")
out=$(cd "$NOBEADS" && printf '%s' "$payload" | python3 -I "$CHECK" 2>&1)
assert_warns "relative cd ./dirty resolves against the payload cwd" "$out"
rm -rf "$PARENT"

# 10. Force-push variants stay covered (no --dry-run)
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git push --force"}}')
assert_warns "force-push warns when dirty" "$out"

# 11. Push with refspec
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git push origin main"}}')
assert_warns "push with refspec warns when dirty" "$out"

# Bug-class (loom-0r6): same Bash chain commits BEFORE pushing — the chain
# itself stages-and-commits .beads/, so the dirty-at-fire-time check would
# warn unnecessarily.

# 12. Chained: add + commit + push (dirty at fire-time) → SILENT
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git add .beads/issues.jsonl && git commit -m \"x\" && git push"}}')
assert_silent "chained commit-then-push is silent (simple)" "$out"

# 13. Chained: add + commit + bd dolt push + git push (multi-step) → SILENT
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git add .beads/issues.jsonl && git commit -m \"x\" && git pull --rebase=merges && bd dolt push && git push"}}')
assert_silent "chained commit-then-multi-step-then-push is silent" "$out"

# 14. Chained with semicolon separators → SILENT
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git add .beads/ ; git commit -m \"x\" ; git push"}}')
assert_silent "chained commit-then-push with semicolons is silent" "$out"

# 15. Push BEFORE commit in the chain (commit doesn't precede push) → WARN
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git push && git commit -m \"x\""}}')
assert_warns "push-then-commit (commit AFTER push) still warns" "$out"

# Bug-class (loom-phb): the canonical session-close block is batched as a
# MULTILINE Bash command (one command per line). The newline is the command
# separator — not `;` or `&&`. The loom-0r6 suppression regex only recognized
# `;`/`&&`, so the commit-then-push chain went undetected and the stale warning
# fired on essentially every multiline close. A newline between commit and push
# must suppress exactly as `;`/`&&` does.

# 16. Newline-separated: add + commit + push (the loom-phb gap) → SILENT
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git add .beads/issues.jsonl\ngit commit -m \"x\"\ngit push"}}')
assert_silent "newline-separated commit-then-push is silent" "$out"

# 17. Canonical CLAUDE.md close: close + add + commit + dolt push + push, newlines → SILENT
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"bd close foo\ngit add .beads/issues.jsonl\ngit commit -m \"x\"\nbd dolt push\ngit push\ngit status"}}')
assert_silent "canonical multiline session-close sequence is silent" "$out"

# 18. Mixed separators: commit on its own line, push after && — newline before push → SILENT
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git add .beads/issues.jsonl && git commit -m \"x\"\ngit push"}}')
assert_silent "mixed-separator commit-then-newline-push is silent" "$out"

# 19. Newline-separated but NO commit before push (genuine dirty case) → WARN
#     Pins the boundary: the suppression keys on an in-chain commit, not merely
#     on the presence of newlines.
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git pull --rebase=merges\ngit push"}}')
assert_warns "newline-separated push with no in-chain commit still warns" "$out"

# 20. Newline-separated push BEFORE commit (commit after push) → WARN
out=$(run_hook "$DIRTY" '{"tool_name":"Bash","tool_input":{"command":"git push\ngit commit -m \"x\""}}')
assert_warns "newline push-then-commit (commit AFTER push) still warns" "$out"

# Port cases (loom-27ft.2).

# 21. The advisory is plain text on stdout, not JSON, and the exit is 0.
out=$(cd "$DIRTY" && printf '{"cwd":"%s","tool_name":"Bash","tool_input":{"command":"git push"}}' "$DIRTY" | python3 -I "$CHECK" 2>/dev/null); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -q 'git-push-bd-sync check' && ! echo "$out" | grep -q 'hookSpecificOutput'; then
  echo "  PASS: advisory is plain text on stdout with exit 0"
  passed=$((passed + 1))
else
  echo "  FAIL: advisory shape (rc=$rc)"
  echo "$out" | sed 's/^/    /'
  failed=$((failed + 1))
fi

# 22. Only an adopted repo gets the advisory. Guest, off and unset stay silent.
for st in guest off ""; do
  out=$(cd "$DIRTY" && printf '{"cwd":"%s","tool_name":"Bash","tool_input":{"command":"git push"}}' "$DIRTY" | LOOM_STATE="$st" python3 -I "$CHECK" 2>&1)
  assert_silent "LOOM_STATE='$st' is silent" "$out"
done

# 23. The payload's cwd decides, not the process cwd.
out=$(cd "$NOBEADS" && printf '{"cwd":"%s","tool_name":"Bash","tool_input":{"command":"git push"}}' "$DIRTY" | python3 -I "$CHECK" 2>&1)
assert_warns "payload cwd = dirty repo, process cwd = clean: warns" "$out"

# 24. Without a payload cwd the check falls back to getcwd().
out=$(cd "$DIRTY" && printf '{"tool_name":"Bash","tool_input":{"command":"git push"}}' | python3 -I "$CHECK" 2>&1)
assert_warns "no payload cwd: falls back to getcwd()" "$out"

# 25. Bad input fails open.
out=$(cd "$DIRTY" && printf '{"tool_name":"Bash",' | python3 -I "$CHECK" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  echo "  PASS: malformed payload fails open"
  passed=$((passed + 1))
else
  echo "  FAIL: malformed payload did not fail open (rc=$rc)"
  echo "$out" | sed 's/^/    /'
  failed=$((failed + 1))
fi

# 26. Through the spine dispatcher: the text lands as additionalContext.
T=$(mktemp -d)
mkdir -p "$T/home" "$T/plugin/checks"
cp "$LOOM_ROOT/plugin/checks/45-git-push-bd-sync.py" "$T/plugin/checks/"
cp -r "$LOOM_ROOT/plugin/guards" "$T/plugin/guards"
DIRTY_ADOPTED=$(mk_dirty_beads_repo)
mkdir -p "$DIRTY_ADOPTED/.claude"
echo '{"state":"adopted"}' > "$DIRTY_ADOPTED/.claude/workflow.json"
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "git push"}}))
' "$(realpath "$DIRTY_ADOPTED")")
out=$(printf '%s' "$payload" | env -u LOOM_STATE HOME="$T/home" CLAUDE_PLUGIN_ROOT="$T/plugin" python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" PreToolUse 2>/dev/null); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -q 'additionalContext' && echo "$out" | grep -q 'git-push-bd-sync check'; then
  echo "  PASS: dispatch.py passes the advisory on as additionalContext"
  passed=$((passed + 1))
else
  echo "  FAIL: dispatch.py output (rc=$rc)"
  echo "$out" | sed 's/^/    /'
  failed=$((failed + 1))
fi
rm -rf "$T" "$DIRTY_ADOPTED"

# 27. Cleanup
rm -rf "$DIRTY" "$CLEAN" "$NOBEADS"

echo "---"
echo "$passed passed, $failed failed"
[ "$failed" -eq 0 ]
