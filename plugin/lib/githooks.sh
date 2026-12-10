#!/usr/bin/env bash
# Loom's git hook shims: install, chain, remove, status, run (loom-4xuv).
# Sourced, never run.

_GITHOOKS_DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
# shellcheck source=guards.sh
. "$_GITHOOKS_DIR/guards.sh"

GITHOOKS_ALL="pre-commit commit-msg pre-push"

githooks_dir() {
  git rev-parse --path-format=absolute --git-path hooks
}

_githooks_is_shim() {
  [ -f "$1" ] && grep -q 'loom-shim v1' "$1"
}

# _githooks_shim STATE LOOM_BIN NAME prints the shim text.
_githooks_shim() {
  cat <<SHIM
#!/usr/bin/env bash
# loom-shim v1. Loom manages this file. \`loom off\` removes it.
LOOM_BIN='$2'
export LOOM_STATE_AT_INSTALL='$1'
if [ -x "\$LOOM_BIN" ]; then exec "\$LOOM_BIN" git-hook $3 "\$@"; fi
if [ -x "\$HOME/.local/bin/loom" ]; then exec "\$HOME/.local/bin/loom" git-hook $3 "\$@"; fi
echo "Loom's CLI is missing at \$LOOM_BIN." >&2
if [ "\$LOOM_STATE_AT_INSTALL" = guest ]; then
  echo "Guest guards can't run, so this is refused. Restore the CLI or delete \$0." >&2
  exit 1
fi
[ -x "\$0.loom-chained" ] && exec "\$0.loom-chained" "\$@"
exit 0
SHIM
}

# _githooks_outside_common DIR succeeds when DIR isn't inside this repo's own
# common git dir. A shared hooks folder (a global core.hooksPath, a folder in
# the work tree, a sibling worktree's tree) would hold shims that fire in
# checkouts that never went Guest or got committed by a careless add.
_githooks_outside_common() {
  local dir="$1" common
  common="$(git rev-parse --path-format=absolute --git-common-dir 2> /dev/null)" || return 0
  # Fail closed: an empty resolution is never a match, since "/" fits "/*".
  common="$(_githooks_realpath "$common")" || return 0
  dir="$(_githooks_realpath "$dir")" || return 0
  case "$dir/" in "$common"/*) return 1 ;; esac
  return 0
}

# _githooks_realpath PATH prints PATH resolved through symlinks. It fails when
# PATH is empty, or python3 can't resolve it or prints nothing. python3 is
# already required, and realpath -m isn't portable (BSD and busybox lack it).
_githooks_realpath() {
  local out
  # An empty path would resolve to the cwd.
  [ -n "$1" ] || return 1
  out="$(python3 -I -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$1" 2> /dev/null)" || return 1
  [ -n "$out" ] || return 1
  printf '%s\n' "$out"
}

# _githooks_is_bd_dir DIR succeeds when DIR is this work tree's own
# .beads/hooks, the folder bd points core.hooksPath at (loom-atwe). It is
# the one hooks folder outside the git dir that Loom writes into, and only
# for an Adopted repo. The shim goes in front, bd's script moves to
# NAME.loom-chained and runs first, so both fire. Guest mode never gets
# here, since a Guest repo's hooks folder must stay out of the work tree.
_githooks_is_bd_dir() {
  local top want got
  top="$(git rev-parse --show-toplevel 2> /dev/null)" || return 1
  want="$(_githooks_realpath "$top/.beads/hooks")" || return 1
  got="$(_githooks_realpath "$1")" || return 1
  [ "$want" = "$got" ]
}

githooks_install() {
  local state="$1" bin="$2" dir name want hook common
  shift 2
  dir="$(githooks_dir)" || return 1
  if _githooks_outside_common "$dir" && ! { [ "$state" = adopted ] && _githooks_is_bd_dir "$dir"; }; then
    echo "The hooks folder $dir is outside this repo's own git dir, so Loom won't write into it. The guards stay missing here." >&2
    return 1
  fi
  if [ "$state" = guest ]; then
    common="$(git rev-parse --path-format=absolute --git-common-dir 2> /dev/null)"
    if [ "$(basename "$common")" != .git ]; then
      echo "Guest mode needs a regular checkout, and $common isn't a .git folder. The guards stay missing here." >&2
      return 1
    fi
  fi
  mkdir -p "$dir"
  for name in "$@"; do
    hook="$dir/$name"
    want="$(_githooks_shim "$state" "$bin" "$name")"
    if _githooks_is_shim "$hook"; then
      if [ "$(cat "$hook")" = "$want" ] && [ -x "$hook" ]; then
        echo "ok: $name"
        continue
      fi
    elif [ -e "$hook" ]; then
      if [ -e "$hook.loom-chained" ] && grep -q 'BEGIN BEADS INTEGRATION' "$hook"; then
        # bd rewrote its hook over our shim. It is the new bd hook, so it
        # replaces the stale chain (loom-atwe).
        mv -f "$hook" "$hook.loom-chained"
      elif [ -e "$hook.loom-chained" ]; then
        echo "Both $name and $name.loom-chained exist in $dir. Loom won't overwrite either." >&2
        return 1
      fi
      mv "$hook" "$hook.loom-chained"
    fi
    printf '%s\n' "$want" > "$hook"
    chmod +x "$hook"
    echo "changed: $name"
  done
  for name in "$@"; do _githooks_warn_ignored "$state" "$dir" "$dir/$name"; done
}

# _githooks_warn_ignored STATE DIR HOOK: a git-ignored chain file never
# reaches a clone, which would get the shim and no bd hook behind it.
_githooks_warn_ignored() {
  [ "$1" = adopted ] && _githooks_is_bd_dir "$2" && [ -e "$3.loom-chained" ] || return 0
  if git check-ignore -q "$3.loom-chained" 2> /dev/null; then
    echo "warning: $3.loom-chained is git-ignored, so a clone won't get bd's hook behind Loom's. Un-ignore it and commit it."
  fi
}

githooks_remove() {
  local dir name hook
  dir="$(githooks_dir)" || return 1
  for name in $GITHOOKS_ALL; do
    hook="$dir/$name"
    if _githooks_is_shim "$hook"; then
      rm -f "$hook"
    fi
    if [ ! -e "$hook" ] && [ -e "$hook.loom-chained" ]; then
      mv "$hook.loom-chained" "$hook"
    fi
  done
}

githooks_status() {
  local state="$1" dir name rc=0 expected
  case "$state" in
    guest) expected="$GITHOOKS_ALL" ;;
    adopted) expected="pre-commit" ;;
    *) return 0 ;;
  esac
  dir="$(githooks_dir)" || return 1
  for name in $expected; do
    if _githooks_is_shim "$dir/$name"; then
      echo "$name ok"
    else
      echo "$name missing"
      rc=1
    fi
  done
  return $rc
}

# githooks_run NAME [args]: the chained hook first, then the state's guard.
# An Adopted pre-commit then regenerates the requirements rules file.
githooks_run() {
  local name="$1" dir chained input="" rc state fn
  shift
  dir="$(githooks_dir)" || return 0
  chained="$dir/$name.loom-chained"
  if [ "$name" = pre-push ]; then
    input="$(mktemp)"
    cat > "$input"
  fi
  if [ ! -e "$chained" ] && _githooks_is_bd_dir "$dir"; then
    echo "Loom: bd's $name hook is missing behind Loom's ($chained). Run loom adopt again, or bd hooks install --beads and then loom adopt." >&2
  fi
  if [ -x "$chained" ]; then
    if [ -n "$input" ]; then "$chained" "$@" < "$input"; else "$chained" "$@"; fi
    rc=$?
    if [ $rc -ne 0 ]; then
      [ -n "$input" ] && rm -f "$input"
      return $rc
    fi
  fi
  LOOM_STATE_JSON="$(python3 -I "$_GITHOOKS_DIR/../spine/state.py" "$PWD" 2> /dev/null)"
  export LOOM_STATE_JSON
  state="$(printf '%s' "$LOOM_STATE_JSON" | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("name",""))' 2> /dev/null)"
  rc=0
  if [ "${LOOM_STATE_AT_INSTALL:-}" = guest ] && [ "$state" != guest ]; then
    echo "Loom can't confirm the repo state, and the guard at $dir/$name was installed for Guest mode. Run loom off or delete that file." >&2
    [ -n "$input" ] && rm -f "$input"
    return 1
  fi
  if [ "$state" = guest ]; then
    fn="guard_${name//-/_}"
    if [ -n "$input" ]; then "$fn" "$@" < "$input"; else "$fn" "$@"; fi
    rc=$?
  elif [ "$state" = adopted ] && [ "$name" = pre-commit ]; then
    python3 -I "$_GITHOOKS_DIR/../intent/precommit.py"
    rc=$?
  fi
  [ -n "$input" ] && rm -f "$input"
  return $rc
}
