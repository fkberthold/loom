#!/usr/bin/env bash
# Runs the rules core Python unit tests (loom-myg3).
#
# Like spine-unit.test.sh: the run starts in a temp folder with a temp HOME and
# event log, and the live record witness must be unchanged afterward.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=live-state-guard.sh
. "$LOOM_ROOT/lib/tests/live-state-guard.sh"
before="$(live_witness_snapshot "$LOOM_ROOT")"
RUN_DIR="$(mktemp -d)"
trap 'rm -rf "$RUN_DIR"' EXIT
export HOME="$RUN_DIR/home"
export LOOM_EVENT_LOG_DIR="$RUN_DIR/events"
mkdir -p "$HOME" "$LOOM_EVENT_LOG_DIR"
cd "$RUN_DIR" || exit 1
python3 -I -m unittest discover -s "$LOOM_ROOT/lib/tests/rules" -t "$LOOM_ROOT/lib/tests/rules" -p "${1:-test_*.py}" -v
rc=$?
after="$(live_witness_snapshot "$LOOM_ROOT")"
if [ "$before" != "$after" ]; then
  echo "FAIL: the run wrote the live record witness: $before -> $after" >&2
  exit 1
fi
exit $rc
