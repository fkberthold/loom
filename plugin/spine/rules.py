"""Assemble .claude/rules/loom-process.md and gate its names (loom-4xuv)."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HEADER = (
    "# Loom process rules\n"
    "\n"
    "> Loom writes this file. `loom adopt` or `loom guest` rewrites it, so edits here get lost.\n"
    ">\n"
    "> Each Loom session starts with a status line that begins \"Loom:\". "
    "If you don't see one, the Loom plugin isn't loaded here. Tell the user to run `loom status`. "
    "On a machine without Loom, point them at "
    "https://github.com/fkberthold/loom/blob/main/docs/reference/loom-plugin.md#adopted-repos-travel.\n"
)
BUILTINS = {"compact", "clear", "context", "help", "config", "plugin"}
_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PLUGIN_ROOT = os.path.dirname(_DIR)
DEFAULT_SECTIONS = os.path.join(DEFAULT_PLUGIN_ROOT, "rules", "sections")

_SLASH = re.compile(r"(?:^|(?<=[ \t`]))/([A-Za-z][\w-]*)(?![\w/-]|\.\w)", re.M)
_LOOM = re.compile(r"(?<![\w:/-])loom:([A-Za-z][\w-]*)")
_DIRS = re.compile(r"(?<![\w/.~-])(?:scripts|skills|commands|bin)/([A-Za-z][\w-]*)")


def assemble(sections_dir=DEFAULT_SECTIONS):
    parts = [HEADER.rstrip("\n")]
    for name in sorted(os.listdir(sections_dir)):
        if not name.endswith(".md"):
            continue
        with open(os.path.join(sections_dir, name), encoding="utf-8") as f:
            body = f.read().strip("\n")
        if body:
            parts.append(body)
    return "\n\n".join(parts) + "\n"


def referenced_names(text):
    names = set()
    for rx in (_SLASH, _LOOM, _DIRS):
        names.update(rx.findall(text))
    return names


def _carried(name, plugin_root):
    return (os.path.isfile(os.path.join(plugin_root, "commands", name + ".md"))
            or os.path.isdir(os.path.join(plugin_root, "skills", name))
            or os.path.isfile(os.path.join(plugin_root, "bin", name)))


def missing_names(text, plugin_root=DEFAULT_PLUGIN_ROOT):
    return sorted(n for n in referenced_names(text)
                  if n not in BUILTINS and not _carried(n, plugin_root))


def main(argv):
    args = argv[1:]
    root, sections = DEFAULT_PLUGIN_ROOT, DEFAULT_SECTIONS
    if "--plugin-root" in args:
        i = args.index("--plugin-root")
        if i + 1 >= len(args):
            print("usage: rules.py [--plugin-root R] assemble|check", file=sys.stderr)
            return 2
        root = args[i + 1]
        sections = os.path.join(root, "rules", "sections")
        del args[i:i + 2]
    if args == ["assemble"]:
        sys.stdout.write(assemble(sections))
        return 0
    if args == ["check"]:
        missing = missing_names(assemble(sections), root)
        if missing:
            print("The rules text names things the plugin doesn't carry: " + ", ".join(missing))
            return 1
        return 0
    print("usage: rules.py [--plugin-root R] assemble|check", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
