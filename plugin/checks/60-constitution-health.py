#!/usr/bin/env -S python3 -I
# check: constitution-health
# event: SessionStart
# fail: open
# reason: A session learns when the constitution can't be enforced because yq is missing, or has drifted from the project's tooling.
# added: 2026-12-09, split from hooks/constitution-enforce.sh (loom-27ft.4)
# priority: 60
"""Report the health of the project constitution at session start.

It prints plain text for the session context and never blocks. With no
constitution above the cwd it prints nothing. Two notes can appear: yq is
missing (so constitution-enforce can't read the profile and allows every
call), and the constitution is more than 7 days older than the newest tooling
manifest (devbox.json, a lockfile, .tool-versions or flake.nix). SessionStart
fires once per start, so no sentinel file is needed."""
import os
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common, constitution
except BaseException:
    sys.exit(0)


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
    if notes:
        print("\n".join(notes))


if __name__ == "__main__":
    sys.exit(common.run(body))
