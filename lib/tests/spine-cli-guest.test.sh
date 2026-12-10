#!/usr/bin/env bash
# shellcheck disable=SC2016,SC2034  # check bodies are eval strings, vars are read inside them
# Tests loom guest (loom-4xuv).
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LOOM_BIN="$LOOM_ROOT/plugin/bin/loom"
FIX="$LOOM_ROOT/lib/tests/fixtures/spine"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com
export GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null

mkdir -p "$TMP/bin"
cp "$FIX/fake-claude" "$TMP/bin/claude"
cp "$FIX/fake-bd" "$TMP/bin/bd"
chmod +x "$TMP/bin/claude" "$TMP/bin/bd"
export PATH="$TMP/bin:$PATH"

# shellcheck disable=SC1091
. "$LOOM_ROOT/plugin/lib/exclude.sh"

N=0
newhome() {
  N=$((N + 1))
  export HOME="$TMP/home$N"
  mkdir -p "$HOME"
}

newrepo() {
  newhome
  R="$TMP/r$N-$1"
  mkdir -p "$R"
  git -C "$R" init -q -b main
  git -C "$R" commit -q --allow-empty -m init
  cd "$R" || exit 1
}

state_json() { python3 -I "$LOOM_ROOT/plugin/spine/state.py" "${1:-.}"; }
state_field() { state_json "${2:-.}" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
sums() {
  local f
  for f in "$@"; do
    if [ -e "$f" ]; then cksum < "$f"; else echo "absent $f"; fi
  done
}

echo "==> guest_needs_beads_choice"
newrepo choice
OUT="$("$LOOM_BIN" guest 2>&1)"
RC=$?
check "exit 2" '[ $RC -eq 2 ]'
check "lists personal and none" 'printf "%s" "$OUT" | grep -q -e "--beads=personal" && printf "%s" "$OUT" | grep -q -e "--beads=none"'
check "no host without .beads" '! printf "%s" "$OUT" | grep -q -e "--beads=host"'
check "nothing written" '[ ! -e .claude ] && [ -z "$(exclude_patterns)" ]'
mkdir .beads
OUT="$("$LOOM_BIN" guest 2>&1)"
RC=$?
check "exit 2 with host beads" '[ $RC -eq 2 ]'
check "host listed" 'printf "%s" "$OUT" | grep -q -e "--beads=host"'
OUT="$("$LOOM_BIN" guest --beads=bogus 2>&1)"
check "bad value exits 2" '[ $? -eq 2 ]'
rmdir .beads
OUT="$("$LOOM_BIN" guest --beads=host 2>&1)"
check "host without .beads exits 2" '[ $? -eq 2 ]'

echo "==> guest_personal_tree_clean"
newrepo personal
OUT="$("$LOOM_BIN" guest --beads=personal 2>&1)"
RC=$?
KEY="$(state_field repo_key)"
check "exit 0" '[ $RC -eq 0 ]'
check "git status is empty" '[ -z "$(git status --porcelain)" ]'
check "state is guest" '[ "$(state_field name)" = guest ]'
check "guest block" 'python3 -I -c "
import json
g = json.load(open(\".claude/workflow.json\"))[\"guest\"]
assert g == {\"active\": True, \"bd_mode\": \"personal\", \"repo_key\": \"$KEY\", \"bd_prefix\": \"guest-$KEY\"}, g"'
check "local settings has the three ids" 'grep -q "loom@loom" .claude/settings.local.json && grep -q "superpowers@claude-plugins-official" .claude/settings.local.json && grep -q "beadpowers@beadpowers-dev" .claude/settings.local.json'
check "exclude block lists the files" '[ "$(exclude_patterns | wc -l)" -eq 7 ] && exclude_patterns | grep -qx ".claude/settings.local.json"'
check "three shims" 'grep -q loom-shim .git/hooks/pre-commit && grep -q loom-shim .git/hooks/commit-msg && grep -q loom-shim .git/hooks/pre-push'
check "rules file equals assemble" 'python3 -I "$LOOM_ROOT/plugin/spine/rules.py" assemble | cmp -s - .claude/rules/loom-process.md'
check "bd got the guest prefix" 'grep -q -e "--prefix guest-$KEY" "$HOME/bd-calls.log"'
check "personal workspace exists" '[ -d "$HOME/.loom/guests/$KEY/.beads" ]'
check "no .beads in the repo" '[ ! -e .beads ]'
check "claude install logged" 'grep -q "plugin install loom@loom --scope user" "$HOME/claude-calls.log"'
check "link resolves to the CLI" '[ "$(readlink -f "$HOME/.local/bin/loom")" = "$(readlink -f "$LOOM_BIN")" ]'
check "final line" 'printf "%s" "$OUT" | grep -q "^Loom: guest. Nothing Loom writes here gets committed. Loom loads at the next session start, or after /reload-plugins.$"'

echo "==> guest_from_worktree_writes_main"
newrepo wt
git worktree add -q "$TMP/wt$N" -b side
cd "$TMP/wt$N" || exit 1
"$LOOM_BIN" guest --beads=none > /dev/null 2>&1
RC=$?
check "exit 0" '[ $RC -eq 0 ]'
check "files in the main checkout" '[ -f "$R/.claude/workflow.json" ] && [ -f "$R/.claude/settings.local.json" ] && [ -f "$R/.claude/rules/loom-process.md" ]'
check "nothing in the worktree" '[ ! -e .claude ]'
check "state is guest from the worktree" '[ "$(state_field name .)" = guest ]'
check "main tree clean" '[ -z "$(git -C "$R" status --porcelain)" ]'
cd "$R" || exit 1

echo "==> guest_off_round_trip"
newrepo round
printf '#!/bin/sh\nexit 0\n' > .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
OLDHOOK="$(cksum < .git/hooks/pre-commit)"
"$LOOM_BIN" guest --beads=personal > /dev/null 2>&1
KEY="$(state_field repo_key)"
check "chained hook parked" '[ -x .git/hooks/pre-commit.loom-chained ]'
OUT="$("$LOOM_BIN" off 2>&1)"
RC=$?
check "exit 0" '[ $RC -eq 0 ]'
check "exclude block gone" '[ -z "$(exclude_patterns)" ]'
check "local settings gone" '[ ! -e .claude/settings.local.json ]'
check "shims gone and hook restored" '[ ! -e .git/hooks/commit-msg ] && [ "$(cksum < .git/hooks/pre-commit)" = "$OLDHOOK" ]'
check "personal workspace remains" '[ -d "$HOME/.loom/guests/$KEY/.beads" ]'
check "state is off" '[ "$(state_field name)" = off ]'

echo "==> guest_off_keeps_other_settings"
newrepo keep
mkdir -p .claude
python3 -I -c '
import json
d = {"permissions": {"allow": ["Bash(ls)"]},
     "enabledPlugins": {"superpowers@claude-plugins-official": True}}
open(".claude/settings.local.json", "w").write(json.dumps(d, indent=2) + "\n")'
BEFORE="$(sums .claude/settings.local.json)"
"$LOOM_BIN" guest --beads=none > /dev/null 2>&1
MID="$(sums .claude/settings.local.json)"
"$LOOM_BIN" off > /dev/null 2>&1
AFTER="$(sums .claude/settings.local.json)"
check "guest changed the file" '[ "$BEFORE" != "$MID" ]'
check "byte-identical after off" '[ "$BEFORE" = "$AFTER" ]'
check "workflow.json gone" '[ ! -e .claude/workflow.json ]'

echo "==> guest_off_restores_replaced_values"
newrepo replaced
mkdir -p .claude
python3 -I -c '
import json
d = {"enabledPlugins": {"loom@loom": False, "superpowers@claude-plugins-official": False}}
open(".claude/settings.local.json", "w").write(json.dumps(d, indent=2) + "\n")'
BEFORE="$(sums .claude/settings.local.json)"
"$LOOM_BIN" guest --beads=none > /dev/null 2>&1
check "guest set them true" 'grep -q "\"loom@loom\": true" .claude/settings.local.json'
"$LOOM_BIN" off > /dev/null 2>&1
AFTER="$(sums .claude/settings.local.json)"
check "false values restored byte-identical" '[ "$BEFORE" = "$AFTER" ]'

echo "==> guest_refuses_in_adopted"
newrepo adopted
"$LOOM_BIN" adopt > /dev/null 2>&1
OUT="$("$LOOM_BIN" guest --beads=none 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "message" 'printf "%s" "$OUT" | grep -q "This repo commits Loom.s state, so Guest mode can.t hide it. Run loom off --remove-tracked first."'
check "no exclude block" '[ -z "$(exclude_patterns)" ]'
check "state still adopted" '[ "$(state_field name)" = adopted ]'

echo "==> guest_tracked_hooks_dir"
newrepo husky
mkdir .husky
printf '#!/bin/sh\n' > .husky/pre-commit
git add .husky
git commit -q -m husky
git config core.hooksPath .husky
OUT="$("$LOOM_BIN" guest --beads=none 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "names the guard failure" 'printf "%s" "$OUT" | grep -q "^Guest guards aren.t installed: "'
check "other steps done" '[ -f .claude/settings.local.json ] && [ -f .claude/rules/loom-process.md ] && [ -n "$(exclude_patterns)" ]'
check "state is guest" '[ "$(state_field name)" = guest ]'
check "final line still printed" 'printf "%s" "$OUT" | grep -q "^Loom: guest."'
check "tracked hooks dir untouched" '[ "$(cat .husky/pre-commit)" = "#!/bin/sh" ]'
check "tree stays clean" '[ -z "$(git status --porcelain)" ]'

echo "==> guest_rerun_keeps_mode"
newrepo rerun
"$LOOM_BIN" guest --beads=none > /dev/null 2>&1
BEFORE="$(sums .claude/workflow.json .claude/settings.local.json .claude/rules/loom-process.md .git/hooks/pre-commit)"
"$LOOM_BIN" guest > /dev/null 2>&1
RC=$?
AFTER="$(sums .claude/workflow.json .claude/settings.local.json .claude/rules/loom-process.md .git/hooks/pre-commit)"
check "exit 0" '[ $RC -eq 0 ]'
check "bd_mode kept" '[ "$(python3 -I -c "import json; print(json.load(open(\".claude/workflow.json\"))[\"guest\"][\"bd_mode\"])")" = none ]'
check "files unchanged" '[ "$BEFORE" = "$AFTER" ]'
check "tree clean" '[ -z "$(git status --porcelain)" ]'

echo "==> guest_refuses_user_scope"
newhome
git init -q -b main "$HOME"
cd "$HOME" || exit 1
OUT="$("$LOOM_BIN" guest --beads=none 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "names user-level .claude" 'printf "%s" "$OUT" | grep -q "user-level ~/.claude"'
check "nothing written" '[ ! -e .claude/workflow.json ]'

echo "==> guest_bd_failure"
newrepo bdfail
cp "$TMP/bin/bd" "$TMP/bin/bd.keep"
printf '#!/usr/bin/env bash\necho boom >&2\nexit 1\n' > "$TMP/bin/bd"
OUT="$("$LOOM_BIN" guest --beads=personal 2>&1)"
RC=$?
mv "$TMP/bin/bd.keep" "$TMP/bin/bd"
check "exit 1" '[ $RC -eq 1 ]'
check "failed line" 'printf "%s" "$OUT" | grep -q "^failed: .*boom"'

echo "==> guest_refuses_tracked_workflow"
newrepo tracked
mkdir -p .claude
echo '{"state":"off"}' > .claude/workflow.json
git add -f .claude/workflow.json
git commit -q -m "old loom"
git config core.hooksPath .husky
EXBEFORE="$(cat .git/info/exclude 2> /dev/null; echo end)"
SBEFORE="$(git status --porcelain)"
OUT="$("$LOOM_BIN" guest --beads=none 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "names the path and why" 'printf "%s" "$OUT" | grep -q ".claude/workflow.json" && printf "%s" "$OUT" | grep -qi "tracked"'
check "names git rm --cached" 'printf "%s" "$OUT" | grep -q "git rm --cached"'
check "exclude file unchanged" '[ "$(cat .git/info/exclude 2> /dev/null; echo end)" = "$EXBEFORE" ]'
check "tree unchanged" '[ "$(git status --porcelain)" = "$SBEFORE" ]'
check "workflow.json untouched" '[ "$(cat .claude/workflow.json)" = "{\"state\":\"off\"}" ]'
check "nothing else written" '[ ! -e .claude/settings.local.json ] && [ ! -e .claude/rules/loom-process.md ]'
check "state still off" '[ "$(state_field name)" = off ]'

echo "==> guest_refuses_unignorable_local_settings"
newrepo negate
printf '.claude/**\n!.claude/*.local.json\n' > .gitignore
git add .gitignore
git commit -q -m ignore
EXBEFORE="$(cat .git/info/exclude 2> /dev/null; echo end)"
OUT="$("$LOOM_BIN" guest --beads=none 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "names the path and why" 'printf "%s" "$OUT" | grep -q ".claude/settings.local.json" && printf "%s" "$OUT" | grep -qi "not ignored"'
check "exclude file unchanged" '[ "$(cat .git/info/exclude 2> /dev/null; echo end)" = "$EXBEFORE" ]'
check "no untracked files" '[ -z "$(git status --porcelain)" ]'
check "nothing written" '[ ! -e .claude/settings.local.json ] && [ ! -e .claude/workflow.json ]'

echo "==> off_clears_stray_exclude_block"
newrepo stray
mkdir -p .claude
echo '[1]' > .claude/settings.local.json
OUT="$("$LOOM_BIN" guest --beads=none 2>&1)"
RC=$?
check "guest fails on a malformed settings file" '[ $RC -eq 1 ]'
check "state is off" '[ "$(state_field name)" = off ]'
"$LOOM_BIN" off > /dev/null 2>&1
check "off exits 0 and leaves no block" '[ $? -eq 0 ] && [ -z "$(exclude_patterns)" ] && ! grep -q "BEGIN LOOM" .git/info/exclude'

echo "==> guest_refuses_symlinked_rules"
newrepo rules
mkdir -p "$HOME/.claude/rules"
mkdir -p .claude
ln -s "$HOME/.claude/rules" .claude/rules
OUT="$("$LOOM_BIN" guest --beads=none 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "user-level message" 'printf "%s" "$OUT" | grep -q "user-level ~/.claude"'
check "nothing written into user rules" '[ -z "$(ls -A "$HOME/.claude/rules")" ]'
rm -f .claude/rules
newrepo arules
mkdir -p "$HOME/.claude/rules" .claude
ln -s "$HOME/.claude/rules" .claude/rules
"$LOOM_BIN" adopt > /dev/null 2>&1
check "adopt refuses the same way" '[ $? -eq 1 ] && [ -z "$(ls -A "$HOME/.claude/rules")" ]'

echo "==> rules_temp_file_never_in_tree"
newrepo tmpfile
"$LOOM_BIN" guest --beads=none > /dev/null 2>&1
check "guest leaves no tmp in the tree" '[ -z "$(find . -path ./.git -prune -o -name "loom-process.md.tmp" -print)" ]'
check "guest leaves no tmp in the git dir" '[ -z "$(ls .git | grep -i "loom-rules")" ]'
newrepo tmpadopt
"$LOOM_BIN" adopt > /dev/null 2>&1
check "adopt leaves no tmp in the tree" '[ -z "$(find . -path ./.git -prune -o -name "loom-process.md.tmp" -print)" ]'

echo "==> guest_personal_needs_bd"
newrepo nobd
mkdir -p "$TMP/nobd"
cp "$FIX/fake-claude" "$TMP/nobd/claude"
chmod +x "$TMP/nobd/claude"
NOBD_PATH="$TMP/nobd"
IFS=: read -r -a DIRS <<< "$PATH"
for d in "${DIRS[@]}"; do
  [ -x "$d/bd" ] || [ "$d" = "$TMP/bin" ] || NOBD_PATH="$NOBD_PATH:$d"
done
OUT="$(PATH="$NOBD_PATH" "$LOOM_BIN" guest --beads=personal 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "failed line" 'printf "%s" "$OUT" | grep -q "^failed: .*bd"'
newrepo nobdnone
OUT="$(PATH="$NOBD_PATH" "$LOOM_BIN" guest --beads=none 2>&1)"
check "none mode needs no bd" '[ $? -eq 0 ]'

echo "==> guest_refuses_symlinked_claude_dir"
newrepo symclaude
mkdir cfg
: > cfg/keep
ln -s cfg .claude
git add cfg .claude
git commit -q -m "claude is a link"
EXBEFORE="$(cat .git/info/exclude 2> /dev/null; echo end)"
OUT="$("$LOOM_BIN" guest --beads=none 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "names a path and says not ignored" 'printf "%s" "$OUT" | grep -q "claude/workflow.json" && printf "%s" "$OUT" | grep -qi "not ignored"'
check "exclude file unchanged" '[ "$(cat .git/info/exclude 2> /dev/null; echo end)" = "$EXBEFORE" ]'
check "tree unchanged" '[ -z "$(git status --porcelain)" ] && [ ! -e cfg/workflow.json ]'
check "no success line" '! printf "%s" "$OUT" | grep -q "^Loom: guest"'

echo "==> off_refuses_symlinked_rules"
newrepo offrules
"$LOOM_BIN" guest --beads=none > /dev/null 2>&1
mkdir -p "$HOME/.claude/rules"
echo keep > "$HOME/.claude/rules/loom-process.md"
rm -rf .claude/rules
ln -s "$HOME/.claude/rules" .claude/rules
OUT="$("$LOOM_BIN" off 2>&1)"
RC=$?
check "guest off exits 1" '[ $RC -eq 1 ]'
check "user rules file survives" '[ "$(cat "$HOME/.claude/rules/loom-process.md")" = keep ]'
newrepo offrulesadopt
"$LOOM_BIN" adopt > /dev/null 2>&1
echo keep > "$HOME/.claude/rules/loom-process.md" 2> /dev/null || { mkdir -p "$HOME/.claude/rules"; echo keep > "$HOME/.claude/rules/loom-process.md"; }
rm -rf .claude/rules
ln -s "$HOME/.claude/rules" .claude/rules
"$LOOM_BIN" off --remove-tracked > /dev/null 2>&1
check "adopted off refuses and the file survives" '[ $? -eq 1 ] && [ "$(cat "$HOME/.claude/rules/loom-process.md")" = keep ]'

echo "==> rules_file_mode"
newrepo mode
"$LOOM_BIN" guest --beads=none > /dev/null 2>&1
check "guest rules file is 644" '[ "$(stat -c %a .claude/rules/loom-process.md)" = 644 ]'
newrepo modeadopt
"$LOOM_BIN" adopt > /dev/null 2>&1
check "adopt rules file is 644" '[ "$(stat -c %a .claude/rules/loom-process.md)" = 644 ]'

echo "==> guest_mktemp_failure_fails_closed"
newrepo badmk
printf 'mine\n' > .git/info/exclude
mkdir -p "$TMP/badmk"
printf '#!/bin/sh\nexit 1\n' > "$TMP/badmk/mktemp"
chmod +x "$TMP/badmk/mktemp"
OUT="$(PATH="$TMP/badmk:$PATH" "$LOOM_BIN" guest --beads=none 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "user exclude untouched" '[ "$(cat .git/info/exclude)" = mine ]'
check "nothing written" '[ ! -e .claude/workflow.json ]'
PATH="$TMP/badmk:$PATH" "$LOOM_BIN" off > /dev/null 2>&1
check "off with a failing mktemp keeps the user exclude" '[ "$(cat .git/info/exclude)" = mine ]'

echo "==> guest_status_missing_hooks_says_guest"
newrepo gstat
"$LOOM_BIN" guest --beads=none > /dev/null 2>&1
rm -f .git/hooks/pre-commit .git/hooks/commit-msg .git/hooks/pre-push
OUT="$("$LOOM_BIN" status 2>&1)"
check "missing-hooks line says loom guest" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*git hooks.*Run loom guest\."'

echo
echo "Passed: $PASS  Failed: $FAIL"
[ "$FAIL" -eq 0 ]
