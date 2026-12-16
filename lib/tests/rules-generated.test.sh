#!/usr/bin/env bash
# Freshness, schema and REQ-70 gate for the rules reference pages (loom-myg3).
#
# Fails when a generated page trails its records, when a record breaks the
# schema (including an unknown requirement), or when a rule does nothing and
# names no open bead (loom-REQ-70). Runs in script/test, so the check never
# depends on someone remembering it (gate, don't advise).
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
fail=0

if ! python3 -I "$LOOM_ROOT/plugin/rulesys/generate.py" --check; then
  echo "FAIL: a generated rules page is stale. Fix: python3 -I plugin/rulesys/generate.py --write" >&2
  fail=1
fi

if ! LOOM_ROOT="$LOOM_ROOT" python3 -I -c '
import os, sys
root = os.environ["LOOM_ROOT"]
sys.path.insert(0, os.path.join(root, "plugin"))
from rulesys import generate, ruleset
reqs = ruleset.known_requirements(
    os.path.join(root, ".claude", "rules", "requirements.md"))
recs = ruleset.load_all()
plain = [{k: v for k, v in r.items() if k != "_area"} for r in recs.values()]
bad = ruleset.problems(plain, reqs)
bad += generate.req70_problems(
    recs, generate.text_consumers(os.path.join(root, "plugin")),
    os.path.join(root, ".beads", "issues.jsonl"))
for line in bad:
    print(line, file=sys.stderr)
sys.exit(1 if bad else 0)
'; then
  echo "FAIL: a rule record has a problem. Fix the record in plugin/rules/*.json, or file an open bead and name it in the record's bead field (loom-REQ-70)." >&2
  fail=1
fi

after="$(live_witness_snapshot "$LOOM_ROOT")"
if [ "$before" != "$after" ]; then
  echo "FAIL: the run wrote the live record witness: $before -> $after" >&2
  fail=1
fi
[ "$fail" -eq 0 ] && echo "PASS: rules pages are current and every rule acts or has an open bead"
exit "$fail"
