"""Pre-commit step for the requirements record (loom-luvy.7).

Run from the repo toplevel. Exit 0 lets the commit through. Exit 1 refuses with
one stderr line. A commit that touches neither the record nor the generated
rules file never starts yq.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RECORD = ".claude/requirements.yaml"
RULES = ".claude/rules/requirements.md"


def _git(*args, data=None):
    return subprocess.run(["git", *args], capture_output=True, input=data)


def _staged(path):
    p = _git("show", ":" + path)
    return p.stdout if p.returncode == 0 else None


def run():
    # The imports live here, inside the backstop, so a broken sibling module
    # refuses the commit with one line instead of a traceback.
    import check
    import generate
    import record
    diff = _git("diff", "--cached", "--name-only")
    if diff.returncode != 0:
        # Without the staged list nothing can say the record is untouched.
        if os.path.exists(RECORD):
            print("Loom couldn't list the staged files, so it can't check "
                  + RECORD + ".", file=sys.stderr)
            return 1
        return 0
    names = diff.stdout.decode("utf-8", "replace").split("\n")
    if RECORD not in names and RULES not in names:
        return 0
    data = _staged(RECORD)
    if data is None:
        return 0
    try:
        rec = record.load_bytes(data)
    except record.RecordError as e:
        print(str(e), file=sys.stderr)
        return 1
    found = check.problems(rec)
    if found:
        print(found[0], file=sys.stderr)
        return 1
    for w in check.warnings(rec):
        print("warning: " + w, file=sys.stderr)
    want = generate.render(rec)
    if _staged(RULES) == want.encode("utf-8"):
        return 0
    os.makedirs(os.path.dirname(RULES), exist_ok=True)
    with open(RULES, "w", encoding="utf-8") as f:
        f.write(want)
    if _git("add", RULES).returncode != 0:
        print("Loom couldn't stage " + RULES + ".", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception as e:  # backstop, the commit never shows a traceback
        print("precommit.py crashed: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        sys.exit(1)
