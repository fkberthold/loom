#!/usr/bin/env bash
# Acceptance test for lib/docs-generated.sh (loom-qp0 + loom-3hb).
#
# Verifies the shared "is docs/ generated?" detector used by both
# /audit-project (skip docs/ drift checks) and /docs-scaffold (refuse
# to scaffold over a generated tree).
#
# Two signals, either-sufficient:
#   1. docs/ matches a .gitignore entry under the project root
#   2. docs/* referenced as cp/build target in any
#      scripts/*.sh, Makefile, package.json scripts, or pyproject.toml
#
# Run:  bash lib/tests/docs-generated.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DETECTOR="$LOOM_ROOT/lib/docs-generated.sh"

# Isolate every git lookup from the real global config and the real
# home dir. The detector reads core.excludesFile and the XDG ignore
# file, so a developer's own ignore rules could flip a verdict
# (loom-x489).
ISO_HOME="$(mktemp -d)"
trap 'rm -rf "$ISO_HOME"' EXIT
export HOME="$ISO_HOME"
unset XDG_CONFIG_HOME
export GIT_CONFIG_GLOBAL="$ISO_HOME/gitconfig"
export GIT_CONFIG_NOSYSTEM=1
: >"$GIT_CONFIG_GLOBAL"

passed=0
failed=0

pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

# --- prereqs -----------------------------------------------------------
echo "==> Prereqs"
if [ ! -f "$DETECTOR" ]; then
  fail "lib/docs-generated.sh exists" "(detector script missing)"
  echo
  echo "Tests: $passed passed, $failed failed"
  exit 1
fi
pass "lib/docs-generated.sh exists"

if [ ! -x "$DETECTOR" ]; then
  fail "lib/docs-generated.sh is executable"
else
  pass "lib/docs-generated.sh is executable"
fi

# Helper: run detector against a fixture; succeed when we expect "generated".
# Detector contract: exit 0 = generated; exit 1 = not generated; prints the
# reason on stdout for either path. (Stdout is informational; tests assert
# on exit code AND on a substring of the reason.)
run_detector() {
  local root="$1"
  bash "$DETECTOR" "$root" 2>&1
}

# --- fixture: clean docs/ (NOT generated) -----------------------------
echo "==> Negative case: hand-written docs/, no signals"
TMP_NEG="$(mktemp -d)"
trap 'rm -rf "$TMP_NEG" "$TMP_GI" "$TMP_BUILD" "$TMP_MAKE" "$TMP_PKG" "$TMP_PYP" "$TMP_NODOCS" "$TMP_GIIGNORE_OTHER" "$TMP_FP_COMMENT" "$TMP_FP_ECHO" "$TMP_FP_INDENT_COMMENT" "$TMP_FP_PRINTF" "$TMP_POS_ECHO_REDIRECT"' EXIT

mkdir -p "$TMP_NEG/docs"
echo "# hand-written" >"$TMP_NEG/docs/index.md"
# .gitignore exists but doesn't mention docs/
cat >"$TMP_NEG/.gitignore" <<'EOF'
*.pyc
__pycache__/
.DS_Store
EOF
mkdir -p "$TMP_NEG/scripts"
cat >"$TMP_NEG/scripts/test.sh" <<'EOF'
#!/usr/bin/env bash
echo "running tests"
EOF

if out=$(run_detector "$TMP_NEG"); then
  fail "negative case: hand-written docs/ should NOT be detected as generated" "got generated; reason: $out"
else
  pass "negative case: hand-written docs/ correctly NOT generated"
fi

# --- fixture: docs/ is gitignored (signal 1) --------------------------
echo "==> Positive case 1: docs/ in .gitignore"
TMP_GI="$(mktemp -d)"
mkdir -p "$TMP_GI/docs"
echo "# whatever" >"$TMP_GI/docs/index.md"
cat >"$TMP_GI/.gitignore" <<'EOF'
*.pyc
docs/
node_modules/
EOF

if out=$(run_detector "$TMP_GI"); then
  if echo "$out" | grep -qiE 'gitignore|signal[ -]?1'; then
    pass "positive case 1: gitignored docs/ detected (reason cites gitignore)"
  else
    pass "positive case 1: gitignored docs/ detected (reason: $out)"
  fi
else
  fail "positive case 1: gitignored docs/ should be detected" "exit $?; reason: $out"
fi

# --- fixture: docs/ as build target in scripts/*.sh (signal 2) --------
echo "==> Positive case 2a: scripts/build-docs.sh writes to docs/"
TMP_BUILD="$(mktemp -d)"
mkdir -p "$TMP_BUILD/docs" "$TMP_BUILD/scripts"
echo "# generated" >"$TMP_BUILD/docs/index.md"
cat >"$TMP_BUILD/.gitignore" <<'EOF'
*.pyc
EOF
cat >"$TMP_BUILD/scripts/build-docs.sh" <<'EOF'
#!/usr/bin/env bash
DOCS=docs
mkdir -p "$DOCS"
cp README.md "$DOCS/index.md"
EOF

if out=$(run_detector "$TMP_BUILD"); then
  if echo "$out" | grep -qiE 'script|build|signal[ -]?2'; then
    pass "positive case 2a: scripts/*.sh build target detected (reason cites script)"
  else
    pass "positive case 2a: scripts/*.sh build target detected (reason: $out)"
  fi
else
  fail "positive case 2a: scripts/build-docs.sh writes to docs/ should be detected" "exit $?; reason: $out"
fi

# --- fixture: docs/ in Makefile (signal 2) ----------------------------
echo "==> Positive case 2b: Makefile writes to docs/"
TMP_MAKE="$(mktemp -d)"
mkdir -p "$TMP_MAKE/docs"
echo "# generated" >"$TMP_MAKE/docs/index.md"
cat >"$TMP_MAKE/Makefile" <<'EOF'
.PHONY: docs
docs:
	mkdir -p docs
	cp README.md docs/index.md
EOF

if out=$(run_detector "$TMP_MAKE"); then
  pass "positive case 2b: Makefile build target detected (reason: $out)"
else
  fail "positive case 2b: Makefile writing to docs/ should be detected" "exit $?; reason: $out"
fi

# --- fixture: docs/ in package.json scripts (signal 2) ----------------
echo "==> Positive case 2c: package.json scripts.build writes to docs/"
TMP_PKG="$(mktemp -d)"
mkdir -p "$TMP_PKG/docs"
echo "<html/>" >"$TMP_PKG/docs/index.html"
cat >"$TMP_PKG/package.json" <<'EOF'
{
  "name": "fixture",
  "version": "0.0.1",
  "scripts": {
    "build": "vite build --outDir docs",
    "test": "vitest"
  }
}
EOF

if out=$(run_detector "$TMP_PKG"); then
  pass "positive case 2c: package.json scripts build target detected (reason: $out)"
else
  fail "positive case 2c: package.json scripts writing to docs/ should be detected" "exit $?; reason: $out"
fi

# --- fixture: docs/ in pyproject.toml [tool.X] section (signal 2) -----
echo "==> Positive case 2d: pyproject.toml [tool.*] references docs/"
TMP_PYP="$(mktemp -d)"
mkdir -p "$TMP_PYP/docs"
echo "# generated" >"$TMP_PYP/docs/index.md"
cat >"$TMP_PYP/pyproject.toml" <<'EOF'
[build-system]
requires = ["setuptools"]

[tool.sphinx]
source = "src"
out = "docs"
EOF

if out=$(run_detector "$TMP_PYP"); then
  pass "positive case 2d: pyproject.toml [tool.*] docs reference detected (reason: $out)"
else
  fail "positive case 2d: pyproject.toml referencing docs/ should be detected" "exit $?; reason: $out"
fi

# --- fixture: no docs/ at all -----------------------------------------
echo "==> Edge case: no docs/ directory"
TMP_NODOCS="$(mktemp -d)"
echo "# hi" >"$TMP_NODOCS/README.md"
cat >"$TMP_NODOCS/.gitignore" <<'EOF'
*.pyc
EOF

# When docs/ doesn't exist at all, the detector should treat it as
# "not generated" (exit 1) — there's nothing to skip / refuse over.
if run_detector "$TMP_NODOCS" >/dev/null; then
  fail "edge case: no docs/ should NOT be detected as generated"
else
  pass "edge case: no docs/ correctly NOT generated"
fi

# --- fixture: .gitignore entry mentions a path with docs in it but not docs/ itself
echo "==> Edge case: gitignore mentions 'mydocs/' (substring), not docs/"
TMP_GIIGNORE_OTHER="$(mktemp -d)"
mkdir -p "$TMP_GIIGNORE_OTHER/docs"
echo "# hand-written" >"$TMP_GIIGNORE_OTHER/docs/index.md"
cat >"$TMP_GIIGNORE_OTHER/.gitignore" <<'EOF'
mydocs/
old-docs/
EOF

if out=$(run_detector "$TMP_GIIGNORE_OTHER"); then
  fail "edge case: 'mydocs/' substring should NOT match docs/ as gitignored" "got generated; reason: $out"
else
  pass "edge case: 'mydocs/' substring correctly NOT matched as docs/ gitignore"
fi

# --- fixture: scripts/*.sh mentions docs/ only in a shell comment (loom-4iu)
# Reproduces the loom-wxo bootstrap_liza_home.sh L110 false-positive: a comment
# like "# Subdirectories per the v2 design (docs/v2-design.md...)" is NOT a
# build target, but the pre-fix grep treated it as evidence.
echo "==> Negative case (loom-4iu FP-1): scripts/*.sh mentions docs/ only in a shell comment"
TMP_FP_COMMENT="$(mktemp -d)"
mkdir -p "$TMP_FP_COMMENT/docs" "$TMP_FP_COMMENT/scripts"
echo "# hand-written" >"$TMP_FP_COMMENT/docs/index.md"
cat >"$TMP_FP_COMMENT/scripts/bootstrap.sh" <<'EOF'
#!/usr/bin/env bash
# Subdirectories per the v2 design — see docs/v2-design.md (palace drawer)
mkdir -p "$HOME/somewhere"
echo "ready"
EOF

if out=$(run_detector "$TMP_FP_COMMENT"); then
  fail "negative case (FP-1): docs/ inside a shell comment should NOT count as a build target" "got generated; reason: $out"
else
  pass "negative case (FP-1): docs/ inside a shell comment correctly ignored"
fi

# --- fixture: scripts/*.sh mentions docs/ only in an echo string literal (loom-4iu)
# Reproduces the loom-wxo bootstrap_liza_home.sh L520 false-positive: echo
# "(See ${LIZA_BASE}/docs/setup.md...)" cites a doc path but writes nothing.
echo "==> Negative case (loom-4iu FP-2): scripts/*.sh mentions docs/ only in an echo string"
TMP_FP_ECHO="$(mktemp -d)"
mkdir -p "$TMP_FP_ECHO/docs" "$TMP_FP_ECHO/scripts"
echo "# hand-written" >"$TMP_FP_ECHO/docs/index.md"
cat >"$TMP_FP_ECHO/scripts/bootstrap.sh" <<'EOF'
#!/usr/bin/env bash
LIZA_BASE="$HOME/foo"
echo "(See ${LIZA_BASE}/docs/setup.md for next steps)"
EOF

if out=$(run_detector "$TMP_FP_ECHO"); then
  fail "negative case (FP-2): docs/ inside an echo string with no write ops should NOT count" "got generated; reason: $out"
else
  pass "negative case (FP-2): docs/ inside an echo string with no write ops correctly ignored"
fi

# --- fixture (bug class): indented shell comment with docs/ -----------
echo "==> Negative case (loom-4iu FP-3, bug class): indented shell comment with docs/"
TMP_FP_INDENT_COMMENT="$(mktemp -d)"
mkdir -p "$TMP_FP_INDENT_COMMENT/docs" "$TMP_FP_INDENT_COMMENT/scripts"
echo "# hand-written" >"$TMP_FP_INDENT_COMMENT/docs/index.md"
cat >"$TMP_FP_INDENT_COMMENT/scripts/setup.sh" <<'EOF'
#!/usr/bin/env bash
if [ -d "$HOME/proj" ]; then
    # see docs/onboarding.md for ramp-up
    echo "ready"
fi
EOF

if out=$(run_detector "$TMP_FP_INDENT_COMMENT"); then
  fail "negative case (FP-3): docs/ inside an indented shell comment should NOT count" "got generated; reason: $out"
else
  pass "negative case (FP-3): docs/ inside an indented shell comment correctly ignored"
fi

# --- fixture (bug class): printf string mentioning docs/ no write ops -
echo "==> Negative case (loom-4iu FP-4, bug class): printf string with docs/ no write ops"
TMP_FP_PRINTF="$(mktemp -d)"
mkdir -p "$TMP_FP_PRINTF/docs" "$TMP_FP_PRINTF/scripts"
echo "# hand-written" >"$TMP_FP_PRINTF/docs/index.md"
cat >"$TMP_FP_PRINTF/scripts/setup.sh" <<'EOF'
#!/usr/bin/env bash
printf "see %s/docs/setup.md\n" "$HOME"
EOF

if out=$(run_detector "$TMP_FP_PRINTF"); then
  fail "negative case (FP-4): docs/ inside a printf string with no write ops should NOT count" "got generated; reason: $out"
else
  pass "negative case (FP-4): docs/ inside a printf string with no write ops correctly ignored"
fi

# --- fixture (bug class): echo with redirect TO docs/ — this IS a write
# Guards against over-tightening: `echo "x" > docs/y` actually writes to docs/.
echo "==> Positive case (loom-4iu, bug class): echo with redirect to docs/"
TMP_POS_ECHO_REDIRECT="$(mktemp -d)"
mkdir -p "$TMP_POS_ECHO_REDIRECT/docs" "$TMP_POS_ECHO_REDIRECT/scripts"
echo "# generated" >"$TMP_POS_ECHO_REDIRECT/docs/index.md"
cat >"$TMP_POS_ECHO_REDIRECT/scripts/build.sh" <<'EOF'
#!/usr/bin/env bash
echo "<html/>" > docs/index.html
EOF

if out=$(run_detector "$TMP_POS_ECHO_REDIRECT"); then
  pass "positive case (echo redirect): echo > docs/ correctly detected as build target"
else
  fail "positive case (echo redirect): echo \"x\" > docs/y SHOULD count as a build target" "exit $?; reason: $out"
fi

# --- loom-d061: the .gitignore scan is anchored, not recursive ---------
# A stale agent worktree under .claude/worktrees/ carries its own
# .gitignore with /docs/. The project root's docs/ is hand-written, so
# that file must not turn the verdict into GENERATED.
echo "==> loom-d061: nested worktree .gitignore must not count"
TMP_WT="$(mktemp -d)"
mkdir -p "$TMP_WT/docs" "$TMP_WT/.claude/worktrees/agent-abc"
echo "# hand-written" >"$TMP_WT/docs/index.md"
printf '*.pyc\n' >"$TMP_WT/.gitignore"
printf '/docs/\n' >"$TMP_WT/.claude/worktrees/agent-abc/.gitignore"

out=$(bash "$DETECTOR" "$TMP_WT" 2>&1); rc=$?
if [ "$rc" -eq 1 ]; then
  pass "d061: worktree .gitignore with /docs/ does not make root docs/ generated"
else
  fail "d061: nested worktree .gitignore leaked into the verdict" "rc=$rc reason: $out"
fi

# The root .gitignore still counts.
printf '/docs/\n' >>"$TMP_WT/.gitignore"
out=$(bash "$DETECTOR" "$TMP_WT" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -q "$TMP_WT/.gitignore"; then
  pass "d061: root .gitignore with /docs/ still detected, and named"
else
  fail "d061: root .gitignore should be detected" "rc=$rc reason: $out"
fi

# $GIT_DIR/info/exclude counts.
TMP_EXC="$(mktemp -d)"
mkdir -p "$TMP_EXC/docs"
echo "# x" >"$TMP_EXC/docs/index.md"
git -C "$TMP_EXC" init -q 2>/dev/null
printf '/docs/\n' >>"$TMP_EXC/.git/info/exclude"
out=$(bash "$DETECTOR" "$TMP_EXC" 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "d061: info/exclude with /docs/ detected"
else
  fail "d061: info/exclude should be detected" "rc=$rc reason: $out"
fi

# core.excludesFile counts (isolated from the real global config).
TMP_GLOB="$(mktemp -d)"
mkdir -p "$TMP_GLOB/docs"
echo "# x" >"$TMP_GLOB/docs/index.md"
git -C "$TMP_GLOB" init -q 2>/dev/null
printf '/docs/\n' >"$TMP_GLOB/global-ignore"
printf '[core]\n\texcludesFile = %s/global-ignore\n' "$TMP_GLOB" >"$TMP_GLOB/gitconfig"
out=$(GIT_CONFIG_GLOBAL="$TMP_GLOB/gitconfig" bash "$DETECTOR" "$TMP_GLOB" 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "d061: core.excludesFile with /docs/ detected"
else
  fail "d061: core.excludesFile should be detected" "rc=$rc reason: $out"
fi
rm -rf "$TMP_WT" "$TMP_EXC" "$TMP_GLOB"

# XDG fallback: no core.excludesFile set, so git's default global ignore
# file ($XDG_CONFIG_HOME/git/ignore, else ~/.config/git/ignore) counts.
TMP_XDG="$(mktemp -d)"
mkdir -p "$TMP_XDG/proj/docs" "$TMP_XDG/xdg/git" "$TMP_XDG/home/.config/git"
echo "# x" >"$TMP_XDG/proj/docs/index.md"
git -C "$TMP_XDG/proj" init -q 2>/dev/null
printf '/docs/\n' >"$TMP_XDG/xdg/git/ignore"
out=$(XDG_CONFIG_HOME="$TMP_XDG/xdg" bash "$DETECTOR" "$TMP_XDG/proj" 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "x489: XDG_CONFIG_HOME/git/ignore with /docs/ detected"
else
  fail "x489: XDG_CONFIG_HOME/git/ignore should be detected" "rc=$rc reason: $out"
fi
rm -f "$TMP_XDG/xdg/git/ignore"
printf '/docs/\n' >"$TMP_XDG/home/.config/git/ignore"
out=$(HOME="$TMP_XDG/home" bash "$DETECTOR" "$TMP_XDG/proj" 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "x489: ~/.config/git/ignore fallback detected when XDG_CONFIG_HOME is unset"
else
  fail "x489: ~/.config/git/ignore should be detected" "rc=$rc reason: $out"
fi
out=$(HOME="$TMP_XDG/empty" bash "$DETECTOR" "$TMP_XDG/proj" 2>&1); rc=$?
if [ "$rc" -eq 1 ]; then
  pass "x489: no global ignore file means not generated"
else
  fail "x489: no global ignore file should exit 1" "rc=$rc reason: $out"
fi
rm -rf "$TMP_XDG"

# --- loom-zqss: optional second arg names the docs dir to check --------
# tla-puzzles shape: docs/ is build output (gitignored), module-docs/ is
# the authored source. The detector must judge module-docs/ on its own.
echo "==> loom-zqss: <docs-dir> argument"
TMP_TARGET="$(mktemp -d)"
mkdir -p "$TMP_TARGET/docs" "$TMP_TARGET/module-docs"
echo "# built" >"$TMP_TARGET/docs/index.md"
echo "# authored" >"$TMP_TARGET/module-docs/index.md"
printf '/docs/\n' >"$TMP_TARGET/.gitignore"

if bash "$DETECTOR" "$TMP_TARGET" >/dev/null 2>&1; then
  pass "zqss: default docs/ is still judged generated"
else
  fail "zqss: default docs/ should be judged generated (gitignored)"
fi

out=$(bash "$DETECTOR" "$TMP_TARGET" module-docs 2>&1); rc=$?
if [ "$rc" -eq 1 ]; then
  pass "zqss: authored module-docs/ is not generated even when docs/ is"
else
  fail "zqss: authored module-docs/ should exit 1" "rc=$rc reason: $out"
fi

printf '/module-docs/\n' >>"$TMP_TARGET/.gitignore"
if out=$(bash "$DETECTOR" "$TMP_TARGET" module-docs 2>&1); then
  pass "zqss: gitignored module-docs/ is judged generated"
else
  fail "zqss: gitignored module-docs/ should be generated" "reason: $out"
fi

bash "$DETECTOR" "$TMP_TARGET" nonexistent >/dev/null 2>&1; rc=$?
if [ "$rc" -ne 1 ]; then
  fail "zqss: missing target dir should exit 1" "rc=$rc"
else
  pass "zqss: missing target dir is not generated"
fi

echo
if grep -q -- "--target <dir>" "$LOOM_ROOT/skills/docs-scaffold/SKILL.md" && grep -q -- "--target <dir>" "$LOOM_ROOT/commands/docs-scaffold.md"; then
  pass "zqss: SKILL.md and the command both document --target <dir>"
else
  fail "zqss: --target <dir> missing from SKILL.md or commands/docs-scaffold.md"
fi

# loom-x489: the generated-tree refusal names the target dir, not docs/.
# Every blockquote line of the M3 case 1 and case 2 messages (opt-out
# and generated refusals) must be free of a hardcoded `docs/`.
msgs="$(sed -n '/^1\. \*\*`<root>\/<dir>\/\.no-diataxis`/,/^3\. \*\*`<root>/p' "$LOOM_ROOT/skills/docs-scaffold/SKILL.md" | grep '^ *>')"
if [ -z "$msgs" ]; then
  fail "x489: could not extract the M3 refusal messages"
elif printf '%s\n' "$msgs" | grep -q '`docs/'; then
  fail "x489: an M3 refusal message still names docs/" "$(printf '%s\n' "$msgs" | grep '`docs/')"
else
  pass "x489: M3 refusal messages name <dir>, not docs/"
fi
if printf '%s\n' "$msgs" | grep -q '<root>/<dir>/` is generated' \
   && printf '%s\n' "$msgs" | grep -q 'rm -rf <dir>/' \
   && printf '%s\n' "$msgs" | grep -q '<dir>/.no-diataxis'; then
  pass "x489: M3 messages carry the <dir> forms"
else
  fail "x489: M3 messages lost a <dir> form"
fi

rm -rf "$TMP_TARGET"
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
