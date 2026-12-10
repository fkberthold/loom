"""Source and test path classifier for the guard checks (loom-27ft.3).

This is the Python copy of loom_path_class in lib/loom-hook-helpers.sh. A
marketplace install carries only plugin/, so a check can't source the bash
one. lib/tests/pathclass-parity.test.sh runs both over the rows of
lib/tests/fixtures/pathclass.tsv and fails on any difference. loom-ltnw
retired dispatch-nudge, the last bash caller. The bash copy stays as the
test's oracle until a Python-only test replaces it.

A path classifies as "source", "test" or "other". Docs, markdown and JSON are
always "other". A test pattern wins over a source pattern, so foo.test.sh is
a test. The language.runtime field of the nearest
.claude/project-constitution.md picks the language set. With no constitution,
no runtime or a runtime the table doesn't know, the widened built-in set
applies. The front matter is read with one `yq -o=json` call, as the bash
version reads it with yq. Without yq, or when yq fails, the fallback applies.
"""
import json
import os
import re
import shutil
import subprocess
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


FENCE = re.compile(r"^---\s*$")
YQ_TIMEOUT = 3


def _frontmatter(text):
    """The lines between the first two --- fences anywhere in text, exactly as
    the awk in lib/loom-hook-helpers.sh slices them. With only one fence the
    block runs to the end."""
    lines = text.split("\n")
    fences = [i for i, ln in enumerate(lines) if FENCE.match(ln)]
    if not fences:
        return ""
    end = fences[1] if len(fences) > 1 else len(lines)
    block = lines[fences[0] + 1:end]
    return "\n".join(block) + "\n" if block else ""


def parse_runtime(text):
    """language.runtime from constitution text, '' when there isn't one.

    This reads YAML the way the bash classifier does, through yq, so the two
    agree by construction. A missing yq, a timeout, a non-zero exit or a value
    that isn't a string all return '', which selects the fallback glob set."""
    block = _frontmatter(text)
    if not block.strip():
        return ""
    yq = shutil.which(os.environ.get("LOOM_YQ_BIN") or "yq")
    if not yq:
        return ""
    try:
        res = subprocess.run([yq, "-o=json", "."], input=block.encode("utf-8", "replace"),
                             capture_output=True, timeout=YQ_TIMEOUT)
        if res.returncode != 0:
            return ""
        doc = json.loads(res.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    lang = doc.get("language") if isinstance(doc, dict) else None
    val = lang.get("runtime") if isinstance(lang, dict) else None
    if not isinstance(val, str):
        return ""
    val = val.rstrip("\n")  # bash's $(...) drops trailing newlines, so a folded scalar loses one
    return "" if val == "null" else val


def project_runtime(start):
    """language.runtime from the nearest constitution above start, else ''.

    Walks up from the logical path of start, the way bash's cd and pwd do. A
    start folder that doesn't exist gives ''."""
    if not os.path.isdir(start):
        return ""
    d = os.path.abspath(start)
    while True:
        cand = os.path.join(d, ".claude", "project-constitution.md")
        if os.path.isfile(cand):
            try:
                with open(cand, "r", errors="replace") as f:
                    return parse_runtime(f.read())
            except OSError:
                return ""
        parent = os.path.dirname(d)
        if parent == d:
            return ""
        d = parent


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
