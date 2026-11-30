#!/usr/bin/env -S python3 -I
# check: loom-state-guard
# event: PreToolUse
# tools: Edit|Write|MultiEdit|Bash
# fail: closed
# reason: An agent can't rewrite the files Loom trusts, which are session transcripts, exception records and the repo state.
# added: 2026-11-29, intent layer phase 1 (loom-ypqm)
"""Deny agent writes to Loom's own state files.

This check is fail closed and runs on every Edit, Write, MultiEdit and Bash
call, so a crash here denies all of them. Every path that can't prove a
violation allows instead. The caller is the dispatcher, which only needs the
exit code and one stderr line."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)),
                                "..", "spine"))

WRITERS = ("rm", "mv", "tee", "truncate")
SPLIT = re.compile(r"&&|\|\||[;|&\n]")
REDIRECT = re.compile(r"^(?:\d*|&)>[>|]?")
MAX_TOKENS = 20000


class Guard:
    def __init__(self, home, cwd):
        # Resolve the protected roots once, so a symlinked ~/.claude or
        # ~/.loom (stow, chezmoi) still matches after realpath on the target.
        self.projects = self.state = ""
        if home:
            try:
                self.projects = os.path.realpath(home + "/.claude/projects")
                self.state = os.path.realpath(home + "/.loom/state")
            except (ValueError, OSError):
                pass
        self.raw_home = home or ""
        self.cwd = cwd
        self.cache = {}

    def protected(self, text):
        """The resolved path if text names a protected file, else None."""
        if text in self.cache:
            return self.cache[text]
        self.cache[text] = out = self._protected(text)
        return out

    def _protected(self, text):
        if not text or ("/" not in text and "~" not in text and "$" not in text):
            return None
        try:
            p = text.replace("${HOME}", self.raw_home).replace("$HOME", self.raw_home)
            if p == "~" or p.startswith("~/"):
                p = self.raw_home + p[1:]
            if not os.path.isabs(p):
                p = os.path.join(self.cwd, p)
            p = os.path.realpath(p)
        except (ValueError, OSError):
            return None
        if p.endswith("/.claude/workflow.json"):
            return p
        if self.state and p.startswith(self.state + "/"):
            return p
        if self.projects and p.startswith(self.projects + "/") and p.endswith(".jsonl"):
            return p
        return None


def tokens(segment):
    out = []
    for raw in segment.split()[:MAX_TOKENS]:
        out.append(raw.strip("\"'"))
    return out


def arg_path(guard, tok):
    """Protected path named by a token, also looking after `=` and a redirect."""
    tok = REDIRECT.sub("", tok, count=1).strip("\"'")
    hit = guard.protected(tok)
    if hit is None and "=" in tok:
        hit = guard.protected(tok.split("=", 1)[1].strip("\"'"))
    return hit


def write_target(guard, toks):
    """The protected path a simple command writes, or None."""
    if not toks:
        return None
    cmd = os.path.basename(toks[0])
    args = toks[1:]
    # redirects
    for i, t in enumerate(toks):
        m = REDIRECT.match(t)
        if not m:
            continue
        rest = t[m.end():]
        target = rest if rest else (toks[i + 1] if i + 1 < len(toks) else "")
        hit = guard.protected(target.strip("\"'"))
        if hit:
            return hit
    if cmd in WRITERS:
        for a in args:
            hit = arg_path(guard, a)
            if hit:
                return hit
    elif cmd == "cp":
        plain = [a for a in args if not a.startswith("-")]
        if plain:
            return arg_path(guard, plain[-1])
    elif cmd == "dd":
        for a in args:
            if a.startswith("of="):
                hit = guard.protected(a[3:].strip("\"'"))
                if hit:
                    return hit
    elif cmd == "sed":
        if any(a.startswith("--in-place") or re.match(r"^-[A-Za-z]*i", a) for a in args):
            for a in args:
                hit = arg_path(guard, a)
                if hit:
                    return hit
    return None


def deny(line):
    sys.stderr.write(line + "\n")
    sys.exit(2)


def note(command):
    try:
        import log
        key = os.environ.get("LOOM_REPO_KEY")
        if key:
            log.append(key, {"kind": "note", "check": "loom-state-guard",
                             "note": "names-protected", "target": command[:200]})
    except Exception:
        pass


def inspect(payload):
    if not isinstance(payload, dict):
        return
    inp = payload.get("tool_input")
    if not isinstance(inp, dict):
        return
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        cwd = os.getcwd()
    guard = Guard(os.environ.get("HOME", ""), cwd)
    tool = payload.get("tool_name")
    if tool in ("Edit", "Write", "MultiEdit"):
        path = inp.get("file_path")
        if isinstance(path, str):
            hit = guard.protected(path)
            if hit:
                deny("Loom's own state files are off limits to tools. %s is one of them." % hit)
        return
    if tool != "Bash":
        return
    command = inp.get("command")
    if not isinstance(command, str):
        return
    segments = [tokens(s) for s in SPLIT.split(command.replace(">|", ">"))]
    for toks in segments:
        if len(toks) >= 2 and os.path.basename(toks[0]) == "loom" and toks[1] == "off":
            deny("Switching Loom off is the owner's move. Ask them to run ! loom off.")
    for toks in segments:
        hit = write_target(guard, toks)
        if hit:
            deny("This command would write %s, one of Loom's own state files." % hit)
    for toks in segments:
        if any(arg_path(guard, t) for t in toks):
            note(command)
            return


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        return 0
    try:
        inspect(payload)
    except SystemExit:
        raise
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
