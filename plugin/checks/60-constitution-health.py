#!/usr/bin/env -S python3 -I
# check: constitution-health
# event: SessionStart
# fail: open
# reason: A session learns when the constitution can't be enforced because yq is missing or can't read it, or has drifted from the project's tooling.
# added: 2026-12-09, split from hooks/constitution-enforce.sh (loom-27ft.4)
# priority: 60
"""Report the health of the project constitution at session start.

It prints plain text for the session context and never blocks. With no
constitution above the cwd it prints nothing. Three notes can appear: yq is
missing, yq can't read the front matter (python-yq, or malformed YAML), so
constitution-enforce allows every call, and the constitution is more than 7
days older than the newest tooling manifest (devbox.json, a lockfile,
.tool-versions or flake.nix). SessionStart fires once per start, so no
sentinel file is needed."""
import os
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common, constitution
except BaseException:
    sys.exit(0)


def _text(path):
    try:
        with open(path, "r", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def body():
    payload = common.read_payload() or {}
    path = constitution.find(common.effective_cwd(payload))
    if not path:
        return
    notes = []
    skew = constitution.age_skew(path)
    if skew:
        notes.append("Constitution: " + skew)
    if constitution.yq_missing():
        notes.append(
            "Constitution: `yq` isn't on PATH, so Loom can't read %s and won't "
            "enforce it. Install yq v4 (mikefarah)." % path)
    elif constitution.front_matter(_text(path)) and constitution.parse(path) is None:
        notes.append(
            "Constitution: `yq` couldn't read the front matter of %s. Loom needs "
            "mikefarah yq v4, or the file's YAML is malformed. Enforcement is off "
            "until it reads." % path)
    if notes:
        print("\n".join(notes))


if __name__ == "__main__":
    sys.exit(common.run(body))
