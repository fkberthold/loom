#!/usr/bin/env -S python3 -I
# check: loom-state-guard
# event: PreToolUse
# tools: .*
# fail: closed
# reason: An agent can't rewrite the files Loom trusts, which are session transcripts, exception records, hook logs and the repo state.
# added: 2026-11-29, intent layer phase 1 (loom-ypqm)
"""Deny agent writes to Loom's own state files.

This check is declared fail closed and runs on every tool call. An exception inside the scan is caught in main() and allows, so
a bug here can't block all work. Only a crash outside that, like a failed
interpreter start, counts as a crash to the dispatcher, which then denies.
Every path that can't prove a violation allows. The caller is the dispatcher,
which only needs the exit code and one stderr line.

Bash is read with shell quoting rules (plugin/spine/shellwords.py), so quoted
prose and heredoc bodies aren't commands. A command it can't read that way,
like one with an unbalanced quote, gets the older quote-blind scan.

A Bash call this check lets through also gets a copy of the repo's
.claude/workflow.json saved first, and the PostToolUse check
loom-state-restore puts it back if the call changed it anyway (loom-mqfw).
The logs, the state folder and session transcripts get no copy. Loom and
Claude Code append to them while a call runs, so a before and after hash
can't tell those writes from the agent's, and a transcript runs to tens of
megabytes. The command scan above stays their guard.

On every call, first, it sweeps the copies a call that never reported back
left behind, and holds the requirements record to its approved baseline
(plugin/guards/record_guard.py). What it puts back goes to the agent as one
context line, and the call goes on."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "spine"))
sys.path.insert(0, os.path.join(HERE, ".."))

SNAPSHOT = "loom-state"
RESTORED = ("A call changed %s, one of Loom's own state files, so Loom put back the "
            "copy it saved before the call. Changing Loom's state is the owner's move.")

WRITERS = ("tee", "truncate")
SHELLS = ("bash", "sh", "zsh", "dash", "ksh")
# A heredoc that feeds one of these is a command stream, so its body is read.
INTERPRETERS = SHELLS + ("python3", "python", "node", "perl", "ruby", "eval", "source")
SHELL_CODE = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
OTHER_CODE = re.compile(r"^(?:-[A-Za-z]*[ceE][A-Za-z]*|--eval|--print)$")
LINE_WORDS = re.compile(r"[\s;&|()<>`'\"]+")
# The blind scan's separators. `$(`, parentheses and backticks start a
# command too, so a command a parse error hid still comes out.
SPLIT = re.compile(r"&&|\|\||\$\(|[;|&\n()`]")
REDIRECT = re.compile(r"^(?:\d*|&)>[>|]?")
# An input redirect, but not a `<(` process substitution or a `<>` open.
INPUT = re.compile(r"^\d*<(?:<<?|&)?(?![(>])")
# Words that can come before the real command name.
RESERVED = ("if", "then", "else", "elif", "do", "while", "until", "!", "{")
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Wrappers that run the command after them, with their short and long flags
# that take a value. timeout's duration comes after its flags.
WRAPPERS = {
    "sudo": ("CDghpRrtTUu", ("--user", "--group", "--chdir", "--prompt", "--role",
                             "--type", "--other-user", "--close-from", "--host",
                             "--chroot", "--command-timeout")),
    "env": ("uCS", ("--unset", "--chdir", "--split-string")),
    "command": ("", ()),
    "exec": ("a", ()),
    "nohup": ("", ()),
    "nice": ("n", ("--adjustment",)),
    "timeout": ("sk", ("--signal", "--kill-after")),
    "time": ("", ()),
}
REMOVERS = ("rm", "unlink", "shred", "mv")
XARGS_SHORT = "IndELPsaJ"
XARGS_LONG = ("--max-args", "--max-procs", "--delimiter", "--arg-file",
              "--max-lines", "--eof", "--replace", "--max-chars")
FIND_EXEC = ("-exec", "-execdir", "-ok", "-okdir")
MAX_TOKENS = 20000
MAX_AWARE = 200000
MAX_DEPTH = 8

LOOM_OFF = "Switching Loom off is the owner's move. Ask them to run ! loom off."
WRITE = "This command would write %s, one of Loom's own state files."
TREE = "This command would remove or move %s, which holds Loom's own state files."
INTO = "This command would write into %s, which holds Loom's own state files."


class Guard:
    def __init__(self, home, cwd):
        # Resolve the protected roots once, so a symlinked ~/.claude or
        # ~/.loom (stow, chezmoi) still matches after realpath on the target.
        self.projects = self.state = self.logs = ""
        if home:
            try:
                self.projects = os.path.realpath(home + "/.claude/projects")
                self.state = os.path.realpath(home + "/.loom/state")
                self.logs = os.path.realpath(home + "/.loom/logs")
            except (ValueError, OSError):
                pass
        self.roots = [r for r in (self.state, self.logs, self.projects) if r]
        self.raw_home = home or ""
        self.cwd = cwd
        self.cache = {}

    def resolve(self, text):
        """The real path text names, or None when it can't name one of ours."""
        if text in self.cache:
            return self.cache[text]
        self.cache[text] = out = self._resolve(text)
        return out

    def _resolve(self, text):
        if not text or ("/" not in text and "~" not in text and "$" not in text):
            return None
        try:
            p = text.replace("${HOME}", self.raw_home).replace("$HOME", self.raw_home)
            if p == "~" or p.startswith("~/"):
                p = self.raw_home + p[1:]
            if not os.path.isabs(p):
                p = os.path.join(self.cwd, p)
            return os.path.realpath(p)
        except (ValueError, OSError):
            return None

    def protected(self, text):
        """The resolved path if text names a protected file, else None."""
        p = self.resolve(text)
        if p is None:
            return None
        if p.endswith("/.claude/workflow.json"):
            return p
        for root in (self.state, self.logs):
            if root and p.startswith(root + "/"):
                return p
        if self.projects and p.startswith(self.projects + "/") and p.endswith(".jsonl"):
            return p
        return None

    def root(self, text):
        """The resolved path if text names a protected folder itself, else None."""
        p = self.resolve(text)
        return p if p is not None and p in self.roots else None

    def above(self, text):
        """The resolved path if text names a folder that holds a protected one."""
        p = self.resolve(text)
        if p is None:
            return None
        prefix = p.rstrip("/") + "/"
        return p if any(r.startswith(prefix) for r in self.roots) else None


def tokens(segment):
    out = []
    for raw in segment.split()[:MAX_TOKENS]:
        out.append(raw.strip("\"'"))
    return out


def _after_eq(guard, fn, tok):
    """fn on a token, then on the text after its `=`, as in `--file=PATH`."""
    hit = fn(tok)
    if hit is None and "=" in tok:
        hit = fn(tok.split("=", 1)[1].strip("\"'"))
    return hit


def arg_path(guard, tok):
    """Protected path named by a token, also looking after `=` and a redirect."""
    tok = REDIRECT.sub("", tok, count=1).strip("\"'")
    return _after_eq(guard, guard.protected, tok)


def _plain(args):
    """Arguments that aren't flags, and the destination a -t flag names."""
    plain, dest, i = [], None, 0
    while i < len(args):
        a = args[i]
        i += 1
        if a in ("-t", "--target-directory") and i < len(args):
            dest = args[i]
            i += 1
        elif a.startswith("--target-directory="):
            dest = a.split("=", 1)[1]
        elif not a.startswith("-"):
            plain.append(a)
    return plain, dest


def _takes_value(flag, short, longs):
    if flag.startswith("--"):
        return flag in longs
    for k, ch in enumerate(flag[1:], 1):
        if ch in short:
            return k == len(flag) - 1
    return False


def real_command(words):
    """The words from the real command name on.

    Skips reserved words like `if` and `then`, NAME=value assignments, and
    wrappers like `sudo -u root` or `timeout 5` that run the next command."""
    i = 0
    while i < len(words):
        w = words[i]
        base = os.path.basename(w)
        if w in RESERVED or ASSIGN.match(w):
            i += 1
            continue
        if base not in WRAPPERS:
            break
        short, longs = WRAPPERS[base]
        i += 1
        while i < len(words) and words[i].startswith("-"):
            flag = words[i]
            i += 1
            if flag == "--":
                break
            if _takes_value(flag, short, longs):
                i += 1
        if base == "timeout":
            i += 1
    return words[i:]


def command_deny(guard, words, targets):
    """The deny line for one simple command, or None."""
    words = real_command(words)
    if len(words) >= 2 and os.path.basename(words[0]) == "loom" and words[1] == "off":
        return LOOM_OFF
    for t in targets:
        hit = guard.protected(t.strip("\"'"))
        if hit:
            return WRITE % hit
    if not words:
        return None
    cmd = os.path.basename(words[0])
    args = words[1:]
    if cmd in REMOVERS:
        plain, dest = _plain(args)
        if cmd == "mv" and dest is None and plain:
            dest = plain.pop()
        hit = extra_deny(remover_extra, guard, args, plain)
        if hit:
            return hit
        # Removing or moving a folder takes everything under it.
        for a in plain:
            hit = arg_path(guard, a)
            if hit:
                return WRITE % hit
            hit = _after_eq(guard, guard.root, a) or _after_eq(guard, guard.above, a)
            if hit:
                return TREE % hit
        if dest is not None:
            return dest_deny(guard, dest)
    elif cmd == "ln":
        plain, dest = _plain(args)
        if dest is None and len(plain) >= 2:
            dest = plain[-1]
        if dest is not None:
            return dest_deny(guard, dest)
    elif cmd in ("find", "rsync", "xargs"):
        return extra_deny(WHOLE[cmd], guard, args, None)
    elif cmd in WRITERS:
        for a in args:
            hit = arg_path(guard, a)
            if hit:
                return WRITE % hit
    elif cmd == "cp":
        plain, dest = _plain(args)
        if dest is None and plain:
            dest = plain[-1]
        if dest is not None:
            return dest_deny(guard, dest)
    elif cmd == "dd":
        for a in args:
            if a.startswith("of="):
                hit = guard.protected(a[3:].strip("\"'"))
                if hit:
                    return WRITE % hit
    elif cmd == "sed":
        if any(a.startswith("--in-place") or re.match(r"^-[A-Za-z]*i", a) for a in args):
            for a in args:
                hit = arg_path(guard, a)
                if hit:
                    return WRITE % hit
    return None


def extra_deny(fn, guard, args, plain):
    """Run one of the newer checks. A bug in it allows and leaves the older
    rules in force, since this check is fail closed on every call."""
    try:
        return fn(guard, args, plain)
    except Exception:
        return None


def feed_names(guard, tok):
    """A protected file or folder, or a folder that holds one but sits below
    HOME. A search root like ~ or / is too broad to count."""
    hit = guard.protected(tok) or guard.root(tok)
    if hit:
        return hit
    hit = guard.above(tok)
    home = os.path.realpath(guard.raw_home) if guard.raw_home else ""
    if hit and home and hit.startswith(home + "/"):
        return hit
    return None


def remover_extra(guard, args, plain):
    """rm, unlink, shred and mv on a command substitution that names state,
    on a repo's .claude folder, or on one folder under ~/.claude/projects."""
    recursive = any(a == "--recursive" or re.match(r"^-[A-Za-z]*[rR]", a)
                    for a in args if a.startswith("-") and a != "--")
    for a in plain:
        a = a.strip("\"'")
        p = guard.resolve(a)
        if p is None and a.rstrip("/") == ".claude":
            p = os.path.realpath(os.path.join(guard.cwd, ".claude"))
        if p is None:
            continue
        if os.path.basename(p) == ".claude" and os.path.exists(p + "/workflow.json"):
            return TREE % p
        if recursive and guard.projects and p.startswith(guard.projects + "/") \
                and "/" not in p[len(guard.projects) + 1:]:
            return TREE % p
    return None


def find_deny(guard, args, _unused):
    """find that deletes under a protected file or folder."""
    kills = "-delete" in args
    for j, a in enumerate(args):
        if a in FIND_EXEC and j + 1 < len(args) and os.path.basename(args[j + 1]) in REMOVERS:
            kills = True
    if not kills:
        return None
    i = 0
    while i < len(args) and (args[i] in ("-H", "-L", "-P") or args[i].startswith("-O")):
        i += 1
    while i < len(args) and not args[i].startswith("-") and args[i] not in ("(", "!", ")"):
        t = args[i].strip("\"'")
        hit = guard.protected(t) or guard.root(t)
        if hit:
            return TREE % hit
        i += 1
    return None


def rsync_deny(guard, args, _unused):
    """rsync into a protected path, or with --delete into a folder above one."""
    plain, dest = _plain(args)
    if dest is None and len(plain) >= 2:
        dest = plain[-1]
    if dest is None:
        return None
    hit = dest_deny(guard, dest)
    if hit:
        return hit
    if any(a.startswith("--delete") for a in args):
        hit = guard.above(dest.strip("\"'"))
        if hit:
            return TREE % hit
    return None


def xargs_inner(args):
    """The command xargs runs, with its own flags skipped."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        a = args[i]
        i += 1
        if a == "--":
            break
        if a.startswith("--"):
            if a in XARGS_LONG:
                i += 1
        elif _takes_value(a, XARGS_SHORT, ()):
            i += 1
    return args[i:]


def xargs_deny(guard, args, _unused):
    """xargs rm with a protected path on its own command line."""
    inner = xargs_inner(args)
    if inner and os.path.basename(inner[0]) in REMOVERS:
        return command_deny(guard, inner, [])
    return None


WHOLE = {"find": find_deny, "rsync": rsync_deny, "xargs": xargs_deny}


SUBST_ARG = re.compile(r"\b(?:rm|unlink|shred|mv)\b[^;&|\n]*?(?:\$\(|`)([^)`\n]*)")


def substitution_feed(guard, command):
    """`rm $(echo PATH)`. The substitution splits into its own command, so the
    remover never sees what it names. Look at the text inside it."""
    if len(command) > 20000:
        return None
    for m in SUBST_ARG.finditer(command):
        for t in re.split(r"[\s$()`'\"]+", m.group(1)):
            hit = feed_names(guard, t)
            if hit:
                return TREE % hit
    return None


def feeds(guard, command):
    return xargs_feed(guard, command) or substitution_feed(guard, command)


def xargs_feed(guard, command):
    """`echo PATH | xargs rm`, `xargs rm <<< PATH` and the like. When the
    command runs xargs on a remover, any token that names state counts."""
    segs = [tokens(s) for s in SPLIT.split(command.replace(">|", ">"))]
    runs = False
    for toks in segs:
        real = real_command(toks)
        if real and os.path.basename(real[0]) == "xargs":
            inner = xargs_inner(real[1:])
            if inner and os.path.basename(inner[0]) in REMOVERS:
                runs = True
    if not runs:
        return None
    for toks in segs:
        for t in toks:
            hit = feed_names(guard, REDIRECT.sub("", t, count=1))
            if hit:
                return TREE % hit
    return None


def dest_deny(guard, dest):
    """A copy or move into a protected file or folder."""
    hit = arg_path(guard, dest)
    if hit:
        return WRITE % hit
    hit = _after_eq(guard, guard.root, dest.strip("\"'"))
    return INTO % hit if hit else None


def blind_command(toks):
    """Split quote-blind tokens into words and the targets of `>` redirects.

    An input redirect and its file drop out, since they're neither."""
    words, targets, i = [], [], 0
    while i < len(toks):
        t = toks[i]
        i += 1
        m = REDIRECT.match(t)
        if m:
            rest = t[m.end():]
            if rest:
                targets.append(rest)
            elif i < len(toks):
                targets.append(toks[i])
                i += 1
            continue
        m = INPUT.match(t)
        if m:
            if not t[m.end():]:
                i += 1
            continue
        words.append(t)
    return words, targets


def blind(guard, text):
    """The older quote-blind scan. It splits at separators even inside quotes.

    The `&` in a redirect like `<&0`, `>&2` or `&>` isn't a separator, so
    those fold to `<` and `>` first."""
    text = text.replace(">|", ">").replace("<&", "<").replace(">&", ">").replace("&>", ">")
    for seg in SPLIT.split(text):
        line = command_deny(guard, *blind_command(tokens(seg)))
        if line:
            return line
    return None


def feeds_interpreter(line):
    return any(os.path.basename(w) in INTERPRETERS for w in LINE_WORDS.split(line))


def code_args(words):
    """Code a command carries in its arguments, as (text, is_shell) pairs."""
    for j, w in enumerate(words):
        base = os.path.basename(w)
        if base == "eval":
            return [(" ".join(words[j + 1:]), True)]
        pat = SHELL_CODE if base in SHELLS else OTHER_CODE if base in INTERPRETERS else None
        if pat is None:
            continue
        for k in range(j + 1, len(words)):
            if pat.match(words[k]):
                return [(a, base in SHELLS) for a in words[k + 1:]]
    return []


def aware(guard, sw, command, depth=0):
    """The deny line for a command read with shell quoting rules, or None."""
    if depth > MAX_DEPTH or len(command) > MAX_AWARE:
        return blind(guard, command)
    rest, docs = sw.heredocs(command)
    try:
        marked = sw.marked_tokens(rest)
    except (ValueError, RecursionError):
        return blind(guard, command)
    for body, line in docs:
        if feeds_interpreter(line):
            hit = blind(guard, body)
            if hit:
                return hit
    for words, targets in sw.commands(marked):
        hit = command_deny(guard, words, targets)
        if hit:
            return hit
        for code, shell in code_args(words):
            hit = aware(guard, sw, code, depth + 1) if shell else blind(guard, code)
            if hit:
                return hit
    # A $(...) or backtick inside double quotes still runs. Only what's
    # inside it is a command. The prose around it is part of the word.
    for t, _ in marked:
        if "$(" in t or "`" in t:
            try:
                inners = sw.substitutions(t)
            except (ValueError, RecursionError):
                # A `$((` bash reads as a command, or nesting too deep to
                # read. The blind scan splits at `$(` and parentheses.
                hit = blind(guard, t)
                if hit:
                    return hit
                continue
            for inner in inners:
                hit = aware(guard, sw, inner, depth + 1)
                if hit:
                    return hit
    return None


def bash_deny(guard, command):
    feed = lambda g, a, p: feeds(g, command)
    try:
        import shellwords
    except Exception:
        return blind(guard, command) or extra_deny(feed, guard, None, None)
    try:
        return aware(guard, shellwords, command) or extra_deny(feed, guard, None, None)
    except Exception:
        # The quote-aware read is new code on every Bash call. If it ever
        # breaks, fall back to the scan it replaced rather than allow.
        return blind(guard, command)


# Every deny names the route and ends with the bead tail (loom-REQ-64).
TAIL = ("If you think this block is wrong, file a bead with what you ran and this "
        "message (bd create ...).")
ROUTE = "See docs/reference/loom-plugin.md#loom-state-guard for what each file is for."


def with_tail(line, route=ROUTE):
    """One line that says the route and ends with the bead tail."""
    line = " ".join(line.split())
    if TAIL in line:
        return line
    if route and route not in line:
        line += " " + route
    return line + " " + TAIL


def deny(line, route=ROUTE):
    sys.stderr.write(with_tail(line, route) + "\n")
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


def names(guard, tok):
    """A token that names a protected file or folder, read or write."""
    return arg_path(guard, tok) or _after_eq(guard, guard.root, REDIRECT.sub("", tok, count=1))


def workflow_paths(cwd):
    """The workflow.json of the call's checkout and of its main checkout."""
    import state
    repo = state.find_repo(cwd)
    if repo is None:
        return []
    out = []
    for root in (repo.toplevel, repo.main_root):
        p = os.path.join(root, ".claude", "workflow.json")
        if p not in out:
            out.append(p)
    return out


def save_workflow(payload, cwd):
    """Save workflow.json before a Bash call, for loom-state-restore.

    A failure saves nothing, so the call goes on with the scan as its guard.
    This check allows on its own errors."""
    key = os.environ.get("LOOM_REPO_KEY")
    try:
        from guards import snapshot
        paths = workflow_paths(cwd)
        if paths:
            snapshot.take(snapshot.folder(key, SNAPSHOT, payload), paths)
    except Exception:
        pass


def hold(payload, cwd):
    """Every PreToolUse, before anything else. Sweep the copies a call that
    never reported back left behind, and hold the requirements record to its
    approved baseline (loom-mqfw). A record that doesn't match denies every
    tool but Read, Grep and Glob. Returns report lines."""
    key = os.environ.get("LOOM_REPO_KEY")
    lines = []
    try:
        from guards import snapshot
        back = snapshot.sweep(snapshot.root(key, SNAPSHOT))
        if back:
            lines.append(RESTORED % ", ".join(back))
    except Exception:
        pass
    try:
        from guards import record_guard
        got = record_guard.pre(payload, key)
    except Exception:
        got = None
    if got is not None:
        kind, line = got
        if kind == "deny":
            deny(line, route=None)
        lines.append(line)
    return lines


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
    line = bash_deny(guard, command)
    if line:
        deny(line)
    save_workflow(payload, cwd)
    # The note pass stays quote-blind, so prose that names a file counts too.
    for seg in SPLIT.split(command.replace(">|", ">")):
        if any(names(guard, t) for t in tokens(seg)):
            note(command)
            return


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        return 0
    lines = []
    if isinstance(payload, dict):
        cwd = payload.get("cwd")
        lines = hold(payload, cwd if isinstance(cwd, str) and cwd else os.getcwd())
    try:
        inspect(payload)
    except SystemExit:
        raise
    except Exception:
        pass
    if lines:
        sys.stdout.write(" ".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
