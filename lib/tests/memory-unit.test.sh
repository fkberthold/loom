#!/usr/bin/env bash
# Runs the memory Python unit tests.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$LOOM_ROOT" || exit 1
# A temp HOME, so the rules load cache (plugin/rulesys/ruleset.py) never
# writes the live ~/.loom.
RUN_HOME="$(mktemp -d)"
trap 'rm -rf "$RUN_HOME"' EXIT
export HOME="$RUN_HOME"
python3 -I -m unittest discover -s lib/tests/memory -t lib/tests/memory -v
rc=$?
exit $rc
