#!/usr/bin/env bash
# The BEGIN LOOM block in the common dir's info/exclude (loom-4xuv).
# Sourced, never run. Every worktree shares the one file.

EXCLUDE_BEGIN='# BEGIN LOOM (Loom guest mode manages this block)'
EXCLUDE_END='# END LOOM'

exclude_path() {
  git rev-parse --path-format=absolute --git-path info/exclude
}

# A block runs from a BEGIN LOOM line to the next END LOOM line. A BEGIN
# with no END after it isn't a block, so the lines after it stay the user's.

# exclude_patterns prints the block's pattern lines.
exclude_patterns() {
  local f
  f="$(exclude_path)" || return 1
  [ -f "$f" ] || return 0
  awk '
    /^# BEGIN LOOM/ { inb = 1; n = 0; next }
    inb && /^# END LOOM/ { for (i = 1; i <= n; i++) print buf[i]; inb = 0; next }
    inb && NF { buf[++n] = $0 }
  ' "$f"
}

# _exclude_strip FILE prints FILE without the block.
_exclude_strip() {
  awk '
    function flush(  i) { for (i = 1; i <= n; i++) print buf[i]; n = 0 }
    /^# BEGIN LOOM/ { flush(); inb = 1; buf[++n] = $0; next }
    inb && /^# END LOOM/ { n = 0; inb = 0; next }
    inb { buf[++n] = $0; next }
    { print }
    END { flush() }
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
