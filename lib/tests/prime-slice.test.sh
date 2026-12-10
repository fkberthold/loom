#!/usr/bin/env bash
# Tests the chained bd-primer hooks (loom-sd0d, loom-REQ-62).
#
# Claude Code caps each hook's output at 10,000 characters, measured per
# hook command. plugin/primer/prime_slice.py runs once per slot, renders
# `bd prime` itself, splits it at block boundaries and prints its own
# slice. Slots run in parallel, so each must compute its slice alone.
# shellcheck disable=SC2016,SC2034  # check bodies are eval strings
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SLICE="${LOOM_PRIME_SLICE:-$LOOM_ROOT/plugin/primer/prime_slice.py}"
HOOKS="$LOOM_ROOT/plugin/hooks/hooks.json"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

SLOTS=4

# A fake bd that prints the fixture named by FAKE_PRIME and logs its args.
mkdir -p "$TMP/bin"
printf '#!/bin/sh\necho "$*" >> "$FAKE_BD_ARGS"\ncat "$FAKE_PRIME"\n' > "$TMP/bin/bd"
chmod +x "$TMP/bin/bd"
export FAKE_BD_ARGS="$TMP/bd-args"
PY3="$(command -v python3)"

# An adopted repo and an off repo.
mkdir -p "$TMP/adopted/.git" "$TMP/adopted/.claude" "$TMP/off/.git"
echo '{"state":"adopted"}' > "$TMP/adopted/.claude/workflow.json"
ADOPTED="$(cd "$TMP/adopted" && pwd -P)"
OFF="$(cd "$TMP/off" && pwd -P)"

# run_slot <repo> <slot> [slots] -> prints the slot's stdout
run_slot() {
  local repo="$1" slot="$2" slots="${3:-$SLOTS}"
  printf '{"cwd":"%s","hook_event_name":"SessionStart"}' "$repo" |
    (cd "$repo" && PATH="$TMP/bin:$PATH" "$PY3" -I "$SLICE" "$slot" "$slots")
}

# make_fixture <name> <python expr producing the text>
make_fixture() {
  "$PY3" -I -c "import sys; sys.stdout.write($2)" > "$TMP/$1.txt"
}

# Memory i: a heading and a body of n chars.
MEM='lambda i, n: "### mem-%02d\n" % i + ("m%02d " % i * (n // 4))[:n] + "\n\n"'
HEAD='"# Beads Workflow Context\n\nIntro line.\n\n## Persistent Memories\n\n"'

# 1. Plugin registration: N slots for SessionStart, none for PreCompact.
echo "==> hooks.json registers $SLOTS primer slots for SessionStart and none for PreCompact"
REG=$("$PY3" -I -c '
import json, sys
hooks = json.load(open(sys.argv[1]))["hooks"]
n = int(sys.argv[2])
bad = []
# PreCompact stdout only instructs the summarizer, and SessionStart
# "compact" re-delivers the primer after compaction.
if any("prime_slice" in h.get("command", "") for g in hooks.get("PreCompact", [])
       for h in g.get("hooks", [])):
    bad.append("PreCompact must not carry primer slots")
for ev in ("SessionStart",):
    cmds = [h for g in hooks.get(ev, []) for h in g.get("hooks", [])
            if "primer/prime_slice.py" in h.get("command", "")]
    want = ["python3 -I \"${CLAUDE_PLUGIN_ROOT}/primer/prime_slice.py\" %d %d" % (i, n)
            for i in range(1, n + 1)]
    got = [h.get("command") for h in cmds]
    if got != want:
        bad.append("%s: %r" % (ev, got))
    if any(h.get("type") != "command" for h in cmds):
        bad.append(ev + ": not type command")
ss = [g for g in hooks.get("SessionStart", []) if any(
    "prime_slice" in h.get("command", "") for h in g.get("hooks", []))]
if not ss or not {"startup", "resume", "clear", "compact"} <= set(ss[0].get("matcher", "").split("|")):
    bad.append("SessionStart primer matcher misses a source")
print("\n".join(bad) or "ok")
' "$HOOKS" "$SLOTS" 2>&1)
check "SessionStart carries slots 1..$SLOTS in order, PreCompact none ($REG)" '[ "$REG" = "ok" ]'

# 2. Memory boundaries: no cut inside a memory, nothing lost.
echo "==> splits at whole-memory boundaries"
make_fixture bound "$HEAD + ''.join(($MEM)(i, 1500) for i in range(1, 11))"
export FAKE_PRIME="$TMP/bound.txt"
for i in 1 2 3 4; do run_slot "$ADOPTED" "$i" > "$TMP/bound.$i"; done
VERDICT=$("$PY3" -I -c '
import re, sys
fix = open(sys.argv[1]).read()
outs = [open(sys.argv[1].replace(".txt", ".%d" % i)).read() for i in range(1, 5)]
outs = [o for o in outs if o]
k = len(outs)
bodies, bad = [], []
for i, o in enumerate(outs, 1):
    head, _, body = o.partition("\n")
    if ("bd primer, part %d of %d" % (i, k)) not in head:
        bad.append("label %d: %r" % (i, head))
    if len(o) >= 10000:
        bad.append("part %d is %d chars" % (i, len(o)))
    first = body.split("\n", 1)[0]
    if not (first.startswith("### mem-") or first.startswith("# Beads")):
        bad.append("part %d starts mid-memory: %r" % (i, first[:40]))
    bodies.append(body)
if k < 2:
    bad.append("expected 2+ parts, got %d" % k)
if "".join(bodies) != fix:
    bad.append("parts do not rejoin to the primer")
print("\n".join(bad) or "ok")
' "$TMP/bound.txt")
check "labels, sizes, boundaries and rejoin ($VERDICT)" '[ "$VERDICT" = "ok" ]'
check "bd prime is asked for every memory" 'grep -q -- "--max-memories 0 --max-memory-chars 0" "$FAKE_BD_ARGS"'

# 3. A heading inside a code fence isn't a boundary.
echo "==> a '# comment' inside a code fence isn't a boundary"
make_fixture fence "$HEAD + ($MEM)(1, 4000) + '### mem-02\n' + 'a' * 4000 + '\n\`\`\`bash\n# not-a-heading\n' + 'b' * 4000 + '\n\`\`\`\n\n'"
export FAKE_PRIME="$TMP/fence.txt"
for i in 1 2 3 4; do run_slot "$ADOPTED" "$i"; done > "$TMP/fence.out"
check "no part starts at the fenced comment" '! grep -A1 "bd primer, part" "$TMP/fence.out" | grep -q "^# not-a-heading"'

# 4. One memory bigger than a slot still arrives whole across parts.
echo "==> an oversize single memory"
make_fixture big "$HEAD + ($MEM)(1, 25000) + ($MEM)(2, 300)"
export FAKE_PRIME="$TMP/big.txt"
for i in 1 2 3 4; do run_slot "$ADOPTED" "$i" > "$TMP/big.$i"; done
VERDICT=$("$PY3" -I -c '
import sys
fix = open(sys.argv[1]).read()
outs = [open(sys.argv[1].replace(".txt", ".%d" % i)).read() for i in range(1, 5)]
outs = [o for o in outs if o]
bad = ["part %d is %d chars" % (i, len(o)) for i, o in enumerate(outs, 1) if len(o) >= 10000]
if "".join(o.partition("\n")[2] for o in outs) != fix:
    bad.append("parts do not rejoin")
if len(outs) < 3:
    bad.append("expected 3+ parts, got %d" % len(outs))
print("\n".join(bad) or "ok")
' "$TMP/big.txt")
check "oversize memory splits under the cap and rejoins ($VERDICT)" '[ "$VERDICT" = "ok" ]'

# 5. Overflow: more parts than slots. The last slot says so.
echo "==> overflow past $SLOTS slots"
make_fixture over "$HEAD + ''.join(($MEM)(i, 2000) for i in range(1, 31))"
export FAKE_PRIME="$TMP/over.txt"
for i in 1 2 3 4; do run_slot "$ADOPTED" "$i" > "$TMP/over.$i"; done
check "the last slot names the overflow and bd prime" 'grep -q "overflow" "$TMP/over.4" && grep -q "bd prime" "$TMP/over.4" && grep -Eq "parts 5 to [0-9]+" "$TMP/over.4"'
check "earlier slots carry no overflow notice" '! grep -q "overflow" "$TMP/over.1" "$TMP/over.2" "$TMP/over.3"'
check "the overflow slot stays under the cap" '[ "$(wc -m < "$TMP/over.4")" -lt 10000 ]'
check "the overflow slot still carries part 4" 'head -1 "$TMP/over.4" | grep -q "part 4 of"'

# 6. Determinism, including slots run in parallel.
echo "==> determinism"
export FAKE_PRIME="$TMP/bound.txt"
run_slot "$ADOPTED" 2 > "$TMP/det.a"
run_slot "$ADOPTED" 2 > "$TMP/det.b"
check "slot 2 is identical across runs" 'cmp -s "$TMP/det.a" "$TMP/det.b"'
for i in 1 2 3 4; do run_slot "$ADOPTED" "$i" > "$TMP/par.$i" & done
wait
check "parallel slots match sequential ones" 'for i in 1 2 3 4; do cmp -s "$TMP/par.$i" "$TMP/bound.$i" || exit 1; done'

# 7. Small primer: one part, the other slots stay quiet.
echo "==> a primer that fits one slot"
make_fixture small "$HEAD + ($MEM)(1, 200)"
export FAKE_PRIME="$TMP/small.txt"
check "slot 1 labels part 1 of 1" 'run_slot "$ADOPTED" 1 | head -1 | grep -q "part 1 of 1"'
check "slot 2 prints nothing" '[ -z "$(run_slot "$ADOPTED" 2)" ]'

# 8. Fail-open and gating.
echo "==> gating"
export FAKE_PRIME="$TMP/bound.txt"
check "an off repo gets nothing" '[ -z "$(run_slot "$OFF" 1)" ]'
: > "$TMP/empty.txt"
export FAKE_PRIME="$TMP/empty.txt"
check "an empty primer prints nothing" '[ -z "$(run_slot "$ADOPTED" 1)" ]'
OUT=$(printf '{"cwd":"%s"}' "$ADOPTED" | (cd "$ADOPTED" && PATH="/nonexistent" "$PY3" -I "$SLICE" 1 4); echo "rc=$?")
check "no bd on PATH exits 0 quietly ($OUT)" '[ "$OUT" = "rc=0" ]'
OUT=$(printf '{"cwd":"%s"}' "$ADOPTED" | (cd "$ADOPTED" && "$PY3" -I "$SLICE" x 4); echo "rc=$?")
check "a bad slot argument exits 0 quietly ($OUT)" '[ "$OUT" = "rc=0" ]'

echo
echo "Tests: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
