# shellcheck shell=bash
# lib/tests/tool-preflight.sh: shared tool checks for loom's test suite (loom-fu1p).
#
# Sourced by script/test (the preflight) and by test files that need a
# tool (so running one file directly also refuses). Not a test itself,
# so script/test's *.test.sh glob skips it.
#
# A missing tool is a failure, never a SKIP that passes (loom-REQ-61).
# The explicit opt-out is LOOM_TEST_ALLOW_MISSING=<tool,...>, named per
# tool. An allowed-missing tool prints a loud SKIP line and the caller
# moves on.
#
# Tool names: mkdocs, mkdocs-material, mkdocs-include-markdown-plugin,
# yq (mikefarah v4), jq, shellcheck, bd, git, python3, zsh, jsonschema
# and pyyaml (the last two are python3 modules).
#
# Functions:
#   loom_tool_ok <tool>          0 when the tool is present and usable
#   loom_tool_allowed <tool>     0 when LOOM_TEST_ALLOW_MISSING names it
#   loom_tool_hint <tool>        the install command for this machine
#   loom_tools_preflight <tool>...
#                                one line per missing tool, 1 if any
#                                missing and not allowed
#   loom_test_require <tool>     0 if present. If missing and allowed,
#                                prints SKIP and returns 1. If missing
#                                and not allowed, prints FAIL and exits 1.

_loom_mkdocs_python() {
  local m sb first second
  m=$(command -v mkdocs 2>/dev/null) || return 1
  sb=$(head -n 1 "$m" 2>/dev/null)
  case "$sb" in
    '#!'*python*)
      sb=${sb#'#!'}
      # shellcheck disable=SC2086
      set -- $sb
      first=${1:-}
      second=${2:-}
      case "$first" in
        */env) echo "$second" ;;
        *) echo "$first" ;;
      esac
      ;;
    *) echo python3 ;;
  esac
}

loom_tool_ok() {
  local py
  case "$1" in
    yq)
      command -v yq >/dev/null 2>&1 || return 1
      yq --version 2>&1 | grep -q 'mikefarah' || return 1
      yq --version 2>&1 | grep -qE 'version v?4\.' ;;
    mkdocs-material)
      command -v mkdocs >/dev/null 2>&1 || return 1
      py=$(_loom_mkdocs_python) || return 1
      "$py" -c 'import material' >/dev/null 2>&1 ;;
    mkdocs-include-markdown-plugin)
      command -v mkdocs >/dev/null 2>&1 || return 1
      py=$(_loom_mkdocs_python) || return 1
      "$py" -c 'import mkdocs_include_markdown_plugin' >/dev/null 2>&1 ;;
    jsonschema)
      command -v python3 >/dev/null 2>&1 && python3 -c 'import jsonschema' >/dev/null 2>&1 ;;
    pyyaml)
      command -v python3 >/dev/null 2>&1 && python3 -c 'import yaml' >/dev/null 2>&1 ;;
    *) command -v "$1" >/dev/null 2>&1 ;;
  esac
}

loom_tool_allowed() {
  case ",${LOOM_TEST_ALLOW_MISSING:-}," in
    *",$1,"*) return 0 ;;
    *) return 1 ;;
  esac
}

loom_tool_hint() {
  case "$1" in
    mkdocs) echo "uv tool install mkdocs --with mkdocs-material --with mkdocs-include-markdown-plugin" ;;
    mkdocs-material|mkdocs-include-markdown-plugin)
      echo "uv tool install --force mkdocs --with mkdocs-material --with mkdocs-include-markdown-plugin" ;;
    yq) echo "add yq-go (mikefarah v4) to your NixOS user packages" ;;
    jq) echo "add jq to your NixOS user packages" ;;
    shellcheck) echo "download the release binary into ~/.local/bin (see 'Developing loom' in README.md)" ;;
    bd) echo "download the release binary into ~/.local/bin (https://github.com/steveyegge/beads)" ;;
    git) echo "add git to your NixOS user packages" ;;
    zsh) echo "add zsh to your NixOS user packages" ;;
    python3) echo "add python3 to your NixOS user packages (python3.withPackages with jsonschema and pyyaml)" ;;
    jsonschema|pyyaml) echo "add $1 to your NixOS python3.withPackages list" ;;
    *) echo "install $1 and put it on PATH" ;;
  esac
}

loom_tools_preflight() {
  local t bad=0
  for t in "$@"; do
    loom_tool_ok "$t" && continue
    if loom_tool_allowed "$t"; then
      echo "SKIP (allowed by LOOM_TEST_ALLOW_MISSING): $t is missing" >&2
    else
      echo "MISSING: $t. Install: $(loom_tool_hint "$t")" >&2
      bad=1
    fi
  done
  return "$bad"
}

loom_test_require() {
  loom_tool_ok "$1" && return 0
  if loom_tool_allowed "$1"; then
    echo "  SKIP (allowed by LOOM_TEST_ALLOW_MISSING): $1 is missing"
    return 1
  fi
  echo "  FAIL: $1 is missing. Install: $(loom_tool_hint "$1")"
  echo "  (opt out for one run with LOOM_TEST_ALLOW_MISSING=$1)"
  exit 1
}
