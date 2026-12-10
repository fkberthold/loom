#!/usr/bin/env bash
# Regression test for loom-b79a: docs-scaffold M2 drops catalogue pages
# for absent primitive types, but the table in docs/reference/index.md
# still linked all four. On a project with no primitive folders the
# scaffold shipped four dead links and mkdocs build --strict failed.
#
# The scaffold is driven by skills/docs-scaffold/SKILL.md, so this test
# pins two things:
#   1. SKILL.md M6 documents the row-removal step.
#   2. Running that documented recipe over a staged copy of
#      templates/diataxis/ with no primitive folders leaves no dead
#      relative link in docs/reference/index.md.
#
# Run:  bash lib/tests/docs-scaffold-catalogue-rows.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SKILL="$LOOM_ROOT/skills/docs-scaffold/SKILL.md"
SRC="$LOOM_ROOT/templates/diataxis"

passed=0
failed=0
pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# --- 1. SKILL.md documents the step ------------------------------------
# Flatten wrapped lines first, then pin a phrase only the M6 step 5
# instruction carries (the bare heading phrase appears elsewhere).
flat="$(tr '\n' ' ' <"$SKILL" | tr -s ' ')"
if printf '%s' "$flat" | grep -q 'delete the row of the Auto-discovered primitives table'; then
  pass "SKILL.md M6 step 5 tells the scaffold to delete the table row"
else
  fail "SKILL.md M6 step 5 lost its row-deletion instruction"
fi

# loom-x489: a non-default --target gets its own rewrite step in M6.
if printf '%s' "$flat" | grep -qF 'rewrite the `docs/**` workflow path filter' \
   && printf '%s' "$flat" | grep -qF 'set `edit_uri` to `edit/main/<dir>/`'; then
  pass "SKILL.md M6 has a non-default target rewrite step"
else
  fail "SKILL.md M6 has no step rewriting edit_uri and docs/** for a non-default target"
fi

# --- 2. Stage a scaffold for a project with no primitive folders -------
STAGE="$TMP/stage"
mkdir -p "$STAGE"
cp -r "$SRC/." "$STAGE/"
for thing in skills commands agents hooks; do
  rm -rf "$STAGE/docs/reference/$thing"
done

index="$STAGE/docs/reference/index.md"

# The documented recipe: delete each dropped page's row, then drop the
# whole section (heading, intro, table) once no row is left.
for thing in skills commands agents hooks; do
  sed -i "/^|.*(${thing}\/index\.md) |\$/d" "$index"
done
if ! grep -q '(.*/index\.md) |$' "$index"; then
  sed -i '/^## Auto-discovered primitives$/,/^## Static reference pages$/{/^## Static reference pages$/!d}' "$index"
fi

dead=0
while IFS= read -r link; do
  target="${link%%#*}"
  [ -z "$target" ] && continue
  case "$target" in http*|mailto:*) continue ;; esac
  base="$(dirname "$index")/$target"
  if [ ! -e "$base" ] && [ ! -e "$base.template" ]; then
    echo "    dead link: $link"
    dead=$((dead + 1))
  fi
done < <(grep -o '\]([^)]*)' "$index" | sed 's/^](//; s/)$//')

if [ "$dead" -eq 0 ]; then
  pass "no dead links in docs/reference/index.md with no primitive folders"
else
  fail "$dead dead link(s) in docs/reference/index.md"
fi

if grep -q 'Auto-discovered primitives' "$index"; then
  fail "empty primitives section survived in docs/reference/index.md"
else
  pass "empty primitives section removed"
fi

# --- 3. Partial case: keep one catalogue, drop the rest ----------------
STAGE2="$TMP/stage2"
mkdir -p "$STAGE2"
cp -r "$SRC/." "$STAGE2/"
index2="$STAGE2/docs/reference/index.md"
for thing in commands agents hooks; do
  rm -rf "$STAGE2/docs/reference/$thing"
  sed -i "/^|.*(${thing}\/index\.md) |\$/d" "$index2"
done
if grep -q '(skills/index.md)' "$index2" && ! grep -q '(hooks/index.md)' "$index2" \
   && grep -q 'Auto-discovered primitives' "$index2"; then
  pass "partial case keeps the Skills row and the section"
else
  fail "partial case lost the Skills row or the section"
fi

echo ""
echo "Results: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
