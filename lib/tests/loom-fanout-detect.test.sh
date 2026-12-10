#!/usr/bin/env bash
# Fixture tests for scripts/loom-fanout-detect (loom-asr, T3 of loom-yb5).
#
# The fan-out detector proposes parallel worker WAVES at bead selection:
# given the ready queue, it groups beads that are safe to dispatch in
# parallel — NO dependency edge between them AND NO overlapping `Files:`
# path declared in their descriptions. A bead with no `Files:` line is
# "unknown, not safe to auto-parallelize" and is EXCLUDED from any
# proposed wave (conservative-by-default).
#
# This mirrors scripts/loom-mine-history + scripts/loom-audit-resolve:
# the deterministic resolution logic lives in a fixture-testable bash
# script so the session-startup / working-a-bead router PROSE can call
# it and read back the proposed group, rather than re-deriving the
# dep-graph + Files-overlap arithmetic in prose.
#
# Test strategy (mirrors loom-mine-history-cmd.test.sh + the
# check-upstream-prs gh-stub pattern):
#   - A PATH-prepended `bd` STUB, steered by side-channel files so each
#     case prepares its own fixture (ready list + per-bead show JSON)
#     without rewriting the stub body. The detector calls real `bd`
#     subcommands (`bd ready --json`, `bd show <id> --json`); the stub
#     answers from fixture files keyed by subcommand.
#
# Detector contract (the surface this test pins):
#   scripts/loom-fanout-detect
#     - reads `bd ready --json` for the candidate set
#     - reads `bd show <id> --json` per candidate for dep edges
#       (.dependencies[].id) + the `Files:` line in .description
#     - groups beads with NO dep edge between them AND NO overlapping
#       Files path; beads with no Files: line are EXCLUDED
#     - stdout: one proposed wave per line, space-separated bead IDs,
#       IDs sorted; only waves of size >=2 are emitted (a lone bead is
#       not a "parallel" proposal)
#     - exit 0 always (a detector, not a gate); empty stdout = no wave
#
# Run:  bash lib/tests/loom-fanout-detect.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BIN="$LOOM_ROOT/scripts/loom-fanout-detect"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

# --- bd stub ---------------------------------------------------------
#
# PATH-prepended `bd` stub. Driven by a fixture directory whose path is
# passed via BD_FIXTURE_DIR:
#   $BD_FIXTURE_DIR/ready.json        -> answer for `bd ready --json`
#   $BD_FIXTURE_DIR/show-<id>.json    -> answer for `bd show <id> --json`
# Any other subcommand exits 1 (the detector must not depend on it).
#
# The `ready` case MODELS bd's `-n`/`--limit` truncation (default 10), so
# a test can verify the detector passes an explicit high limit
# (loom-u2wp). ready.json is a JSON array; the stub slices it to the
# first N entries, where N is the value of `-n`/`--limit` if supplied
# else 10 (bd's documented default window) — mirroring real bd's
# SENTINEL semantics: `0` means UNLIMITED (every row is returned), any
# positive N means "first N", and an absent flag means the default
# window (10 for `bd ready`). Measured on bd v1.0.2: `bd ready --limit 0
# --json | jq length` -> 17 vs a default of 10; `bd list --status=closed
# --limit 0 --json | jq length` -> 368 vs a default of 50 (loom-apcn).
# jq does the slice when available; without jq the stub falls back to
# emitting the array whole (the truncation test asserts jq is present,
# so this fallback only affects the pre-existing jq-agnostic cases,
# which never exceed 10).
mk_bd_stub() {
  local d
  d=$(mktemp -d)
  cat > "$d/bd" <<'EOF'
#!/usr/bin/env bash
sub="${1:-}"
case "$sub" in
  ready)
    # Determine the limit: scan args for -n / --limit; default 10.
    limit=10
    shift
    while [ "$#" -gt 0 ]; do
      case "$1" in
        -n|--limit)
          limit="${2:-10}"; shift 2; continue ;;
        -n*)
          limit="${1#-n}"; shift; continue ;;
        --limit=*)
          limit="${1#--limit=}"; shift; continue ;;
        *) shift ;;
      esac
    done
    if [ "$limit" = "0" ]; then
      # Sentinel: 0 means UNLIMITED in real bd, not "zero rows" — a
      # naive [0:0] slice would wrongly return an empty array.
      cat "${BD_FIXTURE_DIR}/ready.json"
    elif command -v jq >/dev/null 2>&1; then
      jq -c ".[0:${limit}]" "${BD_FIXTURE_DIR}/ready.json"
    else
      cat "${BD_FIXTURE_DIR}/ready.json"
    fi
    ;;
  show)
    id="${2:-}"
    f="${BD_FIXTURE_DIR}/show-${id}.json"
    if [ -f "$f" ]; then cat "$f"; else echo "[]"; fi
    ;;
  *)
    exit 1
    ;;
esac
EOF
  chmod +x "$d/bd"
  echo "$d"
}

# Build a fixture dir. Writes ready.json listing the given bead IDs, and
# one show-<id>.json per bead. Per-bead config passed as repeated triples
# on stdin: "<id>|<deps csv>|<files csv>" — deps are dependency IDs
# (any type), files are the Files: paths (empty string = no Files: line).
mk_fixture() {
  local fdir
  fdir=$(mktemp -d)
  local ids=()
  local line id rest deps files
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    id="${line%%|*}"; rest="${line#*|}"
    deps="${rest%%|*}"; files="${rest#*|}"
    ids+=("$id")
    # Build dependencies[] array from csv.
    local depjson="" first=1 d
    if [ -n "$deps" ]; then
      local oldifs="$IFS"; IFS=,
      for d in $deps; do
        [ "$first" = 1 ] || depjson="$depjson,"
        depjson="$depjson{\"id\":\"$d\",\"dependency_type\":\"blocks\"}"
        first=0
      done
      IFS="$oldifs"
    fi
    # Build the description, with a Files: line only when files non-empty.
    local descr="Goal: do thing $id."
    if [ -n "$files" ]; then
      descr="$descr\nFiles: $files\nSteps: 1. do it."
    else
      descr="$descr\nSteps: 1. do it."
    fi
    cat > "$fdir/show-$id.json" <<JSON
[{"id":"$id","description":"$descr","dependencies":[$depjson]}]
JSON
  done

  # ready.json: array of the bead IDs.
  local rjson="[" first=1 i
  for i in "${ids[@]}"; do
    [ "$first" = 1 ] || rjson="$rjson,"
    rjson="$rjson{\"id\":\"$i\"}"
    first=0
  done
  rjson="$rjson]"
  printf '%s\n' "$rjson" > "$fdir/ready.json"
  echo "$fdir"
}

run_detect() {
  local stub="$1" fdir="$2"
  PATH="$stub:$PATH" BD_FIXTURE_DIR="$fdir" bash "$BIN" 2>&1
}

STUB=$(mk_bd_stub)

# =====================================================================
# 0. Detector exists + is an executable bash script.
# =====================================================================
echo "==> 0. detector shape"
if [ -x "$BIN" ]; then pass "scripts/loom-fanout-detect exists + executable"; else fail "detector missing/not executable"; fi
if head -1 "$BIN" 2>/dev/null | grep -q '^#!.*bash'; then pass "detector is bash-shebanged"; else fail "detector not bash-shebanged"; fi

# =====================================================================
# (a) 3 independent beads (no deps, disjoint Files:) → all proposed.
# =====================================================================
echo "==> (a) 3 independent beads → all proposed as one wave"
FDIR=$(mk_fixture <<'F'
loom-aaa||scripts/loom-fanout-detect, lib/tests/loom-fanout-detect.test.sh
loom-bbb||hooks/dispatch-nudge.sh, lib/tests/dispatch-nudge.test.sh
loom-ccc||scripts/workflow-state, scripts/statusline.sh
F
)
out=$(run_detect "$STUB" "$FDIR")
# Expect a single wave line containing all three IDs (sorted).
if printf '%s\n' "$out" | grep -qE '(^| )loom-aaa( |$)' \
   && printf '%s\n' "$out" | grep -qE '(^| )loom-bbb( |$)' \
   && printf '%s\n' "$out" | grep -qE '(^| )loom-ccc( |$)'; then
  pass "all 3 disjoint independent beads proposed"
else
  fail "3 independent beads not all proposed" "out=$out"
fi
# And they should be ONE wave (one line), since pairwise-compatible.
nlines=$(printf '%s\n' "$out" | grep -c 'loom-')
if [ "$nlines" -eq 1 ]; then pass "proposed as a single wave (one line)"; else fail "expected 1 wave line, got $nlines" "out=$out"; fi
rm -rf "$FDIR"

# =====================================================================
# (b) 2 beads sharing a Files: path → NOT grouped (bn7.2/bn7.3 case).
# =====================================================================
echo "==> (b) shared Files: path → NOT grouped"
FDIR=$(mk_fixture <<'F'
loom-bn72||lib/loom-mine-history.sh, scripts/a.sh
loom-bn73||lib/loom-mine-history.sh, scripts/b.sh
F
)
out=$(run_detect "$STUB" "$FDIR")
# No wave of size >=2 → the two file-colliding beads are never on the
# same line. Empty stdout is acceptable (no wave proposed).
if printf '%s\n' "$out" | grep -qE 'loom-bn72.*loom-bn73|loom-bn73.*loom-bn72'; then
  fail "file-colliding beads were grouped (must not be)" "out=$out"
else
  pass "shared lib/loom-mine-history.sh → bn72 + bn73 NOT grouped"
fi
rm -rf "$FDIR"

# =====================================================================
# (c) a bead with no Files: line → EXCLUDED (conservative).
# =====================================================================
echo "==> (c) bead with no Files: line → excluded"
FDIR=$(mk_fixture <<'F'
loom-have||scripts/x.sh, lib/tests/x.test.sh
loom-also||scripts/y.sh, lib/tests/y.test.sh
loom-none||
F
)
out=$(run_detect "$STUB" "$FDIR")
if printf '%s\n' "$out" | grep -qE '(^| )loom-none( |$)'; then
  fail "bead with no Files: was included (must be excluded)" "out=$out"
else
  pass "loom-none (no Files:) excluded from proposed wave"
fi
# The two that DO declare disjoint Files: should still be proposed.
if printf '%s\n' "$out" | grep -qE 'loom-have' && printf '%s\n' "$out" | grep -qE 'loom-also'; then
  pass "the two Files:-declaring disjoint beads still proposed"
else
  fail "Files:-declaring beads not proposed alongside excluded one" "out=$out"
fi
rm -rf "$FDIR"

# =====================================================================
# (d) a dep edge between two → not grouped.
# =====================================================================
echo "==> (d) dependency edge between two → not grouped"
# loom-dep1 depends on loom-dep2 (edge present). Files disjoint, so the
# ONLY reason to not group is the dep edge.
FDIR=$(mk_fixture <<'F'
loom-dep1|loom-dep2|scripts/p.sh, lib/tests/p.test.sh
loom-dep2||scripts/q.sh, lib/tests/q.test.sh
F
)
out=$(run_detect "$STUB" "$FDIR")
if printf '%s\n' "$out" | grep -qE 'loom-dep1.*loom-dep2|loom-dep2.*loom-dep1'; then
  fail "dep-edged beads were grouped (must not be)" "out=$out"
else
  pass "dep edge dep1->dep2 → NOT grouped"
fi
rm -rf "$FDIR"

# =====================================================================
# (e) exit code is 0 (detector, not a gate), even with no wave.
# =====================================================================
echo "==> (e) exit 0 always"
FDIR=$(mk_fixture <<'F'
loom-solo||scripts/only.sh
F
)
PATH="$STUB:$PATH" BD_FIXTURE_DIR="$FDIR" bash "$BIN" >/dev/null 2>&1; rc=$?
if [ "$rc" -eq 0 ]; then pass "exit 0 with a single ready bead (no wave)"; else fail "expected exit 0, got $rc"; fi
# A single ready bead is not a "wave" — nothing of size >=2.
out=$(run_detect "$STUB" "$FDIR")
nlines=$(printf '%s\n' "$out" | grep -c 'loom-' || true)
if [ "$nlines" -eq 0 ]; then pass "single ready bead → no wave proposed"; else fail "single bead wrongly proposed as wave" "out=$out"; fi
rm -rf "$FDIR"

# =====================================================================
# (f) placeholder-prose Files: line → token-dropped → EXCLUDED.
#     (loom-ytjr) A bead whose Files: line is a parenthetical prose
#     placeholder (e.g. "(investigate — likely a loom convention in
#     docs or CLAUDE.md, or upstream)") must NOT be treated as having
#     a disjoint footprint. The comma-split yields prose fragments,
#     not paths; none look like a repo path, so the bead is treated
#     as "no real Files: declared" → EXCLUDED (conservative), exactly
#     like a bead with no Files: line at all.
# =====================================================================
echo "==> (f) placeholder-prose Files: line → excluded (footprint unknown)"
FDIR=$(mk_fixture <<'F'
loom-real||scripts/x.sh, lib/tests/x.test.sh
loom-ph|(investigate — likely a loom convention/wrapper in docs or CLAUDE.md, or upstream)
F
)
out=$(run_detect "$STUB" "$FDIR")
# loom-ph carries ONLY placeholder prose — it must never be proposed.
if printf '%s\n' "$out" | grep -qE '(^| )loom-ph( |$)'; then
  fail "placeholder-prose bead loom-ph was proposed (footprint is UNKNOWN, must be excluded)" "out=$out"
else
  pass "loom-ph (placeholder-prose Files:) excluded — footprint treated as unknown"
fi
# And since loom-ph is excluded, only one real-Files: bead remains —
# no wave of size >=2 is possible, so stdout must be empty.
nlines=$(printf '%s\n' "$out" | grep -c 'loom-' || true)
if [ "$nlines" -eq 0 ]; then
  pass "no wave proposed (loom-real alone, loom-ph excluded → size <2)"
else
  fail "expected no wave (placeholder excluded leaves a lone bead), got $nlines line(s)" "out=$out"
fi
rm -rf "$FDIR"

# =====================================================================
# (g) real disjoint Files: still proposed alongside a placeholder bead.
#     (loom-ytjr) The hardening must NOT regress real waves: two beads
#     with genuine disjoint Files: still form a wave even when a third
#     bead in the queue carries a placeholder-prose Files: line. Also
#     confirms dotted-no-slash paths (CLAUDE.md / install.sh style)
#     SURVIVE the path filter.
# =====================================================================
echo "==> (g) real disjoint waves survive; dotted-no-slash paths survive"
FDIR=$(mk_fixture <<'F'
loom-r1||CLAUDE.md, scripts/loom-fanout-detect
loom-r2||install.sh, mkdocs.yml
loom-bad|(investigate — likely a loom convention or upstream request)
F
)
out=$(run_detect "$STUB" "$FDIR")
# loom-r1 + loom-r2 are real + disjoint → MUST be proposed together.
if printf '%s\n' "$out" | grep -qE 'loom-r1.*loom-r2|loom-r2.*loom-r1'; then
  pass "real disjoint beads loom-r1 + loom-r2 still proposed as a wave"
else
  fail "real disjoint wave regressed — loom-r1 + loom-r2 not grouped" "out=$out"
fi
# CLAUDE.md / install.sh / mkdocs.yml are dotted-no-slash real paths;
# their survival is what makes loom-r1/loom-r2 eligible at all. The
# placeholder bead must NOT appear.
if printf '%s\n' "$out" | grep -qE '(^| )loom-bad( |$)'; then
  fail "placeholder bead loom-bad was proposed (must be excluded)" "out=$out"
else
  pass "loom-bad (placeholder) excluded; dotted-no-slash paths survived the filter"
fi
rm -rf "$FDIR"

# =====================================================================
# (h) MIXED Files: line — one real path + prose fragments → the real
#     path SURVIVES, prose dropped; the bead keeps its (partial)
#     footprint and a genuine collision on the real path is still
#     detected. (loom-ytjr) Guards against over-dropping: a line that
#     yields at least one real path is NOT treated as "no Files:".
# =====================================================================
echo "==> (h) mixed real+prose Files: → real path survives, collision still caught"
FDIR=$(mk_fixture <<'F'
loom-mix|/scripts/shared.sh, or maybe upstream
loom-col||scripts/shared.sh, lib/tests/col.test.sh
F
)
out=$(run_detect "$STUB" "$FDIR")
# loom-mix declares scripts/shared.sh (real, leading slash stripped by
# norm? no — leading slash is part of the token). Use a real shared path.
rm -rf "$FDIR"
FDIR=$(mk_fixture <<'F'
loom-mix|scripts/shared.sh, or maybe upstream prose
loom-col||scripts/shared.sh, lib/tests/col.test.sh
F
)
out=$(run_detect "$STUB" "$FDIR")
# loom-mix keeps scripts/shared.sh (prose dropped). It collides with
# loom-col on scripts/shared.sh → they must NOT be grouped.
if printf '%s\n' "$out" | grep -qE 'loom-mix.*loom-col|loom-col.*loom-mix'; then
  fail "mixed-line bead lost its real path → false disjoint grouping" "out=$out"
else
  pass "mixed real+prose Files: keeps real path → collision on scripts/shared.sh still caught"
fi
rm -rf "$FDIR"

# =====================================================================
# (i) ready window > 10 — the only disjoint dispatchable pair is ranked
#     OUTSIDE bd's default ready window (loom-u2wp). The detector must
#     pass an explicit high limit to `bd ready` so the full ready queue
#     is considered; otherwise the lower-priority dispatchable beads
#     fall outside the default-10 window and no wave is ever proposed
#     even though disjoint dispatchable beads exist.
#
#     Fixture: the top 10 ready slots are saturated with beads that all
#     collide on one shared Files: path (lib/saturated.sh) — so they form
#     NO wave among themselves. The only genuinely-disjoint dispatchable
#     pair (loom-far1 / loom-far2) sits at positions 11 + 12, OUTSIDE the
#     default window. The bd stub models the -n/--limit truncation
#     (default 10), so:
#       - un-`-n`'d  `bd ready --json`        -> first 10 only -> no wave (RED)
#       - explicit   `bd ready --json -n 100` -> all 12        -> pair proposed (GREEN)
# =====================================================================
echo "==> (i) disjoint pair ranked outside default-10 ready window → still proposed"
# 10 saturating beads all sharing lib/saturated.sh (mutually colliding),
# then the disjoint pair at slots 11 + 12.
FDIR=$(mk_fixture <<'F'
loom-sat01||lib/saturated.sh, scripts/s01.sh
loom-sat02||lib/saturated.sh, scripts/s02.sh
loom-sat03||lib/saturated.sh, scripts/s03.sh
loom-sat04||lib/saturated.sh, scripts/s04.sh
loom-sat05||lib/saturated.sh, scripts/s05.sh
loom-sat06||lib/saturated.sh, scripts/s06.sh
loom-sat07||lib/saturated.sh, scripts/s07.sh
loom-sat08||lib/saturated.sh, scripts/s08.sh
loom-sat09||lib/saturated.sh, scripts/s09.sh
loom-sat10||lib/saturated.sh, scripts/s10.sh
loom-far1||scripts/far1.sh, lib/tests/far1.test.sh
loom-far2||scripts/far2.sh, lib/tests/far2.test.sh
F
)
out=$(run_detect "$STUB" "$FDIR")
# The disjoint pair MUST be proposed as a wave despite ranking 11 + 12.
if printf '%s\n' "$out" | grep -qE 'loom-far1.*loom-far2|loom-far2.*loom-far1'; then
  pass "disjoint pair (slots 11+12) proposed despite default-10 window"
else
  fail "disjoint pair outside default-10 window NOT proposed — detector must pass an explicit high limit to bd ready" "out=$out"
fi
rm -rf "$FDIR"

# =====================================================================
# (j) leading AUTOFAN-EXCLUDE: directive line → EXCLUDED from any wave.
#     (loom-2y6x) A ready bead whose description carries a LEADING
#     `AUTOFAN-EXCLUDE:` directive line (attended/upstream/needs-
#     decision/design work) must NEVER be auto-dispatched into a
#     parallel wave, even when it is otherwise dependency-disjoint AND
#     Files:-disjoint from a sibling. The marker is matched as an
#     ANCHORED line form (`^\s*AUTOFAN-EXCLUDE:`), parallel to the
#     Files:/RED: line matchers — not a bare substring.
#
#     Fixture: loom-keep + loom-excl are real, Files:-disjoint, dep-free.
#     loom-excl additionally carries a leading `AUTOFAN-EXCLUDE:` line.
#     With only loom-keep eligible, NO wave of size >=2 can form → empty
#     stdout, and loom-excl must never appear.
# =====================================================================
echo "==> (j) leading AUTOFAN-EXCLUDE: directive line → excluded from any wave"
FDIR=$(mk_fixture <<'F'
loom-keep||scripts/keep.sh, lib/tests/keep.test.sh
loom-excl||scripts/excl.sh, lib/tests/excl.test.sh
F
)
# Rewrite loom-excl with a LEADING AUTOFAN-EXCLUDE: directive line ahead
# of its (real, disjoint) Files: line — the on-disk shape of an attended
# bead central must hand-filter.
cat > "$FDIR/show-loom-excl.json" <<'JSON'
[{"id":"loom-excl","description":"AUTOFAN-EXCLUDE: needs-decision — file-DELETING machine-global hook; do NOT auto-dispatch.\nGoal: do thing loom-excl.\nFiles: scripts/excl.sh, lib/tests/excl.test.sh\nSteps: 1. do it.","dependencies":[]}]
JSON
out=$(run_detect "$STUB" "$FDIR")
# loom-excl carries a leading AUTOFAN-EXCLUDE: line → must never appear.
if printf '%s\n' "$out" | grep -qE '(^| )loom-excl( |$)'; then
  fail "AUTOFAN-EXCLUDE bead loom-excl was proposed (leading directive must exclude it)" "out=$out"
else
  pass "loom-excl (leading AUTOFAN-EXCLUDE:) excluded from every wave"
fi
# loom-keep is now the only eligible bead → no wave of size >=2 possible.
nlines=$(printf '%s\n' "$out" | grep -c 'loom-' || true)
if [ "$nlines" -eq 0 ]; then
  pass "no wave proposed (loom-keep alone, loom-excl excluded → size <2)"
else
  fail "expected no wave (AUTOFAN-EXCLUDE leaves a lone bead), got $nlines line(s)" "out=$out"
fi
rm -rf "$FDIR"

# =====================================================================
# (k) DOGFOOD negative case — a bead that only MENTIONS AUTOFAN-EXCLUDE
#     mid-prose (modeled on loom-2y6x's OWN description) is NOT excluded.
#     (loom-2y6x) The crux of the anchored-not-substring design: a bare
#     `grep AUTOFAN-EXCLUDE` would self-exclude loom-2y6x itself, whose
#     description discusses the marker several times without being a bead
#     that wants exclusion. The anchored `^\s*AUTOFAN-EXCLUDE:` form
#     matches only the real leading directive lines, so a mid-prose
#     mention leaves the bead fully eligible.
#
#     Fixture: loom-2y6x carries a real Files: line AND prose that
#     mentions AUTOFAN-EXCLUDE mid-sentence; loom-sib is a disjoint,
#     dep-free sibling. They MUST form a wave together.
# =====================================================================
echo "==> (k) mid-prose AUTOFAN-EXCLUDE mention (loom-2y6x dogfood) → NOT excluded"
FDIR=$(mk_fixture <<'F'
loom-2y6x||scripts/loom-fanout-detect, lib/tests/loom-fanout-detect.test.sh
loom-sib||CLAUDE.md, docs/reference/explore.md
F
)
# Rewrite loom-2y6x to mention AUTOFAN-EXCLUDE only MID-PROSE (never as a
# leading directive line) — modeled on this very bead's own text.
cat > "$FDIR/show-loom-2y6x.json" <<'JSON'
[{"id":"loom-2y6x","description":"Goal: loom-fanout-detect currently does NOT parse the AUTOFAN-EXCLUDE marker some beads carry, so it keeps proposing beads that should never be auto-dispatched. Fix: exclude any candidate whose description carries the marker.\nFiles: scripts/loom-fanout-detect, lib/tests/loom-fanout-detect.test.sh\nSteps: 1. match the anchored AUTOFAN-EXCLUDE: line, not a bare substring.","dependencies":[]}]
JSON
out=$(run_detect "$STUB" "$FDIR")
# loom-2y6x only MENTIONS the string mid-prose → it MUST remain eligible
# and form a wave with its disjoint sibling.
if printf '%s\n' "$out" | grep -qE 'loom-2y6x.*loom-sib|loom-sib.*loom-2y6x'; then
  pass "loom-2y6x (mid-prose mention) NOT excluded — proposed with disjoint sibling"
else
  fail "loom-2y6x was wrongly excluded by a bare-substring match (must match anchored line only)" "out=$out"
fi
rm -rf "$FDIR"

# =====================================================================
# (l) case-insensitivity + leading whitespace on the AUTOFAN-EXCLUDE
#     directive line. (loom-2y6x) The matcher mirrors the existing
#     `grep -iE '^[[:space:]]*Files:'` Files: matcher: case-insensitive,
#     leading whitespace tolerated, colon required. A lower/mixed-case
#     marker with indentation must still exclude.
# =====================================================================
echo "==> (l) case-insensitive + leading-whitespace AUTOFAN-EXCLUDE: still excludes"
FDIR=$(mk_fixture <<'F'
loom-ci1||scripts/ci1.sh, lib/tests/ci1.test.sh
loom-ci2||scripts/ci2.sh, lib/tests/ci2.test.sh
F
)
cat > "$FDIR/show-loom-ci2.json" <<'JSON'
[{"id":"loom-ci2","description":"Goal: do thing loom-ci2.\n   autofan-exclude: upstream — watch bead; waits on external PR.\nFiles: scripts/ci2.sh, lib/tests/ci2.test.sh\nSteps: 1. do it.","dependencies":[]}]
JSON
out=$(run_detect "$STUB" "$FDIR")
if printf '%s\n' "$out" | grep -qE '(^| )loom-ci2( |$)'; then
  fail "lower-case/indented autofan-exclude bead loom-ci2 was proposed (must be excluded)" "out=$out"
else
  pass "loom-ci2 (lower-case + indented autofan-exclude:) excluded"
fi
rm -rf "$FDIR"

# =====================================================================
# (m) bd stub SENTINEL coverage — `bd ready --json --limit 0` must
#     return the WHOLE fixture, not an empty (or truncated) array.
#     (loom-apcn) This pins the stub itself, not just the detector: a
#     naive re-introduction of `jq -c ".[0:${limit}]"` for limit=0 would
#     silently slice to zero rows and this case would catch it directly,
#     without depending on the detector's own grouping logic to notice.
#     Fixture: 13 ready beads (> the old default-10 window) so a
#     regression to slice-to-default OR slice-to-zero is both
#     distinguishable from the correct "all 13" answer.
# =====================================================================
echo "==> (m) bd stub sentinel: --limit 0 returns ALL rows (not zero, not truncated)"
FDIR=$(mk_fixture <<'F'
loom-sent01||scripts/sent01.sh
loom-sent02||scripts/sent02.sh
loom-sent03||scripts/sent03.sh
loom-sent04||scripts/sent04.sh
loom-sent05||scripts/sent05.sh
loom-sent06||scripts/sent06.sh
loom-sent07||scripts/sent07.sh
loom-sent08||scripts/sent08.sh
loom-sent09||scripts/sent09.sh
loom-sent10||scripts/sent10.sh
loom-sent11||scripts/sent11.sh
loom-sent12||scripts/sent12.sh
loom-sent13||scripts/sent13.sh
F
)
ready_out=$(PATH="$STUB:$PATH" BD_FIXTURE_DIR="$FDIR" bd ready --json --limit 0 2>&1)
n=$(printf '%s' "$ready_out" | jq 'length' 2>/dev/null || echo -1)
if [ "$n" = "13" ]; then
  pass "bd ready --json --limit 0 returns all 13 rows (sentinel modeled, not sliced to 0 or 10)"
else
  fail "expected 13 rows from --limit 0, got $n" "ready_out=$ready_out"
fi
rm -rf "$FDIR"

rm -rf "$STUB"

# =====================================================================
# --check-actual: merge-time footprint overlap (loom-4bvc)
# =====================================================================
echo "=== --check-actual: actual footprints of wave branches ==="

REPO=$(mktemp -d)
(
  cd "$REPO" || exit 1
  git init -q -b main . && git config user.email t@t && git config user.name t
  mkdir docs
  echo base > docs/ref.md; echo base > a.txt; echo base > b.txt
  git add -A && git commit -qm base
  git checkout -q -b bead-a && echo a >> a.txt && echo a >> docs/ref.md
  git commit -qam a
  git checkout -q main && git checkout -q -b bead-b && echo b >> b.txt
  git commit -qam b
  git checkout -q main && git checkout -q -b bead-c && echo c >> docs/ref.md
  git commit -qam c
  git checkout -q main
  # main moves on after the branches fork: must not count as a branch touch.
  echo more >> b.txt && git commit -qam main-moves
) >/dev/null 2>&1

out=$(cd "$REPO" && bash "$BIN" --check-actual bead-a bead-b 2>&1); rc=$?
if [ "$rc" = "0" ] && [ -z "$out" ]; then
  pass "disjoint branches: exit 0, no output (main's later commits ignored)"
else
  fail "disjoint branches should exit 0 silently, rc=$rc" "$out"
fi

out=$(cd "$REPO" && bash "$BIN" --check-actual bead-a bead-b bead-c 2>&1); rc=$?
if [ "$rc" != "0" ] && printf '%s' "$out" | grep -q 'bead-a' \
   && printf '%s' "$out" | grep -q 'bead-c' \
   && printf '%s' "$out" | grep -q 'docs/ref.md' \
   && ! printf '%s' "$out" | grep -q 'bead-b.*bead-c'; then
  pass "overlapping pair: non-zero exit, names both branches and the shared file"
else
  fail "overlap should exit non-zero naming bead-a, bead-c, docs/ref.md; rc=$rc" "$out"
fi

out=$(cd "$REPO" && bash "$BIN" --check-actual bead-a nope 2>&1); rc=$?
if [ "$rc" != "0" ]; then
  pass "unknown branch: non-zero exit"
else
  fail "unknown branch should not exit 0" "$out"
fi

out=$(cd "$REPO" && bash "$BIN" --check-actual bead-a 2>&1); rc=$?
if [ "$rc" != "0" ]; then
  pass "single branch: usage error, non-zero exit"
else
  fail "single branch should be a usage error" "$out"
fi
rm -rf "$REPO"

# Rename: a branch that renames X away still clashes with one that edits X.
REPO=$(mktemp -d)
(
  cd "$REPO" || exit 1
  git init -q -b main . && git config user.email t@t && git config user.name t
  printf 'one\ntwo\nthree\nfour\nfive\n' > x.txt
  git add -A && git commit -qm base
  git checkout -q -b bead-r && git mv x.txt y.txt && git commit -qm rename
  git checkout -q main && git checkout -q -b bead-e && echo six >> x.txt
  git commit -qam edit
  git checkout -q main
) >/dev/null 2>&1
out=$(cd "$REPO" && bash "$BIN" --check-actual bead-r bead-e 2>&1); rc=$?
if [ "$rc" = "1" ] && printf '%s' "$out" | grep -q 'x.txt'; then
  pass "rename-away vs edit of the same file: overlap on x.txt reported"
else
  fail "rename case should report overlap on x.txt, rc=$rc" "$out"
fi
rm -rf "$REPO"

# =====================================================================
# Summary
# =====================================================================
echo ""
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ] || exit 1
