#!/usr/bin/env bash
# shellcheck disable=SC2016  # check bodies are eval strings
# loom adopt must not deadlock inside bd init (loom-eftt).
#
# bd init writes .beads/hooks, sets core.hooksPath, then commits. The commit
# fires the new pre-commit hook, which waits on the Dolt lock bd init still
# holds, until the hook's 300 s timeout. Loom runs bd init with --skip-hooks
# and installs the hooks after init exits.
#
# This runs the real bd. A shim stands in for the stall: an init without
# --skip-hooks hangs, so a regression fails at the timeout below, well under
# 300 s. A missing bd fails the test (loom-REQ-61).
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

REAL_BD="$(command -v bd || true)"
if [ -z "$REAL_BD" ]; then
  echo "  FAIL: bd is not installed, and this test needs it (loom-REQ-61)"
  exit 1
fi

export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com
export GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
unset BEADS_DIR BD_NON_INTERACTIVE
export HOME="$TMP/home"
mkdir -p "$HOME" "$TMP/bin"

cp "$FIX/fake-claude" "$TMP/bin/claude"
chmod +x "$TMP/bin/claude"
cat > "$TMP/bin/bd" <<SHIM
#!/usr/bin/env bash
echo "\$*" >> "$TMP/bd-calls.log"
if [ "\$1" = init ]; then
  case " \$* " in
    *" --skip-hooks "*) ;;
    *) sleep 300 ;;
  esac
fi
exec "$REAL_BD" "\$@"
SHIM
chmod +x "$TMP/bin/bd"
export PATH="$TMP/bin:$PATH"

echo "==> adopt_runs_bd_init_without_the_stall"
R="$TMP/repo"
mkdir -p "$R"
git -C "$R" init -q -b main
git -C "$R" commit -q --allow-empty -m init
cd "$R" || exit 1
timeout 60 "$LOOM_BIN" adopt > "$TMP/out.log" 2>&1 < /dev/null
RC=$?
check "adopt finishes inside 60 s" '[ $RC -ne 124 ]'
check "adopt reports beads initialised" 'grep -q "^changed: beads initialised" "$TMP/out.log"'
check "bd init got --skip-hooks" 'grep -q "^init .*--skip-hooks" "$TMP/bd-calls.log"'
check ".beads exists" '[ -d .beads ]'
check "bd hooks installed after init" 'grep -q "^hooks install" "$TMP/bd-calls.log"'
check "core.hooksPath points at .beads/hooks" '[ "$(git config core.hooksPath)" = "$R/.beads/hooks" ] || [ "$(git config core.hooksPath)" = ".beads/hooks" ]'
check "bd pre-commit hook exists" '[ -x .beads/hooks/pre-commit ]'

echo "==> loom_and_bd_hooks_coexist (loom-atwe)"
check "adopt prints no 'aren't installed' warning" '! grep -q "git hooks aren.t installed" "$TMP/out.log"'
check "adopt exits 0" '[ $RC -eq 0 ]'
check "pre-commit is Loom's shim" 'grep -q "loom-shim v1" .beads/hooks/pre-commit'
check "bd's own hook is chained behind it" 'grep -q "BEGIN BEADS INTEGRATION" .beads/hooks/pre-commit.loom-chained'
: > "$TMP/bd-calls.log"
git config user.name t
git config user.email t@example.com
echo x > f.txt
git add f.txt
timeout 60 git commit -q -m probe > "$TMP/commit.log" 2>&1 < /dev/null
check "commit succeeds" '[ $? -eq 0 ] && git log -1 --format=%s | grep -qx probe'
check "bd's hook fired on commit" 'grep -q "^hooks run pre-commit" "$TMP/bd-calls.log"'
# A broken record is only refused by Loom's own pre-commit step.
mkdir -p .claude
printf 'not: [valid\n' > .claude/requirements.yaml
git add .claude/requirements.yaml
timeout 60 git commit -q -m bad > "$TMP/bad.log" 2>&1 < /dev/null
BADRC=$?
check "Loom's hook fired and refused a broken record" '[ $BADRC -eq 1 ] && [ -s "$TMP/bad.log" ]'

echo "==> bd_reinstall_then_adopt_again (loom-atwe)"
bd hooks install --beads > "$TMP/reinstall.log" 2>&1 < /dev/null
# bd may rewrite the hook outright. Model that: bd's script lands over the shim.
cp .beads/hooks/pre-commit.loom-chained .beads/hooks/pre-commit
timeout 60 "$LOOM_BIN" adopt > "$TMP/out2.log" 2>&1 < /dev/null
RC2=$?
check "second adopt exits 0" '[ $RC2 -eq 0 ]'
check "second adopt has no 'Both' refusal" '! grep -q "Both pre-commit" "$TMP/out2.log"'
check "shim is back in front" 'grep -q "loom-shim v1" .beads/hooks/pre-commit'
check "chain holds bd's hook" 'grep -q "BEGIN BEADS INTEGRATION" .beads/hooks/pre-commit.loom-chained'

echo "==> missing_chain_is_loud (loom-atwe)"
printf '.beads/hooks/*.loom-chained\n' >> "$(git rev-parse --git-path info/exclude)"
timeout 60 "$LOOM_BIN" adopt > "$TMP/out3.log" 2>&1 < /dev/null
check "adopt warns when the chain file is ignored" 'grep -qi "ignored" "$TMP/out3.log"'
rm -f .beads/hooks/pre-commit.loom-chained
git rm -q --cached f.txt
echo y > f.txt
git add f.txt
git commit -q -m nochain > "$TMP/nochain.log" 2>&1 < /dev/null
check "commit with no chain names the fix" 'grep -q "loom adopt" "$TMP/nochain.log"'

echo ""
echo "Passed: $PASS  Failed: $FAIL"
[ "$FAIL" -eq 0 ]
