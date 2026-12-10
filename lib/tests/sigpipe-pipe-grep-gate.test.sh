#!/usr/bin/env bash
# Gate: no test pipes a whole-file variable into an early-exit grep under
# pipefail (loom-9qlw).
#
# THE PROPERTY UNDER TEST
#   `printf '%s' "$big" | grep -q PAT` under `set -o pipefail` reports 141
#   (SIGPIPE) when grep exits on the first match before printf finishes
#   writing. A match then looks like a failure. In a negative assertion
#   ("pattern must be absent") the same race turns a real hit into a
#   false PASS. It only bites when the input is larger than the 64KB pipe
#   buffer and has many lines, so it passes in development and flips
#   when a file grows. A single long line doesn't trip it, since grep
#   must read the whole line first. Capture-then-match doesn't help,
#   since printf is still the producer. A here-string
#   (`grep -q PAT <<<"$big"`) has no pipe and no race, so the gate
#   treats it as hardening for every whole-file variable.
#
#   This gate flags a variable that holds a whole repo file (assigned
#   from `tr`/`cat`/`<` on a ROOT, SKILL or *_FILE path), then piped
#   through printf/echo into `grep -q`, `grep -m` or `head`, in a file
#   that turns pipefail on. Small fixture variables are not flagged.
#
# Run:  bash lib/tests/sigpipe-pipe-grep-gate.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); }

# scan_file <path>: print "path:line: text" for each risky pipe.
scan_file() {
  local f="$1" line var n=0 vars=""
  grep -qE '^[[:space:]]*set[[:space:]]+(-[A-Za-z]+[[:space:]]+)*-[A-Za-z]*o[[:space:]]+pipefail|^[[:space:]]*set[[:space:]]+-[A-Za-z]*o[[:space:]]*pipefail|^[[:space:]]*set[[:space:]]+-[euo]*pipefail' "$f" || return 0
  # Variables assigned from a whole-file read of a repo file.
  while IFS= read -r line; do
    var="${line%%=*}"
    var="${var##*[[:space:]]}"
    vars="$vars $var"
  done < <(grep -E '^[[:space:]]*(local[[:space:]]+)?[A-Za-z_][A-Za-z_0-9]*="?\$\((tr|cat|sed)[^)]*(<[[:space:]]*"?|cat[[:space:]]+"?)\$\{?[A-Za-z_]*(ROOT|SKILL|_FILE)' "$f")
  # shellcheck disable=SC2086  # intentional word-split of the name list
  for var in $(printf '%s\n' $vars | sort -u); do
    [ -n "$var" ] || continue
    grep -nE "(printf|echo)[^|]*\"\\$\\{?${var}\\}?\"[^|]*\\|[[:space:]]*(grep[[:space:]]+(-[A-Za-z]*[qm]|--quiet|--max-count)|head)" "$f" \
      | sed "s|^|$f:|" && n=$((n + 1))
  done
  return 0
}

echo "==> 1. control: the idiom really fails on a large input"
big="$(yes 'a short line of filler text' | head -n 10000)
needle"
if ( set -o pipefail; printf '%s' "$big" | grep -q a ); then
  fail "control: piped printf|grep -q on 200KB should return 141 under pipefail"
else
  pass "control: piped printf|grep -q on 200KB returns non-zero under pipefail"
fi
if ( set -o pipefail; grep -q needle <<<"$big" ); then
  pass "control: here-string form on the same 200KB input succeeds"
else
  fail "control: here-string form on 200KB input should succeed"
fi

echo "==> 2. scanner self-test"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cat >"$TMP/bad.sh" <<'EOF'
set -uo pipefail
flat="$(tr '\n' ' ' < "$SKILL_FILE" | tr -s ' ')"
if printf '%s' "$flat" | grep -q x; then :; fi
EOF
cat >"$TMP/good.sh" <<'EOF'
set -uo pipefail
flat="$(tr '\n' ' ' < "$SKILL_FILE" | tr -s ' ')"
if grep -q x <<<"$flat"; then :; fi
EOF
cat >"$TMP/nopipefail.sh" <<'EOF'
set -u
flat="$(tr '\n' ' ' < "$SKILL_FILE" | tr -s ' ')"
if printf '%s' "$flat" | grep -q x; then :; fi
EOF
[ -n "$(scan_file "$TMP/bad.sh")" ] && pass "scanner flags a whole-file var piped into grep -q" \
  || fail "scanner missed a whole-file var piped into grep -q"
[ -z "$(scan_file "$TMP/good.sh")" ] && pass "scanner passes the here-string form" \
  || fail "scanner flagged the here-string form"
[ -z "$(scan_file "$TMP/nopipefail.sh")" ] && pass "scanner ignores files without pipefail" \
  || fail "scanner flagged a file without pipefail"

echo "==> 3. no test under lib/tests carries the risky shape"
hits=""
for f in "$LOOM_ROOT"/lib/tests/*.test.sh; do
  case "$f" in */sigpipe-pipe-grep-gate.test.sh) continue ;; esac
  out="$(scan_file "$f")"
  [ -n "$out" ] && hits="$hits$out"$'\n'
done
if [ -z "$hits" ]; then
  pass "no whole-file variable is piped into an early-exit grep under pipefail"
else
  fail "risky printf|grep -q shape (use grep PAT <<<\"\$var\" or grep the file):"
  printf '%s' "$hits" | sed 's/^/    /'
fi

echo ""
echo "==================================="
echo "RESULTS: $passed passed, $failed failed"
echo "==================================="

[ "$failed" -eq 0 ]
