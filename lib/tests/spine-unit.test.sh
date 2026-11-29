#!/usr/bin/env bash
# Runs the spine Python unit tests (loom-4xuv).
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$LOOM_ROOT" || exit 1
python3 -I -m unittest discover -s lib/tests/spine -t lib/tests/spine -v
exit $?
