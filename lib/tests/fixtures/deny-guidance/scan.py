"""Scan a tree's spine checks for deny text that gives no guidance.

Used by lib/tests/deny-guidance.test.sh (loom-1n9g). Usage: scan.py ROOT.
Prints `SEEN <n>` then one `BAD <file:line>: <why>` per problem.

A deny is any of:
  - a call to deny(...) or X.deny(...)
  - sys.stderr.write(...)
  - print(..., file=sys.stderr)
  - a string returned by a known message builder (BUILDERS)
Each one's literal text, with names resolved through assignments in the
same function or at module level, must carry a route marker or a rules
pointer and stay under LIMIT characters. Every sys.exit(2) must follow a
deny in the same block, so a silent exit 2 fails too.
"""
import ast
import glob
import os
import re
import sys

# In rework under another bead. The spine footer still covers them.
ALLOW = {
    "plugin/checks/05-loom-state-guard.py",
    "plugin/checks/10-intent-apply-gate.py",
    "plugin/guards/record_guard.py",
}
# Functions that build a deny line a check passes on. Every string they
# return is a deny template. A builder whose file is absent is skipped.
BUILDERS = {
    "down_line": "plugin/memory/recovery.py",
    "tooling_violation": "plugin/guards/constitution.py",
}
MARK = re.compile(r"`[^`]+`|\b(Use|Run|Fix|Save|Bring|Try|Retry|Restart) |"
                  r"\bsee |Source: |\.md\b")
LIMIT = 300
# `loom adopt` writes only this rules file into a repo (plugin/bin/loom,
# _write_rules). A deny that names any other .claude/rules file points at
# something the repo doesn't have.
RULES_WRITTEN = {".claude/rules/loom-process.md"}
RULES_REF = re.compile(r"\.claude/rules/[\w.-]+\.md")


def consts(node, names):
    """The literal text inside an expression, resolving known names."""
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
        elif isinstance(n, ast.Name) and n.id in names:
            out.append(names[n.id])
    return "".join(out).replace("\n", " ").strip()


def scope_names(stmts, outer):
    """name -> literal text of every assignment to it in this scope."""
    names = dict(outer)
    for node in stmts:
        for n in ast.walk(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not node:
                continue
            targets, value = [], None
            if isinstance(n, ast.Assign):
                targets, value = n.targets, n.value
            elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and n.value is not None:
                targets, value = [n.target], n.value
            for t in targets:
                if isinstance(t, ast.Name):
                    text = consts(value, outer)
                    if text:
                        prev = names.get(t.id, "") if t.id not in outer else ""
                        names[t.id] = (prev + " " + text).strip()
    return names


def top_level(tree):
    """Module statements outside any function or class."""
    return [s for s in tree.body if not isinstance(
        s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]


def is_stderr(node):
    return isinstance(node, ast.Attribute) and node.attr == "stderr"


def emitter_args(call):
    """The message arguments when CALL emits a deny, else None."""
    f = call.func
    if (isinstance(f, ast.Attribute) and f.attr == "deny") or \
            (isinstance(f, ast.Name) and f.id == "deny"):
        return call.args
    if isinstance(f, ast.Attribute) and f.attr == "write" and is_stderr(f.value):
        return call.args
    if isinstance(f, ast.Name) and f.id == "print" and any(
            k.arg == "file" and is_stderr(k.value) for k in call.keywords):
        return call.args
    return None


def is_exit2(stmt):
    if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)):
        return False
    c = stmt.value
    f = c.func
    name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
    return name == "exit" and len(c.args) == 1 and \
        isinstance(c.args[0], ast.Constant) and c.args[0].value == 2


def emits(stmt):
    return any(isinstance(n, ast.Call) and emitter_args(n) is not None
               for n in ast.walk(stmt))


def calls_builder(nodes):
    for node in nodes:
        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                f = n.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                if name in BUILDERS:
                    return True
    return False


def stmt_lists(tree):
    for n in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            v = getattr(n, field, None)
            if isinstance(v, list) and v and isinstance(v[0], ast.stmt):
                yield v


def main(root):
    bad = []
    seen = 0

    def judge(where, text):
        if not text:
            bad.append("%s: no literal text (a raw exception?)" % where)
        elif not MARK.search(text):
            bad.append("%s: no route or rules pointer: %r" % (where, text[:90]))
        elif len(text) > LIMIT:
            bad.append("%s: %d chars, over %d" % (where, len(text), LIMIT))
        for ref in RULES_REF.findall(text):
            if ref not in RULES_WRITTEN:
                bad.append("%s: names %s, which loom adopt never writes"
                           % (where, ref))

    files = sorted(glob.glob(os.path.join(root, "plugin/checks/*.py"))
                   + glob.glob(os.path.join(root, "plugin/guards/*.py")))
    for path in files:
        rel = os.path.relpath(path, root)
        if rel in ALLOW:
            continue
        tree = ast.parse(open(path, encoding="utf-8").read())
        module = scope_names(top_level(tree), {})
        scopes = [(tree, module)]
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scopes.append((fn, scope_names(fn.body, module)))
        for scope, names in scopes:
            if rel == "plugin/guards/common.py" and \
                    getattr(scope, "name", "") == "deny":
                continue  # deny() itself writes the argument it was given
            nodes = top_level(tree) if scope is tree else [scope]
            for node in nodes:
                for n in ast.walk(node):
                    if not isinstance(n, ast.Call):
                        continue
                    args = emitter_args(n)
                    if args is None or calls_builder(args):
                        continue
                    if n in _claimed:
                        continue
                    _claimed.add(n)
                    seen += 1
                    judge("%s:%d" % (rel, n.lineno),
                          "".join(consts(a, names) for a in args))
        for stmts in stmt_lists(tree):
            for i, s in enumerate(stmts):
                if is_exit2(s) and not any(emits(p) for p in stmts[:i]):
                    bad.append("%s:%d: exit 2 with no message before it"
                               % (rel, s.lineno))

    for fn_name, rel in BUILDERS.items():
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            continue
        tree = ast.parse(open(path, encoding="utf-8").read())
        module = scope_names(top_level(tree), {})
        for fn in ast.walk(tree):
            if not (isinstance(fn, ast.FunctionDef) and fn.name == fn_name):
                continue
            names = scope_names(fn.body, module)
            for n in ast.walk(fn):
                if isinstance(n, ast.Return) and n.value is not None:
                    text = consts(n.value, names)
                    if text:
                        seen += 1
                        judge("%s:%d" % (rel, n.lineno), text)

    print("SEEN %d" % seen)
    for b in bad:
        print("BAD " + b)


_claimed = set()

if __name__ == "__main__":
    main(sys.argv[1])
