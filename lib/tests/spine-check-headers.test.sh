#!/usr/bin/env bash
# Spine check headers parse and validate (loom-4xuv).
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$LOOM_ROOT" || exit 1
fails=0

if python3 -I plugin/spine/registry.py validate plugin/checks lib/tests/fixtures/spine/checks; then
  echo "PASS: shipped and fixture checks have valid headers"
else
  echo "FAIL: shipped or fixture check headers invalid"; fails=$((fails+1))
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/10-bad.sh" <<'CHK'
#!/usr/bin/env bash
# check: bad
# event: PreToolUse
# tools: Bash
# reason: test
# added: 2026-11-28
exit 0
CHK
chmod +x "$tmp/10-bad.sh"
out="$(python3 -I plugin/spine/registry.py validate "$tmp" 2>&1)"; rc=$?
if [ "$rc" -eq 1 ] && printf '%s' "$out" | grep -q 'fail'; then
  echo "PASS: a check without fail exits 1 and names the field"
else
  echo "FAIL: expected exit 1 naming fail, got rc=$rc out=$out"; fails=$((fails+1))
fi
exit $((fails > 0 ? 1 : 0))
