#!/usr/bin/env bash
# lib/docs-generated.sh — shared detector for "is <root>/docs/ generated?"
#
# Used by both /audit-project (skip docs/ drift checks) and
# /docs-scaffold (refuse to scaffold over a generated tree).
#
# Contract:
#   bash lib/docs-generated.sh <root> [<docs-dir>]
#     <docs-dir> is the dir under <root> to judge (default: docs). loom-zqss.
#     exit 0 = docs/ IS generated; stdout: one-line reason
#     exit 1 = docs/ is NOT generated (hand-written, or absent); stdout: one-line reason
#     exit 2 = usage error
#
# Two signals — either sufficient:
#   1. docs/ matches an ignore entry in <root>/.gitignore, the git dir's
#      info/exclude, or core.excludesFile (never a recursive .gitignore scan)
#   2. docs/* referenced as a cp/build target in any of:
#        - scripts/*.sh
#        - Makefile (root)
#        - package.json scripts.*
#        - pyproject.toml [tool.*] sections
#
# When docs/ doesn't exist, the answer is "not generated" — there's
# nothing to skip / refuse over.
#
# Lineage:
#   - loom-qp0 (audit-project skip)
#   - loom-3hb (docs-scaffold refuse)
#   - drawer_loom_decisions_dfb5ece53785610c83ca6619 (loom-b6o close-out, signal G)

set -uo pipefail

if [ $# -lt 1 ] || [ $# -gt 2 ]; then
  echo "usage: docs-generated.sh <project-root> [<docs-dir>]" >&2
  exit 2
fi

ROOT="$1"
DOCS="${2:-docs}"
DOCS="${DOCS%/}"
# Regex-safe form of the dir name (escape . and other metachars).
DOCS_RE="$(printf "%s" "$DOCS" | sed 's/[][\.*^$+?(){}|]/\\&/g')"

if [ ! -d "$ROOT" ]; then
  echo "root does not exist: $ROOT" >&2
  exit 2
fi

# Normalize: realpath to drop trailing slashes etc., fall back to as-given
ROOT="$(cd "$ROOT" 2>/dev/null && pwd || echo "$ROOT")"

# If docs/ doesn't exist at all, nothing to detect.
if [ ! -d "$ROOT/$DOCS" ]; then
  echo "no $DOCS/ directory at $ROOT — not generated"
  exit 1
fi

# ---------------------------------------------------------------------
# Signal 1 — docs/ matches an ignore entry (root .gitignore, info/exclude, global)
# ---------------------------------------------------------------------
# A line matches when, after stripping leading/trailing whitespace and
# any leading '/', it equals one of:  docs   docs/   docs/*   /docs   /docs/
# We DO NOT match substrings (so 'mydocs/' or 'old-docs/' don't count).
# Comment lines and blank lines are ignored.

# Candidate ignore files, anchored. Never a recursive descent: a find
# for .gitignore reaches .claude/worktrees/agent-*/ and judges the
# project by a stale worktree's rules (loom-d061).
ignore_candidates() {
  printf '%s\0' "$ROOT/.gitignore"
  local exclude excl_file
  exclude="$(git -C "$ROOT" rev-parse --git-path info/exclude 2>/dev/null)" || exclude=""
  if [ -n "$exclude" ]; then
    case "$exclude" in /*) ;; *) exclude="$ROOT/$exclude" ;; esac
    printf '%s\0' "$exclude"
  fi
  excl_file="$(git -C "$ROOT" config --get core.excludesFile 2>/dev/null)" || excl_file=""
  if [ -z "$excl_file" ]; then
    excl_file="${XDG_CONFIG_HOME:-$HOME/.config}/git/ignore"
  fi
  # shellcheck disable=SC2088  # matching a literal leading tilde on purpose
  case "$excl_file" in '~/'*) excl_file="$HOME/${excl_file#\~/}" ;; esac
  printf '%s\0' "$excl_file"
}

check_gitignore() {
  local gi
  while IFS= read -r -d '' gi; do
    [ -f "$gi" ] || continue
    while IFS= read -r line || [ -n "$line" ]; do
      # strip leading/trailing whitespace
      line="${line#"${line%%[![:space:]]*}"}"
      line="${line%"${line##*[![:space:]]}"}"
      # skip blank + comment
      [ -z "$line" ] && continue
      case "$line" in \#*) continue ;; esac
      # strip leading slash for normalization (gitignore treats /docs and docs the same when root-anchored)
      local norm="${line#/}"
      # also strip trailing /* or **
      case "$norm" in
        "$DOCS"|"$DOCS"/|"$DOCS"/\*|"$DOCS"/\*\*)
          echo "Signal 1: $DOCS/ matches ignore entry '$line' in $gi"
          return 0
          ;;
      esac
    done <"$gi"
  done < <(ignore_candidates)
  return 1
}

# ---------------------------------------------------------------------
# Signal 2 — docs/ referenced as build / copy target
# ---------------------------------------------------------------------
# We look for the literal token "docs/" (or "docs " followed by a path
# operator) appearing as a write target in any of:
#   - scripts/*.sh
#   - Makefile at root
#   - package.json scripts.* values
#   - pyproject.toml [tool.*] sections
#
# Heuristic: presence of "docs" / "docs/" in those build files is
# strong evidence — these files describe the build, and a docs
# reference inside them is almost always a write/output target.
# We accept some false-positives here in exchange for simplicity;
# false-positives mean "skip/refuse" which is the safe direction.
check_build_targets() {
  # 2a: scripts/*.sh — look for docs/ as a path OR a `=docs` assignment.
  # Per loom-4iu: a line-grain grep over the whole file false-positives on
  # documentation cross-references in shell comments (`# see docs/foo.md`)
  # and echo/printf string literals (`echo "see docs/setup.md"`). Scope
  # the match: skip comment-only lines, and skip echo/printf string lines
  # that lack any write operator (cp / mkdir / install / >). Lines that are
  # neither comments nor pure echo/printf still match on the original
  # patterns.
  if [ -d "$ROOT/scripts" ]; then
    local sh
    while IFS= read -r -d '' sh; do
      if DOCS_RE="$DOCS_RE" awk '
        BEGIN { d = ENVIRON["DOCS_RE"] }
        # skip comment-only lines (optional leading whitespace + #)
        /^[[:space:]]*#/ { next }
        # skip echo/printf lines that lack any write operator
        /(^|[[:space:]])(echo|printf)[[:space:]]/ {
          if ($0 !~ /(cp|mkdir|install|>)/) next
        }
        # `docs/` as a path token (preceded by ws, ", =, /, or line-start)
        $0 ~ ("(^|[[:space:]\"=/])" d "/") { found = 1 }
        # `=docs` or `=docs"` or `="docs"` — assigning bare token (e.g. DOCS=docs)
        $0 ~ ("=(\"|\047)?" d "(\"|\047|/|[[:space:]]|$)") { found = 1 }
        END { exit found ? 0 : 1 }
      ' "$sh" 2>/dev/null; then
        echo "Signal 2: scripts/ build script references docs/ ($sh)"
        return 0
      fi
    done < <(find "$ROOT/scripts" -maxdepth 1 -name '*.sh' -type f -print0 2>/dev/null)
  fi

  # 2b: Makefile at root
  if [ -f "$ROOT/Makefile" ]; then
    if grep -Eq '(^|[[:space:]"=/])'"$DOCS_RE"'(/|[[:space:]]|$)' "$ROOT/Makefile" 2>/dev/null; then
      echo "Signal 2: Makefile references docs/ ($ROOT/Makefile)"
      return 0
    fi
  fi

  # 2c: package.json scripts.*
  # We don't fully parse JSON; a substring match within the file is
  # sufficient for the heuristic, scoped to lines that look like
  # script entries (anything between the "scripts" key and the next })
  # is approximated as "any line containing 'docs' inside package.json".
  if [ -f "$ROOT/package.json" ]; then
    # Scope: only flag if "docs" appears somewhere AND a "scripts" key exists.
    if grep -q '"scripts"' "$ROOT/package.json" 2>/dev/null \
       && grep -Eq '(^|[[:space:]"=/])'"$DOCS_RE"'(/|[[:space:]]|"|$)' "$ROOT/package.json" 2>/dev/null; then
      echo "Signal 2: package.json references docs/ ($ROOT/package.json)"
      return 0
    fi
  fi

  # 2d: pyproject.toml [tool.*]
  if [ -f "$ROOT/pyproject.toml" ]; then
    # Scope: only inside a [tool.*] or build-system section. Approximate
    # with "any 'docs' reference under a [tool" header" — read line-by-line.
    DOCS_RE="$DOCS_RE" awk '
      BEGIN { d = ENVIRON["DOCS_RE"] }
      /^\[/ { in_tool = ($0 ~ /^\[tool\./ || $0 ~ /^\[build-system\]/) }
      in_tool && $0 ~ ("(^|[ \t\"=/])" d "([ \t/\"]|$)") { found = 1 }
      END { exit found ? 0 : 1 }
    ' "$ROOT/pyproject.toml" 2>/dev/null && {
      echo "Signal 2: pyproject.toml [tool.*] references docs/ ($ROOT/pyproject.toml)"
      return 0
    }
  fi

  return 1
}

# ---------------------------------------------------------------------
# Run signals
# ---------------------------------------------------------------------
if reason=$(check_gitignore); then
  echo "$reason"
  exit 0
fi

if reason=$(check_build_targets); then
  echo "$reason"
  exit 0
fi

echo "no generated-docs signal at $ROOT (docs/ appears hand-written)"
exit 1
