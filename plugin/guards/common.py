"""Helpers the guard checks share (loom-27ft.2).

A marketplace install carries only plugin/, so nothing here reaches into
hooks/ or lib/. Every helper fails soft. A check wraps its body in run(),
which turns any exception into a silent allow.
"""
import json
import os
import re
import sys

AGENT_WORKTREE = re.compile(r"^(?P<main>.*)/\.claude/worktrees/(?P<wt>agent-[^/]+)(?:/.*)?$")


def read_payload():
    """The hook payload as a dict, or None when stdin isn't a JSON object."""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def tool_input(payload):
    ti = payload.get("tool_input")
    return ti if isinstance(ti, dict) else {}


def effective_cwd(payload):
    """The payload's cwd, falling back to the process cwd."""
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        return cwd
    return os.getcwd()


def deny(line):
    """One stderr line and exit 2. The dispatcher keeps only the first line."""
    sys.stderr.write(line.replace("\n", " ") + "\n")
    sys.exit(2)


def agent_worktree(cwd):
    """(worktree root, main root) when cwd sits in .claude/worktrees/agent-*."""
    m = AGENT_WORKTREE.match(os.path.realpath(cwd))
    if not m:
        return None
    main = m.group("main")
    return main + "/.claude/worktrees/" + m.group("wt"), main


def linked_worktree_root(cwd):
    """Real path of the linked git worktree holding cwd, else None.

    A linked worktree has a .git file that names a gitdir under
    <main>/.git/worktrees/. A main checkout has a .git folder. A submodule
    of a main checkout has a .git file naming a gitdir under modules/, so
    neither counts. A submodule inside a linked worktree has /worktrees/ in
    its gitdir, so it counts and becomes the root.
    """
    cur = os.path.realpath(cwd)
    while True:
        dotgit = os.path.join(cur, ".git")
        if os.path.isdir(dotgit):
            return None
        if os.path.isfile(dotgit):
            try:
                with open(dotgit, "r", errors="replace") as f:
                    first = f.readline().strip()
            except OSError:
                return None
            if first.startswith("gitdir:"):
                gitdir = first[len("gitdir:"):].strip().replace("\\", "/")
                if "/worktrees/" in gitdir:
                    return cur
            return None
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def run(body):
    """Run a check body and exit 0 on any failure, so every check fails open."""
    try:
        body()
    except SystemExit:
        raise
    except BaseException:
        pass
    return 0
