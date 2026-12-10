#!/usr/bin/env bash
# The pre-commit regeneration step in an Adopted repo (loom-luvy.7).
# shellcheck disable=SC2034,SC2016  # variables are read inside eval strings
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LOOM_BIN="$LOOM_ROOT/plugin/bin/loom"
FIX="$LOOM_ROOT/lib/tests/fixtures/intent"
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
export CLAUDE_PLUGIN_ROOT="$LOOM_ROOT/plugin"

# newrepo NAME -> sets R, an Adopted repo with the shim, one commit
newrepo() {
  R="$TMP/$1"
  mkdir -p "$R/.claude"
  git -C "$R" init -q -b main
  echo '{"state":"adopted"}' > "$R/.claude/workflow.json"
  git -C "$R" add .claude/workflow.json
  git -C "$R" commit -q -m init
  cd "$R" || exit 1
  # Install the shim the way githooks_install does for an Adopted repo.
  # shellcheck disable=SC1091
  . "$LOOM_ROOT/plugin/lib/githooks.sh"
  githooks_install adopted "$LOOM_BIN" pre-commit > /dev/null
}

commit() { # commit MSG -> RC, ERR
  git commit -q -m "$1" > "$TMP/co" 2> "$TMP/ce"
  RC=$?
  ERR="$(cat "$TMP/ce")"
}

echo "==> valid record, no rules file"
newrepo ok
cp "$FIX/valid.yaml" .claude/requirements.yaml
git add .claude/requirements.yaml
commit rec
check "commit succeeds" '[ $RC -eq 0 ]'
python3 -I "$LOOM_ROOT/plugin/intent/generate.py" "$FIX/valid.yaml" > "$TMP/want.md"
git show HEAD:.claude/rules/requirements.md > "$TMP/got.md" 2> /dev/null
check "commit holds the generated rules file" 'cmp -s "$TMP/want.md" "$TMP/got.md"'

echo "==> invalid record"
newrepo bad
cp "$FIX/bad-id.yaml" .claude/requirements.yaml
git add .claude/requirements.yaml
commit rec
check "commit refused" '[ $RC -ne 0 ]'
check "one refusal line from the checker" '[ -n "$ERR" ] && ! printf "%s" "$ERR" | grep -q Traceback'
check "nothing new staged" '[ "$(git diff --cached --name-only)" = ".claude/requirements.yaml" ]'

echo "==> failing yq"
FAKE="$TMP/fakebin"
mkdir -p "$FAKE"
printf '#!/bin/sh\nexit 1\n' > "$FAKE/yq"
chmod +x "$FAKE/yq"
newrepo noyq
echo hi > README.md
git add README.md
PATH="$FAKE:$PATH" commit readme
check "README-only commit doesn't run yq" '[ $RC -eq 0 ]'
cp "$FIX/valid.yaml" .claude/requirements.yaml
git add .claude/requirements.yaml
PATH="$FAKE:$PATH" commit rec
check "record commit refused" '[ $RC -ne 0 ]'
check "refusal is the install line" 'printf "%s" "$ERR" | grep -q "Install it from https://github.com/mikefarah/yq"'

echo "==> partly staged record"
newrepo part
cp "$FIX/valid.yaml" .claude/requirements.yaml
git add .claude/requirements.yaml
sed '0,/^    text: "/s//    text: "Changed. /' "$FIX/valid.yaml" > .claude/requirements.yaml
cp "$FIX/valid.yaml" "$TMP/staged.yaml"
commit rec
check "commit succeeds" '[ $RC -eq 0 ]'
git show HEAD:.claude/rules/requirements.md > "$TMP/got.md" 2> /dev/null
check "rules file comes from the staged copy" 'cmp -s "$TMP/want.md" "$TMP/got.md"'

echo "==> record over budget"
newrepo over
cp "$FIX/over-budget.yaml" .claude/requirements.yaml
git add .claude/requirements.yaml
commit rec
check "commit succeeds" '[ $RC -eq 0 ]'
check "stderr holds the budget warning" 'printf "%s" "$ERR" | grep -q "warning: record: 41 active items exceed budget 40"'

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
