#!/usr/bin/env bash
# The BEGIN LOOM block in the common dir's info/exclude (loom-4xuv).
# Sourced, never run. Every worktree shares the one file.

EXCLUDE_BEGIN='# BEGIN LOOM (Loom guest mode manages this block)'
EXCLUDE_END='# END LOOM'

exclude_path() {
  git rev-parse --path-format=absolute --git-path info/exclude
}

# exclude_patterns prints the block's pattern lines.
exclude_patterns() {
  local f
  f="$(exclude_path)" || return 1
  [ -f "$f" ] || return 0
  awk '
    /^# BEGIN LOOM/ { inb = 1; next }
    /^# END LOOM/ { inb = 0; next }
    inb && NF { print }
  ' "$f"
}

# _exclude_strip FILE prints FILE without the block.
_exclude_strip() {
  awk '
    /^# BEGIN LOOM/ { inb = 1; next }
    /^# END LOOM/ { inb = 0; next }
    !inb { print }
  ' "$1"
}

exclude_add() {
  local f merged rest
  f="$(exclude_path)" || return 1
  mkdir -p "$(dirname "$f")"
  [ -f "$f" ] || : > "$f"
  merged="$( { exclude_patterns; printf '%s\n' "$@"; } | awk 'NF && !seen[$0]++')"
  rest="$(mktemp)" || return 1
  _exclude_strip "$f" > "$rest"
  {
    cat "$rest"
    printf '%s\n%s\n%s\n' "$EXCLUDE_BEGIN" "$merged" "$EXCLUDE_END"
  } > "$f"
  rm -f "$rest"
}

exclude_remove() {
  local f tmp
  f="$(exclude_path)" || return 1
  [ -f "$f" ] || return 0
  tmp="$(mktemp)" || return 1
  _exclude_strip "$f" > "$tmp"
  cat "$tmp" > "$f"
  rm -f "$tmp"
}
