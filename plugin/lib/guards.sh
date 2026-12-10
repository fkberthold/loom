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

# _guard_tmp_git ARGS... runs git with none of the hook's repo redirects, for
# a throwaway repo. Git exports GIT_DIR and friends to hooks, and without this
# an init here would rewrite the host repo's config.
_guard_tmp_git() {
  env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR \
    -u GIT_OBJECT_DIRECTORY -u GIT_ALTERNATE_OBJECT_DIRECTORIES \
    -u GIT_PREFIX git "$@"
}

guard_pre_commit() {
  local mode tmp f has_block=0
  local -a hit=()
  mode="$(guard_field bd_mode)"
  tmp="$(mktemp -d)"
  # The exclude block's patterns go to a file that check-ignore reads as its only
  # source. A throwaway repo gives check-ignore somewhere to run. Any failure
  # here refuses the commit, since a check that can't run can't vouch for it.
  if [ -n "$(exclude_patterns 2> /dev/null)" ]; then
    if ! exclude_patterns > "$tmp/block" 2> /dev/null ||
      ! _guard_tmp_git init -q --template= "$tmp/m" > /dev/null 2>&1; then
      rm -rf "$tmp"
      echo "Loom refused this commit. It couldn't load the Guest exclude list to check your staged files." >&2
      return 1
    fi
    has_block=1
  fi
  while IFS= read -r -d '' f; do
    [ -n "$f" ] || continue
    case "$f" in
      .beads | .beads/*) [ "$mode" = host ] && continue; hit+=("$f"); continue ;;
      .claude/workflow.json | .claude/settings.local.json | .claude/rules/loom-* | .claude/requirements.yaml | \
        docs/superpowers | docs/superpowers/* | .superpowers | .superpowers/*)
        hit+=("$f"); continue ;;
    esac
    if [ "$has_block" = 1 ]; then
      # The ./ prefix keeps a staged name like ":!odd" from reading as
      # pathspec magic. check-ignore refuses GIT_LITERAL_PATHSPECS.
      _guard_tmp_git -C "$tmp/m" -c core.excludesFile="$tmp/block" check-ignore -q --no-index -- "./$f" 2> /dev/null
      case $? in
        0) hit+=("$f") ;;
        1) ;;
        *) hit+=("$f (the exclude check failed on it)") ;;
      esac
    fi
  done < <(git diff --cached --name-only -z --diff-filter=ACMR)
  rm -rf "$tmp"
  [ ${#hit[@]} -eq 0 ] && return 0
  {
    echo "Loom refused this commit. These staged files are Loom's:"
    printf '  %s\n' "${hit[@]}"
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
  re='\bloom\b|'"$(_guard_id_regex)"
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
