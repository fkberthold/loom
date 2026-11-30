#!/usr/bin/env bash
# Measures the dispatcher's no-match latency (loom-4xuv).
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export HOME="$TMP/home"
mkdir -p "$HOME" "$TMP/repo/.git/" "$TMP/repo/.claude"
echo '{"state":"adopted"}' > "$TMP/repo/.claude/workflow.json"
REPO="$(cd "$TMP/repo" && pwd -P)"
export CLAUDE_PLUGIN_ROOT="$LOOM_ROOT/plugin"
PAYLOAD="{\"cwd\":\"$REPO\",\"session_id\":\"s1\",\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"ls\"}}"
python3 -I - "$LOOM_ROOT/plugin/spine/dispatch.py" "$PAYLOAD" <<'PY'
import statistics, subprocess, sys, time
script, payload = sys.argv[1:3]
times = []
for _ in range(30):
    t = time.perf_counter()
    r = subprocess.run(["python3", "-I", script, "PreToolUse"], input=payload.encode(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    times.append((time.perf_counter() - t) * 1000)
    if r.returncode != 0:
        print("FAIL: exit %d" % r.returncode)
        sys.exit(1)
med = statistics.median(times)
print("spine median, guard running: %d ms" % med)
if med > 250:
    print("FAIL: median over 250 ms")
    sys.exit(1)
PY
