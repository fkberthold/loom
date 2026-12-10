"""Print one slice of `bd prime` for one chained hook slot (loom-sd0d).

Usage: prime_slice.py <slot> <slots>

Claude Code caps each hook command's output at 10,000 characters, so a
primer bigger than that can't arrive through one hook. hooks.json
registers this script <slots> times per event. Matching hooks run in
parallel, so each slot renders the primer itself, splits it the same way
and prints only its own part. No slot reads another slot's output.

The split is at block boundaries: a block starts at a markdown heading
outside a code fence, so each bd memory (one `###` heading) stays whole
when it fits. A block bigger than a part splits at line boundaries, and
a line bigger than a part splits at the character budget.

When the primer needs more parts than there are slots, the last slot
still prints its part and adds a notice naming what didn't arrive and
how to read it. Nothing drops without a word.

Fails open: any problem prints nothing and exits 0.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "spine"))

PART_BUDGET = 9000
HEADING = re.compile(r"^#{1,6} ")
FENCE = re.compile(r"^\s*(```|~~~)")
BD_ARGS = ["prime", "--max-memories", "0", "--max-memory-chars", "0"]


def blocks(text):
    """Split text into blocks that each start at a heading outside a fence."""
    out, cur, fenced = [], [], False
    for line in text.splitlines(keepends=True):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and HEADING.match(line) and cur:
            out.append("".join(cur))
            cur = []
        cur.append(line)
    if cur:
        out.append("".join(cur))
    return out


def pieces(block, budget):
    """Cut an oversize block at line boundaries, then at the budget."""
    if len(block) <= budget:
        return [block]
    out, cur = [], ""
    for line in block.splitlines(keepends=True):
        while len(line) > budget:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:budget])
            line = line[budget:]
        if cur and len(cur) + len(line) > budget:
            out.append(cur)
            cur = ""
        cur += line
    if cur:
        out.append(cur)
    return out


def split(text, budget=PART_BUDGET):
    """Pack blocks greedily into parts of at most budget characters."""
    parts, cur = [], ""
    for block in blocks(text):
        for piece in pieces(block, budget):
            if cur and len(cur) + len(piece) > budget:
                parts.append(cur)
                cur = ""
            cur += piece
    if cur:
        parts.append(cur)
    return parts


def render(slot, slots, parts):
    """Return the text slot (1-based) prints, or "" when it has nothing."""
    k = len(parts)
    if slot > min(k, slots):
        return ""
    head = ("[bd primer, part %d of %d. Loom sends `bd prime` in %d parts "
            "through separate hooks, and they may arrive in any order.]\n"
            % (slot, k, k))
    text = head + parts[slot - 1]
    if k > slots and slot == slots:
        rest = parts[slots:]
        first = rest[0].strip().splitlines()[0][:80] if rest[0].strip() else ""
        text += ("\n[bd primer overflow: parts %d to %d (%d characters) didn't "
                 "fit in Loom's %d hook slots. Run `bd prime` and read from "
                 "the line \"%s\" to get the rest.]\n"
                 % (slots + 1, k, sum(len(p) for p in rest), slots, first))
    return text


def primer(cwd):
    run = dict(cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
               stderr=subprocess.DEVNULL, timeout=20)
    try:
        proc = subprocess.run(["bd"] + BD_ARGS, **run)
        if proc.returncode != 0:
            # An older bd without the cap flags: fall back to the plain call.
            proc = subprocess.run(["bd", "prime"], **run)
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    return proc.stdout.decode("utf-8", "replace")


def main(argv):
    try:
        slot, slots = int(argv[1]), int(argv[2])
    except (IndexError, ValueError):
        return 0
    if slot < 1 or slots < 1:
        return 0
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        cwd = os.getcwd()
    import state as state_mod
    if state_mod.resolve(cwd).name == "off":
        return 0
    text = primer(cwd)
    if not text.strip():
        return 0
    sys.stdout.write(render(slot, slots, split(text)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception:  # fail open, a hook must never break the session
        sys.exit(0)
