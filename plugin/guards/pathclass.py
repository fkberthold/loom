"""Source and test path classifier for the guard checks (loom-27ft.3).

This is the Python copy of loom_path_class in lib/loom-hook-helpers.sh. A
marketplace install carries only plugin/, so a check can't source the bash
one. lib/tests/pathclass-parity.test.sh runs both over the rows of
lib/tests/fixtures/pathclass.tsv. Rows for front matter this reader doesn't
model name the Python class on purpose. Remove the bash copy and that test
when dispatch-nudge is ported or retired (loom-ltnw).

A path classifies as "source", "test" or "other". Docs, markdown and JSON are
always "other". A test pattern wins over a source pattern, so foo.test.sh is
a test. The language.runtime field of the nearest
.claude/project-constitution.md picks the language set. With no constitution,
no runtime or a runtime the table doesn't know, the widened built-in set
applies. So does any front matter the small reader here doesn't model, since
the bash version falls back whenever yq can't parse a file cleanly. It falls
back on more shapes than yq rejects, and the fixture rows for those say so.
"""
import os
import re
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
MAPPING = re.compile(r"""^(?P<indent> *)(?P<key>[A-Za-z0-9_.-]+|"[A-Za-z0-9_.-]+"|'[A-Za-z0-9_.-]+')"""
                     r""":(?:\s+(?P<val>.*))?$""")
# A value this starts with is a flow collection, block scalar, anchor, alias or tag.
LIST_ITEM = re.compile(r"^ *- +(.*)$")
UNMODELED_VAL = re.compile(r"^[&*!|>{\[%@`]")


def _frontmatter(text):
    """Lines between the first two --- fences anywhere in text, like the awk in
    lib/loom-hook-helpers.sh. With only one fence the block runs to the end."""
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    fences = [i for i, ln in enumerate(lines) if FENCE.match(ln)]
    if not fences:
        return []
    end = fences[1] if len(fences) > 1 else len(lines)
    return lines[fences[0] + 1:end]


def _scalar(val):
    """The plain or quoted scalar in val, or None for a shape not modeled here."""
    val = val.strip()
    if not val or val.startswith("#"):
        return ""
    if val[0] in "\"'":
        close = val.find(val[0], 1)
        rest = val[close + 1:].strip() if close > 0 else "x"
        if close < 0 or (rest and not rest.startswith("#")) or "\\" in val[:close]:
            return None
        return val[1:close]
    return val.split(" #")[0].strip()


def parse_runtime(text):
    """language.runtime from constitution text, '' when absent or not modeled.

    yq reads this in the bash classifier, and anything yq can't parse cleanly
    means the fallback glob set. This parser models plain block mappings only.
    A shape it doesn't model returns '' on purpose, so a surprising file
    lands on the fallback instead of on a guess."""
    top = {}
    children = None  # keys under language:
    child_indent = None
    runtime = ""
    prev_had_value = False
    prev_indent = -1
    for ln in _frontmatter(text):
        body = ln.strip()
        if not body or body.startswith("#"):
            continue
        if "\t" in ln or ln.count('"') % 2 or ln.count("'") % 2:
            return ""
        if ln.rstrip()[-1] in "{[|>":
            return ""
        item = LIST_ITEM.match(ln)
        if item:
            # A list item elsewhere in the file is plain data. One inside the
            # language block means language isn't a mapping the way we read it.
            if children is not None or UNMODELED_VAL.match(item.group(1).strip()):
                return ""
            prev_indent, prev_had_value = len(ln) - len(ln.lstrip(" ")), False
            continue
        m = MAPPING.match(ln)
        if not m:
            return ""
        indent = len(m.group("indent"))
        key = m.group("key").strip("\"'")
        raw = m.group("val") or ""
        has_val = bool(raw.strip()) and not raw.strip().startswith("#")
        if has_val and UNMODELED_VAL.match(raw.strip()):
            return ""
        if prev_had_value and indent > prev_indent:
            return ""  # a value followed by a deeper line is a multi-line scalar
        prev_indent, prev_had_value = indent, has_val
        if indent == 0:
            if key in top:
                return ""
            top[key] = True
            if key == "language":
                if has_val:
                    return ""
                children, child_indent = [], None
            else:
                children = None
            continue
        if children is None:
            continue
        if child_indent is None:
            child_indent = indent
        if indent < child_indent:
            return ""
        if key == "runtime":
            if indent != child_indent or "runtime" in children:
                return ""
            val = _scalar(raw)
            if val is None:
                return ""
            runtime = "" if val == "null" else val
        elif indent == child_indent and key in children:
            return ""
        if indent == child_indent:
            children.append(key)
    return runtime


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
