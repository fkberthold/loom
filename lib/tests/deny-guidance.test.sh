#!/usr/bin/env bash
# Every deny guides, never flatly refuses (loom-1n9g, loom-REQ-64).
#
# Owner rule: a block gives the route to what the agent was trying, or the
# rules file to read, plus a way to report a block it thinks is wrong. The
# spine owns the report line (a file-a-bead footer on every deny). Each
# check owns its route.
#
#   1. Footer. A fixture check that exits 2 with a bare "no" must still
#      reach the agent with the file-a-bead line, for a main session, a
#      worker and a crashed fail-closed check. PostToolUse too.
#   2. Guidance. Every literal deny string in plugin/checks and plugin/guards
#      (plus the message builders they call) carries a route marker or a
#      rules pointer, and stays under 300 characters. A deny built from a
#      raw exception with no literal at all fails.
#   3. Legacy. Any hooks/*.sh that exits 2 carries the file-a-bead line,
#      since the spine footer never reaches it.
#
# Allowlist for part 2: plugin/checks/05-loom-state-guard.py,
# plugin/checks/10-intent-apply-gate.py, plugin/guards/record_guard.py and
# plugin/intent/gate.py are being rewritten by another bead at the same
# time. The spine footer still covers them. Drop them from ALLOW once that
# rewrite lands.
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DISPATCH="$LOOM_ROOT/plugin/spine/dispatch.py"
FIX="$LOOM_ROOT/lib/tests/fixtures/spine/checks"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

# setup NAME -> fresh HOME, adopted REPO, empty plugin/checks
setup() {
  T="$TMP/$1"
  mkdir -p "$T/home" "$T/repo/.git" "$T/repo/.claude" "$T/plugin/checks"
  export HOME="$T/home"
  unset CLAUDE_ENV_FILE
  REPO="$(cd "$T/repo" && pwd -P)"
  echo '{"state":"adopted"}' > "$REPO/.claude/workflow.json"
  export CLAUDE_PLUGIN_ROOT="$T/plugin"
}

# bare_check EVENT -> a check that denies with a bare "no"
bare_check() {
  cat > "$T/plugin/checks/10-bare-no.sh" <<CHK
#!/usr/bin/env bash
# check: bare-no
# event: $1
# tools: Bash
# match: command ^echo bare-no
# fail: closed
# reason: Proves the spine adds the file-a-bead footer to a flat refusal.
# added: 2026-12-10, loom-1n9g
echo "no" >&2
exit 2
CHK
  chmod +x "$T/plugin/checks/10-bare-no.sh"
}

payload() { # payload COMMAND [extra-json-members]
  python3 -I - "$@" <<PY
import json, sys
p = {"cwd": "$REPO", "session_id": "s1", "tool_name": "Bash",
     "tool_input": {"command": sys.argv[1]}}
if len(sys.argv) > 2:
    p.update(json.loads(sys.argv[2]))
print(json.dumps(p))
PY
}

run() { # run EVENT JSON -> RC, OUT, ERR
  printf '%s' "$2" | python3 -I "$DISPATCH" "$1" > "$T/out" 2> "$T/err"
  RC=$?
  OUT="$(cat "$T/out")"
  ERR="$(cat "$T/err")"
}

echo "1. spine footer"
setup main
bare_check PreToolUse
run PreToolUse "$(payload 'echo bare-no')"
check "main: denied" '[ "$RC" = 2 ]'
check "main: file-a-bead line" 'printf "%s" "$ERR" | grep -q "file a bead"'
check "main: names bd create" 'printf "%s" "$ERR" | grep -q "bd create"'
check "main: keeps loom allow" 'printf "%s" "$ERR" | grep -q "loom allow bare-no"'

setup worker
bare_check PreToolUse
run PreToolUse "$(payload 'echo bare-no' '{"agent_id":"a1"}')"
check "worker: denied" '[ "$RC" = 2 ]'
check "worker: file-a-bead line" 'printf "%s" "$ERR" | grep -q "file a bead"'
check "worker: the main session files it" 'printf "%s" "$ERR" | grep -q "main session can file a bead"'
check "worker: not told to run bd create" '! printf "%s" "$ERR" | grep -q "bd create"'

setup crash
cp "$FIX"/30-fixture-crash-closed.sh "$T/plugin/checks/"
run PreToolUse "$(payload 'echo loom-fixture-crash')"
check "crash main: denied" '[ "$RC" = 2 ]'
check "crash main: file-a-bead line" 'printf "%s" "$ERR" | grep -q "file a bead"'
check "crash main: says retry once" 'printf "%s" "$ERR" | grep -q "Retry once"'
run PreToolUse "$(payload 'echo loom-fixture-crash' '{"agent_id":"a1"}')"
check "crash worker: file-a-bead line" 'printf "%s" "$ERR" | grep -q "file a bead"'

setup post
bare_check PostToolUse
run PostToolUse "$(payload 'echo bare-no')"
check "post: reason carries the footer" 'printf "%s" "$OUT" | python3 -I -c "
import json,sys
r=json.load(sys.stdin)[\"reason\"]
assert r.startswith(\"no\") and \"file a bead\" in r, r"'

echo "2. every check's deny text guides"
SCAN_OUT="$(python3 -I - "$LOOM_ROOT" <<'PY'
import ast, glob, os, re, sys

root = sys.argv[1]
ALLOW = {  # in rework under another bead, see the header comment
    "plugin/checks/05-loom-state-guard.py",
    "plugin/checks/10-intent-apply-gate.py",
    "plugin/guards/record_guard.py",
}
# Functions that build a deny line a check passes on. Every string they
# return is a deny template.
BUILDERS = {
    "down_line": "plugin/memory/recovery.py",
    "tooling_violation": "plugin/guards/constitution.py",
}
MARK = re.compile(r"`[^`]+`|\b(Use|Run|Fix|Save|Bring|Try|Retry|Restart) |"
                  r"\bsee |Source: |\.md\b")
LIMIT = 300
bad = []


def consts(node, names):
    """The literal text inside an expression. Resolves module-level names."""
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
        elif isinstance(n, ast.Name) and n.id in names:
            out.append(names[n.id])
    return "".join(out).replace("\n", " ").strip()


def module_names(tree):
    names = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 \
                and isinstance(n.targets[0], ast.Name):
            text = consts(n.value, {})
            if text:
                names[n.targets[0].id] = text
    return names


def judge(where, text):
    if not text:
        bad.append("%s: no literal text (a raw exception?)" % where)
    elif not MARK.search(text):
        bad.append("%s: no route or rules pointer: %r" % (where, text[:90]))
    elif len(text) > LIMIT:
        bad.append("%s: %d chars, over %d" % (where, len(text), LIMIT))


def calls_builder(node):
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name in BUILDERS:
                return True
    return False


files = sorted(glob.glob(os.path.join(root, "plugin/checks/*.py"))
               + glob.glob(os.path.join(root, "plugin/guards/*.py")))
seen = 0
for path in files:
    rel = os.path.relpath(path, root)
    if rel in ALLOW:
        continue
    tree = ast.parse(open(path, encoding="utf-8").read())
    names = module_names(tree)
    skip = set()
    if rel == "plugin/guards/common.py":  # deny() itself writes its argument
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name == "deny":
                skip.update(id(n) for n in ast.walk(fn))
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call) or id(n) in skip:
            continue
        f = n.func
        is_deny = (isinstance(f, ast.Attribute) and f.attr == "deny") or \
            (isinstance(f, ast.Name) and f.id == "deny")
        is_write = isinstance(f, ast.Attribute) and f.attr == "write" and \
            isinstance(f.value, ast.Attribute) and f.value.attr == "stderr"
        if not (is_deny or is_write) or not n.args:
            continue
        if calls_builder(n.args[0]):
            continue
        seen += 1
        judge("%s:%d" % (rel, n.lineno), consts(n.args[0], names))

for fn_name, rel in BUILDERS.items():
    tree = ast.parse(open(os.path.join(root, rel), encoding="utf-8").read())
    names = module_names(tree)
    for fn in ast.walk(tree):
        if not (isinstance(fn, ast.FunctionDef) and fn.name == fn_name):
            continue
        locs = dict(names)
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 \
                    and isinstance(n.targets[0], ast.Name):
                locs[n.targets[0].id] = consts(n.value, names)
        for n in ast.walk(fn):
            if isinstance(n, ast.Return) and n.value is not None:
                text = consts(n.value, locs)
                if text:
                    seen += 1
                    judge("%s:%d" % (rel, n.lineno), text)

print("SEEN %d" % seen)
for b in bad:
    print("BAD " + b)
PY
)"
echo "$SCAN_OUT" | grep '^BAD' | sed 's/^BAD /    /'
SEEN="$(echo "$SCAN_OUT" | sed -n 's/^SEEN //p')"
check "scanner found the deny sites (saw ${SEEN:-0})" '[ "${SEEN:-0}" -ge 12 ]'
check "every deny literal names a route or rules file" '! echo "$SCAN_OUT" | grep -q "^BAD"'

echo "3. legacy hooks that exit 2 carry the bead line"
for h in "$LOOM_ROOT"/hooks/*.sh; do
  grep -Eq '^[[:space:]]*exit 2([[:space:];]|$)' "$h" || continue
  check "$(basename "$h") has the bead line" 'grep -q "file a bead" "$h"'
done

echo
echo "Results: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
