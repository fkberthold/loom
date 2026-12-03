#!/usr/bin/env bash
# Runs the memory Python unit tests.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$LOOM_ROOT" || exit 1
python3 -I -m unittest discover -s lib/tests/memory -t lib/tests/memory -v
exit $?
