#!/usr/bin/env bash
# Fixture tests for plugin/checks/12-constitution-enforce.py and
# plugin/checks/60-constitution-health.py (ported from
# hooks/constitution-enforce.sh in loom-27ft.4).
#
# Closes loom-8jz (feature): the narrow hard-enforcement check. It is a
# PreToolUse check on Bash, Edit, Write and MultiEdit. It walks up from the
# payload's cwd (getcwd() when the payload has none) for
# .claude/project-constitution.md, reads the YAML front-matter with one
# `yq -o=json .` call, matches a Bash command against the forbidden /
# package_manager / run_prefix rules, and denies (exit 2, one stderr line
# carrying the fix).
#
# It FAILS OPEN on every condition where it cannot prove a violation:
#   - absent constitution file   -> exit 0 silent
#   - yq missing in PATH         -> exit 0 silent
#   - malformed YAML             -> exit 0 silent
# LOOM_CONSTITUTION_SKIP is ignored. `loom allow` is the escape.
#
# The yq-missing WARN and the age-skew INFO moved to the SessionStart check
# 60-constitution-health, which prints plain text and keeps no sentinel.
#
# Anchored-regex discipline (loom-9ng / loom-oq0s bug class): the check
# matches command-SHAPE (argv tokens), not bare substrings. A substring
# like `tipping.py` must NOT trigger the bare-`python` rule.
#
# yq is NOT assumed installed in CI. When the host has none, a stub that
# prints `-o=json .` output (lib/tests/fixtures/yq-json-stub.py) goes on
# PATH. Set LOOM_TEST_FORCE_YQ_STUB=1 to use the stub even where a real yq
# exists. The yq-missing case scrubs PATH.
#
# Run:  bash lib/tests/constitution-enforce.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HOOK="$LOOM_ROOT/plugin/checks/12-constitution-enforce.py"
HEALTH="$LOOM_ROOT/plugin/checks/60-constitution-health.py"
STUB_SRC="$LOOM_ROOT/lib/tests/fixtures/yq-json-stub.py"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

# The profile cache lives under XDG_RUNTIME_DIR. Keep it private to this run.
XDG_RUNTIME_DIR=$(mktemp -d)
export XDG_RUNTIME_DIR

# Built once here. yq_path runs inside $(...), so a lazy build would leak a
# temp dir per call.
STUB_BIN=$(mktemp -d)
cp "$LOOM_ROOT/lib/tests/fixtures/yq-json-stub.py" "$STUB_BIN/yq"
chmod +x "$STUB_BIN/yq"
# The yq stub fallback is intentional (loom-fu1p): the check under test
# must work without yq, so a missing yq is not a test failure here.
yq_path() {
  if [ -z "${LOOM_TEST_FORCE_YQ_STUB:-}" ] && command -v yq >/dev/null 2>&1; then
    echo "$PATH"
  else
    echo "$STUB_BIN:$PATH"
  fi
}

# --- Fixture project trees ---------------------------------------------
# A constitution.md with shell=devbox, pkg=pnpm. The check should:
#   deny bare `python`     -> suggest `devbox run python`
#   allow `devbox run python`
#   allow `python --version`  (in bypass_patterns)
#   deny `npm install`     -> suggest `pnpm install`
#   allow `pnpm install`
#   NOT deny `tipping.py`  (anchored-regex discipline)
mk_devbox_pnpm_project() {
  local d; d=$(mktemp -d)
  mkdir -p "$d/.claude"
  cat >"$d/.claude/project-constitution.md" <<'EOF'
---
shell:
  enter: "devbox shell"
  run_prefix: "devbox run"

package_manager: pnpm

language:
  runtime: python
  version: "3.13"

forbidden:
  - "npm install"
  - "yarn install"

canonical_commands:
  build: "devbox run build"
  test: "devbox run test"
  lint: ""
  gen: ""
  dev: ""

bypass_patterns:
  - "python --version"
---

# fixture constitution
EOF
  echo "$d"
}

# A project whose constitution is STALE relative to a touched tooling
# manifest (loom-1lj): the constitution's mtime is 8 days OLDER than a
# present devbox.json.
mk_stale_constitution_project() {
  local d; d=$(mk_devbox_pnpm_project)
  printf '{}\n' >"$d/devbox.json"
  touch "$d/devbox.json"
  # Back-date the constitution 8 days. `touch -d` is GNU. BSD takes a -t stamp.
  if touch -d '8 days ago' "$d/.claude/project-constitution.md" 2>/dev/null; then
    :
  else
    stamp=$(date -v-8d '+%Y%m%d%H%M' 2>/dev/null) \
      && touch -t "$stamp" "$d/.claude/project-constitution.md"
  fi
  echo "$d"
}

mk_malformed_project() {
  local d; d=$(mktemp -d)
  mkdir -p "$d/.claude"
  cat >"$d/.claude/project-constitution.md" <<'EOF'
---
__MALFORMED_YAML__
shell: : : [ unbalanced
package_manager: pnpm
---

# malformed fixture
EOF
  echo "$d"
}

# --- Check runners -----------------------------------------------------
# bash_payload <cwd> <command>   (cwd "" leaves the key out)
bash_payload() {
  python3 -c '
import json, sys
p = {"tool_name": "Bash", "tool_input": {"command": sys.argv[2]}}
if sys.argv[1]:
    p["cwd"] = sys.argv[1]
print(json.dumps(p))' "$1" "$2"
}

# run_hook <cwd> <command> [env assignments...]
# The payload carries cwd, and so does the process cwd. Output is
# stdout+stderr, and the exit code is the caller's $?.
run_hook() {
  local cwd="$1" cmd="$2"; shift 2
  local payload; payload=$(bash_payload "$cwd" "$cmd")
  ( cd "$cwd" && env "$@" PATH="$(yq_path)" python3 -I "$HOOK" <<<"$payload" 2>&1 )
}

# run_health <cwd> [env assignments...]
run_health() {
  local cwd="$1"; shift
  local payload
  payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "hook_event_name": "SessionStart", "session_id": "s1"}))' "$cwd")
  ( cd "$cwd" && env "$@" PATH="$(yq_path)" python3 -I "$HEALTH" <<<"$payload" 2>&1 )
}

# =====================================================================
echo "==> devbox/pnpm project: enforcement decisions"
P=$(mk_devbox_pnpm_project)

out=$(run_hook "$P" "python train.py"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'devbox run python'; then
  pass "bare python denied with 'devbox run python' suggestion"
else
  fail "bare python not denied/suggested. rc=$rc" "$out"
fi

out=$(run_hook "$P" "devbox run python train.py"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "devbox run python allowed"
else
  fail "devbox run python denied. rc=$rc" "$out"
fi

out=$(run_hook "$P" "python --version"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "python --version allowed via bypass_patterns"
else
  fail "python --version denied despite bypass_patterns. rc=$rc" "$out"
fi

out=$(run_hook "$P" "npm install lodash"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'pnpm install'; then
  pass "npm install denied with 'pnpm install' suggestion"
else
  fail "npm install not denied/suggested. rc=$rc" "$out"
fi

out=$(run_hook "$P" "pnpm install"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "pnpm install allowed"
else
  fail "pnpm install denied. rc=$rc" "$out"
fi

# A forbidden phrase that no competing-manager rule covers.
out=$(run_hook "$P" "cd sub && yarn install"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'yarn install'; then
  pass "forbidden phrase in the second sub-command of a chain is denied"
else
  fail "chained forbidden phrase not denied. rc=$rc" "$out"
fi

# Anchored-regex discipline: a filename ending in .py must NOT match the
# bare-python rule (loom-9ng / loom-oq0s bug class).
out=$(run_hook "$P" "cat tipping.py"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "substring 'tipping.py' does NOT trigger python rule (anchored)"
else
  fail "false-positive: tipping.py triggered python rule. rc=$rc" "$out"
fi

# A forbidden phrase inside a quoted argument of a DIFFERENT command must
# not fire (sibling of the loom-oq0s class).
out=$(run_hook "$P" "git commit -m 'note: npm install is forbidden here'"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "'npm install' inside a quoted commit message does NOT fire"
else
  fail "false-positive: quoted 'npm install' denied. rc=$rc" "$out"
fi

# Unbalanced quotes: the command can't be tokenized, so nothing is proven.
out=$(run_hook "$P" "npm install 'lodash"); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "unbalanced quotes fail open"
else
  fail "unbalanced quotes were denied. rc=$rc" "$out"
fi
rm -rf "$P"

# =====================================================================
echo "==> deny shape: one stderr line that carries the fix and the source"
P=$(mk_devbox_pnpm_project)
payload=$(bash_payload "$P" "npm install lodash")
err=$( cd "$P" && env PATH="$(yq_path)" python3 -I "$HOOK" <<<"$payload" 2>&1 >/dev/null ); rc=$?
nlines=$(printf '%s\n' "$err" | wc -l)
if [ "$rc" -eq 2 ] && [ "$nlines" -eq 1 ] \
   && echo "$err" | grep -q 'Use `pnpm install`' \
   && echo "$err" | grep -qF "$P/.claude/project-constitution.md"; then
  pass "deny is one line with the pnpm suggestion and the constitution path"
else
  fail "deny line shape wrong. rc=$rc lines=$nlines" "$err"
fi
if echo "$err" | grep -qi 'SKIP'; then
  fail "deny line advises a skip variable" "$err"
else
  pass "deny line names no skip variable"
fi
rm -rf "$P"

# =====================================================================
echo "==> cwd: the payload's cwd wins, getcwd() is the fallback"
P=$(mk_devbox_pnpm_project)
NC=$(mktemp -d)
# Process cwd has no constitution, payload cwd is the project.
payload=$(bash_payload "$P" "npm install lodash")
out=$( cd "$NC" && env PATH="$(yq_path)" python3 -I "$HOOK" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'pnpm install'; then
  pass "payload cwd inside the project denies even when the process cwd is elsewhere"
else
  fail "payload cwd not honored. rc=$rc" "$out"
fi
# Payload without cwd: fall back to the process cwd.
payload=$(bash_payload "" "npm install lodash")
out=$( cd "$P" && env PATH="$(yq_path)" python3 -I "$HOOK" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'pnpm install'; then
  pass "payload with no cwd falls back to the process cwd"
else
  fail "getcwd fallback not used. rc=$rc" "$out"
fi
# Walk-up: a subfolder of the project still finds the constitution.
mkdir -p "$P/a/b"
out=$(run_hook "$P/a/b" "npm install lodash"); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "walk-up from a nested folder finds the constitution"
else
  fail "walk-up did not find the constitution. rc=$rc" "$out"
fi
rm -rf "$P" "$NC"

# =====================================================================
echo "==> bypass: LOOM_CONSTITUTION_SKIP is ignored"
P=$(mk_devbox_pnpm_project)
out=$(run_hook "$P" "npm install lodash" LOOM_CONSTITUTION_SKIP=1); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "LOOM_CONSTITUTION_SKIP=1 does NOT bypass a denied command"
else
  fail "SKIP=1 bypassed the check. rc=$rc" "$out"
fi
rm -rf "$P"

# =====================================================================
echo "==> fail-open: no constitution file -> exit 0 silent"
NC=$(mktemp -d)   # no .claude/project-constitution.md anywhere up-tree
out=$(run_hook "$NC" "npm install lodash"); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "no constitution -> exit 0 AND silent"
else
  fail "no-constitution path not silent-allow. rc=$rc" "$out"
fi
rm -rf "$NC"

# =====================================================================
echo "==> fail-open: malformed YAML -> exit 0 silent"
P=$(mk_malformed_project)
out=$(run_hook "$P" "npm install lodash"); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "malformed YAML -> exit 0 and silent"
else
  fail "malformed YAML not silent-allow. rc=$rc" "$out"
fi
rm -rf "$P"

# =====================================================================
echo "==> fail-open: yq missing in PATH -> exit 0 silent"
P=$(mk_devbox_pnpm_project)
# A PATH with NO yq: a scratch dir holding only python3.
SCRUB=$(mktemp -d)
src=$(command -v python3 2>/dev/null) && ln -sf "$src" "$SCRUB/python3"
payload=$(bash_payload "$P" "npm install lodash")
out=$( cd "$P" && env -i HOME="$HOME" PATH="$SCRUB" python3 -I "$HOOK" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "yq missing -> exit 0 and silent"
else
  fail "yq-missing not silent-allow. rc=$rc" "$out"
fi
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1]}))' "$P")
out=$( cd "$P" && env -i HOME="$HOME" PATH="$SCRUB" python3 -I "$HEALTH" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -q 'isn.t on PATH' && echo "$out" | grep -q 'enforce it'; then
  pass "yq missing -> the health check says yq isn't on PATH and enforcement is off"
else
  fail "yq-missing health line absent. rc=$rc" "$out"
fi
rm -rf "$SCRUB" "$P"

# =====================================================================
echo "==> fail-open: a yq that rejects -o=json (python-yq) -> allow, and the health check says so"
P=$(mk_devbox_pnpm_project)
FAKE=$(mktemp -d)
printf '#!/usr/bin/env bash\necho "yq: unknown option -o=json" >&2\nexit 2\n' >"$FAKE/yq"
chmod +x "$FAKE/yq"
payload=$(bash_payload "$P" "npm install lodash")
out=$( cd "$P" && env XDG_RUNTIME_DIR="$(mktemp -d)" PATH="$FAKE:$PATH" python3 -I "$HOOK" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "yq that rejects -o=json: exit 0 and silent"
else
  fail "python-yq case not silent-allow. rc=$rc" "$out"
fi
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1]}))' "$P")
out=$( cd "$P" && env PATH="$FAKE:$PATH" python3 -I "$HEALTH" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -q "couldn't read the front matter" && echo "$out" | grep -q 'mikefarah yq v4'; then
  pass "yq that rejects -o=json: the health check names mikefarah yq v4 and says enforcement is off"
else
  fail "health check missed the unreadable front matter. rc=$rc" "$out"
fi
# A healthy yq on the same file prints nothing.
out=$(run_health "$P"); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "a working yq on the same file: health prints nothing"
else
  fail "health printed with a working yq. rc=$rc" "$out"
fi
rm -rf "$FAKE" "$P"

# =====================================================================
echo "==> tools outside the match list, and an empty command -> no-op"
P=$(mk_devbox_pnpm_project)
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "tool_name": "Read", "tool_input": {"file_path": "x.py"}}))' "$P")
out=$( cd "$P" && env PATH="$(yq_path)" python3 -I "$HOOK" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "Read: silent no-op"
else
  fail "Read fired. rc=$rc" "$out"
fi
# Edit has no tooling-rules path. A constitution without invariants allows it.
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "tool_name": "Edit", "tool_input": {"file_path": "x.py", "new_string": "npm install"}}))' "$P")
out=$( cd "$P" && env PATH="$(yq_path)" python3 -I "$HOOK" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "Edit: tooling rules never apply to a file write"
else
  fail "Edit hit the tooling rules. rc=$rc" "$out"
fi
out=$(run_hook "$P" ""); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "empty Bash command: silent no-op"
else
  fail "empty Bash command fired. rc=$rc" "$out"
fi
payload='not json'
out=$( cd "$P" && env PATH="$(yq_path)" python3 -I "$HOOK" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "malformed payload fails open"
else
  fail "malformed payload did not fail open. rc=$rc" "$out"
fi
rm -rf "$P"

# =====================================================================
echo "==> cache survives an unchanged file (yq invoked at most once)"
# Wrap yq so each invocation appends a line to a counter file. Run the
# check twice against the SAME unchanged constitution. The second run
# must NOT re-invoke yq (mtime-keyed cache hit).
P=$(mk_devbox_pnpm_project)
CACHE_DIR=$(mktemp -d)        # private XDG_RUNTIME_DIR for the cache
COUNT_DIR=$(mktemp -d)
COUNTER="$COUNT_DIR/yq.count"
: >"$COUNTER"
REAL_YQ_PATH=$(yq_path)
cat >"$COUNT_DIR/yq" <<EOF
#!/usr/bin/env bash
echo x >> "$COUNTER"
PATH="$REAL_YQ_PATH" exec yq "\$@"
EOF
chmod +x "$COUNT_DIR/yq"

payload=$(bash_payload "$P" "pnpm run build")
( cd "$P" && env XDG_RUNTIME_DIR="$CACHE_DIR" PATH="$COUNT_DIR:$REAL_YQ_PATH" python3 -I "$HOOK" <<<"$payload" >/dev/null 2>&1 )
after_first=$(wc -l <"$COUNTER")
( cd "$P" && env XDG_RUNTIME_DIR="$CACHE_DIR" PATH="$COUNT_DIR:$REAL_YQ_PATH" python3 -I "$HOOK" <<<"$payload" >/dev/null 2>&1 )
after_second=$(wc -l <"$COUNTER")
if [ "$after_first" -eq 1 ] && [ "$after_second" -eq "$after_first" ]; then
  pass "one yq call to parse, none on a cache hit ($after_first -> $after_second)"
else
  fail "cache did not hold yq to one call ($after_first -> $after_second)"
fi

# Touching the file (mtime bump) must invalidate the cache -> re-parse.
sleep 0.2; touch "$P/.claude/project-constitution.md"
( cd "$P" && env XDG_RUNTIME_DIR="$CACHE_DIR" PATH="$COUNT_DIR:$REAL_YQ_PATH" python3 -I "$HOOK" <<<"$payload" >/dev/null 2>&1 )
after_touch=$(wc -l <"$COUNTER")
if [ "$after_touch" -gt "$after_second" ]; then
  pass "mtime bump invalidates cache -> re-parse ($after_second -> $after_touch)"
else
  fail "mtime bump did NOT invalidate cache ($after_second -> $after_touch)"
fi

# A cache file that isn't JSON is ignored and rewritten.
for f in "$CACHE_DIR"/loom-constitution-profile-*.json; do printf 'junk' >"$f"; done
out=$( cd "$P" && env XDG_RUNTIME_DIR="$CACHE_DIR" PATH="$COUNT_DIR:$REAL_YQ_PATH" python3 -I "$HOOK" <<<"$(bash_payload "$P" "npm install x")" 2>&1 ); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "a corrupt cache file is ignored"
else
  fail "corrupt cache broke the check. rc=$rc" "$out"
fi
rm -rf "$P" "$CACHE_DIR" "$COUNT_DIR"

# =====================================================================
echo "==> settings.snippet.json no longer wires the retired hook"
SNIP="$LOOM_ROOT/settings.snippet.json"
if grep -q 'constitution-enforce' "$SNIP"; then
  fail "settings.snippet.json still names constitution-enforce"
else
  pass "snippet has no constitution-enforce entry"
fi
if grep -q '"Bash(bd:\*)"' "$SNIP"; then
  pass "snippet keeps its permissions"
else
  fail "snippet lost its Bash(bd:*) permission"
fi
if [ -e "$LOOM_ROOT/hooks/constitution-enforce.sh" ]; then
  fail "hooks/constitution-enforce.sh still exists"
else
  pass "hooks/constitution-enforce.sh is gone"
fi

# =====================================================================
echo "==> reference doc exists and is registered in mkdocs nav"
DOC="$LOOM_ROOT/docs/reference/constitution-enforce-hook.md"
if [ -f "$DOC" ]; then
  pass "reference doc present: docs/reference/constitution-enforce-hook.md"
else
  fail "reference doc missing: $DOC"
fi
if grep -q 'reference/constitution-enforce-hook\.md' "$LOOM_ROOT/mkdocs.yml"; then
  pass "mkdocs.yml nav registers the reference doc"
else
  fail "mkdocs.yml nav does NOT register reference/constitution-enforce-hook.md"
fi

# =====================================================================
echo "==> health check: stale constitution prints the age-skew note (loom-1lj)"
# The constitution's mtime is 8 days older than a touched devbox.json.
# SessionStart prints plain text and exits 0. It keeps no sentinel, so a
# second start prints the note again.
P=$(mk_stale_constitution_project)
SESSION_DIR=$(mktemp -d)
out=$(run_health "$P" XDG_RUNTIME_DIR="$SESSION_DIR"); rc=$?
if [ "$rc" -eq 0 ] \
   && echo "$out" | grep -qi 'older' \
   && echo "$out" | grep -q '/audit-project --check=constitution' \
   && echo "$out" | grep -q 'devbox.json'; then
  pass "stale constitution: prints the note naming devbox.json and /audit-project --check=constitution"
else
  fail "stale constitution: no age-skew note. rc=$rc" "$out"
fi
out2=$(run_health "$P" XDG_RUNTIME_DIR="$SESSION_DIR"); rc2=$?
if [ "$rc2" -eq 0 ] && echo "$out2" | grep -qi 'older'; then
  pass "second start prints the note again (no sentinel)"
else
  fail "second start was silent. rc=$rc2" "$out2"
fi
if ls "$SESSION_DIR"/loom-constitution-ageskew-* >/dev/null 2>&1; then
  fail "an age-skew sentinel file was written"
else
  pass "no sentinel file is written"
fi
rm -rf "$P" "$SESSION_DIR"

echo "==> health check: fresh constitution prints nothing"
P=$(mk_devbox_pnpm_project)
# A tooling manifest OLDER than the (just-written) constitution.
printf '{}\n' >"$P/devbox.json"
if touch -d '30 days ago' "$P/devbox.json" 2>/dev/null; then :; else
  stamp=$(date -v-30d '+%Y%m%d%H%M' 2>/dev/null) && touch -t "$stamp" "$P/devbox.json"
fi
out=$(run_health "$P"); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "fresh constitution: nothing printed"
else
  fail "fresh constitution wrongly printed. rc=$rc" "$out"
fi
rm -rf "$P"

echo "==> health check: no constitution prints nothing"
NC=$(mktemp -d)
out=$(run_health "$NC"); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "no constitution: nothing printed"
else
  fail "no-constitution health check printed. rc=$rc" "$out"
fi
rm -rf "$NC"

echo "==> health check: yq missing prints the warning, even for a fresh constitution"
P=$(mk_devbox_pnpm_project)
SCRUB=$(mktemp -d)
src=$(command -v python3 2>/dev/null) && ln -sf "$src" "$SCRUB/python3"
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1]}))' "$P")
out=$( cd "$P" && env -i HOME="$HOME" PATH="$SCRUB" python3 -I "$HEALTH" <<<"$payload" 2>&1 ); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -q 'yq' && echo "$out" | grep -qF "$P/.claude/project-constitution.md"; then
  pass "yq missing -> exit 0 with a note naming yq and the constitution"
else
  fail "yq-missing health note absent. rc=$rc" "$out"
fi
rm -rf "$SCRUB" "$P"

# =====================================================================
echo "==> spine dispatch: PreToolUse denies, SessionStart reports"
# A temp plugin root holds only the two checks and the shared guards. The
# repo is adopted, since the dispatcher returns at once in an Off repo.
mk_dispatch_fixture() {  # echoes the plugin root, repo in $REPO
  T=$(mktemp -d)
  mkdir -p "$T/home" "$T/plugin/checks"
  cp "$LOOM_ROOT/plugin/checks/12-constitution-enforce.py" \
     "$LOOM_ROOT/plugin/checks/60-constitution-health.py" "$T/plugin/checks/"
  cp -r "$LOOM_ROOT/plugin/guards" "$T/plugin/guards"
}
mk_dispatch_fixture
REPO=$(mk_stale_constitution_project)
mkdir -p "$REPO/.git"
echo '{"state":"adopted"}' > "$REPO/.claude/workflow.json"
dispatch() {  # <event> <payload> -> stdout+stderr, exit code in $?
  printf '%s' "$2" | env HOME="$T/home" CLAUDE_PLUGIN_ROOT="$T/plugin" PATH="$(yq_path)" \
    python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" "$1" 2>&1
}
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "npm install lodash"}}))' "$REPO")
out=$(dispatch PreToolUse "$payload"); rc=$?
first=$(echo "$out" | sed -n 1p)
if [ "$rc" -eq 2 ] && echo "$first" | grep -q "Loom check constitution-enforce blocked this" \
   && echo "$first" | grep -q 'Use `pnpm install`'; then
  pass "dispatch.py denies npm install in an adopted repo, first line carries the fix"
else
  fail "dispatch.py did not deny with the fix on line 1. rc=$rc" "$out"
fi
if echo "$first" | grep -qi 'SKIP'; then
  fail "dispatch deny advises a skip variable" "$first"
else
  pass "dispatch deny names no skip variable"
fi
out=$(printf '%s' "$payload" | env LOOM_CONSTITUTION_SKIP=1 HOME="$T/home" CLAUDE_PLUGIN_ROOT="$T/plugin" PATH="$(yq_path)" \
  python3 -I "$LOOM_ROOT/plugin/spine/dispatch.py" PreToolUse 2>&1); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "LOOM_CONSTITUTION_SKIP=1 is ignored through the dispatcher"
else
  fail "SKIP=1 bypassed through the dispatcher. rc=$rc" "$out"
fi

sp=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "session_id": "s1", "hook_event_name": "SessionStart", "source": "startup"}))' "$REPO")
out=$(dispatch SessionStart "$sp"); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -q 'audit-project --check=constitution'; then
  pass "dispatch.py SessionStart carries the age-skew note as context"
else
  fail "SessionStart context lacks the age-skew note. rc=$rc" "$out"
fi

# An Off repo (no workflow.json): the dispatcher returns before any check.
OFF=$(mk_devbox_pnpm_project)
mkdir -p "$OFF/.git"
payload=$(python3 -c '
import json, sys
print(json.dumps({"cwd": sys.argv[1], "session_id": "s2", "tool_name": "Bash", "tool_input": {"command": "npm install lodash"}}))' "$OFF")
out=$(dispatch PreToolUse "$payload"); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass "an Off repo is not enforced (the dispatcher returns at once)"
else
  fail "Off repo was enforced. rc=$rc" "$out"
fi
rm -rf "$T" "$REPO" "$OFF"

# =====================================================================
# loom-dkx9: package_manager accepts a list. Every listed manager is exempt
# from the competing-manager rule. A plain string behaves as before.
mk_pm_project() {
  # mk_pm_project <front-matter lines for package_manager>
  local d; d=$(mktemp -d)
  mkdir -p "$d/.claude"
  { printf -- '---\n'; printf '%s\n' "$1"; printf -- 'forbidden: []\n---\n\n# fixture\n'; } \
    >"$d/.claude/project-constitution.md"
  echo "$d"
}
LISTED=$(mk_pm_project "package_manager:
  - uv
  - pnpm")

echo "==> package_manager list: every listed manager is allowed"
out=$(run_hook "$LISTED" "pnpm install"); rc=$?
if [ "$rc" -eq 0 ]; then pass "list [uv, pnpm] allows pnpm install"
else fail "list denied pnpm install. rc=$rc" "$out"; fi
out=$(run_hook "$LISTED" "uv sync && uv add requests"); rc=$?
if [ "$rc" -eq 0 ]; then pass "list [uv, pnpm] allows uv add"
else fail "list denied uv add. rc=$rc" "$out"; fi

echo "==> package_manager list: an unlisted competitor is still blocked"
out=$(run_hook "$LISTED" "npm install lodash"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'npm install'; then
  pass "list [uv, pnpm] still denies npm install"
else fail "list let npm install through. rc=$rc" "$out"; fi
rm -rf "$LISTED"

echo "==> package_manager list holding none: none doesn't switch the block off"
NONEL=$(mk_pm_project "package_manager:
  - none
  - uv")
out=$(run_hook "$NONEL" "npm install lodash"); rc=$?
if [ "$rc" -eq 2 ]; then pass "list [none, uv] still denies npm install"
else fail "list [none, uv] let npm install through. rc=$rc" "$out"; fi
rm -rf "$NONEL"

echo "==> package_manager string: unchanged"
STR=$(mk_pm_project "package_manager: pnpm")
out=$(run_hook "$STR" "pnpm install"); rc=$?
if [ "$rc" -eq 0 ]; then pass "string pnpm allows pnpm install"
else fail "string pnpm denied pnpm install. rc=$rc" "$out"; fi
out=$(run_hook "$STR" "uv add requests"); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'pinned `pnpm`'; then
  pass "string pnpm still denies uv add"
else fail "string pnpm let uv add through. rc=$rc" "$out"; fi
rm -rf "$STR"

# =====================================================================
rm -rf "$STUB_BIN"
rm -rf "$XDG_RUNTIME_DIR"
echo ""
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ] || exit 1
