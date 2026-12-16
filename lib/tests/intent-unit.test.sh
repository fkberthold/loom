#!/usr/bin/env bash
# Runs the intent Python unit tests (loom-4xuv).
#
# The run must leave this checkout's live record witness alone (loom-1r5q).
# It runs from a temp folder, so a hook payload with no usable cwd lands in
# no repo, and the before and after snapshots of the live witness must match.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=live-state-guard.sh
. "$LOOM_ROOT/lib/tests/live-state-guard.sh"
before="$(live_witness_snapshot "$LOOM_ROOT")"
RUN_DIR="$(mktemp -d)"
trap 'rm -rf "$RUN_DIR"' EXIT
# Checks 15, 16 and 20 load the rule records, which keep a cache under HOME.
# A temp HOME keeps the run off the live ~/.loom.
export HOME="$RUN_DIR/home"
mkdir -p "$HOME"
cd "$RUN_DIR" || exit 1
python3 -I -m unittest discover -s "$LOOM_ROOT/lib/tests/intent" -t "$LOOM_ROOT/lib/tests/intent" -v
rc=$?
after="$(live_witness_snapshot "$LOOM_ROOT")"
if [ "$before" != "$after" ]; then
  echo "FAIL: the run wrote the live record witness: $before -> $after" >&2
  exit 1
fi
exit $rc
