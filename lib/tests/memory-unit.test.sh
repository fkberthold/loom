#!/usr/bin/env bash
# Runs the memory Python unit tests.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$LOOM_ROOT" || exit 1
# shellcheck source=live-state-guard.sh
. "$LOOM_ROOT/lib/tests/live-state-guard.sh"
before="$(live_witness_snapshot "$LOOM_ROOT")"
# A temp HOME, so the rules load cache (plugin/rulesys/ruleset.py) never
# writes the live ~/.loom.
RUN_HOME="$(mktemp -d)"
trap 'rm -rf "$RUN_HOME"' EXIT
export HOME="$RUN_HOME"
python3 -I -m unittest discover -s lib/tests/memory -t lib/tests/memory -v
rc=$?
after="$(live_witness_snapshot "$LOOM_ROOT")"
if [ "$before" != "$after" ]; then
  echo "FAIL: the run wrote live state: $before -> $after" >&2
  exit 1
fi
exit $rc
