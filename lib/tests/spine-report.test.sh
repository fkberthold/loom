#!/usr/bin/env bash
# Tests loom-hook-report and the SessionStart nudge (loom-4xuv).
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REPORT="$LOOM_ROOT/plugin/bin/loom-hook-report"
DISPATCH="$LOOM_ROOT/plugin/spine/dispatch.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

export HOME="$TMP/home"
mkdir -p "$HOME" "$TMP/repo/.git" "$TMP/repo/.claude" "$TMP/plugin/checks"
echo '{"state":"adopted"}' > "$TMP/repo/.claude/workflow.json"
REPO="$(cd "$TMP/repo" && pwd -P)"
KEY="$(python3 -I "$LOOM_ROOT/plugin/spine/state.py" "$REPO" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["repo_key"])')"
LOG="$HOME/.loom/logs/$KEY/hooks.jsonl"
mkdir -p "$(dirname "$LOG")"
python3 -I - "$LOG" <<'PY'
import datetime, json, sys
ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
def rec(**kw):
    kw.update(ts=ts, session="s1", agent="main", tool="Edit")
    return json.dumps(kw)
lines = []
for _ in range(3):
    lines.append(rec(kind="check", check="alpha", outcome="exception"))
    lines.append(rec(kind="call", outcome="context"))
lines.append(rec(kind="check", check="beta", outcome="allow"))
lines.append(rec(kind="call", outcome="pass"))
open(sys.argv[1], "w").write("\n".join(lines) + "\n")
PY

echo "report_table"
OUT="$(cd "$REPO" && "$REPORT")"
check "header columns" 'echo "$OUT" | head -1 | grep -qE "^check +fires +denies +exceptions +errors +noted +dodges$"'
check "one row per check" '[ "$(echo "$OUT" | tail -n +2 | wc -l)" = 2 ]'
check "alpha row" 'echo "$OUT" | grep -qE "^alpha +3 +0 +3 +0 +0 +0$"'
OUT="$("$REPORT" --repo-key "$KEY" --json)"
check "json parses" 'printf "%s" "$OUT" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert d[\"alpha\"][\"exceptions\"]==3"'
OUT="$("$REPORT" --repo-key "$KEY" --since 2999-01-01)"
check "since filters all rows" '[ "$(echo "$OUT" | wc -l)" = 1 ]'

echo "off_repo"
mkdir -p "$TMP/plain"
OUT="$(cd "$TMP/plain" && "$REPORT")"; RC=$?
check "off prints message" '[ "$RC" = 0 ] && [ "$OUT" = "Loom is off here." ]'

echo "session_start_nudge"
OUT="$(printf '%s' "{\"cwd\":\"$REPO\",\"session_id\":\"s2\"}" | CLAUDE_PLUGIN_ROOT="$TMP/plugin" python3 -I "$DISPATCH" SessionStart)"
check "nudge in status" 'printf "%s" "$OUT" | grep -q "Check alpha had 3 exceptions and 0 dodges in 14 days. Fix or drop it? That'"'"'s the owner'"'"'s call."'

echo "RESULT: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
