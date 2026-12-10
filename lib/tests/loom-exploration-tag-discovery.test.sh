#!/usr/bin/env bash
# Locking-spec contract test for exploration-drawer discovery via a
# dedicated `explorations` room (loom-j2kc). Upstream MemPalace 3.12 has no
# tag tool (mempalace_tag_drawer does not exist), so loom-40ec.4.5.2's tag
# discovery cannot work. This reverses loom-ld1q's tag-not-room choice:
# explorations are filed in the project wing, room `explorations`, and the
# drawer body's status field carries active | rested | promoted.
#
# The filename is kept for history. It now pins the room contract.
#
# CONTRACT:
#   Every loom skill, command, agent and template file MUST NOT call
#   `mempalace_tag_drawer`, and no file may name `tag_filter` as a search arg.
#   skills/explore/SKILL.md MUST file explorations in room `explorations`.
#   skills/session-startup/SKILL.md MUST scan room `explorations` for open
#   explorations and read the drawer body's status field.
#   skills/loom-mine-history/SKILL.md MUST mark mined drawers with a
#   `provenance: mined` body line and say how bug-family search finds them.
#
# Interface under test is prose, not code.
#
# Run:  bash lib/tests/loom-exploration-tag-discovery.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SESSION_STARTUP_FILE="$LOOM_ROOT/skills/session-startup/SKILL.md"
EXPLORE_FILE="$LOOM_ROOT/skills/explore/SKILL.md"

passed=0
failed=0

pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

assert_contains_fixed() {
  local name="$1" file="$2" needle="$3"
  if [ ! -f "$file" ]; then
    fail "$name" "(file missing: $file)"
    return
  fi
  if grep -qiF "$needle" "$file"; then
    pass "$name"
  else
    fail "$name" "(string not found in $file: $needle)"
  fi
}

assert_not_contains_fixed() {
  local name="$1" file="$2" needle="$3"
  if [ ! -f "$file" ]; then
    fail "$name" "(file missing: $file)"
    return
  fi
  if grep -qiF "$needle" "$file"; then
    fail "$name" "(retired string still present in $file: $needle)"
  else
    pass "$name"
  fi
}

MINE_FILE="$LOOM_ROOT/skills/loom-mine-history/SKILL.md"

# ---------------------------------------------------------------------------
echo "==> Marker 1: no tag_drawer mention in skills, commands, agents, templates, docs, CLAUDE.md"
# docs/superpowers holds dated specs and plans, so it is excluded.
# docs/reference/mempalace-mcp.md names the retired memory-server's tool
# on purpose, so that one file is allowed (checked in Marker 5).
hits=$(grep -rlF "tag_drawer" "$LOOM_ROOT/skills" "$LOOM_ROOT/commands" \
  "$LOOM_ROOT/agents" "$LOOM_ROOT/templates" "$LOOM_ROOT/docs" \
  "$LOOM_ROOT/CLAUDE.md" --exclude-dir=superpowers 2>/dev/null \
  | grep -v "docs/reference/mempalace-mcp.md" || true)
if [ -z "$hits" ]; then
  pass "no tag_drawer mention outside the retired-tool reference"
else
  fail "tag_drawer still mentioned" "$hits"
fi

# ---------------------------------------------------------------------------
echo "==> Marker 2: tag_filter retired from the discovery path"
assert_not_contains_fixed \
  "session-startup no longer uses tag_filter" \
  "$SESSION_STARTUP_FILE" \
  "tag_filter"
assert_not_contains_fixed \
  "explore no longer uses tag_filter" \
  "$EXPLORE_FILE" \
  "tag_filter"

# ---------------------------------------------------------------------------
echo "==> Marker 3: explorations live in room 'explorations'"
assert_contains_fixed \
  "explore files into room explorations" \
  "$EXPLORE_FILE" \
  'room="explorations"'
assert_contains_fixed \
  "session-startup scans room explorations" \
  "$SESSION_STARTUP_FILE" \
  'room="explorations"'
assert_contains_fixed \
  "session-startup reads the status field in the drawer body" \
  "$SESSION_STARTUP_FILE" \
  "status field"

# ---------------------------------------------------------------------------
echo "==> Marker 4: mined drawers carry a provenance body line"
assert_contains_fixed \
  "loom-mine-history writes a 'provenance: mined' body line" \
  "$MINE_FILE" \
  "provenance: mined"
assert_contains_fixed \
  "loom-mine-history says how bug-family search finds mined drawers" \
  "$MINE_FILE" \
  "bug-family search"

# ---------------------------------------------------------------------------
echo "==> Marker 5: mempalace-mcp.md marks the tag tools as retired memory-server tools"
MCP_FILE="$LOOM_ROOT/docs/reference/mempalace-mcp.md"
assert_contains_fixed \
  "mempalace-mcp.md says the tag tools are the retired memory-server's" \
  "$MCP_FILE" \
  "retired memory-server"

# ---------------------------------------------------------------------------
echo "==> Marker 6: session-startup names the query and the status line"
assert_contains_fixed \
  "session-startup names mempalace_search with the explorations room" \
  "$SESSION_STARTUP_FILE" \
  'mempalace_search(query="exploration status active"'
assert_contains_fixed \
  "session-startup reads each body's status line" \
  "$SESSION_STARTUP_FILE" \
  "status line"

echo ""
echo "==================================="
echo "RESULTS: $passed passed, $failed failed"
echo "==================================="

[ "$failed" -eq 0 ]
