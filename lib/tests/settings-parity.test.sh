#!/usr/bin/env bash
# Fixture tests + live gate for install.sh's settings-registration
# parity check (loom-kwkc).
#
# Failure mode this guards against:
#   A hook can be SHIPPED (file in hooks/), SYMLINKED (~/.claude/hooks/
#   link live — `install.sh --check-invocable` green), and REGISTERED IN
#   THE SNIPPET (settings.snippet.json names it under an event) and STILL
#   never run — because `~/.claude/settings.json`, the file the harness
#   actually reads, has no such registration. `settings.json` is
#   deliberately NOT checked in (it is user-machine-specific and holds
#   config outside loom's scope), so the repo cannot own it; nothing in
#   the suite compared the two halves.
#
#   Live instance at the time this gate was written:
#   `hooks/loom-drift-nudge.sh` shipped 2026-07-17 (loom-ig3p.3), is
#   registered at settings.snippet.json as a SessionStart hook, and was
#   ABSENT from the live settings.json — loom's own downstream
#   convention-drift detector had never fired, in any project, including
#   loom itself. Every future hook loom ships inherits this
#   silent-dark failure mode.
#
# Fix shape:
#   install.sh grows a `--check-registration` mode: a NO-MUTATION pass
#   that reads settings.snippet.json DYNAMICALLY (so hooks added later
#   are covered without editing this test or install.sh), reads the live
#   ~/.claude/settings.json, and reports every (event, command) pair
#   present in the snippet but missing from live. Exits non-zero on
#   drift. The normal install path additionally REPORTS the same drift
#   before merging; it never gains a new auto-write of settings.json
#   (loom does not own that file).
#
# RED contract:
#   INVARIANT: a hook registered in settings.snippet.json but absent
#   from the live ~/.claude/settings.json fails `script/test`, naming
#   the missing hook and its event. The check reads the snippet
#   DYNAMICALLY, so hooks added later are covered without editing the
#   test.
#
# The plugin era (loom-ltnw). Loom's hooks moved into the plugin, whose
# plugin/hooks/hooks.json registers only plugin/spine/dispatch.py. The
# snippet no longer registers any hook, so live settings.json has nothing
# to be in parity with. loom-kwkc's invariant now reads "every event a
# spine check listens on reaches the dispatcher". Sections 8 and 9 gate
# that, on by default. The fixture sections still pin
# --check-registration, which stays for any future snippet hook.
#
# Env-var overrides (used by the fixtures below):
#   LOOM_SETTINGS_PARITY_SNIPPET  -- snippet path (default: repo snippet)
#   LOOM_SETTINGS_PARITY_LIVE     -- live settings path
#                                    (default: $CLAUDE_HOME/settings.json)
#
# Missing-vs-unreadable policy (asserted below):
#   * live settings file ABSENT  -> SKIP, exit 0. loom is simply not
#     installed on this machine (fresh clone / CI / container); there is
#     no live registration surface to be out of parity WITH, so the
#     invariant is vacuous. Failing here would be a false red that
#     trains people to ignore the gate.
#   * live settings file PRESENT but unparseable -> FAIL, exit non-zero.
#     A corrupt settings.json means EVERY registration is dark, which is
#     strictly worse than the drift this gate hunts. It is a real defect
#     and must not be swallowed.
#
# Run:  bash lib/tests/settings-parity.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
INSTALL_SH="$LOOM_ROOT/install.sh"
SNIPPET="$LOOM_ROOT/settings.snippet.json"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

. "$(dirname "${BASH_SOURCE[0]}")/tool-preflight.sh"
loom_test_require python3 || exit 0

# ----------------------------------------------------------------------
# Helper: run install.sh --check-registration against explicit paths.
# Sets globals OUT (combined stdout+stderr) and RC (exit code).
#
# Deliberately NOT called via command substitution — a subshell would
# discard RC and every exit-code assertion below would silently read the
# initial 0 (a false-green trap this harness hit once already).
# ----------------------------------------------------------------------
RC=0
OUT=""
run_check() {
  local snippet="$1" live="$2"
  OUT=$(LOOM_SETTINGS_PARITY_SNIPPET="$snippet" \
        LOOM_SETTINGS_PARITY_LIVE="$live" \
        bash "$INSTALL_SH" --check-registration 2>&1)
  RC=$?
}

# write_settings <path> <json>
write_settings() { mkdir -p "$(dirname "$1")"; printf '%s\n' "$2" >"$1"; }

FIXTURE_SNIPPET_JSON='{
  "_comment": "fixture",
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {"type": "command", "command": "bash $HOME/.claude/hooks/zz-fixture-alpha.sh"}
        ]
      }
    ],
    "SessionStart": [
      {
        "hooks": [
          {"type": "command", "command": "bash $HOME/.claude/hooks/zz-fixture-beta.sh"},
          {"type": "command", "command": "bash $HOME/.claude/hooks/zz-fixture-gamma.sh"}
        ]
      }
    ]
  }
}'

FULL_LIVE_JSON='{
  "model": "opusplan",
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {"type": "command", "command": "bash $HOME/.claude/hooks/zz-fixture-alpha.sh"}
        ]
      }
    ],
    "SessionStart": [
      {
        "hooks": [
          {"type": "command", "command": "bash $HOME/.claude/hooks/zz-fixture-beta.sh"},
          {"type": "command", "command": "bash $HOME/.claude/hooks/zz-fixture-gamma.sh"}
        ]
      }
    ]
  }
}'

# Same as FULL_LIVE_JSON but zz-fixture-gamma.sh is not registered.
PARTIAL_LIVE_JSON='{
  "model": "opusplan",
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {"type": "command", "command": "bash $HOME/.claude/hooks/zz-fixture-alpha.sh"}
        ]
      }
    ],
    "SessionStart": [
      {
        "hooks": [
          {"type": "command", "command": "bash $HOME/.claude/hooks/zz-fixture-beta.sh"}
        ]
      }
    ]
  }
}'

# ----------------------------------------------------------------------
# 1. install.sh exposes a --check-registration mode
# ----------------------------------------------------------------------
echo "==> install.sh --check-registration mode exists"
fix=$(mktemp -d)
write_settings "$fix/snippet.json" "$FIXTURE_SNIPPET_JSON"
write_settings "$fix/settings.json" "$FULL_LIVE_JSON"
run_check "$fix/snippet.json" "$fix/settings.json"
if [ "$RC" = "0" ]; then
  pass "full parity -> exit 0"
else
  fail "full parity -> exit 0" "(rc=$RC out=$OUT)"
fi
if echo "$OUT" | grep -qi "unknown\|usage\|no such"; then
  fail "--check-registration is a recognized mode" "(got: $OUT)"
else
  pass "--check-registration is a recognized mode"
fi
rm -rf "$fix"

# ----------------------------------------------------------------------
# 2. Snippet hook missing from live -> non-zero, NAMES hook + event
# ----------------------------------------------------------------------
echo "==> Missing registration -> non-zero naming hook + event"
fix=$(mktemp -d)
write_settings "$fix/snippet.json" "$FIXTURE_SNIPPET_JSON"
write_settings "$fix/settings.json" "$PARTIAL_LIVE_JSON"
run_check "$fix/snippet.json" "$fix/settings.json"
if [ "$RC" != "0" ]; then
  pass "missing registration -> non-zero exit"
else
  fail "missing registration -> non-zero exit" "(rc=$RC out=$OUT)"
fi
if echo "$OUT" | grep -q "zz-fixture-gamma.sh"; then
  pass "output names the missing hook"
else
  fail "output names the missing hook" "(got: $OUT)"
fi
if echo "$OUT" | grep -q "SessionStart"; then
  pass "output names the event"
else
  fail "output names the event" "(got: $OUT)"
fi
# Registered siblings must NOT be reported as missing.
if echo "$OUT" | grep -q "zz-fixture-beta.sh"; then
  fail "registered sibling not reported" "(got: $OUT)"
else
  pass "registered sibling not reported"
fi
rm -rf "$fix"

# ----------------------------------------------------------------------
# 3. DYNAMIC snippet read — a brand-new hook name is covered with no
#    edit to install.sh or this test
# ----------------------------------------------------------------------
echo "==> Snippet is read dynamically (new hook covered automatically)"
fix=$(mktemp -d)
python3 - "$fix/snippet.json" <<'PY'
import json, sys
snip = {
    "hooks": {
        "SessionStart": [
            {"hooks": [
                {"type": "command",
                 "command": "bash $HOME/.claude/hooks/zz-never-hardcoded-anywhere.sh"}
            ]}
        ]
    }
}
with open(sys.argv[1], "w") as f:
    json.dump(snip, f, indent=2)
PY
write_settings "$fix/settings.json" '{"hooks": {"SessionStart": [{"hooks": []}]}}'
run_check "$fix/snippet.json" "$fix/settings.json"
if [ "$RC" != "0" ] && echo "$OUT" | grep -q "zz-never-hardcoded-anywhere.sh"; then
  pass "brand-new snippet hook detected without editing the checker"
else
  fail "brand-new snippet hook detected without editing the checker" "(rc=$RC out=$OUT)"
fi
rm -rf "$fix"

# ----------------------------------------------------------------------
# 4. Events present in snippet but wholly absent from live
# ----------------------------------------------------------------------
echo "==> Whole event absent from live -> reported"
fix=$(mktemp -d)
write_settings "$fix/snippet.json" "$FIXTURE_SNIPPET_JSON"
write_settings "$fix/settings.json" '{"model": "opusplan", "hooks": {}}'
run_check "$fix/snippet.json" "$fix/settings.json"
if [ "$RC" != "0" ]; then
  pass "empty live hooks block -> non-zero"
else
  fail "empty live hooks block -> non-zero" "(rc=$RC out=$OUT)"
fi
for h in zz-fixture-alpha.sh zz-fixture-beta.sh zz-fixture-gamma.sh; do
  if echo "$OUT" | grep -q "$h"; then
    pass "reports $h"
  else
    fail "reports $h" "(got: $OUT)"
  fi
done
rm -rf "$fix"

# ----------------------------------------------------------------------
# 5. Missing live settings file -> SKIP (exit 0), loudly
# ----------------------------------------------------------------------
echo "==> Absent live settings.json -> SKIP, exit 0"
fix=$(mktemp -d)
write_settings "$fix/snippet.json" "$FIXTURE_SNIPPET_JSON"
run_check "$fix/snippet.json" "$fix/does-not-exist/settings.json"
if [ "$RC" = "0" ]; then
  pass "absent live settings -> exit 0"
else
  fail "absent live settings -> exit 0" "(rc=$RC out=$OUT)"
fi
if echo "$OUT" | grep -qi "skip"; then
  pass "absent live settings -> says SKIP"
else
  fail "absent live settings -> says SKIP" "(got: $OUT)"
fi
rm -rf "$fix"

# ----------------------------------------------------------------------
# 6. Unparseable live settings file -> FAIL (exit non-zero)
# ----------------------------------------------------------------------
echo "==> Malformed live settings.json -> non-zero"
fix=$(mktemp -d)
write_settings "$fix/snippet.json" "$FIXTURE_SNIPPET_JSON"
write_settings "$fix/settings.json" '{this is not json'
run_check "$fix/snippet.json" "$fix/settings.json"
if [ "$RC" != "0" ]; then
  pass "malformed live settings -> non-zero"
else
  fail "malformed live settings -> non-zero" "(rc=$RC out=$OUT)"
fi
if echo "$OUT" | grep -qi "parse\|json\|malformed\|invalid"; then
  pass "malformed live settings -> diagnostic names the parse problem"
else
  fail "malformed live settings -> diagnostic names the parse problem" "(got: $OUT)"
fi
rm -rf "$fix"

# ----------------------------------------------------------------------
# 7. NO MUTATION — the live settings file is byte-identical afterwards
# ----------------------------------------------------------------------
echo "==> --check-registration never writes the live settings file"
fix=$(mktemp -d)
write_settings "$fix/snippet.json" "$FIXTURE_SNIPPET_JSON"
write_settings "$fix/settings.json" "$PARTIAL_LIVE_JSON"
before=$(md5sum <"$fix/settings.json")
run_check "$fix/snippet.json" "$fix/settings.json"
after=$(md5sum <"$fix/settings.json")
if [ "$before" = "$after" ]; then
  pass "live settings unchanged by the check"
else
  fail "live settings unchanged by the check"
fi
if [ -e "$fix/settings.json.pre-loom.bak" ]; then
  fail "check does not create a backup (no mutation path taken)"
else
  pass "check does not create a backup (no mutation path taken)"
fi
rm -rf "$fix"

# ----------------------------------------------------------------------
# 8. Repo snippet: parses, keeps its permissions, registers no hooks
#    (loom-ltnw). A hook entry here would point at a file nothing runs.
# ----------------------------------------------------------------------
echo "==> Repo settings.snippet.json keeps permissions and has no hooks block"
if python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if (d.get("permissions") or {}).get("allow") else 1)' "$SNIPPET" 2>/dev/null; then
  pass "settings.snippet.json parses and keeps permissions.allow"
else
  fail "settings.snippet.json parses and keeps permissions.allow"
fi
if python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(1 if "hooks" in d else 0)' "$SNIPPET" 2>/dev/null; then
  pass "settings.snippet.json has no hooks block"
else
  fail "settings.snippet.json still has a hooks block (Loom's hooks live in the plugin)"
fi

# ----------------------------------------------------------------------
# 9. The plugin's hooks.json reaches the dispatcher (loom-ltnw, replacing
#    the opt-in LOOM_SETTINGS_PARITY_LIVE_MACHINE gate). On by default.
#    plugin/hooks/hooks.json must register plugin/spine/dispatch.py for
#    PreToolUse, PostToolUse and SessionStart, passing the event name,
#    with a catch-all matcher on the tool events. And every event a
#    plugin/checks/* header names must be among those registered, so a
#    check on a new event can't ship dark.
# ----------------------------------------------------------------------
PLUGIN_HOOKS="$LOOM_ROOT/plugin/hooks/hooks.json"
PLUGIN_CHECKS="$LOOM_ROOT/plugin/checks"

# check_plugin_hooks <hooks.json> <checks dir> sets OUT and RC.
check_plugin_hooks() {
  OUT=$(python3 -I -c '
import json, os, re, sys
hooks_path, checks_dir = sys.argv[1], sys.argv[2]
REQUIRED = ("PreToolUse", "PostToolUse", "SessionStart")
TOOL_EVENTS = ("PreToolUse", "PostToolUse")
DISPATCH = "${CLAUDE_PLUGIN_ROOT}/spine/dispatch.py"
SOURCES = {"startup", "resume", "clear", "compact"}
try:
    hooks = json.load(open(hooks_path)).get("hooks") or {}
except (OSError, ValueError) as e:
    print("cannot read %s: %s" % (hooks_path, e)); sys.exit(1)
registered, problems = set(), []
for event, groups in hooks.items():
    for g in groups or []:
        for h in g.get("hooks") or []:
            cmd = h.get("command") or ""
            if "spine/dispatch.py" not in cmd:
                continue
            if h.get("type") != "command":
                problems.append("%s: type is %r, not \"command\"" % (event, h.get("type")))
                continue
            if DISPATCH not in cmd:
                problems.append("%s: command %r doesn'"'"'t run %s" % (event, cmd, DISPATCH))
                continue
            if cmd.split()[-1] != event:
                problems.append("%s: dispatch.py gets %r, not the event name" % (event, cmd.split()[-1]))
                continue
            if event in TOOL_EVENTS and g.get("matcher") != "*":
                problems.append("%s: matcher is %r, not \"*\"" % (event, g.get("matcher")))
                continue
            if event == "SessionStart":
                got = set((g.get("matcher") or "").split("|"))
                if not SOURCES <= got:
                    problems.append("SessionStart: matcher %r misses %s" % (
                        g.get("matcher"), "|".join(sorted(SOURCES - got))))
                    continue
            registered.add(event)
for event in REQUIRED:
    if event not in registered:
        problems.append("MISSING: %s doesn'"'"'t reach plugin/spine/dispatch.py" % event)
for name in sorted(os.listdir(checks_dir)):
    try:
        head = open(os.path.join(checks_dir, name), errors="replace").read(4000)
    except OSError:
        continue
    m = re.search(r"^# event: *(.+)$", head, re.M)
    for ev in (re.split(r"[\s,]+", m.group(1).strip()) if m else []):
        if ev not in registered:
            problems.append("DARK: %s listens on %s, which hooks.json doesn'"'"'t register" % (name, ev))
print("\n".join(problems) or "ok")
sys.exit(1 if problems else 0)
' "$1" "$2" 2>&1)
  RC=$?
}

echo "==> plugin/hooks/hooks.json registers dispatch.py for every check event"
check_plugin_hooks "$PLUGIN_HOOKS" "$PLUGIN_CHECKS"
if [ "$RC" = "0" ]; then
  pass "hooks.json reaches dispatch.py for PreToolUse, PostToolUse and SessionStart"
else
  fail "hooks.json reaches dispatch.py for PreToolUse, PostToolUse and SessionStart" "$OUT"
fi

echo "==> The plugin-hooks gate has teeth"
fix=$(mktemp -d)
mkdir -p "$fix/checks"
MUTATE="$LOOM_ROOT/lib/tests/fixtures/mutate-plugin-hooks.py"
python3 -I "$MUTATE" "$PLUGIN_HOOKS" "$fix/no-post.json" no-post
check_plugin_hooks "$fix/no-post.json" "$fix/checks"
if [ "$RC" != "0" ] && echo "$OUT" | grep -q "MISSING: PostToolUse"; then
  pass "a hooks.json without PostToolUse fails, naming the event"
else
  fail "a hooks.json without PostToolUse fails, naming the event" "(rc=$RC out=$OUT)"
fi
printf '#!/usr/bin/env python3\n# check: zz\n# event: PreToolUse Notification\n' >"$fix/checks/99-zz.py"
check_plugin_hooks "$PLUGIN_HOOKS" "$fix/checks"
if [ "$RC" != "0" ] && echo "$OUT" | grep -q "DARK: 99-zz.py listens on Notification"; then
  pass "a check on an unregistered event fails, naming the check"
else
  fail "a check on an unregistered event fails, naming the check" "(rc=$RC out=$OUT)"
fi
rm -f "$fix/checks/99-zz.py"
# brk|expected text in the gate's output
for row in \
  "nonexistent|doesn't run \${CLAUDE_PLUGIN_ROOT}/spine/dispatch.py" \
  "no-root|doesn't run \${CLAUDE_PLUGIN_ROOT}/spine/dispatch.py" \
  "narrow-matcher|SessionStart: matcher 'startup' misses clear|compact|resume" \
  "prompt-type|SessionStart: type is 'prompt', not \"command\""; do
  brk="${row%%|*}"; want="${row#*|}"
  python3 -I "$MUTATE" "$PLUGIN_HOOKS" "$fix/$brk.json" "$brk"
  check_plugin_hooks "$fix/$brk.json" "$fix/checks"
  if [ "$RC" != "0" ] && echo "$OUT" | grep -qF "$want" && echo "$OUT" | grep -q "MISSING: SessionStart"; then
    pass "a hooks.json with break '$brk' fails, naming it"
  else
    fail "a hooks.json with break '$brk' fails, naming it" "(rc=$RC want=$want out=$OUT)"
  fi
done
rm -rf "$fix"

# ----------------------------------------------------------------------
# Summary
# ----------------------------------------------------------------------
echo
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
