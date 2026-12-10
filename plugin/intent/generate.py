"""Generator for .claude/rules/requirements.md.

Stdlib only. render() is deterministic. It keeps active glossary terms and
active items whose source is owner or agreed, children under their parents.
Anchors and history stay in the record.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import record  # noqa: E402

HEADER = ("<!-- Loom generates this file from `.claude/requirements.yaml`. "
          "Edits get lost, change the record instead. -->")
STANDING = (
    "Plan tasks cite requirements as `ID@rev` and carry the text inline.",
    "Retired and rejected items are in `.claude/requirements.yaml`, to read when asked why something changed.",
)


def _bound(it):
    return it.get("status") == "active" and it.get("source") in ("owner", "agreed")


def _one_line(value):
    """Text with a line break would split its bullet, so join the lines."""
    text = str(value)
    return " ".join(text.split()) if "\n" in text or "\r" in text else text


def _line(it, depth):
    kind = f"{it.get('type')}, {it.get('source')}"
    return f"{'  ' * depth}- {it.get('id')}@{it.get('rev')} ({kind}): {_one_line(it.get('text'))}"


def render(rec):
    items = [it for it in rec.get("requirements") or [] if _bound(it)]
    ids = {it["id"] for it in items}
    kids = {}
    roots = []
    for it in items:
        parents = [c.rsplit("@", 1)[0] for c in it.get("clarifies") or []]
        parent = next((p for p in parents if p in ids and p != it["id"]), None)
        if parent is None:
            roots.append(it)
        else:
            kids.setdefault(parent, []).append(it)
    out = [HEADER, "", "# Requirements", ""]
    out += [s for line in STANDING for s in (line, "")]
    out += ["## Glossary", ""]
    for t in rec.get("glossary") or []:
        if t.get("status") == "active":
            out.append(f"- **{t['term']}**: {_one_line(t.get('definition'))}")
    out += ["", "## Active requirements", ""]
    seen = set()

    def walk(it, depth):
        if it["id"] in seen:
            return
        seen.add(it["id"])
        out.append(_line(it, depth))
        for k in kids.get(it["id"], []):
            walk(k, depth + 1)

    for it in roots:
        walk(it, 0)
    for it in items:  # a clarifies cycle has no root, so list what's left
        walk(it, 0)
    return "\n".join(out) + "\n"


def main(argv):
    args = argv[1:]
    dest = None
    if "--out" in args:
        i = args.index("--out")
        if i + 1 >= len(args):
            print("generate.py: --out needs a path")
            return 1
        dest = args[i + 1]
        del args[i:i + 2]
    if len(args) != 1:
        print("usage: generate.py RECORD [--out PATH]")
        return 1
    try:
        text = render(record.load_path(args[0]))
        if dest is None:
            sys.stdout.write(text)
        else:
            with open(dest, "w", encoding="utf-8") as f:
                f.write(text)
    except record.RecordError as e:
        print(str(e))
        return 1
    except Exception as e:  # backstop, the pre-commit never shows a traceback
        print(f"generate.py crashed: {type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
