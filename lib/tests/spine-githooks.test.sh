#!/usr/bin/env bash
# shellcheck disable=SC2016,SC2034  # check bodies are eval strings, vars are read inside them
# Tests Loom's git hook shims, Guest guards and exclude block (loom-4xuv).
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LOOM_BIN="$LOOM_ROOT/plugin/bin/loom"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

export HOME="$TMP/home"
mkdir -p "$HOME"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com
export GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null

for lib in githooks guards exclude; do
  # shellcheck disable=SC1090
  [ -f "$LOOM_ROOT/plugin/lib/$lib.sh" ] && . "$LOOM_ROOT/plugin/lib/$lib.sh"
done

KEY="proj-ab12cd34"
PREFIX="guest-$KEY"

# newrepo NAME [guest|adopted] [bd_mode] -> sets R, with one commit
newrepo() {
  R="$TMP/$1"
  mkdir -p "$R"
  git -C "$R" init -q -b main
  git -C "$R" commit -q --allow-empty -m init
  mkdir -p "$R/.claude"
  case "${2:-}" in
    guest)
      printf '{"guest":{"active":true,"bd_mode":"%s","repo_key":"%s","bd_prefix":"%s"}}\n' \
        "${3:-none}" "$KEY" "$PREFIX" > "$R/.claude/workflow.json" ;;
    adopted) echo '{"state":"adopted"}' > "$R/.claude/workflow.json" ;;
  esac
  cd "$R" || exit 1
}

commit_rc() { # commit_rc MSG... -> rc, ERR
  git commit -q "$@" > "$TMP/co" 2> "$TMP/ce"
  RC=$?
  ERR="$(cat "$TMP/ce")"
}

echo "==> install_chains_existing"
newrepo chain guest
printf '#!/bin/sh\ntouch "%s/marker"\nexit 0\n' "$TMP" > .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > "$TMP/inst.out"
check "chained file exists" '[ -x .git/hooks/pre-commit.loom-chained ]'
check "shim in place" 'grep -q "loom-shim v1" .git/hooks/pre-commit'
rm -f "$TMP/marker"
echo ok > plain.txt && git add plain.txt
commit_rc -m "Add plain"
check "chained hook ran on commit" '[ -f "$TMP/marker" ]'
check "clean commit passes" '[ $RC -eq 0 ]'
rm -f "$TMP/marker"
mkdir -p .beads && echo x > .beads/a.jsonl && git add -f .beads/a.jsonl
commit_rc -m "Add beads"
check "guard runs after chained hook" '[ -f "$TMP/marker" ] && [ $RC -ne 0 ]'
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > "$TMP/inst2.out"
check "second install reports ok" 'grep -q "^ok: pre-commit" "$TMP/inst2.out" && ! grep -q "^changed" "$TMP/inst2.out"'
check "first install reported changed" 'grep -q "^changed: pre-commit" "$TMP/inst.out"'

echo "==> bd_style_hook_survives"
newrepo bd guest
cat > .git/hooks/pre-commit <<'HOOK'
#!/bin/sh
echo generated > generated.jsonl
git add generated.jsonl
HOOK
chmod +x .git/hooks/pre-commit
cp .git/hooks/pre-commit "$TMP/orig-hook"
githooks_install guest "$LOOM_BIN" pre-commit > /dev/null
echo a > a.txt && git add a.txt
commit_rc -m "Add a"
check "commit ok" '[ $RC -eq 0 ]'
check "generated file got committed" 'git ls-tree -r HEAD --name-only | grep -qx generated.jsonl'
githooks_remove
check "original restored byte-identical" 'cmp -s .git/hooks/pre-commit "$TMP/orig-hook" && [ -x .git/hooks/pre-commit ]'
check "no chained file left" '[ ! -e .git/hooks/pre-commit.loom-chained ]'

echo "==> guest_refuses_staged_loom_files"
newrepo guard guest
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
git add -f .claude/workflow.json
commit_rc -m "Add config"
check "commit refused" '[ $RC -ne 0 ]'
check "message names file" 'echo "$ERR" | grep -q ".claude/workflow.json"'
check "message has the restore advice" 'echo "$ERR" | grep -q "Guest mode keeps Loom.s files out of this repo. Unstage them with git restore --staged <file>."'
git restore --staged .claude/workflow.json
: > .git/info/exclude
echo '{}' > .claude/settings.local.json
git add -f .claude/settings.local.json
commit_rc -m "Add local settings"
check "settings.local.json refused with no exclude block" '[ $RC -ne 0 ] && echo "$ERR" | grep -q "settings.local.json"'
git restore --staged .claude/settings.local.json
mkdir -p docs/superpowers .superpowers && echo x > docs/superpowers/p.md && echo x > .superpowers/q.md
git add -f docs/superpowers/p.md .superpowers/q.md
commit_rc -m "Add plans"
check "superpowers paths refused" '[ $RC -ne 0 ] && echo "$ERR" | grep -q "docs/superpowers/p.md"'
git restore --staged docs .superpowers
mkdir -p .claude/rules && echo x > .claude/rules/loom-process.md && git add -f .claude/rules/loom-process.md
commit_rc -m "Add rules"
check "rules file refused" '[ $RC -ne 0 ]'
git restore --staged .claude/rules/loom-process.md

echo "==> exclude patterns refused at commit"
exclude_add 'secret-notes/' > /dev/null
mkdir -p secret-notes && echo x > secret-notes/n.md && git add -f secret-notes/n.md
commit_rc -m "Add notes"
check "exclude block pattern refused" '[ $RC -ne 0 ] && echo "$ERR" | grep -q "secret-notes/n.md"'
git restore --staged secret-notes/n.md
echo x > ':!odd' && git add -- ':(literal):!odd'
commit_rc -m "Add odd name"
check "pathspec-looking name passes the exclude check" '[ $RC -eq 0 ]'

echo "==> host_beads_allowed"
newrepo host guest host
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
mkdir -p .beads && echo x > .beads/issues.jsonl && git add -f .beads/issues.jsonl
commit_rc -m "Track beads"
check "host mode allows .beads" '[ $RC -eq 0 ]'

echo "==> commit_msg_guard"
newrepo msg guest personal
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
try_msg() { git commit -q --allow-empty "$@" > /dev/null 2> "$TMP/ce"; RC=$?; ERR="$(cat "$TMP/ce")"; }
try_msg -m "Fix parser (loom-4xuv)"
check "bead id refused" '[ $RC -ne 0 ]'
try_msg -m "Fix parser (loom-4xuv.2)"
check "child bead id refused" '[ $RC -ne 0 ]'
try_msg -m "Weave the loom"
check "word loom refused" '[ $RC -ne 0 ]'
try_msg -m "Use superpowers here"
check "superpowers refused" '[ $RC -ne 0 ]'
try_msg -m "Fix parser ($PREFIX-abc1)"
check "personal prefix id refused" '[ $RC -ne 0 ]'
try_msg -m "Fix parser"
check "plain message passes" '[ $RC -eq 0 ]'
try_msg -m "Fix parser again" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
check "trailer lines ignored" '[ $RC -eq 0 ]'
try_msg -m "Fix loomy parser"
check "loomy is not loom" '[ $RC -eq 0 ]'

echo "==> pre_push_guard"
newrepo push guest personal
git init -q --bare "$TMP/remote.git"
git remote add origin "$TMP/remote.git"
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
git push -q origin "HEAD:refs/heads/fix/guest-$KEY-abc1" > /dev/null 2> "$TMP/pe"
RC=$?
check "personal prefix branch refused" '[ $RC -ne 0 ] && ! git -C "$TMP/remote.git" rev-parse -q --verify "refs/heads/fix/guest-$KEY-abc1" > /dev/null'
git push -q origin "HEAD:refs/heads/loom-4xuv" > /dev/null 2>&1
check "bead id branch refused" '[ $? -ne 0 ]'
git push -q origin "HEAD:refs/heads/fix/parser" > /dev/null 2>&1
check "ordinary branch passes" '[ $? -eq 0 ] && git -C "$TMP/remote.git" rev-parse -q --verify refs/heads/fix/parser > /dev/null'

echo "==> worktree_shares_hooks"
newrepo wt guest
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
git worktree add -q "$TMP/wt-linked" -b side
cd "$TMP/wt-linked" || exit 1
mkdir -p .beads && echo x > .beads/a.jsonl && git add -f .beads/a.jsonl
commit_rc -m "From worktree"
check "linked worktree commit hits the guard" '[ $RC -ne 0 ] && echo "$ERR" | grep -q ".beads/a.jsonl"'
check "githooks_dir is the common dir's" '[ "$(githooks_dir)" = "$TMP/wt/.git/hooks" ]'
cd "$TMP/wt" || exit 1

echo "==> tracked_hooks_dir_refused"
newrepo husky guest
mkdir -p .husky && printf '#!/bin/sh\nexit 0\n' > .husky/pre-commit && chmod +x .husky/pre-commit
git add .husky/pre-commit && git commit -q -m "Add husky"
git config core.hooksPath .husky
before="$(git status --porcelain)"
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > "$TMP/h.out" 2> "$TMP/h.err"
RC=$?
check "install returns 1" '[ $RC -eq 1 ]'
check "says why" '[ -s "$TMP/h.err" ] || [ -s "$TMP/h.out" ]'
check "nothing written" '[ "$(git status --porcelain)" = "$before" ] && [ ! -e .husky/pre-commit.loom-chained ] && ! grep -q loom-shim .husky/pre-commit'
githooks_status guest > "$TMP/hs.out"
check "status reports missing" '[ $? -ne 0 ] || grep -q missing "$TMP/hs.out"'

echo "==> githooks_status"
newrepo status guest
githooks_status guest > "$TMP/s1.out"; RC=$?
check "missing -> rc 1" '[ $RC -eq 1 ] && grep -q "^pre-commit missing" "$TMP/s1.out"'
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
githooks_status guest > "$TMP/s2.out"; RC=$?
check "installed -> rc 0" '[ $RC -eq 0 ] && grep -q "^pre-push ok" "$TMP/s2.out"'
newrepo status2 adopted
githooks_install adopted "$LOOM_BIN" pre-commit > /dev/null
githooks_status adopted > "$TMP/s3.out"; RC=$?
check "adopted expects only pre-commit" '[ $RC -eq 0 ] && [ "$(wc -l < "$TMP/s3.out")" -eq 1 ]'
echo y > y.txt && git add y.txt
commit_rc -m "Adopted commit"
check "adopted shim passes" '[ $RC -eq 0 ]'

echo "==> missing_cli_guest_fails_closed"
newrepo nocli guest
githooks_install guest "$TMP/no/such/loom" pre-commit > /dev/null
echo z > z.txt && git add z.txt
commit_rc -m "Add z"
check "guest commit refused" '[ $RC -ne 0 ] && echo "$ERR" | grep -q "missing"'
newrepo nocli2 adopted
githooks_install adopted "$TMP/no/such/loom" pre-commit > /dev/null
echo z > z.txt && git add z.txt
commit_rc -m "Add z"
check "adopted commit allowed" '[ $RC -eq 0 ]'

echo "==> realpath_of_empty_fails"
check "empty path doesn't resolve to the cwd" '! _githooks_realpath "" > /dev/null'

echo "==> exclude_block_round_trip"
newrepo excl guest
printf '# mine\nlocal-thing\n' > .git/info/exclude
cp .git/info/exclude "$TMP/exclude-orig"
git worktree add -q "$TMP/excl-linked" -b side2
cd "$TMP/excl-linked" || exit 1
exclude_add '.claude/workflow.json' 'notes/' > /dev/null
exclude_add 'notes/' 'other/' > /dev/null
check "block in common dir" 'grep -q "^# BEGIN LOOM (Loom guest mode manages this block)" "$R/.git/info/exclude" && grep -q "^# END LOOM" "$R/.git/info/exclude"'
check "patterns deduped" '[ "$(grep -c "^notes/$" "$R/.git/info/exclude")" -eq 1 ] && [ "$(exclude_patterns | wc -l)" -eq 3 ]'
check "earlier lines intact" 'grep -q "^local-thing$" "$R/.git/info/exclude"'
check "exclude_path is common dir's" '[ "$(exclude_path)" = "$R/.git/info/exclude" ]'
exclude_remove
check "remove restores original" 'cmp -s "$R/.git/info/exclude" "$TMP/exclude-orig"'
printf '# BEGIN LOOM old style\nold/\n# END LOOM\n' >> "$R/.git/info/exclude"
exclude_add 'new/' > /dev/null
check "old block merged not duplicated" '[ "$(grep -c "^# BEGIN LOOM" "$R/.git/info/exclude")" -eq 1 ] && exclude_patterns | grep -qx "old/" && exclude_patterns | grep -qx "new/"'
printf '# mine\n# BEGIN LOOM stray\nkeep-me\n' > "$R/.git/info/exclude"
check "unterminated BEGIN gives no patterns" '[ -z "$(exclude_patterns)" ]'
exclude_remove
check "remove keeps lines after an unterminated BEGIN" 'grep -qx "keep-me" "$R/.git/info/exclude" && grep -q "^# BEGIN LOOM stray" "$R/.git/info/exclude"'
exclude_add 'new/' > /dev/null
check "add keeps lines after an unterminated BEGIN" 'grep -qx "keep-me" "$R/.git/info/exclude" && exclude_patterns | grep -qx "new/" && ! exclude_patterns | grep -qx "keep-me"'
cd "$R" || exit 1

echo "==> loom CLI"
"$LOOM_BIN" bogus > /dev/null 2> "$TMP/ue"; RC=$?
check "unknown subcommand exits 2" '[ $RC -eq 2 ] && [ -s "$TMP/ue" ]'
mkdir -p "$TMP/bin" && ln -sf "$LOOM_BIN" "$TMP/bin/loom"
newrepo viasym guest
githooks_install guest "$TMP/bin/loom" pre-commit > /dev/null
mkdir -p .beads && echo x > .beads/a.jsonl && git add -f .beads/a.jsonl
commit_rc -m "Via symlink"
check "works through a symlink" '[ $RC -ne 0 ] && echo "$ERR" | grep -q ".beads/a.jsonl"'

echo "==> sessionstart_names_missing_hooks"
newrepo ss adopted
mkdir -p "$TMP/plug/checks"
export CLAUDE_PLUGIN_ROOT="$TMP/plug"
unset CLAUDE_ENV_FILE
printf '{"cwd":"%s","session_id":"s1"}' "$R" | python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" SessionStart > "$TMP/ss.out" 2>/dev/null
check "adopted without shim says loom adopt" 'grep -q "git hooks aren.t installed here. Ask the owner to run loom adopt" "$TMP/ss.out"'
githooks_install adopted "$LOOM_BIN" pre-commit > /dev/null
printf '{"cwd":"%s","session_id":"s1"}' "$R" | python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" SessionStart > "$TMP/ss2.out" 2>/dev/null
check "with shim the issue is gone" '! grep -q "git hooks aren.t installed" "$TMP/ss2.out"'
newrepo ss2 guest
printf '{"cwd":"%s","session_id":"s1"}' "$R" | python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" SessionStart > "$TMP/ss3.out" 2>/dev/null
check "guest says loom guest" 'grep -q "Ask the owner to run loom guest" "$TMP/ss3.out" && grep -q "git hooks aren.t installed" "$TMP/ss3.out"'

echo "==> fix round 1"
# 1a. a guest commit from a linked worktree must not touch the common config
newrepo iso guest
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
git worktree add -q "$TMP/iso-linked" -b isoside
( cd "$TMP/iso-linked" && echo ok > fine.txt && git add fine.txt && git commit -q -m "Fine" ) > /dev/null 2> "$TMP/ie"
check "linked worktree clean commit passes" '[ $? -eq 0 ]'
git commit -q --allow-empty -m "In main" > /dev/null 2> "$TMP/ie2"
check "main checkout still commits afterwards" '[ $? -eq 0 ]'
check "common config core.bare not true" '[ "$(git config --file "$R/.git/config" --get core.bare)" != true ]'
check "common config has no core.worktree" '! git config --file "$R/.git/config" --get core.worktree > /dev/null'
# 1b. the exclude-block check still refuses from a linked worktree
exclude_add 'secret/' > /dev/null
( cd "$TMP/iso-linked" && mkdir -p secret && echo x > secret/n.md && git add -f secret/n.md && git commit -q -m "Leak" ) > /dev/null 2> "$TMP/ie3"
check "exclude block refuses from linked worktree" '[ $? -ne 0 ] && grep -q "secret/n.md" "$TMP/ie3"'

# 2. any in-tree hooks dir is refused, tracked or not
newrepo untracked guest
git config core.hooksPath .githooks
mkdir -p .githooks && printf '#!/bin/sh\nexit 0\n' > .githooks/pre-commit && chmod +x .githooks/pre-commit
before="$(git status --porcelain --ignored)"
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null 2> "$TMP/u.err"
RC=$?
check "untracked in-tree hooks dir refused" '[ $RC -eq 1 ] && [ -s "$TMP/u.err" ]'
check "untracked dir left alone" '[ "$(git status --porcelain --ignored)" = "$before" ] && [ ! -e .githooks/pre-commit.loom-chained ] && [ ! -e .githooks/commit-msg ]'
newrepo ignored guest
git config core.hooksPath .husky/_
mkdir -p .husky/_ && echo '*' > .husky/_/.gitignore
before="$(git status --porcelain --ignored)"
githooks_install guest "$LOOM_BIN" pre-commit > /dev/null 2> "$TMP/i.err"
RC=$?
check "ignored in-tree hooks dir refused" '[ $RC -eq 1 ] && [ -s "$TMP/i.err" ]'
check "ignored dir left alone" '[ "$(git status --porcelain --ignored)" = "$before" ] && [ ! -e .husky/_/pre-commit ]'

# 3. odd file names
newrepo names guest
githooks_install guest "$LOOM_BIN" pre-commit > /dev/null
mkdir -p .superpowers
printf x > ".superpowers/a	b.md"
printf x > '.superpowers/c"d.md'
git add -f .superpowers
commit_rc -m "Odd names"
check "tab and quote names refused" '[ $RC -ne 0 ]'
git restore --staged .superpowers

# 4. a symlink named .superpowers
newrepo link guest
githooks_install guest "$LOOM_BIN" pre-commit > /dev/null
ln -s /tmp .superpowers
git add -f .superpowers
commit_rc -m "Link"
check "symlink named .superpowers refused" '[ $RC -ne 0 ] && echo "$ERR" | grep -q "superpowers"'
git rm -q --cached .superpowers
mkdir -p docs && ln -s /tmp docs/superpowers
git add -f docs/superpowers
commit_rc -m "Link docs"
check "symlink named docs/superpowers refused" '[ $RC -ne 0 ]'
git rm -q --cached docs/superpowers

# 5. pre-push refuses a branch named loom
newrepo pushloom guest personal
git init -q --bare "$TMP/remote2.git"
git remote add origin "$TMP/remote2.git"
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
git push -q origin "HEAD:refs/heads/loom/ui" > /dev/null 2>&1
check "loom/ui branch refused" '[ $? -ne 0 ]'
git push -q origin "HEAD:refs/heads/fix/parser" > /dev/null 2>&1
check "fix/parser still passes" '[ $? -eq 0 ]'

# 6. fail closed when state can't be read
check "shim exports the install state" 'grep -q "^export LOOM_STATE_AT_INSTALL=.guest.$" "$R/.git/hooks/pre-commit"'
cp -r "$LOOM_ROOT/plugin" "$TMP/brokenplug"
printf 'import sys\nsys.exit(1)\n' > "$TMP/brokenplug/spine/state.py"
newrepo broken guest
githooks_install guest "$TMP/brokenplug/bin/loom" pre-commit > /dev/null
echo b > b.txt && git add b.txt
commit_rc -m "Broken state"
check "state.py failure refuses a guest commit" '[ $RC -ne 0 ] && echo "$ERR" | grep -q "can.t confirm the repo state"'
check "refusal names the shim path" 'echo "$ERR" | grep -qF "$R/.git/hooks/pre-commit"'
check "refusal never mentions no-verify" '! echo "$ERR" | grep -q -- "--no-verify"'
newrepo unreadable guest
githooks_install guest "$LOOM_BIN" pre-commit > /dev/null
echo b > b.txt && git add b.txt
chmod 000 .claude/workflow.json
commit_rc -m "Unreadable config"
chmod 644 .claude/workflow.json
check "unreadable config (reads Off) refuses a guest commit" '[ $RC -ne 0 ] && echo "$ERR" | grep -q "can.t confirm the repo state"'
newrepo adoptedok adopted
githooks_install adopted "$TMP/brokenplug/bin/loom" pre-commit > /dev/null
echo b > b.txt && git add b.txt
commit_rc -m "Adopted broken state"
check "adopted install still fails open" '[ $RC -eq 0 ]'

echo "==> fix round 2"
# 1a. a global core.hooksPath is refused and nothing is written
GCFG="$TMP/global.gitconfig"
printf '[core]\n\thooksPath = %s/globalhooks\n' "$TMP" > "$GCFG"
newrepo glob guest
GIT_CONFIG_GLOBAL="$GCFG" githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null 2> "$TMP/g.err"
RC=$?
check "global hooksPath refused" '[ $RC -eq 1 ] && [ -s "$TMP/g.err" ] && [ ! -e "$TMP/globalhooks" ]'
newrepo other
echo o > o.txt && git add o.txt
GIT_CONFIG_GLOBAL="$GCFG" git commit -q -m "Other repo" > /dev/null 2>&1
check "commit in an unrelated repo is unaffected" '[ $? -eq 0 ]'
# 1b. an absolute hooksPath into the main checkout, installed from a linked worktree
newrepo abspath guest
git config core.hooksPath "$R/hk"
git worktree add -q "$TMP/abspath-linked" -b abs
before="$(git status --porcelain --ignored)"
( cd "$TMP/abspath-linked" && githooks_install guest "$LOOM_BIN" pre-commit > /dev/null 2> "$TMP/a.err" )
check "main-tree hooksPath from a worktree refused" '[ $? -eq 1 ] && [ ! -e "$R/hk" ] && [ "$(git status --porcelain --ignored)" = "$before" ]'
# 1c. a folder inside the common git dir is fine
newrepo inside guest
git config core.hooksPath "$R/.git/myhooks"
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null 2> "$TMP/m.err"
check ".git/myhooks allowed" '[ $? -eq 0 ] && grep -q "loom-shim v1" "$R/.git/myhooks/pre-commit"'
mkdir -p .beads && echo x > .beads/a.jsonl && git add -f .beads/a.jsonl
commit_rc -m "In myhooks"
check "guard runs from .git/myhooks" '[ $RC -ne 0 ]'
# 1d. a bare repo with worktrees is refused in Guest
newrepo barefrom
git clone -q --bare "$R" "$TMP/bare.git"
git -C "$TMP/bare.git" worktree add -q "$TMP/bare-wt" main
cd "$TMP/bare-wt" || exit 1
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null 2> "$TMP/b.err"
check "bare repo refused in Guest" '[ $? -eq 1 ] && grep -qi "regular checkout" "$TMP/b.err" && [ ! -e "$TMP/bare.git/hooks/pre-commit" ]'
cd "$R" || exit 1

# 3. no info/ dir in the throwaway repo must not fail open
newrepo tmpl guest
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
exclude_add 'secret/' > /dev/null
mkdir -p "$TMP/tmpl-dir/hooks"
printf '[init]\n\ttemplateDir = %s/tmpl-dir\n' "$TMP" > "$TMP/tmpl.gitconfig"
mkdir -p secret && echo x > secret/n.md && git add -f secret/n.md
GIT_CONFIG_GLOBAL="$TMP/tmpl.gitconfig" git commit -q -m "Leak" > /dev/null 2> "$TMP/t.err"
check "exclude path refused with an info-less init template" '[ $? -ne 0 ] && grep -q "secret/n.md" "$TMP/t.err"'

echo "==> fix round 3"
mkdir -p "$TMP/fakebin-rp" "$TMP/fakebin-py"
printf '#!/bin/sh\nexit 1\n' > "$TMP/fakebin-rp/realpath"
printf '#!/bin/sh\nexit 1\n' > "$TMP/fakebin-py/python3"
chmod +x "$TMP/fakebin-rp/realpath" "$TMP/fakebin-py/python3"
newrepo rp guest
PATH="$TMP/fakebin-rp:$PATH" GIT_CONFIG_GLOBAL="$GCFG" githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > "$TMP/rp.out" 2> "$TMP/rp.err"
RC=$?
check "failing realpath: global hooksPath still refused" '[ $RC -eq 1 ] && [ ! -e "$TMP/globalhooks" ] && ! grep -q changed "$TMP/rp.out"'
PATH="$TMP/fakebin-py:$PATH" GIT_CONFIG_GLOBAL="$GCFG" githooks_install guest "$LOOM_BIN" pre-commit > "$TMP/py.out" 2> "$TMP/py.err"
RC=$?
check "failing python: global hooksPath refused" '[ $RC -eq 1 ] && [ -s "$TMP/py.err" ] && [ ! -e "$TMP/globalhooks" ] && ! grep -q changed "$TMP/py.out"'
PATH="$TMP/fakebin-py:$PATH" githooks_install guest "$LOOM_BIN" pre-commit > "$TMP/py2.out" 2> "$TMP/py2.err"
RC=$?
check "failing python: even the normal hooks dir is refused, nothing written" '[ $RC -eq 1 ] && [ ! -e .git/hooks/pre-commit ]'
githooks_install guest "$LOOM_BIN" pre-commit > /dev/null 2>&1
check "normal install still works afterwards" '[ $? -eq 0 ] && grep -q loom-shim .git/hooks/pre-commit'

echo "==> shim_falls_back_to_local_bin"
newrepo fallback guest
githooks_install guest "$TMP/no/such/loom" pre-commit > /dev/null
mkdir -p "$HOME/.local/bin"
printf '#!/bin/sh\necho "ran $*" > "%s/fallback.ran"\nexit 1\n' "$TMP" > "$HOME/.local/bin/loom"
chmod +x "$HOME/.local/bin/loom"
echo z > z.txt && git add z.txt
commit_rc -m "Add z"
check "shim ran ~/.local/bin/loom when LOOM_BIN is gone" '[ $RC -ne 0 ] && grep -q "ran git-hook pre-commit" "$TMP/fallback.ran" && ! echo "$ERR" | grep -q "missing"'
rm -f "$HOME/.local/bin/loom"

echo
echo "Results: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
