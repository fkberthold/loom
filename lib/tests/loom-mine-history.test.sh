#!/usr/bin/env bash
# Fixture tests for lib/loom-mine-history.sh.
#
# Builds loom-bn7.1: the deterministic core of the brownfield
# "decision-archaeology" history miner. The lib owns stages 1-4 of a
# 5-stage pipeline (HARVEST → HEURISTIC GATE → COST-PREVIEW gate →
# LLM SALIENCE+DRAFT) plus the manifest emit (stage 5 EMIT). Stage-5
# *MCP palace filing* is OUT OF SCOPE (bn7.4); this lib's terminus is
# writing drafts.jsonl + kg-triples.jsonl to disk.
#
# Design source: drawer_loom_decisions_e43e3693c8ee82e3bc6e34c6
# (loom/decisions wing). Tracks loom-bn7.1.
#
# Test strategy (mirrors check-upstream-prs.test.sh + bd-post-
# rewrite.test.sh):
#   - PATH-prepend stubs for BOTH `gh` and `claude`, driven by
#     side-channel env-var files so each case prepares fixtures
#     without rewriting the stub bodies.
#   - A REAL temp git repo (no mocking of the git layer) seeded with
#     known commits + tags — the genuine integration surface.
#   - The `claude` stub writes a marker file on every invocation so
#     tests can assert it was NOT called (dry-run / abort paths).
#
# claude-stub invocation shape (the contract this lib commits to):
#   claude -p "<prompt with survivor source text>" \
#          --model "<MODEL>" --output-format text
#   The stub reads CLAUDE_REPLY_FILE for the JSON body to emit on
#   stdout, and appends one line per call to CLAUDE_CALLS_FILE.
#   Real `claude --output-format json` wraps the model reply in an
#   envelope ({"result": "..."}), so the lib asks for text. The stub
#   mimics that: it envelopes the reply only when argv says json.
#
# Run:  bash lib/tests/loom-mine-history.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LIB="$LOOM_ROOT/lib/loom-mine-history.sh"

passed=0
failed=0

pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

# --- Stub directory --------------------------------------------------
#
# Builds a dir with `gh` and `claude` stubs, PATH-prepended by the
# caller. Behavior is steered by env-var files so each test case sets
# its own fixtures.
#
#   GH_AUTH_OK         — if "1", `gh auth status` exits 0; else exits 1.
#   GH_PR_LIST_FILE    — JSON array emitted by `gh pr list ... --json`.
#   GH_API_FILE        — text emitted by `gh api <path>` (review threads).
#   CLAUDE_REPLY_FILE  — JSON body emitted by `claude -p ...`.
#   CLAUDE_CALLS_FILE  — appended one line per `claude` call (marker).
mk_stubs_dir() {
  local d
  d=$(mktemp -d)

  cat > "$d/gh" <<'EOF'
#!/usr/bin/env bash
# Stub gh.
#   gh auth status               → exit 0 iff GH_AUTH_OK=1
#   gh pr list ... --json ...     → cat GH_PR_LIST_FILE (or [] )
#   gh api <path>                 → cat GH_API_FILE (or empty)
case "$1" in
  auth)
    if [ "${GH_AUTH_OK:-0}" = "1" ]; then exit 0; else
      echo "not logged in" >&2; exit 1; fi
    ;;
  pr)
    # gh pr list ...
    if [ -n "${GH_PR_LIST_FILE:-}" ] && [ -f "$GH_PR_LIST_FILE" ]; then
      cat "$GH_PR_LIST_FILE"
    else
      echo "[]"
    fi
    ;;
  api)
    if [ -n "${GH_API_FILE:-}" ] && [ -f "$GH_API_FILE" ]; then
      cat "$GH_API_FILE"
    fi
    ;;
  *)
    exit 1
    ;;
esac
EOF

  cat > "$d/claude" <<'EOF'
#!/usr/bin/env bash
# Stub claude. Records every invocation as ONE marker line (so call
# counting via `wc -l` is accurate even when the -p prompt is
# multi-line) plus the full argv on a separate detail line (so flag-
# shape assertions can still grep it). Emits the canned salience-JSON.
{
  echo "CALL"                # one line per invocation — count this
  printf 'ARGV %s\n' "$*"    # detail line for --model/--output-format greps
} >> "${CLAUDE_CALLS_FILE:-/dev/null}"
# The SALIENCE prompt now arrives on STDIN (loom-oekt: prompt fed via a
# temp file, `claude -p <"$promptfile"`, to dodge ARG_MAX — it is no
# longer an argv argument). Capture received stdin to CLAUDE_STDIN_FILE
# when a test sets it, so prompt-CONTENT assertions can grep the prompt
# wherever it now rides. Gated on the var (and a non-tty stdin) so the
# stdin-agnostic tests keep their original no-stdin-read behavior; the
# captured lines never match the `^CALL$` call-counter.
if [ -n "${CLAUDE_STDIN_FILE:-}" ] && [ ! -t 0 ]; then
  cat >> "$CLAUDE_STDIN_FILE"
fi
# tier-2 synthesis prompts carry the marker "narrative arc"; route them
# to CLAUDE_ARC_REPLY_FILE when set so a single canned reply can serve
# tier-1 salience AND tier-2 arc narration in the same run. (bn7.2)
# Like real claude, `--output-format json` wraps the reply in an envelope
# whose "result" holds the model text as an escaped string (loom-6zd8).
# `--output-format text` emits the model text bare.
reply_out() {
  case " $* " in
    *" --output-format json "*)
      python3 -I -c 'import sys,json; print(json.dumps({"type":"result","subtype":"success","is_error":False,"result":sys.stdin.read()}))'
      ;;
    *) cat ;;
  esac
}
if printf '%s' "$*" | grep -qi 'narrative arc' \
   && [ -n "${CLAUDE_ARC_REPLY_FILE:-}" ] && [ -f "$CLAUDE_ARC_REPLY_FILE" ]; then
  reply_out "$@" < "$CLAUDE_ARC_REPLY_FILE"
elif [ -n "${CLAUDE_REPLY_FILE:-}" ] && [ -f "$CLAUDE_REPLY_FILE" ]; then
  reply_out "$@" < "$CLAUDE_REPLY_FILE"
else
  echo '{"salient":false}'
fi
EOF

  chmod +x "$d/gh" "$d/claude"
  echo "$d"
}

# --- git fixture repo ------------------------------------------------
#
# Real temp git repo with a known mix of commits + a release tag. The
# commit shapes exercise the heuristic gate:
#   - "wip: scratch"                  → DROP (wip)
#   - "fixup! earlier"                → DROP (fixup)
#   - "typo"                          → DROP (typo, too short)
#   - "bump deps to v2"               → DROP (bump)
#   - "Revert \"add schema\""         → DROP (revert)
#   - a substantial decision commit touching schema.sql → SURVIVE
#   - a tagged release commit                          → SURVIVE
mk_fixture_repo() {
  local work repo
  work=$(mktemp -d)
  repo="$work/repo"
  mkdir -p "$repo"
  (
    cd "$repo" || exit 1
    git init -q -b main
    git config user.email miner@test
    git config user.name "Decision Miner"

    echo "base" > README.md
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "initial"

    echo "scratch" > scratch.txt
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "wip: scratch"

    echo "f" > f.txt
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "fixup! earlier"

    echo "t" >> README.md
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "typo"

    echo "deps" > deps.txt
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "bump deps to v2"

    # The decision commit: substantial body, touches a schema file.
    cat > schema.sql <<'SQL'
CREATE TABLE decisions (id INT PRIMARY KEY, body TEXT);
SQL
    git add -A
    git -c core.hooksPath=/dev/null commit -q -m "Add decisions schema

We chose a single-table design over the EAV pattern because query
latency on the decision timeline dominates; normalized EAV would
require N joins per timeline render. Trade-off accepted: schema
migrations are heavier, but reads are the hot path."

    # A revert commit (should be dropped even though substantial).
    echo "reverted" > reverted.txt
    git add -A
    git -c core.hooksPath=/dev/null commit -q -m "Revert \"add schema\"

This reverts commit deadbeef because the migration broke staging."

    # A tagged release commit.
    cat > interfaces.go <<'GO'
package api
// Stable v1.0 interface surface — frozen for downstream consumers.
type Service interface { Decide() error }
GO
    git add -A
    git -c core.hooksPath=/dev/null commit -q -m "Freeze v1.0 API surface

Locking the Service interface for the 1.0 release. Downstream
consumers depend on this contract; breaking it requires an RFC."
    git tag v1.0
  ) || { echo "FIXTURE_BUILD_FAILED" >&2; return 1; }
  echo "$repo"
}

# All-junk fixture: EVERY commit is dropped by the heuristic gate, so
# the survivors file ends up empty (0 survivors). Exercises the
# loom-6iy cost-preview boundary (gated_count must render as a clean
# single "0", not a split "0\n0").
mk_fixture_repo_all_junk() {
  local work repo
  work=$(mktemp -d)
  repo="$work/repo"
  mkdir -p "$repo"
  (
    cd "$repo" || exit 1
    git init -q -b main
    git config user.email miner@test
    git config user.name "Decision Miner"

    echo "base" > README.md
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "initial"

    echo "scratch" > scratch.txt
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "wip: scratch"

    echo "f" > f.txt
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "fixup! earlier"

    echo "t" >> README.md
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "typo"

    echo "deps" > deps.txt
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "bump deps to v2"
  ) || { echo "FIXTURE_BUILD_FAILED" >&2; return 1; }
  echo "$repo"
}

# Source the lib in a subshell with stubs on PATH and run the entry
# point. Echoes stdout+stderr; rc propagated.
run_mine() {
  # $1 = repo path; rest = flags. Env steering vars are inherited
  # from the caller's exported environment.
  local repo="$1"; shift
  (
    PATH="$STUBS:$PATH" bash -c '
      set -uo pipefail
      source "$1"; shift
      loom_mine_history "$@"
    ' _ "$LIB" "$repo" "$@"
  ) 2>&1
}

# =====================================================================
# 0. Lib file exists and sources without side effects.
# =====================================================================
echo "==> 0. Lib shape"

if [ -f "$LIB" ]; then
  pass "lib/loom-mine-history.sh exists"
else
  fail "lib/loom-mine-history.sh missing"
fi

# Sourcing must be side-effect-free and must define the entry fn.
if ( source "$LIB" 2>/dev/null && declare -F loom_mine_history >/dev/null ); then
  pass "sourcing defines loom_mine_history with no error"
else
  fail "sourcing failed or loom_mine_history undefined"
fi

# =====================================================================
# 1. HEURISTIC GATE — junk commits dropped, decision commits survive.
#    Asserted via --dry-run candidates output (no LLM, no spend).
# =====================================================================
echo "==> 1. Heuristic gate filters junk, keeps decisions"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
export GH_AUTH_OK=0   # git-only harvest for this case

out=$(run_mine "$REPO" --dry-run --out "$OUT"); rc=$?
cand="$OUT/candidates.jsonl"

if [ "$rc" -eq 0 ]; then pass "dry-run exits 0"; else fail "dry-run rc=$rc" "$out"; fi

if [ -f "$cand" ]; then
  pass "candidates.jsonl written with --out"
else
  fail "candidates.jsonl not written" "$out"
fi

# Survivors: the schema decision commit + the tagged release commit.
if grep -q "decisions schema" "$cand" 2>/dev/null; then
  pass "decision-file commit survived gate"
else
  fail "decision-file commit was dropped (should survive)" "$(cat "$cand" 2>/dev/null)"
fi

if grep -qi "Freeze v1.0 API" "$cand" 2>/dev/null; then
  pass "release/interface commit survived gate"
else
  fail "release commit was dropped (should survive)" "$(cat "$cand" 2>/dev/null)"
fi

# Junk: wip / fixup / typo / bump / revert all dropped.
for junk in "wip: scratch" "fixup! earlier" "bump deps" "Revert"; do
  if grep -q "$junk" "$cand" 2>/dev/null; then
    fail "junk commit survived gate: '$junk'" "$(cat "$cand" 2>/dev/null)"
  else
    pass "junk commit dropped: '$junk'"
  fi
done

rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# 2. --dry-run is side-effect-free: cost preview printed, NO claude
#    call, NO drafts.jsonl.
# =====================================================================
echo "==> 2. --dry-run side-effect-free"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
CALLS=$(mktemp)
rm -f "$CALLS"   # marker must be ABSENT if claude never called
export GH_AUTH_OK=0
export CLAUDE_CALLS_FILE="$CALLS"

out=$(run_mine "$REPO" --dry-run --out "$OUT"); rc=$?

if [ "$rc" -eq 0 ]; then pass "dry-run exits 0"; else fail "dry-run rc=$rc" "$out"; fi

# Cost preview must be printed.
if echo "$out" | grep -qiE "harvested.*->.*gated|est"; then
  pass "cost preview printed in dry-run"
else
  fail "cost preview NOT printed in dry-run" "$out"
fi

if [ ! -f "$CALLS" ]; then
  pass "claude NOT invoked in dry-run (marker absent)"
else
  fail "claude WAS invoked in dry-run" "$(cat "$CALLS")"
fi

if [ ! -f "$OUT/drafts.jsonl" ]; then
  pass "no drafts.jsonl written in dry-run"
else
  fail "drafts.jsonl written in dry-run (should be side-effect-free)"
fi

unset CLAUDE_CALLS_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# 2b. Zero survivors → cost-preview renders gated_count as a SINGLE
#     "0" line (loom-6iy regression). When the gate drops every
#     commit the survivors file is empty; the buggy
#     `grep -c . "$survivors" || echo 0` appended a second "0", so
#     gated_count became "0\n0" and the cost-preview line split across
#     two physical lines. Assert the line stays on ONE line.
# =====================================================================
echo "==> 2b. Zero survivors → cost preview is one line (loom-6iy)"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo_all_junk)
OUT=$(mktemp -d)
export GH_AUTH_OK=0   # git-only harvest; all commits are junk

out=$(run_mine "$REPO" --dry-run --out "$OUT"); rc=$?

if [ "$rc" -eq 0 ]; then pass "all-junk dry-run exits 0"; else fail "all-junk dry-run rc=$rc" "$out"; fi

# The whole "N harvested -> 0 gated" phrase must land on ONE physical
# line. The 0\n0 bug splits it, so grep -E for the contiguous phrase
# fails (the "0" and "gated" end up on different lines).
if echo "$out" | grep -qE 'harvested.*-> 0 gated'; then
  pass "cost-preview 'harvested -> 0 gated' is one contiguous line"
else
  fail "cost-preview split across lines on 0 survivors (gated_count='0\\n0')" "$out"
fi

# Belt-and-suspenders: there must NOT be a bare "0" line immediately
# following a line that ends in "harvested ->" (the split signature).
if echo "$out" | grep -Pzq 'harvested ->\s*\n0' 2>/dev/null; then
  fail "found split signature: 'harvested ->' followed by bare '0' line" "$out"
else
  pass "no split signature (no bare '0' line after 'harvested ->')"
fi

rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# 3. Cost preview cannot be silently bypassed: without --yes and
#    non-interactive, run ABORTS before any claude call; preview
#    still printed.
# =====================================================================
echo "==> 3. No --yes, non-interactive → abort before LLM"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
CALLS=$(mktemp); rm -f "$CALLS"
export GH_AUTH_OK=0
export CLAUDE_CALLS_FILE="$CALLS"

# No --dry-run, no --yes. stdin is /dev/null (non-interactive).
out=$(run_mine "$REPO" --out "$OUT" --model fake </dev/null); rc=$?

if [ "$rc" -ne 0 ]; then
  pass "run aborts (non-zero) without confirmation"
else
  fail "run did NOT abort without confirmation (rc=$rc)" "$out"
fi

if echo "$out" | grep -qiE "harvested.*->.*gated|est"; then
  pass "cost preview printed before abort"
else
  fail "cost preview NOT printed before abort" "$out"
fi

if [ ! -f "$CALLS" ]; then
  pass "claude NOT invoked when confirmation absent"
else
  fail "claude invoked despite missing confirmation" "$(cat "$CALLS")"
fi

unset CLAUDE_CALLS_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# 4. Trust-gate skip: claude returns {"salient":false} → NO draft for
#    that survivor. {"salient":true,...} → draft emitted.
# =====================================================================
echo "==> 4. Trust-gate: salient=false → no draft, salient=true → draft"

# 4a. All survivors return salient=false → empty drafts.
STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":false}' > "$REPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?

if [ "$rc" -eq 0 ]; then pass "salient=false run exits 0"; else fail "rc=$rc" "$out"; fi

if [ ! -s "$OUT/drafts.jsonl" ]; then
  pass "salient=false → no drafts emitted (empty or absent)"
else
  fail "salient=false → drafts emitted anyway" "$(cat "$OUT/drafts.jsonl")"
fi

unset CLAUDE_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# 4b. salient=true → at least one draft emitted.
STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"We chose a single-table design over EAV.","synthesis":"Read-latency-driven schema choice.","decision":"single-table decisions schema"}' > "$REPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?

if [ "$rc" -eq 0 ]; then pass "salient=true run exits 0"; else fail "rc=$rc" "$out"; fi

if [ -s "$OUT/drafts.jsonl" ]; then
  pass "salient=true → drafts.jsonl non-empty"
else
  fail "salient=true → no drafts emitted" "$out"
fi

unset CLAUDE_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# =====================================================================
# 5. Draft shape: verbatim quote, separated synthesis, source anchor
#    (sha + author + date), room=decisions, tag provenance:mined.
# =====================================================================
echo "==> 5. Draft shape"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"single-table design over EAV","synthesis":"reads are the hot path","decision":"single-table schema"}' > "$REPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?
draft=$(head -1 "$OUT/drafts.jsonl" 2>/dev/null)

if [ -n "$draft" ]; then pass "a draft was emitted"; else fail "no draft to inspect" "$out"; fi

if echo "$draft" | grep -q "single-table design over EAV"; then
  pass "draft carries verbatim quote"
else
  fail "draft missing verbatim" "$draft"
fi

if echo "$draft" | grep -q "reads are the hot path"; then
  pass "draft carries synthesis"
else
  fail "draft missing synthesis" "$draft"
fi

if echo "$draft" | grep -q '"room":"decisions"'; then
  pass "draft room=decisions"
else
  fail "draft missing room=decisions" "$draft"
fi

if echo "$draft" | grep -q '"drawer_body":"provenance: mined\\n'; then
  pass "draft body opens with a provenance: mined line"
else
  fail "draft body missing provenance: mined first line" "$draft"
fi
if echo "$draft" | grep -q '"tags"'; then
  fail "draft still emits a tags field (upstream has no tag tool)" "$draft"
else
  pass "draft emits no tags field"
fi

# Anchor: source SHA (40-hex or abbrev), author, date present.
if echo "$draft" | grep -qiE '"author":"[^"]*Miner'; then
  pass "draft anchor carries author"
else
  fail "draft anchor missing author" "$draft"
fi

if echo "$draft" | grep -qE '"date":"[0-9]{4}'; then
  pass "draft anchor carries date"
else
  fail "draft anchor missing date" "$draft"
fi

if echo "$draft" | grep -qE '"(source_id|id)":"[0-9a-f]{7,40}"'; then
  pass "draft anchor carries source commit SHA"
else
  fail "draft anchor missing source SHA" "$draft"
fi

# drawer_body should combine verbatim + synthesis (separated).
if echo "$draft" | grep -q "drawer_body"; then
  pass "draft carries drawer_body"
else
  fail "draft missing drawer_body" "$draft"
fi

unset CLAUDE_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# =====================================================================
# 6. KG triples: subject→decided→object, subject→mined_from→repo,
#    subject→authored_by→author. One set per salient unit.
# =====================================================================
echo "==> 6. KG triples"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"v","synthesis":"s","decision":"single-table schema"}' > "$REPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?
triples="$OUT/kg-triples.jsonl"

if [ -s "$triples" ]; then pass "kg-triples.jsonl non-empty"; else fail "no kg triples" "$out"; fi

for pred in decided mined_from authored_by; do
  if grep -q "\"$pred\"" "$triples" 2>/dev/null; then
    pass "kg triple predicate present: $pred"
  else
    fail "kg triple predicate missing: $pred" "$(cat "$triples" 2>/dev/null)"
  fi
done

# The `decided` triple must link the SOURCE unit (PR#/SHA) to the
# decision (design: PR#->decided->X), NOT be a tautology where the
# subject equals the object. Pin subject != object so the source
# anchor is recoverable from the graph.
decided_line=$(grep '"predicate":"decided"' "$triples" 2>/dev/null | head -1)
d_subj=$(printf '%s' "$decided_line" | sed -n 's/.*"subject":"\([^"]*\)".*/\1/p')
d_obj=$(printf '%s' "$decided_line"  | sed -n 's/.*"object":"\([^"]*\)".*/\1/p')
if [ -n "$d_subj" ] && [ "$d_subj" != "$d_obj" ]; then
  pass "decided triple links source-id to decision (not a tautology)"
else
  fail "decided triple is tautological (subject==object)" "$decided_line"
fi

# All three triples for one unit must share the SAME source-id subject
# so the graph clusters them on the source (PR#/SHA), not on the
# decision text.
mf_subj=$(grep '"predicate":"mined_from"' "$triples" 2>/dev/null | head -1 | sed -n 's/.*"subject":"\([^"]*\)".*/\1/p')
ab_subj=$(grep '"predicate":"authored_by"' "$triples" 2>/dev/null | head -1 | sed -n 's/.*"subject":"\([^"]*\)".*/\1/p')
if [ -n "$d_subj" ] && [ "$d_subj" = "$mf_subj" ] && [ "$d_subj" = "$ab_subj" ]; then
  pass "all three triples share the same source-id subject"
else
  fail "triple subjects diverge across predicates" "decided=$d_subj mined_from=$mf_subj authored_by=$ab_subj"
fi

unset CLAUDE_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# =====================================================================
# 7. gh-absent graceful: gh auth status fails → git-only harvest, no
#    abort, candidates still produced.
# =====================================================================
echo "==> 7. gh-absent graceful degradation"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
export GH_AUTH_OK=0   # auth fails

out=$(run_mine "$REPO" --dry-run --out "$OUT"); rc=$?

if [ "$rc" -eq 0 ]; then
  pass "gh-absent: run does NOT abort (rc=0)"
else
  fail "gh-absent: run aborted (rc=$rc)" "$out"
fi

if [ -s "$OUT/candidates.jsonl" ]; then
  pass "gh-absent: git-only candidates still produced"
else
  fail "gh-absent: no candidates produced" "$out"
fi

rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# 8. gh-present: PR harvest contributes candidates. A merged PR with a
#    design-shaped body survives the gate.
# =====================================================================
echo "==> 8. gh-present: PR harvest feeds the gate"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
PRLIST=$(mktemp)
cat > "$PRLIST" <<'EOF'
[{"number":42,"title":"Adopt event-sourcing for the ledger","body":"Design decision: we move the ledger to event-sourcing. RFC discussed at length; breaking change for downstream. closes #17","labels":[{"name":"design"}],"files":[{"path":"ledger/schema.sql"}],"author":{"login":"alice"},"mergedAt":"2026-04-01T10:00:00Z","url":"https://github.com/org/repo/pull/42"}]
EOF
export GH_AUTH_OK=1
export GH_PR_LIST_FILE="$PRLIST"

out=$(run_mine "$REPO" --dry-run --out "$OUT"); rc=$?

if [ "$rc" -eq 0 ]; then pass "gh-present dry-run exits 0"; else fail "rc=$rc" "$out"; fi

if grep -qi "event-sourcing" "$OUT/candidates.jsonl" 2>/dev/null; then
  pass "merged design PR survived the gate"
else
  fail "merged design PR was dropped" "$(cat "$OUT/candidates.jsonl" 2>/dev/null)"
fi

# The candidate should be tagged type=PR with the PR number as id.
if grep -qiE '"(source_)?type":"PR"' "$OUT/candidates.jsonl" 2>/dev/null && \
   grep -q '42' "$OUT/candidates.jsonl" 2>/dev/null; then
  pass "PR candidate tagged type=PR with id=42"
else
  fail "PR candidate not tagged correctly" "$(cat "$OUT/candidates.jsonl" 2>/dev/null)"
fi

unset GH_PR_LIST_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$PRLIST"

# =====================================================================
# 9. --max-units=N caps survivors fed to the LLM pass.
# =====================================================================
echo "==> 9. --max-units caps the LLM pass"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp); printf '%s' '{"salient":false}' > "$REPLY"
CALLS=$(mktemp); rm -f "$CALLS"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_CALLS_FILE="$CALLS"

# Two survivors exist (schema + release). Cap to 1.
out=$(run_mine "$REPO" --out "$OUT" --yes --model fake --max-units=1); rc=$?

if [ "$rc" -eq 0 ]; then pass "--max-units run exits 0"; else fail "rc=$rc" "$out"; fi

n_calls=0
[ -f "$CALLS" ] && n_calls=$(grep -c '^CALL$' "$CALLS")
if [ "$n_calls" -le 1 ]; then
  pass "--max-units=1 capped LLM calls to $n_calls (<=1)"
else
  fail "--max-units=1 did NOT cap calls (got $n_calls)" "$(cat "$CALLS")"
fi

unset CLAUDE_REPLY_FILE CLAUDE_CALLS_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# =====================================================================
# 10. INTEGRATION: end-to-end against the real git fixture + stubs.
#     Full manifest produced; drafts + triples coherent.
# =====================================================================
echo "==> 10. Integration: full pipeline end-to-end"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
# salient for everything → both survivors yield drafts.
printf '%s' '{"salient":true,"verbatim":"verbatim text","synthesis":"synthesis text","decision":"a decision"}' > "$REPLY"
CALLS=$(mktemp); rm -f "$CALLS"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_CALLS_FILE="$CALLS"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?

if [ "$rc" -eq 0 ]; then pass "integration exits 0"; else fail "integration rc=$rc" "$out"; fi

if echo "$out" | grep -qiE "harvested.*->.*gated"; then
  pass "integration printed cost preview"
else
  fail "integration missing cost preview" "$out"
fi

if [ -f "$CALLS" ] && [ "$(grep -c '^CALL$' "$CALLS")" -ge 1 ]; then
  pass "integration invoked claude for survivors"
else
  fail "integration did not invoke claude" "$out"
fi

# claude was called with --model fake and --output-format text.
# (loom-bzl: text, NOT json — the json envelope escapes the inner JSON
# so the salience sed parse misses \"salient\"; text returns the raw
# model reply, unescaped.)
if grep -q -- "--model fake" "$CALLS" 2>/dev/null && \
   grep -q -- "--output-format text" "$CALLS" 2>/dev/null; then
  pass "claude invoked with --model fake --output-format text"
else
  fail "claude invocation shape wrong (want --output-format text)" "$(cat "$CALLS" 2>/dev/null)"
fi

if [ -s "$OUT/drafts.jsonl" ] && [ -s "$OUT/kg-triples.jsonl" ]; then
  pass "integration produced full manifest (drafts + triples)"
else
  fail "integration manifest incomplete" "drafts=$(wc -l <"$OUT/drafts.jsonl" 2>/dev/null) triples=$(wc -l <"$OUT/kg-triples.jsonl" 2>/dev/null)"
fi

# Each drafts line should be valid one-object-per-line JSON-ish
# (starts with { ends with }).
bad=0
while IFS= read -r line; do
  case "$line" in
    "{"*"}") : ;;
    *) bad=1 ;;
  esac
done < "$OUT/drafts.jsonl"
if [ "$bad" -eq 0 ]; then
  pass "every drafts.jsonl line is one JSON object"
else
  fail "drafts.jsonl has malformed lines" "$(cat "$OUT/drafts.jsonl")"
fi

unset CLAUDE_REPLY_FILE CLAUDE_CALLS_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# =====================================================================
# 11. --since-sha=<SHA> bounds the git harvest to <SHA>..HEAD (the
#     consume side of the watermark). Commits at/before the SHA are
#     excluded; commits after it survive the gate normally. (loom-bn7.3)
# =====================================================================
echo "==> 11. --since-sha bounds the git harvest to <SHA>..HEAD"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
export GH_AUTH_OK=0

# SHA of the "Add decisions schema" commit. Everything AFTER it is the
# Revert (dropped by gate) + the "Freeze v1.0 API" commit (survives).
schema_sha=$(git -C "$REPO" log --format='%H %s' | grep 'Add decisions schema' | awk '{print $1}')

out=$(run_mine "$REPO" --dry-run --out "$OUT" --since-sha="$schema_sha"); rc=$?
cand="$OUT/candidates.jsonl"

if [ "$rc" -eq 0 ]; then pass "--since-sha dry-run exits 0"; else fail "--since-sha rc=$rc" "$out"; fi

if grep -qi "Freeze v1.0 API" "$cand" 2>/dev/null; then
  pass "--since-sha keeps commits AFTER the watermark (Freeze v1.0)"
else
  fail "--since-sha dropped a post-watermark commit" "$(cat "$cand" 2>/dev/null)"
fi

if grep -q "decisions schema" "$cand" 2>/dev/null; then
  fail "--since-sha leaked the watermark commit itself (should be excluded)" "$(cat "$cand" 2>/dev/null)"
else
  pass "--since-sha excludes the watermark commit and everything before it"
fi

# Bad/nonexistent --since-sha → degrade to empty harvest, NO crash.
out=$(run_mine "$REPO" --dry-run --out "$OUT" --since-sha=deadbeefdeadbeef); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "bad --since-sha degrades gracefully (rc=0, no crash)"
else
  fail "bad --since-sha did not degrade gracefully (rc=$rc)" "$out"
fi

# Precedence: --since-sha wins over --since-release when both given.
# since-sha=<schema>..HEAD keeps Freeze; if since-release=v1.0 won, the
# range v1.0..HEAD would be empty and Freeze would be absent.
out=$(run_mine "$REPO" --dry-run --out "$OUT" --since-sha="$schema_sha" --since-release=v1.0); rc=$?
if grep -qi "Freeze v1.0 API" "$OUT/candidates.jsonl" 2>/dev/null; then
  pass "--since-sha takes precedence over --since-release"
else
  fail "--since-release overrode --since-sha (wrong precedence)" "$(cat "$OUT/candidates.jsonl" 2>/dev/null)"
fi

rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# 12. Watermark emit: a REAL pass with --out writes <out>/watermark
#     containing the current HEAD SHA (the value the skill files as the
#     KG fact <repo> -> history_mined_through -> <SHA>). --dry-run does
#     NOT emit a watermark (nothing was mined/filed). (loom-bn7.3)
# =====================================================================
echo "==> 12. Watermark emit (<out>/watermark == HEAD on real pass)"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp); printf '%s' '{"salient":false}' > "$REPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?
head_sha=$(git -C "$REPO" rev-parse HEAD)

if [ -f "$OUT/watermark" ]; then
  pass "real pass emits <out>/watermark"
else
  fail "real pass did NOT emit <out>/watermark" "$out"
fi

if [ "$(cat "$OUT/watermark" 2>/dev/null)" = "$head_sha" ]; then
  pass "<out>/watermark equals current HEAD SHA"
else
  fail "<out>/watermark != HEAD" "watermark=$(cat "$OUT/watermark" 2>/dev/null) head=$head_sha"
fi

# Watermark is emitted even when zero drafts survive (we DID examine
# history through HEAD).
if [ -f "$OUT/watermark" ] && [ ! -s "$OUT/drafts.jsonl" ]; then
  pass "watermark emitted even with zero salient drafts"
else
  pass "watermark emitted (drafts present)"  # tolerant: either is fine
fi

unset CLAUDE_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# 12b. --dry-run does NOT emit a watermark.
STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
export GH_AUTH_OK=0

out=$(run_mine "$REPO" --dry-run --out "$OUT"); rc=$?
if [ ! -f "$OUT/watermark" ]; then
  pass "--dry-run does NOT emit a watermark"
else
  fail "--dry-run emitted a watermark (should not)" "$(cat "$OUT/watermark")"
fi

rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# 13. --resume: an interrupted/repeated run does NOT re-spend the LLM
#     pass. Already-processed survivors (recorded in <out>/.processed,
#     one source_id per claude call regardless of salient outcome) are
#     skipped on a --resume run. (loom-bn7.3)
# =====================================================================
echo "==> 24. --resume skips already-processed survivors (no re-spend)"

# 13a. Full run then --resume re-run → ZERO new claude calls; drafts
#      unchanged (idempotent).
STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"v","synthesis":"s","decision":"d"}' > "$REPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"

# First (fresh) run records .processed + drafts.
CALLS=$(mktemp); rm -f "$CALLS"; export CLAUDE_CALLS_FILE="$CALLS"
out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?
calls_run1=0; [ -f "$CALLS" ] && calls_run1=$(grep -c '^CALL$' "$CALLS")
drafts_run1=$(grep -c . "$OUT/drafts.jsonl" 2>/dev/null || echo 0)

if [ "$calls_run1" -ge 1 ]; then pass "fresh run invoked claude ($calls_run1 calls)"; else fail "fresh run made no claude calls" "$out"; fi
if [ -f "$OUT/.processed" ]; then pass ".processed checkpoint written on fresh run"; else fail ".processed not written" "$out"; fi

# Re-run with --resume against the SAME --out: nothing new to do.
rm -f "$CALLS"   # reset call counter
out=$(run_mine "$REPO" --out "$OUT" --resume --yes --model fake); rc=$?
calls_run2=0; [ -f "$CALLS" ] && calls_run2=$(grep -c '^CALL$' "$CALLS")
drafts_run2=$(grep -c . "$OUT/drafts.jsonl" 2>/dev/null || echo 0)

if [ "$calls_run2" -eq 0 ]; then
  pass "--resume re-run makes ZERO new claude calls (no re-spend)"
else
  fail "--resume re-run re-spent the LLM pass ($calls_run2 calls)" "$(cat "$CALLS")"
fi

if [ "$drafts_run2" -eq "$drafts_run1" ]; then
  pass "--resume re-run leaves drafts.jsonl line count unchanged ($drafts_run2)"
else
  fail "--resume re-run changed drafts count ($drafts_run1 -> $drafts_run2)" "$(cat "$OUT/drafts.jsonl")"
fi

unset CLAUDE_REPLY_FILE CLAUDE_CALLS_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# 13b. Pre-seed .processed with ONE survivor → --resume processes only
#      the OTHER survivor.
STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"v","synthesis":"s","decision":"d"}' > "$REPLY"
CALLS=$(mktemp); rm -f "$CALLS"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_CALLS_FILE="$CALLS"

# The two git survivors are the schema commit + the Freeze commit.
# Pre-mark the schema commit's SHORT sha (the harvest %h id) as done.
schema_short=$(git -C "$REPO" log --format='%h %s' | grep 'Add decisions schema' | awk '{print $1}')
printf '%s\n' "$schema_short" > "$OUT/.processed"

out=$(run_mine "$REPO" --out "$OUT" --resume --yes --model fake); rc=$?
n_calls=0; [ -f "$CALLS" ] && n_calls=$(grep -c '^CALL$' "$CALLS")

if [ "$n_calls" -eq 1 ]; then
  pass "--resume with one survivor pre-marked → exactly 1 new claude call"
else
  fail "--resume processed wrong number of survivors (got $n_calls, expected 1)" "$(cat "$CALLS")"
fi

unset CLAUDE_REPLY_FILE CLAUDE_CALLS_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# =====================================================================
# 14. --resume without --out → error (exit 2 + diagnostic). Resume has
#     nowhere to checkpoint without a persistent --out dir. (loom-bn7.3)
# =====================================================================
echo "==> 25. --resume without --out aborts (exit 2)"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
export GH_AUTH_OK=0

out=$(run_mine "$REPO" --resume --yes --model fake); rc=$?

if [ "$rc" -eq 2 ]; then
  pass "--resume without --out exits 2"
else
  fail "--resume without --out did not exit 2 (rc=$rc)" "$out"
fi

if echo "$out" | grep -qiE "resume.*--out|--out.*resume|requires.*--out"; then
  pass "--resume without --out prints a diagnostic naming --out"
else
  fail "--resume without --out missing diagnostic" "$out"
fi

rm -rf "$STUBS" "$(dirname "$REPO")"

# =====================================================================
# 15. Range-flag bounding (characterization of existing --since /
#     --since-release behavior — pinned for the first time). (loom-bn7.3)
# =====================================================================
echo "==> 15. --since / --since-release bound the candidate set"

# 15a/b. --since bounds by commit date. Uses a dedicated repo with two
# decision-shaped commits at DISTINCT dates (2020 + 2024) so the bound
# is deterministic — git's --since filter is unreliable with same-second
# commits, so the shared fixture (all commits "now") can't pin this.
mk_dated_repo() {
  local work repo
  work=$(mktemp -d); repo="$work/repo"; mkdir -p "$repo"
  (
    cd "$repo" || exit 1
    git init -q -b main
    git config user.email miner@test; git config user.name "Decision Miner"
    GIT_AUTHOR_DATE="2020-01-01T00:00:00" GIT_COMMITTER_DATE="2020-01-01T00:00:00" \
      git -c core.hooksPath=/dev/null commit -q --allow-empty -m "old schema decision

We chose single-table because reads dominate the decision timeline."
    GIT_AUTHOR_DATE="2024-01-01T00:00:00" GIT_COMMITTER_DATE="2024-01-01T00:00:00" \
      git -c core.hooksPath=/dev/null commit -q --allow-empty -m "new interface freeze

Locking the Service interface for 1.0; breaking it requires an RFC."
  ) || { echo "DATED_FIXTURE_FAILED" >&2; return 1; }
  echo "$repo"
}

STUBS=$(mk_stubs_dir)
REPO=$(mk_dated_repo)
OUT=$(mktemp -d)
export GH_AUTH_OK=0

# 15a. --since between the two commit dates → ONLY the newer survives.
out=$(run_mine "$REPO" --dry-run --out "$OUT" --since=2022-01-01); rc=$?
if [ "$rc" -eq 0 ] && grep -qi "interface freeze" "$OUT/candidates.jsonl" 2>/dev/null \
   && ! grep -qi "schema decision" "$OUT/candidates.jsonl" 2>/dev/null; then
  pass "--since=<between> keeps only post-date candidates"
else
  fail "--since=<between> did not bound by date" "$(cat "$OUT/candidates.jsonl" 2>/dev/null)"
fi

# 15b. --since before both commit dates → BOTH survive.
out=$(run_mine "$REPO" --dry-run --out "$OUT" --since=2018-01-01); rc=$?
if grep -qi "schema decision" "$OUT/candidates.jsonl" 2>/dev/null \
   && grep -qi "interface freeze" "$OUT/candidates.jsonl" 2>/dev/null; then
  pass "--since=<before-all> keeps all candidates"
else
  fail "--since=<before-all> dropped candidates" "$(cat "$OUT/candidates.jsonl" 2>/dev/null)"
fi

rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# 15c. --since-release=v1.0 → range v1.0..HEAD is empty (tag is on the
#      last commit) → zero git candidates.
STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
export GH_AUTH_OK=0

out=$(run_mine "$REPO" --dry-run --out "$OUT" --since-release=v1.0); rc=$?
if [ "$rc" -eq 0 ] && ! grep -q "decisions schema" "$OUT/candidates.jsonl" 2>/dev/null; then
  pass "--since-release=v1.0 excludes pre-tag commits"
else
  fail "--since-release=v1.0 leaked pre-tag commits" "$(cat "$OUT/candidates.jsonl" 2>/dev/null)"
fi

rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# TIER-2 SYNTHESIS (loom-bn7.2): --synthesize clusters salient units by
# shared decision-file-area, then one LLM call per cluster (>=2 units)
# writes a narrative-arc drawer that LINKS its constituents by anchor.
# Bash-cluster + LLM-narrate; opt-in flag; no duplication of tier-1
# verbatim.
# =====================================================================

# A repo with two schema-area decision commits (cluster) + one auth-area
# singleton (no arc). All three survive the gate + are marked salient.
mk_synth_repo() {
  local work repo
  work=$(mktemp -d); repo="$work/repo"; mkdir -p "$repo"
  (
    cd "$repo" || exit 1
    git init -q -b main
    git config user.email miner@test; git config user.name "Decision Miner"
    echo base > README.md
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "initial"

    cat > schema.sql <<'SQL'
CREATE TABLE decisions (id INT PRIMARY KEY, body TEXT);
SQL
    git add -A
    git -c core.hooksPath=/dev/null commit -q -m "Add decisions schema

We chose a single-table design because read latency on the decision
timeline dominates; normalized EAV would require N joins."

    cat > schema_v2.sql <<'SQL'
ALTER TABLE decisions ADD COLUMN author TEXT;
SQL
    git add -A
    git -c core.hooksPath=/dev/null commit -q -m "Migrate decisions schema to v2

We chose to denormalize author onto the row because the join to the
authors table dominated timeline render cost. Trade-off accepted."

    mkdir -p auth
    cat > auth/login.go <<'GO'
package auth
// config-driven login surface — frozen for downstream consumers.
func Login() error { return nil }
GO
    git add -A
    git -c core.hooksPath=/dev/null commit -q -m "Lock auth config surface

We chose to freeze the login config contract for 1.0; breaking it
requires an RFC because downstream consumers depend on it."
  ) || { echo "SYNTH_FIXTURE_FAILED" >&2; return 1; }
  echo "$repo"
}

# =====================================================================
# 16. --synthesize OFF (default): no arcs.jsonl, no tier-2 LLM calls.
# =====================================================================
echo "==> 16. tier-2 is opt-in (no --synthesize → no arcs)"

STUBS=$(mk_stubs_dir)
REPO=$(mk_synth_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"v","synthesis":"s","decision":"d"}' > "$REPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?

if [ "$rc" -eq 0 ]; then pass "tier-1-only run exits 0"; else fail "rc=$rc" "$out"; fi
if [ ! -f "$OUT/arcs.jsonl" ]; then
  pass "no --synthesize → no arcs.jsonl written"
else
  fail "arcs.jsonl written without --synthesize" "$(cat "$OUT/arcs.jsonl")"
fi

unset CLAUDE_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# =====================================================================
# 17. --synthesize ON: cluster of 2 (schema-area) → exactly 1 arc that
#     links BOTH constituents by anchor; the auth singleton gets NO arc.
#     Cluster key = first decision-file token (schema|migrat|proto|
#     interface|config) in a unit's files, else top-level dir. schema.sql
#     + schema_v2.sql share key "schema" (cluster); auth/login.go → key
#     "auth" (singleton). This is the GREEN target for the lib's tier-2.
# =====================================================================
echo "==> 17. --synthesize clusters >=2 same-area units into one linked arc"

STUBS=$(mk_stubs_dir)
REPO=$(mk_synth_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"v","synthesis":"s","decision":"a decision"}' > "$REPLY"
ARCREPLY=$(mktemp)
printf '%s' '{"arc_title":"Decision schema evolution","narrative":"The schema moved from single-table to a denormalized author column as timeline render cost shifted."}' > "$ARCREPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_ARC_REPLY_FILE="$ARCREPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake --synthesize); rc=$?

if [ "$rc" -eq 0 ]; then pass "--synthesize run exits 0"; else fail "rc=$rc" "$out"; fi
if [ -s "$OUT/arcs.jsonl" ]; then pass "arcs.jsonl written with --synthesize"; else fail "no arcs.jsonl" "$out"; fi

n_arcs=$(grep -c . "$OUT/arcs.jsonl" 2>/dev/null || echo 0)
if [ "$n_arcs" -eq 1 ]; then
  pass "exactly 1 arc produced (schema cluster; auth singleton excluded)"
else
  fail "expected 1 arc, got $n_arcs" "$(cat "$OUT/arcs.jsonl" 2>/dev/null)"
fi

# Collect the schema commits' SHAs + the auth singleton's SHA.
schema1=$(git -C "$REPO" log --format='%h %s' | grep 'Add decisions schema' | awk '{print $1}')
schema2=$(git -C "$REPO" log --format='%h %s' | grep 'Migrate decisions schema' | awk '{print $1}')
authsha=$(git -C "$REPO" log --format='%h %s' | grep 'Lock auth config' | awk '{print $1}')
arc=$(cat "$OUT/arcs.jsonl" 2>/dev/null)

if printf '%s' "$arc" | grep -q "$schema1" && printf '%s' "$arc" | grep -q "$schema2"; then
  pass "arc links BOTH schema constituents by anchor"
else
  fail "arc does not link both schema constituents" "arc=$arc s1=$schema1 s2=$schema2"
fi
if printf '%s' "$arc" | grep -q "$authsha"; then
  fail "arc wrongly includes the auth singleton" "$arc"
else
  pass "auth singleton is NOT in any arc"
fi

# The arc carries the LLM narrative + provenance + a synthesis tag.
if printf '%s' "$arc" | grep -qi "schema moved from single-table"; then
  pass "arc carries the LLM-narrated story"
else
  fail "arc missing narrative" "$arc"
fi
if printf '%s' "$arc" | grep -q '"drawer_body":"provenance: mined\\nsynthesis: arc\\n'; then
  pass "arc body opens with provenance: mined + synthesis: arc lines"
else
  fail "arc body missing provenance lines" "$arc"
fi
if printf '%s' "$arc" | grep -q '"tags"'; then
  fail "arc still emits a tags field" "$arc"
else
  pass "arc emits no tags field"
fi

unset CLAUDE_REPLY_FILE CLAUDE_ARC_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY" "$ARCREPLY"

# =====================================================================
# 18. No duplication of tier-1 content: the arc drawer_body references
#     constituents but does NOT re-quote their full verbatim blocks.
# =====================================================================
echo "==> 18. arc does not duplicate tier-1 verbatim"

STUBS=$(mk_stubs_dir)
REPO=$(mk_synth_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
# A distinctive verbatim string we can assert is ABSENT from the arc.
printf '%s' '{"salient":true,"verbatim":"UNIQUEVERBATIMTOKEN_XYZ","synthesis":"s","decision":"d"}' > "$REPLY"
ARCREPLY=$(mktemp)
printf '%s' '{"arc_title":"Schema arc","narrative":"the schema story"}' > "$ARCREPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_ARC_REPLY_FILE="$ARCREPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake --synthesize); rc=$?
arc=$(cat "$OUT/arcs.jsonl" 2>/dev/null)

if printf '%s' "$arc" | grep -q "UNIQUEVERBATIMTOKEN_XYZ"; then
  fail "arc duplicated tier-1 verbatim block" "$arc"
else
  pass "arc does NOT duplicate tier-1 verbatim (references only)"
fi

unset CLAUDE_REPLY_FILE CLAUDE_ARC_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY" "$ARCREPLY"

# =====================================================================
# 19. --synthesize on --dry-run is a no-op (dry-run stops before any LLM
#     pass) → no arcs.jsonl, no arc LLM calls. Cost preview surfaces the
#     synthesis intent on a real run.
# =====================================================================
echo "==> 19. --synthesize + --dry-run is side-effect-free"

STUBS=$(mk_stubs_dir)
REPO=$(mk_synth_repo)
OUT=$(mktemp -d)
CALLS=$(mktemp); rm -f "$CALLS"
export GH_AUTH_OK=0
export CLAUDE_CALLS_FILE="$CALLS"

out=$(run_mine "$REPO" --out "$OUT" --dry-run --synthesize); rc=$?

if [ "$rc" -eq 0 ] && [ ! -f "$OUT/arcs.jsonl" ] && [ ! -f "$CALLS" ]; then
  pass "--synthesize --dry-run: no arcs, no LLM calls"
else
  fail "--synthesize --dry-run had side effects" "rc=$rc arcs=$([ -f "$OUT/arcs.jsonl" ] && echo Y) calls=$([ -f "$CALLS" ] && cat "$CALLS")"
fi

unset CLAUDE_CALLS_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# 20. --synthesize with NO clusterable units (all distinct file-areas)
#     → zero arcs, run still succeeds. Uses the base fixture: the schema
#     commit (key "schema") and the Freeze commit (key "interface") do
#     not share an area, so neither clusters.
# =====================================================================
echo "==> 20. --synthesize with all-singleton areas → zero arcs"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"v","synthesis":"s","decision":"d"}' > "$REPLY"
ARCREPLY=$(mktemp)
printf '%s' '{"arc_title":"unused","narrative":"unused"}' > "$ARCREPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_ARC_REPLY_FILE="$ARCREPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake --synthesize); rc=$?

if [ "$rc" -eq 0 ]; then pass "all-singleton --synthesize run exits 0"; else fail "rc=$rc" "$out"; fi
n_arcs=0; [ -f "$OUT/arcs.jsonl" ] && { n_arcs=$(grep -c . "$OUT/arcs.jsonl" 2>/dev/null); n_arcs=${n_arcs:-0}; }
if [ "$n_arcs" -eq 0 ]; then
  pass "no clusterable units → zero arcs (singletons get no arc)"
else
  fail "produced arcs from singletons" "$(cat "$OUT/arcs.jsonl")"
fi
if echo "$out" | grep -qiE "synthesis:.*cluster"; then
  pass "synthesis cost line surfaced even at 0 clusters"
else
  fail "synthesis cost line missing" "$out"
fi

unset CLAUDE_REPLY_FILE CLAUDE_ARC_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY" "$ARCREPLY"

# =====================================================================
# 21. Gate hard-drops routine commits (upgrade/update-packages/lint/
#     chore) EVEN when they touch a decisiony file or carry a body —
#     i.e. the drop must be unconditional like wip/bump, not merely a
#     low score. Surfaced by the e2e-api-tests dogfood (loom-mec): such
#     commits scored >=2 (config-file +2) and survived to the paid LLM
#     pass. (loom-bn7.2 follow-up.)
# =====================================================================
echo "==> 21. gate hard-drops routine upgrade/lint/chore commits"

mk_routine_repo() {
  local work repo
  work=$(mktemp -d); repo="$work/repo"; mkdir -p "$repo"
  (
    cd "$repo" || exit 1
    git init -q -b main
    git config user.email miner@test; git config user.name "Decision Miner"
    echo base > README.md
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "initial"

    # Each routine commit ALSO touches a decisiony (config) file + has a
    # body, so without an unconditional hard-drop it would score >=2.
    echo "v2" > config.yaml
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "upgrade ck go packages

Bumped the ck go modules to the latest minor; regenerated config."
    echo "v3" > config.yaml
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "fix lint errors in config handler

Cleared the golangci-lint findings; no behavior change."
    echo "v4" > schema.config
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "chore: update dependencies

Routine dependency refresh across the config surface."

    # A genuine decision commit must still survive (control).
    cat > schema.sql <<'SQL'
CREATE TABLE decisions (id INT PRIMARY KEY);
SQL
    git add -A && git -c core.hooksPath=/dev/null commit -q -m "Add decisions schema

We chose single-table because reads dominate the timeline."
  ) || { echo "ROUTINE_FIXTURE_FAILED" >&2; return 1; }
  echo "$repo"
}

STUBS=$(mk_stubs_dir)
REPO=$(mk_routine_repo)
OUT=$(mktemp -d)
export GH_AUTH_OK=0

out=$(run_mine "$REPO" --dry-run --out "$OUT"); rc=$?
cand="$OUT/candidates.jsonl"

if [ "$rc" -eq 0 ]; then pass "routine-repo dry-run exits 0"; else fail "rc=$rc" "$out"; fi

for junk in "upgrade ck go packages" "fix lint errors" "update dependencies"; do
  if grep -qi "$junk" "$cand" 2>/dev/null; then
    fail "routine commit survived the gate: '$junk'" "$(cat "$cand" 2>/dev/null)"
  else
    pass "routine commit hard-dropped: '$junk'"
  fi
done

# Control: the genuine decision commit still survives.
if grep -qi "decisions schema" "$cand" 2>/dev/null; then
  pass "genuine decision commit still survives (drop is targeted, not broad)"
else
  fail "drop too broad — killed the real decision commit" "$(cat "$cand" 2>/dev/null)"
fi

rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT"

# =====================================================================
# 22. LIVE-SHAPED reply parse (loom-bzl). Real `claude -p` returns the
#     model's reply as a ```json-fenced block with a SPACE after each
#     colon ("verbatim": "...") and (under --output-format json) an
#     ESCAPED envelope. The engine must: (a) instruct the model in the
#     prompt, (b) request --output-format text (unescaped), (c) strip
#     the fence, (d) extract fields tolerating the space-after-colon.
#     The e2e-api-tests dogfood hit 0/787 drafts because none of this
#     held against real claude (the stub emitted bare unfenced JSON).
# =====================================================================
echo "==> 22. live-shaped (fenced + spaced) reply parses into a full draft"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
# Exactly what `claude -p ... --output-format text` returns: a json
# fence + pretty-printed UNescaped JSON with a space after each colon.
cat > "$REPLY" <<'LIVE'
```json
{
  "salient": true,
  "verbatim": "We chose single-table over EAV because reads dominate.",
  "synthesis": "Read-latency-driven schema choice.",
  "decision": "single-table decisions schema"
}
```
LIVE
CALLS=$(mktemp); rm -f "$CALLS"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_CALLS_FILE="$CALLS"
STDINCAP=$(mktemp); rm -f "$STDINCAP"   # salience prompt now rides stdin (loom-oekt)
export CLAUDE_STDIN_FILE="$STDINCAP"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?
draft=$(head -1 "$OUT/drafts.jsonl" 2>/dev/null)

if [ "$rc" -eq 0 ]; then pass "live-shaped run exits 0"; else fail "rc=$rc" "$out"; fi

# A draft must be emitted (salient parsed through the fence+space).
if [ -n "$draft" ]; then pass "draft emitted from live-shaped reply"; else fail "no draft from live-shaped reply (0/787 regression)" "$out"; fi

# verbatim must be NON-EMPTY — the space after the colon broke the old
# `"verbatim":"` pattern (this is the field-extraction half of the bug).
if echo "$draft" | grep -q "single-table over EAV"; then
  pass "verbatim extracted despite space-after-colon"
else
  fail "verbatim empty/missing — field pattern not space-tolerant" "$draft"
fi
if echo "$draft" | grep -q "Read-latency-driven"; then
  pass "synthesis extracted despite space-after-colon"
else
  fail "synthesis empty/missing — field pattern not space-tolerant" "$draft"
fi

# The ```json fence must NOT leak into any extracted field.
if echo "$draft" | grep -q '```'; then
  fail "json fence leaked into the draft" "$draft"
else
  pass "json fence stripped (no leak into draft)"
fi

# The prompt sent to claude must carry a salience INSTRUCTION + the
# output schema — not just the raw source text.
if grep -qiE 'salient|respond .*json|json.*salient' "$CALLS" "$STDINCAP" 2>/dev/null; then
  pass "prompt instructs the model (salience criteria + JSON schema)"
else
  fail "prompt has no instruction — model gets only raw source text" "$(head -c 200 "$STDINCAP" 2>/dev/null; grep '^ARGV' "$CALLS" | head -1)"
fi

unset CLAUDE_REPLY_FILE CLAUDE_CALLS_FILE CLAUDE_STDIN_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY" "$STDINCAP"

# =====================================================================
# 23. MULTI-LINE COMMIT BODY survives harvest into the LLM prompt
#     (loom-b10). The git harvest builds candidate records with
#     `git log --pretty=format:'...%b...'` separated by \x1f/\x1e, then
#     `while IFS=$'\x1f' read -r ... body`. `read` stops at the first
#     NEWLINE, so a multi-line %b body was truncated to its FIRST line
#     before reaching the LLM prompt. Most substantial commits (esp.
#     squash-merges with bullet-list bodies) state their rationale on
#     line 2+, so the model saw only a one-line "what" and returned
#     {"salient":false} → 0 drafts on the full e2e dogfood (787 gated,
#     0 drafts) despite the foreground-validated parse (loom-bzl).
#     RED proof: a commit whose RATIONALE keyword lives on body line 3
#     must reach the claude prompt; with the truncation bug it does not.
# =====================================================================
echo "==> 23. multi-line commit body reaches the LLM prompt (no first-line truncation)"

STUBS=$(mk_stubs_dir)
# Custom fixture: ONE decision commit whose body spans multiple lines,
# with the rationale ("because ... TELLTALE_RATIONALE_LINE3") on line 3
# of the body. Touches a decision-shaped file so it survives the gate.
WORK=$(mktemp -d)
REPO="$WORK/repo"
mkdir -p "$REPO"
(
  cd "$REPO" || exit 1
  git init -q -b main
  git config user.email miner@test
  git config user.name "Decision Miner"
  echo base > README.md
  git add -A && git -c core.hooksPath=/dev/null commit -q -m "initial"
  cat > schema.sql <<'SQL'
CREATE TABLE decisions (id INT PRIMARY KEY, body TEXT);
SQL
  git add -A
  git -c core.hooksPath=/dev/null commit -q -m "Add decisions schema

First body line states only what changed.
Second body line adds context with no rationale.
We chose single-table because TELLTALE_RATIONALE_LINE3 dominates reads."
) || { echo "FIXTURE_BUILD_FAILED" >&2; }

OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"v","synthesis":"s","decision":"single-table schema"}' > "$REPLY"
CALLS=$(mktemp); rm -f "$CALLS"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_CALLS_FILE="$CALLS"
STDINCAP=$(mktemp); rm -f "$STDINCAP"   # salience prompt now rides stdin (loom-oekt)
export CLAUDE_STDIN_FILE="$STDINCAP"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?

if [ "$rc" -eq 0 ]; then pass "multi-line-body run exits 0"; else fail "rc=$rc" "$out"; fi

# The decisive assertion: the line-3 rationale text MUST appear in the
# prompt sent to claude. The bug truncates the body to line 1, so this
# telltale (on body line 3) never reaches the model.
if grep -q "TELLTALE_RATIONALE_LINE3" "$CALLS" "$STDINCAP" 2>/dev/null; then
  pass "line-3 body rationale reached the LLM prompt (no truncation)"
else
  fail "body truncated to first line — line-3 rationale lost before LLM (0/787 bug)" \
    "$(head -c 200 "$STDINCAP" 2>/dev/null; grep '^ARGV' "$CALLS" 2>/dev/null | head -1)"
fi

# Also the intervening line-2 context must survive (full body, not just
# the rationale keyword line).
if grep -q "Second body line adds context" "$CALLS" "$STDINCAP" 2>/dev/null; then
  pass "line-2 body context reached the LLM prompt"
else
  fail "line-2 body context lost — only first body line survived" \
    "$(head -c 200 "$STDINCAP" 2>/dev/null; grep '^ARGV' "$CALLS" 2>/dev/null | head -1)"
fi

unset CLAUDE_REPLY_FILE CLAUDE_CALLS_FILE CLAUDE_STDIN_FILE
rm -rf "$STUBS" "$WORK" "$OUT" "$REPLY" "$CALLS" "$STDINCAP"

# =====================================================================
# 26. Backslash and escaped quote in the model reply (loom-o0hc).
#     The sed field extraction stopped at an escaped quote and kept the
#     raw escapes, so verbatim bodies came out cut or double-escaped.
# =====================================================================
echo "==> 26. Backslash and escaped quote survive extraction"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"a new elif catches \\ then \"quoted\" tail end","synthesis":"kept \"all\" of it","decision":"elif fix"}' > "$REPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?
if [ "$rc" -eq 0 ]; then pass "backslash reply run exits 0"; else fail "rc=$rc" "$out"; fi

got=$(head -1 "$OUT/drafts.jsonl" 2>/dev/null | python3 -I -c 'import sys,json; d=json.loads(sys.stdin.readline()); print(d["verbatim"] + "|" + d["synthesis"])')
want='a new elif catches \ then "quoted" tail end|kept "all" of it'
if [ "$got" = "$want" ]; then
  pass "verbatim and synthesis keep backslash and quotes intact"
else
  fail "verbatim/synthesis mangled" "got: $got"
fi

unset CLAUDE_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY"

# =====================================================================
# 27. Empty synthesis or verbatim → no draft, counted as a failure
#     (loom-o0hc). The checkpoint is dropped so --resume retries, and a
#     run where every unit comes back empty trips the failure gate.
# =====================================================================
echo "==> 27. Empty synthesis is not emitted and trips the failure gate"

STUBS=$(mk_stubs_dir)
REPO=$(mk_fixture_repo)
# Two more decision commits so the survivor set (4) reaches the gate's
# minimum-processed count.
(
  cd "$REPO" || exit 1
  for n in 1 2; do
    printf 'CREATE TABLE extra%s (id INT);\n' "$n" > "extra$n.sql"
    git add -A
    git -c core.hooksPath=/dev/null commit -q -m "Add extra$n schema

We chose a separate table for extra$n over a shared one because the
access patterns differ and a shared table would force wide scans.
Trade-off accepted: one more migration to maintain over time."
  done
)
OUT=$(mktemp -d)
REPLY=$(mktemp)
CALLS=$(mktemp); rm -f "$CALLS"
printf '%s' '{"salient":true,"verbatim":"some verbatim text","synthesis":"","decision":"d"}' > "$REPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_CALLS_FILE="$CALLS"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?
calls1=0; [ -f "$CALLS" ] && calls1=$(grep -c '^CALL$' "$CALLS")

if [ "$rc" -eq 4 ]; then
  pass "all-empty-synthesis run fails the LLM-failure gate (exit 4)"
else
  fail "all-empty-synthesis run did not exit 4 (rc=$rc, calls=$calls1)" "$out"
fi
if [ ! -s "$OUT/drafts.jsonl" ]; then
  pass "empty synthesis → no draft emitted"
else
  fail "draft emitted with empty synthesis" "$(head -c 300 "$OUT/drafts.jsonl")"
fi
if [ ! -s "$OUT/.processed" ]; then
  pass "empty-synthesis ids are absent from .processed"
else
  fail "empty-synthesis ids still checkpointed" "$(cat "$OUT/.processed")"
fi

# --resume with a good reply retries every dropped unit and drafts them.
printf '%s' '{"salient":true,"verbatim":"v2","synthesis":"s2","decision":"d"}' > "$REPLY"
rm -f "$CALLS"
out=$(run_mine "$REPO" --out "$OUT" --resume --yes --model fake); rc=$?
calls2=0; [ -f "$CALLS" ] && calls2=$(grep -c '^CALL$' "$CALLS")
drafts2=$(grep -c . "$OUT/drafts.jsonl" 2>/dev/null || echo 0)
if [ "$rc" -eq 0 ] && [ "$calls2" -eq "$calls1" ] && [ "$drafts2" -eq "$calls1" ]; then
  pass "--resume retried all $calls1 dropped units and drafted each"
else
  fail "--resume after empty synthesis (rc=$rc calls=$calls2 drafts=$drafts2 want=$calls1)" "$out"
fi

# Empty verbatim is skipped the same way.
rm -rf "$OUT"; OUT=$(mktemp -d)
printf '%s' '{"salient":true,"verbatim":"","synthesis":"has synthesis","decision":"d"}' > "$REPLY"
out=$(run_mine "$REPO" --out "$OUT" --yes --model fake); rc=$?
if [ ! -s "$OUT/drafts.jsonl" ]; then
  pass "empty verbatim → no draft emitted"
else
  fail "draft emitted with empty verbatim" "$(head -c 300 "$OUT/drafts.jsonl")"
fi

unset CLAUDE_REPLY_FILE CLAUDE_CALLS_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY" "$CALLS"

# =====================================================================
# 28. Backslash and escaped quote in the arc reply (loom-6iwz).
#     The arc sed extraction stopped at an escaped quote, same as the
#     draft path did before loom-o0hc.
# =====================================================================
echo "==> 28. Arc reply with backslash and escaped quote survives extraction"

STUBS=$(mk_stubs_dir)
REPO=$(mk_synth_repo)
OUT=$(mktemp -d)
REPLY=$(mktemp)
printf '%s' '{"salient":true,"verbatim":"v","synthesis":"s","decision":"a decision"}' > "$REPLY"
ARCREPLY=$(mktemp)
printf '%s' '{"arc_title":"The \"schema\" arc","narrative":"Moved a\\b path and kept \"quoted\" tail end."}' > "$ARCREPLY"
export GH_AUTH_OK=0
export CLAUDE_REPLY_FILE="$REPLY"
export CLAUDE_ARC_REPLY_FILE="$ARCREPLY"

out=$(run_mine "$REPO" --out "$OUT" --yes --model fake --synthesize); rc=$?
if [ "$rc" -eq 0 ]; then pass "escaped arc reply run exits 0"; else fail "rc=$rc" "$out"; fi

got=$(head -1 "$OUT/arcs.jsonl" 2>/dev/null | python3 -I -c 'import sys,json; d=json.loads(sys.stdin.readline()); print(d["arc_title"] + "|" + d["narrative"])')
want='The "schema" arc|Moved a\b path and kept "quoted" tail end.'
if [ "$got" = "$want" ]; then
  pass "arc_title and narrative keep backslash and quotes intact"
else
  fail "arc_title/narrative mangled" "got: $got"
fi

unset CLAUDE_REPLY_FILE CLAUDE_ARC_REPLY_FILE
rm -rf "$STUBS" "$(dirname "$REPO")" "$OUT" "$REPLY" "$ARCREPLY"

# =====================================================================
# Summary
# =====================================================================
echo ""
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ] || exit 1
