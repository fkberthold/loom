"""The emit scan: find literal text a check prints that isn't in a record.

Each area's records test builds a Scan with its own checks, the modules their
text can come from and the calls whose result is data, not rule text. The
scan follows names and helper returns back from every emitter call. A string
literal with a letter in it that reaches an emitter is a leak. A
rulebook.text() call is the one sanctioned source, and only its keyword
values are followed.

Emitters: print(), say(), sys.stderr.write(), deny() and X.deny().
"""
import ast
import os
import re

LETTER = re.compile(r"[A-Za-z]")


def is_rulebook_text(call):
    f = call.func
    return (isinstance(f, ast.Attribute) and f.attr == "text"
            and isinstance(f.value, ast.Name) and f.value.id == "rulebook")


def _assigns(stmts):
    """name -> value nodes assigned in STMTS, outside nested functions.

    x.append(v) counts as an assignment to x, so a list of lines is followed."""
    out = {}

    def visit(n):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                          ast.ClassDef, ast.Lambda)):
            return
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    out.setdefault(t.id, []).append(n.value)
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and n.value:
            if isinstance(n.target, ast.Name):
                out.setdefault(n.target.id, []).append(n.value)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and n.func.attr == "append" \
                and isinstance(n.func.value, ast.Name):
            out.setdefault(n.func.value.id, []).extend(n.args)
        for c in ast.iter_child_nodes(n):
            visit(c)

    for s in stmts:
        visit(s)
    return out


def _dotted(node):
    """a.b.c for a chain of names, else None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


class Module:
    def __init__(self, root, rel, name=None):
        self.rel = rel
        # The name the checks import it under, such as gate or delta.
        self.name = name
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            self.tree = ast.parse(f.read())
        self.funcs = {n.name: n for n in self.tree.body
                      if isinstance(n, ast.FunctionDef)}
        self.top = _assigns([s for s in self.tree.body if not isinstance(
            s, (ast.FunctionDef, ast.ClassDef))])


class Scan:
    """Find literal text that reaches an emitter without a rule record.

    CHECKS maps a check name to its repo-relative path. MODULES maps the name
    a check imports a module under to its path. OPAQUE holds dotted call
    names whose result is data, such as recall.recall or os.path.relpath."""

    def __init__(self, root, checks, modules, opaque):
        self.root = root
        self.checks = checks
        self.opaque = set(opaque)
        self.mods = {k: Module(root, v, k) for k, v in modules.items()}
        self.leaks = []
        self.calls = []

    def emitted(self, node, mod, scope, seen):
        if isinstance(node, ast.Call):
            if is_rulebook_text(node):
                for k in node.keywords:
                    self.emitted(k.value, mod, scope, seen)
                return
            f = node.func
            if _dotted(f) in self.opaque:
                return
            target = None
            if isinstance(f, ast.Name) and f.id in mod.funcs:
                if mod.name and "%s.%s" % (mod.name, f.id) in self.opaque:
                    return
                target = (mod, f.id)
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) \
                    and f.value.id in self.mods:
                m = self.mods[f.value.id]
                if f.attr in m.funcs:
                    target = (m, f.attr)
            if target:
                m, name = target
                if (m.rel, name) in seen:
                    return
                seen = seen | {(m.rel, name)}
                fn = m.funcs[name]
                fscope = _assigns(fn.body)
                for r in ast.walk(fn):
                    if isinstance(r, ast.Return) and r.value is not None:
                        self.emitted(r.value, m, fscope, seen)
                return
            if isinstance(f, ast.Attribute):
                # A str method such as "x".join(...) or .format(...).
                self.emitted(f.value, mod, scope, seen)
                for a in node.args:
                    self.emitted(a, mod, scope, seen)
            return
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str) and LETTER.search(node.value):
                self.leaks.append("%s:%d: %r" % (mod.rel, node.lineno,
                                                 node.value[:60]))
            return
        if isinstance(node, ast.Name):
            key = (mod.rel, "name", node.id, id(scope))
            if key in seen:
                return
            seen = seen | {key}
            for v in scope.get(node.id, []) + (
                    mod.top.get(node.id, []) if scope is not mod.top else []):
                self.emitted(v, mod, scope if node.id in scope else mod.top,
                             seen)
            return
        if isinstance(node, ast.IfExp):
            # The test picks a branch and is never emitted itself.
            self.emitted(node.body, mod, scope, seen)
            self.emitted(node.orelse, mod, scope, seen)
            return
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id in self.mods:
            m = self.mods[node.value.id]
            for v in m.top.get(node.attr, []):
                self.emitted(v, m, m.top, seen)
            return
        for c in ast.iter_child_nodes(node):
            self.emitted(c, mod, scope, seen)

    @staticmethod
    def emitter_args(call):
        f = call.func
        if isinstance(f, ast.Name) and f.id in ("print", "say", "deny"):
            return call.args
        if isinstance(f, ast.Attribute) and f.attr == "deny":
            return call.args
        if isinstance(f, ast.Attribute) and f.attr == "write" \
                and isinstance(f.value, ast.Attribute) \
                and f.value.attr == "stderr":
            return call.args
        return None

    def scan_file(self, mod):
        scopes = [(mod.top, [s for s in mod.tree.body if not isinstance(
            s, (ast.FunctionDef, ast.ClassDef))])]
        for fn in ast.walk(mod.tree):
            if isinstance(fn, ast.FunctionDef):
                scopes.append((_assigns(fn.body), fn.body))
        for scope, stmts in scopes:
            for s in stmts:
                for n in ast.walk(s):
                    if not isinstance(n, ast.Call):
                        continue
                    args = self.emitter_args(n)
                    if args is None:
                        continue
                    for a in args:
                        self.emitted(a, mod, scope, frozenset())
        for n in ast.walk(mod.tree):
            if isinstance(n, ast.Call) and is_rulebook_text(n):
                self.calls.append((mod.rel, n))

    def run(self):
        for rel in self.checks.values():
            self.scan_file(Module(self.root, rel))
        for m in self.mods.values():
            self.scan_file(m)
        return self
