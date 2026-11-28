#!/usr/bin/env bash
# Guest guards for pre-commit, commit-msg and pre-push (loom-4xuv).
# Sourced, never run. They read the repo state from $LOOM_STATE_JSON,
# which githooks_run sets from state.py.

_GUARDS_DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
# shellcheck source=exclude.sh
. "$_GUARDS_DIR/exclude.sh"

# guard_field NAME prints guest.NAME from $LOOM_STATE_JSON, or nothing.
guard_field() {
  printf '%s' "${LOOM_STATE_JSON:-}" | python3 -I -c '
import json, sys
try:
    v = json.load(sys.stdin).get("guest", {}).get(sys.argv[1])
except ValueError:
    v = None
print("" if v is None else v)
' "$1"
}

# Loom bead ids, and the personal workspace prefix when there is one.
_guard_id_regex() {
  local re='\bloom-[a-z0-9]{3,5}(\.[0-9]+)*\b' prefix
  prefix="$(guard_field bd_prefix)"
  if [ -n "$prefix" ]; then
    prefix="$(printf '%s' "$prefix" | sed 's/[][\.*^$+?(){}|/]/\\&/g')"
    re="$re|\\b$prefix-[a-z0-9]+"
  fi
  printf '%s' "$re"
}

guard_pre_commit() {
  local mode tmp hit="" f pat
  mode="$(guard_field bd_mode)"
  tmp="$(mktemp -d)"
  git -c core.quotepath=off diff --cached --name-only --diff-filter=ACMR > "$tmp/staged"
  # The exclude block's patterns, matched by a throwaway repo that has only them.
  git init -q "$tmp/m" 2> /dev/null
  exclude_patterns > "$tmp/m/.git/info/exclude" 2> /dev/null
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    case "$f" in
      .beads/*) [ "$mode" = host ] && continue; hit="$hit$f"$'\n'; continue ;;
      .claude/workflow.json | .claude/rules/loom-* | .claude/requirements.yaml | docs/superpowers/* | .superpowers/*)
        hit="$hit$f"$'\n'; continue ;;
    esac
    if [ -s "$tmp/m/.git/info/exclude" ]; then
      pat="$(env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE git -C "$tmp/m" -c core.excludesFile=/dev/null check-ignore --no-index -- "$f" 2> /dev/null)"
      [ -n "$pat" ] && hit="$hit$f"$'\n'
    fi
  done < "$tmp/staged"
  rm -rf "$tmp"
  [ -z "$hit" ] && return 0
  {
    echo "Loom refused this commit. These staged files are Loom's:"
    printf '%s' "$hit" | sed 's/^/  /'
    echo "Guest mode keeps Loom's files out of this repo. Unstage them with git restore --staged <file>."
  } >&2
  return 1
}

guard_commit_msg() {
  local file="$1" body re m
  [ -f "$file" ] || return 0
  body="$(grep -Ev '^#|^Co-Authored-By:|^Claude-Session:|Generated with \[Claude Code\]' "$file")"
  re='\bloom\b|\bsuperpowers\b|\bbeadpowers\b|'"$(_guard_id_regex)"
  m="$(printf '%s\n' "$body" | grep -Eio "$re" | head -1)"
  [ -z "$m" ] && return 0
  {
    echo "Loom refused this commit message. It names \"$m\"."
    echo "Guest mode keeps Loom out of this repo's history. Reword the message and commit again."
  } >&2
  return 1
}

# guard_pre_push reads git's pre-push lines on stdin.
guard_pre_push() {
  local re lsha rref name bad=""
  re="$(_guard_id_regex)"
  while read -r _ lsha rref _; do
    [ -n "$rref" ] || continue
    case "$lsha" in *[!0]*) ;; *) continue ;; esac # a delete is always fine
    name="${rref#refs/heads/}"
    name="${name#refs/tags/}"
    if printf '%s\n' "$name" | grep -Eiq "$re"; then
      bad="$bad  $name"$'\n'
    fi
  done
  [ -z "$bad" ] && return 0
  {
    echo "Loom refused this push. These remote names carry a Loom or personal bead ID:"
    printf '%s' "$bad"
    echo "Guest mode keeps Loom out of the host repo. Rename the branch and push again."
  } >&2
  return 1
}
