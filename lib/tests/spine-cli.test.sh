#!/usr/bin/env bash
# shellcheck disable=SC2016,SC2034  # check bodies are eval strings, vars are read inside them
# Tests the loom CLI's adopt, off, status and exception (loom-4xuv).
set -uo pipefail
# The exception CLI filters denies by the calling session (loom-lx5d). The
# fixtures log their own session ids, so a caller's real Claude Code
# session id must not leak in.
unset CLAUDE_CODE_SESSION_ID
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

N=0
# newhome sets a fresh HOME.
newhome() {
  N=$((N + 1))
  export HOME="$TMP/home$N"
  mkdir -p "$HOME"
}

# newrepo NAME: fresh HOME, a repo with one commit, cwd inside it.
newrepo() {
  newhome
  R="$TMP/r$N-$1"
  mkdir -p "$R"
  git -C "$R" init -q -b main
  git -C "$R" commit -q --allow-empty -m init
  cd "$R" || exit 1
}

sums() { # sums FILE... -> one checksum line per file
  local f
  for f in "$@"; do
    if [ -e "$f" ]; then cksum < "$f"; else echo "absent $f"; fi
  done
}

state_of() { python3 -I "$LOOM_ROOT/plugin/spine/state.py" "${1:-.}" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["name"])'; }

echo "==> adopt_fresh_repo"
newrepo fresh
OUT="$("$LOOM_BIN" adopt 2>&1)"
RC=$?
check "exit 0" '[ $RC -eq 0 ]'
check "settings.json written" 'grep -q "loom@loom" .claude/settings.json && grep -q "superpowers@claude-plugins-official" .claude/settings.json && grep -q "beadpowers@beadpowers-dev" .claude/settings.json'
check "marketplaces declared" 'grep -q "fkberthold/loom" .claude/settings.json && grep -q "fkberthold/beadpowers" .claude/settings.json'
check "workflow.json adopted" '[ "$(state_of .)" = adopted ]'
check "rules file equals assemble" 'python3 -I "$LOOM_ROOT/plugin/spine/rules.py" assemble | cmp -s - .claude/rules/loom-process.md'
check "pre-commit shim exists" 'grep -q "loom-shim v1" .git/hooks/pre-commit'
check "loom marketplace auto-updates" 'python3 -I -c "import json,sys; sys.exit(0 if json.load(open(\".claude/settings.json\"))[\"extraKnownMarketplaces\"][\"loom\"].get(\"autoUpdate\") is True else 1)"'
check "claude marketplace add logged" 'grep -q "plugin marketplace add fkberthold/loom" "$HOME/claude-calls.log"'
check "claude install logged" 'grep -q "plugin install loom@loom --scope user" "$HOME/claude-calls.log"'
check "bd init ran" '[ -d .beads ]'
check "link resolves to the CLI" '[ "$(readlink -f "$HOME/.local/bin/loom")" = "$(readlink -f "$LOOM_BIN")" ]'
check "final line printed" 'printf "%s" "$OUT" | grep -q "^Loom: adopted. Commit .claude/ (and .beads/ if it.s new) to share it. Loom loads at the next session start, or after /reload-plugins.$"'
check "user scope stays false" 'grep -q "\"loom@loom\": false" "$HOME/.claude/settings.json"'

echo "==> adopt_twice_is_noop"
BEFORE="$(sums .claude/settings.json .claude/workflow.json .claude/rules/loom-process.md .git/hooks/pre-commit)"
OUT2="$("$LOOM_BIN" adopt 2>&1)"
RC=$?
AFTER="$(sums .claude/settings.json .claude/workflow.json .claude/rules/loom-process.md .git/hooks/pre-commit)"
check "exit 0" '[ $RC -eq 0 ]'
check "only ok lines before the final one" '[ -z "$(printf "%s\n" "$OUT2" | grep -v "^ok: " | grep -v "^Loom: adopted\.")" ]'
check "checksums unchanged" '[ "$BEFORE" = "$AFTER" ]'
check "claude not called again" '[ "$(wc -l < "$HOME/claude-calls.log")" -eq 2 ]'

echo "==> adopt_preserves_other_settings"
newrepo keep
mkdir -p .claude
python3 -I -c '
import json
d = {"permissions": {"allow": ["Bash(ls)"], "deny": []},
     "enabledPlugins": {"other@mkt": True}}
open(".claude/settings.json", "w").write(json.dumps(d, indent=2) + "\n")'
BEFORE="$(sums .claude/settings.json)"
"$LOOM_BIN" adopt > /dev/null 2>&1
MID="$(sums .claude/settings.json)"
"$LOOM_BIN" off --remove-tracked > /dev/null 2>&1
AFTER="$(sums .claude/settings.json)"
check "adopt changed the file" '[ "$BEFORE" != "$MID" ]'
check "byte-identical after off --remove-tracked" '[ "$BEFORE" = "$AFTER" ]'
check "workflow.json gone" '[ ! -e .claude/workflow.json ]'
check "rules file gone" '[ ! -e .claude/rules/loom-process.md ]'

echo "==> adopt_from_subdir"
newrepo sub
mkdir -p deep/er
cd deep/er || exit 1
"$LOOM_BIN" adopt > /dev/null 2>&1
check "files at the toplevel" '[ -f "$R/.claude/settings.json" ] && [ -f "$R/.claude/workflow.json" ] && [ -f "$R/.claude/rules/loom-process.md" ]'
check "nothing in the subdir" '[ ! -e .claude ]'
cd "$R" || exit 1

echo "==> adopt_refuses_in_guest"
newrepo guest
mkdir -p .claude
echo '{"guest":{"active":true,"bd_mode":"none","repo_key":"k","bd_prefix":null}}' > .claude/workflow.json
OUT="$("$LOOM_BIN" adopt 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "message" 'printf "%s" "$OUT" | grep -q "This repo is in Guest mode. Run loom off first."'
check "nothing written" '[ ! -e .claude/settings.json ] && [ ! -e .git/hooks/pre-commit ]'

echo "==> adopt_outside_repo"
newhome
mkdir -p "$TMP/norepo"
cd "$TMP/norepo" || exit 1
"$LOOM_BIN" adopt > /dev/null 2>&1
check "exit 1 outside a repo" '[ $? -eq 1 ]'

echo "==> adopt_chains_existing_hook"
newrepo chain
printf '#!/bin/sh\nexit 0\n' > .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
"$LOOM_BIN" adopt > /dev/null 2>&1
check "old hook chained" '[ -x .git/hooks/pre-commit.loom-chained ]'
check "shim in place" 'grep -q "loom-shim v1" .git/hooks/pre-commit'

echo "==> adopt_hooks_refused_exits_1"
newrepo refuse
mkdir hooksdir
git config core.hooksPath "$R/hooksdir"
OUT="$("$LOOM_BIN" adopt 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "names the hooks failure" 'printf "%s" "$OUT" | grep -q "^Loom.s git hooks aren.t installed: "'
check "other steps finished" '[ -f .claude/settings.json ] && [ -f .claude/rules/loom-process.md ]'

echo "==> off_adopted_needs_flag"
newrepo offflag
"$LOOM_BIN" adopt > /dev/null 2>&1
BEFORE="$(sums .claude/settings.json .claude/workflow.json .claude/rules/loom-process.md .git/hooks/pre-commit)"
OUT="$("$LOOM_BIN" off 2>&1)"
RC=$?
AFTER="$(sums .claude/settings.json .claude/workflow.json .claude/rules/loom-process.md .git/hooks/pre-commit)"
check "exit 1 without the flag" '[ $RC -eq 1 ]'
check "message" 'printf "%s" "$OUT" | grep -q "This repo commits Loom.s state. loom off --remove-tracked removes these from the working tree, then you commit that."'
check "files unchanged" '[ "$BEFORE" = "$AFTER" ]'
OUT="$("$LOOM_BIN" off --remove-tracked 2>&1)"
RC=$?
check "exit 0 with the flag" '[ $RC -eq 0 ]'
check "plugin keys gone" '[ ! -e .claude/settings.json ]'
check ".beads remains" '[ -d .beads ]'
check "state is off" '[ "$(state_of .)" = off ]'
check "shim removed" '[ ! -e .git/hooks/pre-commit ]'

echo "==> off_restores_replaced_values"
newrepo replaced
mkdir -p .claude
python3 -I -c '
import json
d = {"enabledPlugins": {"superpowers@claude-plugins-official": False},
     "extraKnownMarketplaces": {"beadpowers-dev": {"source": {"source": "github", "repo": "someone/fork"}}}}
open(".claude/settings.json", "w").write(json.dumps(d, indent=2) + "\n")'
BEFORE="$(sums .claude/settings.json)"
"$LOOM_BIN" adopt > /dev/null 2>&1
check "adopt overwrote the false value" 'grep -q "\"superpowers@claude-plugins-official\": true" .claude/settings.json'
"$LOOM_BIN" off --remove-tracked > /dev/null 2>&1
AFTER="$(sums .claude/settings.json)"
check "old values back byte-identical" '[ "$BEFORE" = "$AFTER" ]'

echo "==> off_when_off"
newrepo alreadyoff
printf '#!/usr/bin/env bash\n# loom-shim v1. stale\nexit 0\n' > .git/hooks/pre-commit
OUT="$("$LOOM_BIN" off 2>&1)"
RC=$?
check "exit 0" '[ $RC -eq 0 ]'
check "message" 'printf "%s" "$OUT" | grep -q "Loom is already off here."'
check "leftover shim removed" '[ ! -e .git/hooks/pre-commit ]'

echo "==> off_guest"
newrepo offguest
mkdir -p .claude/rules
echo '{"guest":{"active":true,"bd_mode":"personal","repo_key":"k","bd_prefix":"guest-k"}}' > .claude/workflow.json
python3 -I "$LOOM_ROOT/plugin/spine/settings.py" plugins .claude/settings.local.json loom@loom=true superpowers@claude-plugins-official=true beadpowers@beadpowers-dev=true
python3 -I "$LOOM_ROOT/plugin/spine/rules.py" assemble > .claude/rules/loom-process.md
# shellcheck disable=SC1091
. "$LOOM_ROOT/plugin/lib/githooks.sh"
. "$LOOM_ROOT/plugin/lib/exclude.sh"
exclude_add '.claude/settings.local.json' > /dev/null
githooks_install guest "$LOOM_BIN" pre-commit commit-msg pre-push > /dev/null
OUT="$("$LOOM_BIN" off 2>&1)"
RC=$?
check "exit 0" '[ $RC -eq 0 ]'
check "local settings gone" '[ ! -e .claude/settings.local.json ]'
check "guest block and rules gone" '[ ! -e .claude/workflow.json ] && [ ! -e .claude/rules/loom-process.md ]'
check "exclude block gone" '[ -z "$(exclude_patterns)" ]'
check "shims gone" '[ ! -e .git/hooks/pre-commit ] && [ ! -e .git/hooks/pre-push ]'
check "prints the personal beads path" 'printf "%s" "$OUT" | grep -q "$HOME/.loom/guests/k/.beads"'
check "state is off" '[ "$(state_of .)" = off ]'

echo "==> status_plugin_not_loaded"
newrepo notloaded
mkdir -p .claude
echo '{"state":"adopted"}' > .claude/workflow.json
OUT="$("$LOOM_BIN" status 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "installed MISSING" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*plugin installed"'
check "trusted MISSING" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*folder trusted"'
check "names the state and key" 'printf "%s\n" "$OUT" | grep -q "adopted" && printf "%s\n" "$OUT" | grep -q "$(basename "$R")-"'
check "status wrote nothing" '[ ! -e .claude/settings.json ] && [ ! -e .git/hooks/pre-commit ] && [ ! -e "$HOME/.loom/state" ]'

echo "==> status_all_ok"
newrepo allok
"$LOOM_BIN" adopt > /dev/null 2>&1
printf '{"projects":{"%s":{"hasTrustDialogAccepted":true}}}\n' "$(dirname "$R")" > "$HOME/.claude.json"
OUT="$("$LOOM_BIN" status 2>&1)"
RC=$?
check "exit 0 when healthy (trust from an ancestor)" '[ $RC -eq 0 ]'
check "no MISSING lines" '! printf "%s\n" "$OUT" | grep -q "^MISSING"'
check "no sessions shows never" 'printf "%s\n" "$OUT" | grep -q "last session seen.*never"'
printf '{"session_id":"s1","cwd":"%s","hook_event_name":"SessionStart"}' "$R" \
  | python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" SessionStart > /dev/null 2>&1
OUT="$("$LOOM_BIN" status 2>&1)"
check "session start shows a timestamp" 'printf "%s\n" "$OUT" | grep -q "last session seen.*20[0-9][0-9]-" && ! printf "%s\n" "$OUT" | grep -q "last session seen.*never"'
KEY="$(python3 -I "$LOOM_ROOT/plugin/spine/state.py" . | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["repo_key"])')"
sleep 1.1
python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
import log
log.append(sys.argv[2], {"kind": "error", "check": "x", "error": "boom"})' "$LOOM_ROOT/plugin/spine" "$KEY"
OUT="$("$LOOM_BIN" status 2>&1)"
check "one error reads singular" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*1 hook error since the last session"'

echo "==> stable_cli_path"
newrepo stable
CLONE="$TMP/clone-stable"
mkdir -p "$CLONE"
cp -r "$LOOM_ROOT/plugin" "$CLONE/plugin"
CACHED="$HOME/.claude/plugins/cache/loom/loom/abc123"
mkdir -p "$CACHED" "$HOME/.claude/plugins"
cp -r "$LOOM_ROOT/plugin/." "$CACHED/"
printf '{"loom":{"installLocation":"%s"}}\n' "$CLONE" > "$HOME/.claude/plugins/known_marketplaces.json"
"$CACHED/bin/loom" adopt > /dev/null 2>&1
check "link targets the marketplace clone" '[ "$(readlink -f "$HOME/.local/bin/loom")" = "$CLONE/plugin/bin/loom" ]'
check "shim bakes the marketplace clone" 'grep -q "^LOOM_BIN=.$CLONE/plugin/bin/loom.$" .git/hooks/pre-commit'
rm -f "$HOME/.local/bin/loom"
ln -s "$CACHED/bin/loom" "$HOME/.local/bin/loom"
"$CACHED/bin/loom" adopt > /dev/null 2>&1
check "stale cache link is relinked" '[ "$(readlink -f "$HOME/.local/bin/loom")" = "$CLONE/plugin/bin/loom" ]'
rm -f "$HOME/.claude/plugins/known_marketplaces.json" "$HOME/.local/bin/loom" .git/hooks/pre-commit
"$CACHED/bin/loom" adopt > /dev/null 2>&1
check "no known_marketplaces falls back to SELF" '[ "$(readlink -f "$HOME/.local/bin/loom")" = "$(readlink -f "$CACHED/bin/loom")" ]'

echo "==> status_fresh_clone"
newrepo origin
"$LOOM_BIN" adopt > /dev/null 2>&1
git add .claude > /dev/null 2>&1
git commit -q -m "adopt" > /dev/null 2>&1
newhome
git clone -q "$R" "$TMP/clone$N" 2> /dev/null
cd "$TMP/clone$N" || exit 1
OUT="$("$LOOM_BIN" status 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "plugin missing" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*plugin installed"'
check "hooks missing" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*git hooks"'

echo "==> status_user_scope_bleed"
newrepo bleed
"$LOOM_BIN" adopt > /dev/null 2>&1
python3 -I "$LOOM_ROOT/plugin/spine/settings.py" plugins "$HOME/.claude/settings.json" loom@loom=true
OUT="$("$LOOM_BIN" status 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "bleed named" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*Loom would load in every repo."'

echo "==> status_off"
newrepo statoff
OUT="$("$LOOM_BIN" status 2>&1)"
RC=$?
check "exit 0 and says off" '[ $RC -eq 0 ] && printf "%s" "$OUT" | grep -q "Loom is off here."'

echo "==> exception_last_deny"
newrepo exc
"$LOOM_BIN" adopt > /dev/null 2>&1
PR="$TMP/pluginroot$N"
mkdir -p "$PR"
cp -r "$FIX/checks" "$PR/checks"
KEY="$(python3 -I "$LOOM_ROOT/plugin/spine/state.py" . | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["repo_key"])')"
python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
import log
log.append(sys.argv[2], {"kind": "check", "outcome": "deny", "check": "fixture-deny",
                         "target": "echo loom-fixture-deny now", "session": "s1"})' "$LOOM_ROOT/plugin/spine" "$KEY"
OUT="$(CLAUDE_PLUGIN_ROOT="$PR" "$LOOM_BIN" exception fixture-deny --last-deny 2>&1)"
RC=$?
check "exit 0" '[ $RC -eq 0 ]'
check "request recorded with the deny target" 'grep -q "echo loom-fixture-deny now" "$HOME/.loom/state/$KEY/exceptions.jsonl"'
CLAUDE_PLUGIN_ROOT="$PR" "$LOOM_BIN" exception fixture-deny --target "echo loom-fixture-deny none" > /dev/null 2>&1
RC=$?
check "--target with no matching deny refuses (loom-lx5d)" '[ $RC -ne 0 ]'
python3 -I -c '
import sys
sys.path.insert(0, sys.argv[1])
import log
log.append(sys.argv[2], {"kind": "check", "outcome": "deny", "check": "fixture-deny",
                         "target": "echo loom-fixture-deny two", "session": "s1"})' "$LOOM_ROOT/plugin/spine" "$KEY"
CLAUDE_PLUGIN_ROOT="$PR" "$LOOM_BIN" exception fixture-deny --target "echo loom-fixture-deny two" > /dev/null 2>&1
check "--target records too" 'grep -q "loom-fixture-deny two" "$HOME/.loom/state/$KEY/exceptions.jsonl"'


echo "==> settings_not_clobbered"
for bad in '{"permissions": {"allow": ["Bash(ls)"]},}' '[1, 2]'; do
  newrepo bad
  mkdir -p .claude
  printf '%s\n' "$bad" > .claude/settings.json
  BEFORE="$(sums .claude/settings.json)"
  OUT="$("$LOOM_BIN" adopt 2>&1)"
  RC=$?
  check "bad settings.json ($bad) makes adopt fail" '[ $RC -ne 0 ]'
  check "names the file" 'printf "%s" "$OUT" | grep -q "settings.json"'
  check "file byte-identical" '[ "$BEFORE" = "$(sums .claude/settings.json)" ]'
  check "no adopted claim" '! printf "%s" "$OUT" | grep -q "^Loom: adopted"'
done
newrepo badwf
mkdir -p .claude
printf '{"state": "x",}\n' > .claude/workflow.json
BEFORE="$(sums .claude/workflow.json)"
OUT="$("$LOOM_BIN" adopt 2>&1)"
check "bad workflow.json fails, untouched" '[ $? -ne 0 ] && [ "$BEFORE" = "$(sums .claude/workflow.json)" ] && printf "%s" "$OUT" | grep -q workflow.json'

echo "==> failed_steps_are_reported"
newrepo ro
mkdir -p .claude
echo '{"permissions": {}}' > .claude/settings.json
echo '{}' > .claude/workflow.json
chmod a-w .claude/settings.json .claude/workflow.json
OUT="$("$LOOM_BIN" adopt 2>&1)"
RC=$?
chmod u+w .claude/settings.json .claude/workflow.json
if [ "$(id -u)" -ne 0 ]; then
  check "read-only files make adopt exit 1" '[ $RC -eq 1 ]'
  check "no final line" '! printf "%s" "$OUT" | grep -q "^Loom: adopted"'
  check "failure line printed" 'printf "%s" "$OUT" | grep -q "^failed: "'
fi
newrepo badrules
cp -r "$LOOM_ROOT/plugin" "$TMP/plugin-badrules$N"
printf 'import sys\nprint("partial")\nsys.exit(1)\n' > "$TMP/plugin-badrules$N/spine/rules.py"
OUT="$("$TMP/plugin-badrules$N/bin/loom" adopt 2>&1)"
RC=$?
check "failing rules.py makes adopt exit 1" '[ $RC -eq 1 ] && ! printf "%s" "$OUT" | grep -q "^Loom: adopted"'
check "no tmp file left" '[ -z "$(ls .claude/rules/ 2>/dev/null)" ]'
OUT="$("$TMP/plugin-badrules$N/bin/loom" off --remove-tracked 2>&1)"

echo "==> user_scope_refused"
newhome
git init -q -b main "$HOME"
mkdir -p "$HOME/proj/sub"
cd "$HOME/proj/sub" || exit 1
BEFORE="$(sums "$HOME/.claude/settings.json")"
OUT="$("$LOOM_BIN" adopt 2>&1)"
RC=$?
check "adopt refused" '[ $RC -eq 1 ]'
check "user settings unchanged" '[ "$BEFORE" = "$(sums "$HOME/.claude/settings.json")" ]'
check "no user rules or beads" '[ ! -e "$HOME/.claude/rules" ] && [ ! -e "$HOME/.beads" ]'
mkdir -p "$HOME/.claude"
echo '{"state":"adopted"}' > "$HOME/.claude/workflow.json"
python3 -I "$LOOM_ROOT/plugin/spine/settings.py" plugins "$HOME/.claude/settings.json" superpowers@claude-plugins-official=true
BEFORE="$(sums "$HOME/.claude/settings.json")"
OUT="$("$LOOM_BIN" off --remove-tracked 2>&1)"
check "off --remove-tracked refused too" '[ $? -eq 1 ] && [ "$BEFORE" = "$(sums "$HOME/.claude/settings.json")" ]'

echo "==> off_keeps_preexisting_keys"
newrepo pre
mkdir -p .claude
python3 -I -c '
import json
d = {"permissions": {"allow": ["Bash(echo café)"]},
     "enabledPlugins": {"superpowers@claude-plugins-official": True},
     "extraKnownMarketplaces": {"beadpowers-dev": {"source": {"source": "github", "repo": "fkberthold/beadpowers"}}}}
open(".claude/settings.json", "w", encoding="utf-8").write(json.dumps(d, indent=2, ensure_ascii=False) + "\n")'
BEFORE="$(sums .claude/settings.json)"
"$LOOM_BIN" adopt > /dev/null 2>&1
check "adopt added keys" '[ "$BEFORE" != "$(sums .claude/settings.json)" ]'
"$LOOM_BIN" off --remove-tracked > /dev/null 2>&1
check "byte-identical, companions and non-ASCII kept" '[ "$BEFORE" = "$(sums .claude/settings.json)" ]'
check "workflow.json gone" '[ ! -e .claude/workflow.json ]'

echo "==> status_helper_failure"
newrepo helperfail
"$LOOM_BIN" adopt > /dev/null 2>&1
cp -r "$LOOM_ROOT/plugin" "$TMP/plugin-broken$N"
printf 'this is not python(\n' > "$TMP/plugin-broken$N/spine/status.py"
OUT="$("$TMP/plugin-broken$N/bin/loom" status 2>&1)"
RC=$?
check "exit 1" '[ $RC -eq 1 ]'
check "rules line MISSING" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*rules file current"'
check "errors line MISSING" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*hook errors"'
check "last session MISSING" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*last session"'

echo "==> status_local_false_beats_project_true"
newrepo localfalse
"$LOOM_BIN" adopt > /dev/null 2>&1
python3 -I "$LOOM_ROOT/plugin/spine/settings.py" plugins .claude/settings.local.json loom@loom=false
OUT="$("$LOOM_BIN" status 2>&1)"
check "enabled MISSING" 'printf "%s\n" "$OUT" | grep -q "^MISSING.*enabled at"'

echo "==> external_command_failures_shown"
newrepo extfail
cat > "$TMP/bin/claude-bad" << 'FAKE'
#!/usr/bin/env bash
echo "boom from claude" >&2
exit 1
FAKE
chmod +x "$TMP/bin/claude-bad"
mkdir -p "$TMP/badpath$N"
cp "$TMP/bin/claude-bad" "$TMP/badpath$N/claude"
OUT="$(PATH="$TMP/badpath$N:$PATH" "$LOOM_BIN" adopt 2>&1)"
RC=$?
check "claude stderr shown" 'printf "%s" "$OUT" | grep -q "boom from claude"'
check "adopt exits 1" '[ $RC -eq 1 ]'
newrepo stdin
newrepo stdin
mkdir -p "$TMP/stdinpath$N"
printf '#!/usr/bin/env bash\ncat > "$HOME/claude-stdin.log"\nexit 0\n' > "$TMP/stdinpath$N/claude"
chmod +x "$TMP/stdinpath$N/claude"
echo "data that must not reach claude" | PATH="$TMP/stdinpath$N:$PATH" "$LOOM_BIN" adopt > /dev/null 2>&1
check "claude runs with stdin from /dev/null" '[ -f "$HOME/claude-stdin.log" ] && [ ! -s "$HOME/claude-stdin.log" ]'

echo "==> partial_adopt_keeps_record_in_sync"
newrepo partial
mkdir -p .claude
echo '{}' > .claude/workflow.json
chmod a-w .claude/workflow.json
OUT="$("$LOOM_BIN" adopt 2>&1)"
RC=$?
chmod u+w .claude/workflow.json
check "read-only workflow.json makes adopt exit 1" '[ $RC -eq 1 ]'
OUT="$("$LOOM_BIN" adopt 2>&1)"
check "second adopt succeeds" '[ $? -eq 0 ]'
"$LOOM_BIN" off --remove-tracked > /dev/null 2>&1
check "off removes loom@loom from settings.json" '! grep -qs "loom@loom" .claude/settings.json'
check "no Loom key left in settings.json" '! grep -qs "superpowers@claude-plugins-official\|beadpowers" .claude/settings.json'

echo "==> off_fails_when_removal_fails"
newrepo rodir
"$LOOM_BIN" adopt > /dev/null 2>&1
BEFORE="$(sums .claude/settings.json .claude/workflow.json)"
chmod a-w .claude
OUT="$("$LOOM_BIN" off --remove-tracked 2>&1)"
RC=$?
chmod u+w .claude
check "off exits 1" '[ $RC -eq 1 ]'
check "no off claim" '! printf "%s" "$OUT" | grep -q "Loom is off here"'
check "files unchanged" '[ "$BEFORE" = "$(sums .claude/settings.json .claude/workflow.json)" ]'

echo "==> user_scope_fails_closed"
newrepo nohome
"$LOOM_BIN" adopt > /dev/null 2>&1
BEFORE="$(sums .claude/settings.json .claude/workflow.json)"
OUT="$(env -u HOME "$LOOM_BIN" off --remove-tracked 2>&1)"
check "off with HOME unset refuses" '[ $? -eq 1 ] && [ "$BEFORE" = "$(sums .claude/settings.json .claude/workflow.json)" ]'

echo "==> user_scope_symlink_refused"
newrepo symlink
mkdir -p "$HOME/.claude" .claude
python3 -I "$LOOM_ROOT/plugin/spine/settings.py" plugins "$HOME/.claude/settings.json" superpowers@claude-plugins-official=true
ln -s "$HOME/.claude/settings.json" .claude/settings.json
BEFORE="$(sums "$HOME/.claude/settings.json")"
OUT="$("$LOOM_BIN" adopt 2>&1)"
RC=$?
check "adopt refused" '[ $RC -eq 1 ]'
check "user settings unchanged" '[ "$BEFORE" = "$(sums "$HOME/.claude/settings.json")" ]'

echo "==> usage_exits_2"
"$LOOM_BIN" > /dev/null 2>&1
check "no args exits 2" '[ $? -eq 2 ]'
"$LOOM_BIN" bogus > /dev/null 2>&1
check "unknown exits 2" '[ $? -eq 2 ]'
newrepo badargs
for cmd in "adopt --bogus" "guest --bogus" "off --bogus" "off --remove-tracked extra" "status --bogus" "status extra"; do
  # shellcheck disable=SC2086
  "$LOOM_BIN" $cmd > /dev/null 2> "$TMP/ua.err"
  check "$cmd exits 2 with usage" '[ $? -eq 2 ] && grep -q "^Usage: loom adopt" "$TMP/ua.err"'
done
check "rejected adopt wrote nothing" '[ ! -e .claude/settings.json ]'
OUT="$("$LOOM_BIN" adopt 2>&1)"
check "adopt ends with the load sentence" 'printf "%s\n" "$OUT" | tail -1 | grep -q "Loom loads at the next session start, or after /reload-plugins."'
newrepo ignored
echo ".claude/" > .gitignore
OUT="$("$LOOM_BIN" adopt 2>&1)"
RC=$?
check "adopt warns on an ignored .claude" 'printf "%s\n" "$OUT" | grep -q "^warning: .claude/ is git-ignored" && [ $RC -eq 0 ]'
newrepo notignored
OUT="$("$LOOM_BIN" adopt 2>&1)"
check "no warning when not ignored" '! printf "%s\n" "$OUT" | grep -q "^warning:"'

echo
echo "spine-cli: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
