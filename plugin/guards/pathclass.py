"""Source and test path classifier for the guard checks (loom-27ft.3).

This is the Python copy of loom_path_class in lib/loom-hook-helpers.sh. A
marketplace install carries only plugin/, so a check can't source the bash
one. lib/tests/pathclass-parity.test.sh runs both over
lib/tests/fixtures/pathclass.tsv and fails on any difference. Remove the
bash copy and that test when dispatch-nudge is ported or retired (loom-ltnw).

A path classifies as "source", "test" or "other". Docs, markdown and JSON are
always "other". A test pattern wins over a source pattern, so foo.test.sh is
a test. The language.runtime field of the nearest
.claude/project-constitution.md picks the language set. With no constitution,
no runtime, or a runtime the table doesn't know, the widened built-in set
applies.
"""
import os
from fnmatch import fnmatchcase

UNI_TEST = (
    "*/tests/*", "tests/*", "*/test/*", "test/*",
    "*/spec/*", "spec/*", "*/__tests__/*", "__tests__/*",
    "*.test.sh", "*_test.sh", "*.bats",
)
UNI_SRC = ("*.sh", "*.bash", "*/scripts/*", "scripts/*")

RUNTIMES = {
    "python": (("test_*.py", "*/test_*.py", "*_test.py", "conftest.py", "*/conftest.py"),
               ("*.py",)),
    "bash": ((), ("*/hooks/*.sh", "hooks/*.sh", "*/lib/*.sh", "lib/*.sh")),
    "go": (("*_test.go",), ("*.go",)),
    "node": (("*.test.*", "*.spec.*"),
             ("*.js", "*.jsx", "*.mjs", "*.cjs", "*.ts", "*.tsx")),
    "ruby": (("*_test.rb", "*_spec.rb"), ("*.rb",)),
    "rust": (("*_test.rs",), ("*.rs",)),
}
ALIASES = {
    "python": "python", "python3": "python", "py": "python",
    "bash": "bash", "sh": "bash", "shell": "bash", "zsh": "bash",
    "go": "go", "golang": "go",
    "node": "node", "nodejs": "node", "javascript": "node", "js": "node",
    "typescript": "node", "ts": "node", "deno": "node", "bun": "node",
    "ruby": "ruby", "rb": "ruby",
    "rust": "rust", "rs": "rust",
}
FALLBACK = (
    ("test_*.py", "*/test_*.py", "conftest.py", "*/conftest.py",
     "*_test.*", "*.test.*", "*_spec.*", "*.spec.*"),
    ("*.py", "*.go", "*.js", "*.jsx", "*.mjs", "*.cjs", "*.ts", "*.tsx",
     "*.rb", "*.rs", "*/hooks/*.sh", "hooks/*.sh", "*/lib/*.sh", "lib/*.sh"),
)


def _match(path, patterns):
    return any(fnmatchcase(path, p) for p in patterns)


def project_runtime(start):
    """language.runtime from the nearest constitution above start, else ''."""
    d = os.path.realpath(start)
    const = None
    while True:
        cand = os.path.join(d, ".claude", "project-constitution.md")
        if os.path.isfile(cand):
            const = cand
            break
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    if const is None:
        return ""
    try:
        with open(const, "r", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return ""
    fences = [i for i, ln in enumerate(lines) if ln.rstrip() == "---"]
    if not fences or fences[0] != 0:
        return ""
    end = fences[1] if len(fences) > 1 else len(lines)
    in_lang = False
    for ln in lines[1:end]:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if not ln[0].isspace():
            in_lang = ln.split("#")[0].rstrip() == "language:"
            continue
        if in_lang and ln.strip().startswith("runtime:"):
            val = ln.split(":", 1)[1].split(" #")[0].strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            return "" if val == "null" else val
    return ""


def path_class(path, start):
    """Return "source", "test" or "other" for path."""
    if path.endswith((".md", ".json")) or "/docs/" in path or path.startswith("docs/"):
        return "other"
    rt_test, rt_src = RUNTIMES.get(ALIASES.get(project_runtime(start), ""), FALLBACK)
    if _match(path, UNI_TEST + rt_test):
        return "test"
    if _match(path, UNI_SRC + rt_src):
        return "source"
    return "other"


def is_source_or_test(path, start):
    return path_class(path, start) in ("source", "test")
