"""The apply gate's logic. The check in plugin/checks/ is a thin wrapper.

Stdlib only. The gate rebuilds the record as an Edit, Write or MultiEdit
would leave it, lists the binding changes between the record now and after,
and checks each change's owner reply against the main session's transcript.
It also checks that each new item, or one whose anchor or source changed,
quotes words the owner typed. It never re-checks structure, since the checker
does that at commit time.
"""
import fnmatch
import os
import re
import sys
from dataclasses import dataclass
from typing import Optional

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "spine"))

import owner  # noqa: E402
import shellwords  # noqa: E402

BINDING = ("text", "type", "clarifies", "source", "anchor")
TERM_BINDING = ("definition",)

BASH_DENY = ("Change .claude/requirements.yaml with Edit or Write so the apply "
             "gate can check the owner's replies. Read it with Read.")
FORMAT_DENY = ("Loom can't read this transcript's format, so the apply gate "
               "can't verify replies.")
NEXT = "Show the owner the change, then record their reply word for word."
NO_ANCHOR = ("%s has no anchor quoting the owner. Quote the owner's words in "
             "anchor.quote, with anchor.date, or ask the owner to state the intent.")
QUOTE_DENY = ('%s\'s anchor quote "%s" isn\'t in anything the owner typed on %s in '
              "session %s. Quote the owner's words exactly, or ask the owner to state "
              "the intent.")
NO_SESSION = ("%s's anchor names session %s, and Loom can't find its transcript in "
              "this project. Name a session from this project, or quote the owner "
              "from this one.")
ORDER_DENY = ("%s's anchor comes from a message typed after its text was last shown, "
              "so the reply can't be its own anchor. Anchor it to what the owner said "
              "before.")
REPLY_DENY = ("%s's anchor matches the owner's reply to this change, so the reply would be "
              "its own anchor. An earlier reply in the same words counts too. Anchor it to "
              "what the owner said before.")
# `session <id>` stays literal. It shows the form, not a real id.
UNNAMED = ("%s's anchor quote isn't in this session's transcript. Name the session it "
           "came from in anchor.where, as `session <id>`.")
# An anchor's where names its session as `session <uuid>`, the transcript's
# file name. Only lowercase hex counts, so the id is safe to join to a path.
SESSION = re.compile(r"(?<![\w-])session\s+([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
                     r"[0-9a-f]{4}-[0-9a-f]{12})(?![\w-])")

RECORD = "requirements.yaml"
# Commands that can't write a file they name, except through a redirect,
# which the redirect rule catches.
READERS = ("ls", "test", "stat", "diff", "cmp", "wc", "head", "tail", "cat", "grep",
           "cut", "tr", "nl", "jq")
# NAME= at the start of a word. Alone it's an assignment, before a command an
# environment prefix.
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# The only environment prefixes allowed, and only before git. Any other value
# could name a program the pager or a loader runs.
SAFE_ENV = ("GIT_PAGER=cat", "PAGER=cat", "GIT_PAGER=", "PAGER=")
# git options that come before the subcommand and only change where it looks
# or whether it pages.
GIT_GLOBAL = ("--no-pager", "-P")
# sed scripts that only print a line or a range.
SED_PRINT = re.compile(r"(?:\d+|\$)(?:,(?:\d+|\$))?p")
SED_FLAGS = re.compile(r"-[nEr]+|--(?:quiet|silent)")
# Commands that may mention the record in prose but not take it as a file.
# A bare path word could be a file argument, so only a word with whitespace
# in it, as in a quoted note, may name the record.
PROSE = ("bd", "echo", "printf")
# bd flags that write the file they're given, such as --mem-profile.
BD_FILE_FLAG = re.compile(
    r"^(?:-o|--output|--db|--(?:[\w-]*-)?file|--(?:[\w-]*-)?path|--[\w-]*profile)$")
GIT_OK = ("add", "diff", "show", "status", "log", "blame", "commit")
# Loom's own scripts that only read the record. generate.py writes only to
# its --out path.
READ_SCRIPTS = ("plugin/intent/check.py", "plugin/intent/generate.py")
# The quote-blind scan, used only on heredoc bodies, where bash reads every
# quote as a literal. Quiet redirects drop out first, since `&` splits.
QUIET = re.compile(r"(?<!\S)(?:[0-9]?>&[0-9]|2>/dev/null|>/dev/null)(?!\S)")
# A chain ends at these. Within one, pipes, parentheses and backticks link
# commands that can feed each other.
SEQ = re.compile(r"&&|\|\||[;&\n]")
LINK = re.compile(r"\$\(|[|()`]")
# A body line ending in a pipe, && or || carries on past the newline, and
# an unescaped backslash-newline joins two lines.
JOIN = re.compile(r"(\|&?|&&)[ \t]*(?:\n[ \t]*)+")
CONTINUE = re.compile(r"(?<!\\)((?:\\\\)*)\\\n")
MAX_DEPTH = 8
# yq short flags that take a value. The rest of a cluster after one is that value.
YQ_VALUE = "fIpos"


class GateDeny(Exception):
    def __init__(self, line):
        super().__init__(line)
        self.line = line


@dataclass
class Change:
    kind: str
    key: str
    needle: Optional[str]
    entry: Optional[dict]
    term: bool = False
    # True when an update moves the item's anchor, so its order is checked.
    anchor_moved: bool = False


# ---------------------------------------------------------------- after_text

def _replace(text, edit):
    if not isinstance(edit, dict):
        return None
    old, new = edit.get("old_string"), edit.get("new_string")
    if not isinstance(old, str) or not old or not isinstance(new, str):
        return None
    n = text.count(old)
    if n == 0:
        return None
    if edit.get("replace_all") is True:
        return text.replace(old, new)
    if n > 1:
        return None
    return text.replace(old, new, 1)


def after_text(tool_name, tool_input, current):
    """The file text after the call, or None when it can't be rebuilt."""
    if not isinstance(tool_input, dict):
        return None
    if tool_name == "Write":
        content = tool_input.get("content")
        return content if isinstance(content, str) else None
    if current is None:
        return None
    if tool_name == "Edit":
        return _replace(current, tool_input)
    if tool_name == "MultiEdit":
        edits = tool_input.get("edits")
        if not isinstance(edits, list) or not edits:
            return None
        text = current
        for e in edits:
            text = _replace(text, e)
            if text is None:
                return None
        return text
    return None


# ----------------------------------------------------------------- bash_line

# What a Bash check knows about where the call runs. dirs holds each folder
# a relative path could resolve from, as a tuple of components, or None when
# it can't be known. record is True when the call's repo holds a record.
_CTX = {"dirs": [None], "record": True}
GLOB = "*?[{"
# A word that expands a variable or a substitution, so its value is unknown.
VAR_REF = re.compile(r"\$[{(\w@*#?!-]|`")
# Shell special parameters, like $? or ${#}. They're never a path, so they're
# taken out before the glob and $-path checks read a word.
SPECIAL = re.compile(r"\$(?:[?#$!*@0-9-]|\{[?#$!*@0-9-]\})")
# An array element or count, like ${a[0]} or ${#a[@]}. Its brackets are a
# subscript, not a glob, so it reads as the plain variable $a.
SUBSCRIPT = re.compile(r"\$\{#?([A-Za-z_]\w*)\[[^\]{}$`\\]*\]\}")
# A variable in the last part of a glob path, unless a backslash escapes its $.
LIVE_VAR = re.compile(r"(?<!\\)\$[{(\w@*#?!-]|(?<!\\)`")


def _plain(tok):
    """tok with its special parameters taken out and its subscripts folded."""
    if "$" not in tok:
        return tok
    return SUBSCRIPT.sub(r"$\1", SPECIAL.sub("", tok))
# Commands that write or remove a file they're given.
WRITERS = ("rm", "mv", "cp", "tee", "truncate", "sed", "perl", "dd", "install", "ln",
           "touch", "shred", "rsync", "patch", "ed", "ex", "unlink", "chmod", "chown",
           "awk", "yq", "xargs")
MAX_ALTS = 256
MAX_DIRS = 64


def _braces(s):
    """Bash brace expansion of s, or None past MAX_ALTS. A `{a..b}` becomes `*`."""
    out = [""]
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c != "{" or (i > 0 and s[i - 1] == "$"):
            out = [o + c for o in out]
            i += 1
            continue
        level, j, cuts = 0, i, []
        while j < n:
            if s[j] == "{":
                level += 1
            elif s[j] == "}":
                level -= 1
                if level == 0:
                    break
            elif s[j] == "," and level == 1:
                cuts.append(j)
            j += 1
        if j >= n:
            out = [o + s[i:] for o in out]
            break
        inner = s[i + 1:j]
        if cuts:
            edges = [i] + cuts + [j]
            parts = []
            for a, b in zip(edges, edges[1:]):
                sub = _braces(s[a + 1:b])
                if sub is None:
                    return None
                parts.extend(sub)
        elif ".." in inner:
            parts = ["*"]
        else:
            parts = ["{" + inner + "}"]
        out = [o + p for o in out for p in parts]
        if len(out) > MAX_ALTS:
            return None
        i = j + 1
    return out


def _resolve(start, comps):
    """The last folder of start joined with comps, or None when unknown."""
    stack = list(start) if start is not None else None
    for c in comps:
        if c in ("", "."):
            continue
        if VAR_REF.search(c) or c.startswith("~"):
            return None
        if c == "..":
            if not stack:
                return None
            stack.pop()
        elif stack is None:
            stack = [c]
        else:
            stack.append(c)
    if not stack:
        return None if stack is None else ""
    return stack[-1]


def _glob_hit(a):
    """True when glob path a could match the record from a folder in _CTX."""
    parts = a.split("/")
    base = parts[-1]
    # A variable in the last part could expand to anything. A bare `$`, as
    # at the end of a regex, isn't one, and nor is an escaped `\$` in a sed
    # script.
    if LIVE_VAR.search(base):
        return True
    if not fnmatch.fnmatchcase(RECORD, base):
        return False
    comps = parts[:-1]
    starts = [()] if a.startswith("/") else _CTX["dirs"]
    if comps and comps[0].startswith("~"):
        return True
    for start in starts:
        last = _resolve(start, comps)
        if last is None or fnmatch.fnmatchcase(".claude", last.lower()):
            return True
    return False


def _could_name(tok):
    """True when a glob or brace in tok could expand to the record's path."""
    if not any(c in tok for c in GLOB):
        return False
    for piece in tok.lower().split():
        if not any(c in piece for c in GLOB):
            continue
        try:
            alts = _braces(piece)
        except RecursionError:
            return True
        if alts is None:
            return True
        for a in alts:
            if RECORD in a or (any(c in a for c in "*?[") and _glob_hit(a)):
                return True
    return False


def _names_record(tok):
    # Any word holding the path names it, so code like
    # open(".claude/requirements.yaml","w") counts as well as a bare path.
    # Case doesn't matter, since a filesystem may fold it, and a glob or
    # brace that could expand to the path counts too.
    tok = _plain(tok)
    return RECORD in tok.lower() or _could_name(tok)


def _record_near(cwd):
    """True when a record sits in cwd's repo, or cwd is unknown."""
    if not isinstance(cwd, str) or not cwd:
        return True
    d = os.path.abspath(cwd)
    while True:
        if os.path.isfile(os.path.join(d, ".claude", RECORD)):
            return True
        if os.path.exists(os.path.join(d, ".git")):
            return False
        up = os.path.dirname(d)
        if up == d:
            return False
        d = up


def _comps(path):
    return tuple(c for c in os.path.normpath(path).lower().split("/") if c)


def _after_cd(words, dirs):
    """dirs plus where a `cd` in words leads. Old folders stay, to be safe."""
    if not words or words[0] != "cd":
        return dirs
    args = [w for w in words[1:] if not w.startswith("-") or w == "-"]
    new = []
    for d in dirs:
        if not args or args[0] == "-" or VAR_REF.search(args[0]) or any(
                c in args[0] for c in GLOB) or args[0].startswith("~"):
            new.append(None)
        elif args[0].startswith("/"):
            new.append(_comps(args[0]))
        elif d is None:
            new.append(None)
        else:
            stack = list(d)
            for c in args[0].lower().split("/"):
                if c in ("", "."):
                    continue
                if c != "..":
                    stack.append(c)
                elif stack:
                    stack.pop()
                else:
                    stack = None
                    break
            new.append(tuple(stack) if stack is not None else None)
    out = list(dirs)
    for n in new:
        if n not in out:
            out.append(n)
    # A long run of cds can't grow the list without bound. Past the cap the
    # folder is unknown, which judges every glob as though it could match.
    return out if len(out) <= MAX_DIRS else [None]


# Variables that choose a program git or a reader runs. Setting one in a call
# that names the record is refused, but a GIT_PAGER=cat prefix on git isn't.
STEER_VAR = re.compile(r"(?:GIT_EXTERNAL_DIFF|GIT_PAGER|PAGER|LESS\w*|GIT_CONFIG\w*|PATH)(?:=|$)")
DECLARE = ("export", "declare", "typeset", "readonly", "local", "env")


def _steers(words):
    """True when a command sets a steering variable or runs git config."""
    if not words:
        return False
    if _assigns(words) and any(STEER_VAR.match(w) for w in words):
        return True
    if words[0] in DECLARE and any(STEER_VAR.match(w) for w in words[1:]):
        return True
    k = 0
    while k < len(words) and ASSIGN.match(words[k]):
        k += 1
    rest = words[k:]
    if rest[:1] == ["git"]:
        i = 1
        while i < len(rest) and (rest[i] in GIT_GLOBAL or rest[i] == "-C"):
            i += 2 if rest[i] == "-C" else 1
        return rest[i:i + 1] == ["config"]
    return False


SEQ_OPS = ("&&", "||", ";", "&", "\n", ";;")
# ${x:=...} and ${x=...} assign x when it's unset or empty.
DEFAULT_SET = re.compile(r"\$\{\w+:?=")
# $_ and ${_}, the last word of the command before.
LAST_ARG = re.compile(r"\$(?:_(?!\w)|\{_\})")
SCRIPTED = ("sed", "awk", "perl")


# Words that point at the record's folder or name. The gate stops accidents,
# not an adversary, so a $-built path counts only when its literal parts, or
# a value set earlier in the same call, say requirements or end at the
# .claude folder, where a variable could finish the record's path. A deeper
# path like .claude/worktrees/a doesn't count.
MENTION = re.compile(r"(?i)requirements|\.claude")
POINTS = re.compile(r"(?i)requirements|\.claude/?$")
VAR_NAME = re.compile(r"\$\{?(\w+)")
VAR_PART = re.compile(r"\$\{[^}]*\}|\$\w+")


def _dollar_write(marked, text):
    """True when a writer or a redirect takes a $-built path that might be the record's.

    A $-built word counts when its literal parts mention .claude or
    requirements, or a variable it uses was set to such a value earlier in
    the call. A substitution counts when the call mentions either anywhere.
    A writer and its word share a list item, which runs from one `;`, `&`,
    `&&`, `||` or newline to the next. A sed, awk or perl script isn't a
    path, so its `$` doesn't count."""
    if not MENTION.search(text):
        return False
    hot = set()

    def sus(word):
        word = _plain(word)
        if not VAR_REF.search(word):
            return False
        return bool(POINTS.search(VAR_PART.sub("", word))
                    or any(v in hot for v in VAR_NAME.findall(word)))

    def note(word):
        name, _, value = word.partition("=")
        if POINTS.search(value) or any(v in hot for v in VAR_NAME.findall(value)):
            hot.add(name)

    writer = dynamic = target = skip_in = declare = False
    start, scripted, pending, skip, prev = True, False, False, False, None
    for t, op in marked:
        if op:
            subs = shellwords._split_op(t)
            opens = "`" in subs or ("(" in subs and prev == "$")
            # A redirect whose target opens a substitution writes where it says.
            if target and opens:
                return True
            target = False
            if any(s in SEQ_OPS for s in subs):
                if writer and dynamic:
                    return True
                writer = dynamic = False
            if opens:
                dynamic = True
            if subs and subs[-1] in shellwords.REDIRECT_OPS:
                target = True
                prev = t
                continue
            if subs and subs[-1] in shellwords.INPUT_OPS:
                # The word after an input redirect is a file or a marker.
                skip_in = True
                prev = t
                continue
            start, scripted, pending, skip, declare, prev = True, False, False, False, False, t
            continue
        if target:
            # The word after a redirect is its target. A digit or - after >&
            # copies a descriptor.
            target = False
            if t == "$":
                prev = t
                target = True
                continue
            if sus(t):
                return True
            prev = t
            continue
        prev = t
        if skip_in:
            skip_in = False
            continue
        if start:
            if ASSIGN.match(t):
                note(t)
                continue
            start = False
            writer = writer or t in WRITERS
            scripted = pending = t in SCRIPTED
            declare = t in DECLARE
            continue
        if declare and ASSIGN.match(t):
            note(t)
            continue
        if skip:
            skip = pending = False
            continue
        if scripted and t in ("-e", "--expression", "-f"):
            skip = True
            continue
        if pending and not t.startswith("-"):
            pending = False
            continue
        if sus(t):
            dynamic = True
    return writer and dynamic


def _yq_ok(args):
    for a in args:
        if a.startswith("--"):
            if a.startswith(("--inplace", "--split-exp", "--security-enable-system")):
                return False
        elif a.startswith("-") and len(a) > 1:
            for ch in a[1:]:
                if ch in "is":
                    return False
                if ch in YQ_VALUE or ch == "=":
                    break
    return True


def _read_script(args):
    """python3 [-I] running one of Loom's read-only intent scripts."""
    if args[:1] == ["-I"]:
        args = args[1:]
    if not args:
        return False
    script = args[0]
    if not any(script == s or script.endswith("/" + s) for s in READ_SCRIPTS):
        return False
    rest = args[1:]
    for i, a in enumerate(rest):
        out = rest[i + 1] if a == "--out" and i + 1 < len(rest) else (
            a[len("--out="):] if a.startswith("--out=") else None)
        if out is not None and _names_record(out):
            return False
    return True


def _prose_ok(cmd, args):
    """bd, echo or printf may name the record only inside prose."""
    for k, a in enumerate(args):
        if _names_record(a) and not any(ch.isspace() for ch in a):
            return False
        if cmd != "bd":
            continue
        # A path with a space in it still names a file, so check bd's file
        # flags by their value too.
        flag, eq, val = a.partition("=")
        if eq and BD_FILE_FLAG.match(flag) and _names_record(val):
            return False
        if BD_FILE_FLAG.match(a) and k + 1 < len(args) and _names_record(args[k + 1]):
            return False
        if a.startswith("-o") and not a.startswith("--") and _names_record(a[2:]):
            return False
    return True


def _long_prefix(arg, *names):
    """True when arg's option name is an abbreviation of one of names."""
    name = arg.split("=", 1)[0]
    return len(name) > 2 and any(n.startswith(name) for n in names)


def _sort_ok(args):
    """sort without -o or --compress-program, which write or run."""
    for a in args:
        if a.startswith("--"):
            if _long_prefix(a, "--output", "--compress-program"):
                return False
        elif a.startswith("-") and len(a) > 1:
            for ch in a[1:]:
                if ch == "o":
                    return False
                if ch in "ktTS":
                    break
    return True


def _uniq_ok(args):
    """uniq with one file at most, since a second one is its output."""
    files, opts = 0, True
    for a in args:
        if opts and a == "--":
            opts = False
        elif opts and a.startswith("-") and a != "-":
            continue
        else:
            files += 1
    return files < 2


def _sed_ok(args):
    """sed printing a line or a range, with no other script or flag."""
    scripts = [a for a in args if not a.startswith("-")]
    flags = [a for a in args if a.startswith("-")]
    return (bool(scripts) and SED_PRINT.fullmatch(scripts[0]) is not None
            and all(SED_FLAGS.fullmatch(f) for f in flags))


def _git_ok(args):
    i = 0
    while i < len(args):
        if args[i] in GIT_GLOBAL:
            i += 1
        elif args[i] == "-C" and i + 1 < len(args):
            i += 2
        else:
            break
    rest = args[i:]
    return (bool(rest) and rest[0] in GIT_OK
            and not any(a.startswith("--output") or _long_prefix(a, "--output") for a in rest))


def _allowed(toks, assign=True):
    """True when the simple command can't write the record.

    With assign, an assignment alone passes, and GIT_PAGER=cat or PAGER=cat
    may come before git. The heredoc scan passes assign=False."""
    n = 0
    while n < len(toks) and ASSIGN.match(toks[n]):
        n += 1
    if n:
        if not assign:
            return False
        if n == len(toks):
            return True
        if toks[n] != "git" or not all(t in SAFE_ENV for t in toks[:n]):
            return False
        toks = toks[n:]
    cmd, args = toks[0], toks[1:]
    if cmd in PROSE:
        return _prose_ok(cmd, args)
    if cmd in READERS:
        return True
    if cmd == "python3":
        return _read_script(args)
    if cmd == "yq":
        return _yq_ok(args)
    if cmd == "git":
        return _git_ok(args)
    if cmd == "sort":
        return _sort_ok(args)
    if cmd == "uniq":
        return _uniq_ok(args)
    if cmd == "sed":
        return _sed_ok(args)
    return False


def _assigns(words):
    """True when the simple command sets a variable: only assignments, or printf -v."""
    if words[:1] == ["printf"] and any(w.startswith("-v") for w in words[1:]):
        return True
    return bool(words) and all(ASSIGN.match(w) for w in words)


def _loose(words):
    """In a strict check, a word that expands a variable might be the path."""
    return [w + RECORD if VAR_REF.search(_plain(w)) else w for w in words]


def _blind_line(text):
    text = JOIN.sub(r"\1 ", CONTINUE.sub(r"\1", text))
    # The `&` in `|&`, `<&`, `>&` or `&>` isn't a separator, so fold those
    # once the quiet redirects are gone.
    text = QUIET.sub(" ", text)
    text = text.replace("|&", "|").replace("<&", "<").replace(">&", ">").replace("&>", ">")
    for part in SEQ.split(text):
        pieces = LINK.split(part)
        segs = [[t.strip("\"'") for t in p.split()] for p in pieces]
        if not any(_names_record(t) for toks in segs for t in toks):
            continue
        # Every command linked to one that names the record must pass too.
        for piece, toks in zip(pieces, segs):
            if toks and (">" in piece or not _allowed(toks, assign=False)):
                return BASH_DENY
    return None


DOC_EXT = (".md", ".txt", ".csv", ".log")
# Files that steer the agent or the tools, so they never count as plain docs.
STEERING = ("claude.md", "agents.md", ".mcp.json", "settings.json", "settings.local.json")
# The whole call, as one data heredoc: cat > FILE or tee FILE, quoted marker.
DATA_CALL = re.compile(
    r"""(?:cat\s*>\s*|tee\s+)([^\s'"`$;&|<>()*?\[\]~\\]+)\s*<<\s*(?:'[^'\s]+'|"[^"\s]+")""")


def _data_heredoc(line, rest, ndocs, command):
    """True when the whole call is one cat or tee feeding a quoted heredoc.

    Nothing else may share the call: no second command, separator, pipe or
    heredoc. The single target needs a doc extension and a path with no `..`,
    `~`, `$` or glob, nothing under .git or .claude, and a name that isn't
    one of the files that steer the agent. An unquoted marker is never data,
    since bash runs `$(...)` and backticks in that body."""
    # Bash keeps a \r in a quoted marker, so a CRLF call ends its body somewhere
    # the reader doesn't. Refuse any call that holds one.
    if "\r" in command or ndocs != 1 or rest.strip() != line.strip():
        return False
    m = DATA_CALL.fullmatch(line.strip())
    if not m:
        return False
    t = m.group(1)
    parts = t.split("/")
    return (t.lower().endswith(DOC_EXT)
            and not {"..", ".git", ".claude"} & set(parts)
            and parts[-1].lower() not in STEERING)


def _inners_deny(text, depth, strict):
    """True when a substitution in text fails the check."""
    if "$(" not in text and "`" not in text:
        return False
    try:
        inners = shellwords.substitutions(text)
    except (ValueError, RecursionError):
        return True
    return any(_check(inner, depth + 1, strict) for inner in inners)


def bash_line(command, depth=0, cwd=None):
    """The deny line for a Bash command that names the record, or None.

    cwd is the call's folder. Without it, relative globs and $-built paths
    are judged as though they could reach the record."""
    _CTX["dirs"] = [_comps(cwd) if isinstance(cwd, str) and cwd else None]
    _CTX["record"] = _record_near(cwd)
    return _check(command, depth, False)


def _check(command, depth, strict):
    """The deny line, or None. A strict check holds every command to the
    allowlist, whether or not it names the record."""
    if not isinstance(command, str) or depth > MAX_DEPTH:
        return BASH_DENY
    rest, docs = shellwords.heredocs(command)
    # A heredoc body gets the quote-blind scan, which reads every quote as a
    # literal, the way bash does there. A body that only feeds cat or tee is
    # data, so it isn't scanned.
    live = [body for body, line in docs if not _data_heredoc(line, rest, len(docs), command)]
    if any(_blind_line(body) for body in live):
        return BASH_DENY
    # A body that names the record feeds it to the command that opened the
    # heredoc, so the whole call is held to the allowlist.
    if any(_names_record(body) for body in live):
        strict = True
    # A command the reader can't parse is refused. That covers an unbalanced
    # quote, nesting past the reader's limit, and a `$((` that bash would read
    # as a command rather than arithmetic.
    try:
        marked = shellwords.marked_tokens(rest)
        # A pipe or a substitution can carry the record's path or its text
        # into the next command, so when one command in a chain names the
        # record, every command in that chain has to pass.
        chains = shellwords.chains(marked)
    except (ValueError, RecursionError):
        return BASH_DENY
    # A relative name after `cd` resolves from the new folder too, so each
    # chain is judged from every folder the call could be in by then.
    dirs_at, named = [], []
    for chain in chains:
        dirs_at.append(list(_CTX["dirs"]))
        # $_ is the last word of the command before, so once a chain names
        # the record, a later $_ might be its path.
        named.append(any(_names_record(w) or (any(named) and LAST_ARG.search(w))
                         for words, _ in chain for w in words))
        for words, _ in chain:
            _CTX["dirs"] = _after_cd(words, _CTX["dirs"])
    # A path built from a variable or a substitution could be the record's,
    # so in a repo with a record, a redirect to one or a writer given one
    # is refused.
    if _CTX["record"] and _dollar_write(marked, rest):
        return BASH_DENY
    # A call that names the record can't also change what git or a reader
    # runs, since that would turn a read into a write.
    if any(named) and any(_steers(words) for chain in chains for words, _ in chain):
        return BASH_DENY
    # A variable set from the record can carry its path to any later command
    # in the call, so the whole call is held to the allowlist.
    # A ${x:=...} or ${x=...} in any word sets x too.
    if any(_assigns(words) or any(DEFAULT_SET.search(w) for w in words)
           for chain, hit in zip(chains, named) if hit for words, _ in chain):
        strict = True
    for chain, hit, dirs in zip(chains, named, dirs_at):
        if not (hit or strict):
            continue
        _CTX["dirs"] = dirs
        for words, redirect in chain:
            if redirect or (words and not _allowed(_loose(words) if strict else words)):
                return BASH_DENY
            # A quoted $(...) or backtick reads its holder's pipe too.
            if len(chain) > 1 and any(_inners_deny(w, depth, True) for w in words):
                return BASH_DENY
    # A $(...) or backtick inside double quotes still runs, so check what's
    # inside it. The prose around it is part of the word, not a command.
    if any(_inners_deny(t, depth, strict) for t, _ in marked):
        return BASH_DENY
    # An unquoted body runs its substitutions too.
    if strict and any(_inners_deny(body, depth, True) for body in live):
        return BASH_DENY
    return None


# ----------------------------------------------------------- binding_changes

def _flat(s):
    return " ".join(str(s).split())


def _entries(rec, field, keyname):
    """Map key to entry. Raises GateDeny on a keyless entry or a repeat."""
    lst = rec.get(field) if isinstance(rec, dict) else None
    out = {}
    if not isinstance(lst, list):
        return out
    for e in lst:
        if not isinstance(e, dict):
            continue
        k = e.get(keyname)
        if not isinstance(k, str) or not k.strip():
            raise GateDeny("An entry in .claude/requirements.yaml has no %s. "
                           "Give every item an id and every term a name." % keyname)
        if k in out:
            raise GateDeny("%s appears twice in .claude/requirements.yaml. "
                           "Keep one entry per key." % _flat(k))
        out[k] = e
    return out


def _before_entries(rec, field, keyname):
    try:
        return _entries(rec, field, keyname)
    except GateDeny:
        # A broken current file can't block its own repair. Keep what's keyed.
        lst = rec.get(field) if isinstance(rec, dict) else None
        out = {}
        for e in lst if isinstance(lst, list) else []:
            if isinstance(e, dict) and isinstance(e.get(keyname), str):
                out[e[keyname]] = e
        return out


def _rev(it):
    r = it.get("rev") if isinstance(it, dict) else None
    return r if isinstance(r, int) and not isinstance(r, bool) else None


def _history(it):
    h = it.get("history") if isinstance(it, dict) else None
    return h if isinstance(h, list) else []


def _kind(key, b, a, fields):
    """The binding change from b to a, or None. Raises GateDeny on a bad move."""
    bs = b.get("status") if b else None
    as_ = a.get("status")
    if as_ == "active":
        if bs == "retired":
            return "reinstate"
        if bs != "active":
            return "activate"
        if any(b.get(f) != a.get(f) for f in fields):
            return "update"
        return None
    if bs == "active":
        if as_ == "retired":
            return "retire"
        raise GateDeny("%s can't leave active except by retiring. Set its status "
                       "to retired with a retire history entry." % _flat(key))
    return None


def _check_rev(key, kind, b, a):
    if kind not in ("update", "reinstate"):
        return
    br, ar = _rev(b), _rev(a)
    what = "changed a binding field" if kind == "update" else "is reinstated"
    if br is None:
        raise GateDeny("%s %s, so its rev must go up by one, and the record now "
                       "has no rev to start from." % (_flat(key), what))
    if ar != br + 1:
        raise GateDeny("%s %s, so its rev must go up by one, from %d to %d."
                       % (_flat(key), what, br, br + 1))


def _check_entry(key, kind, b, a, term):
    hist = _history(a)
    last = hist[-1] if hist else None
    rev = _rev(a)
    if not term and rev is None:
        raise GateDeny("%s has no rev. Give it a rev of 1 or more." % _flat(key))
    want = "a new '%s' history entry" % kind
    if not term:
        want += " with rev %s" % rev
    line = "%s needs %s as its last entry." % (_flat(key), want)
    if not isinstance(last, dict) or last.get("change") != kind:
        raise GateDeny(line)
    if b is not None and last in _history(b):
        raise GateDeny(line)
    if not term and _rev(last) != rev:
        raise GateDeny(line)
    return last


def _needle(key, kind, b, a, term):
    field = "definition" if term else "text"
    # Any move that changes the text shows the text. A reinstatement always
    # does (Ruling 15), since a retired item's text can change unchecked.
    changed = b is None or b.get(field) != a.get(field)
    if kind in ("activate", "reinstate") or changed:
        v = a.get(field)
        return v if isinstance(v, str) else None
    if term:
        return key
    return "%s@%s" % (key, _rev(a))


def binding_changes(before, after):
    """List the binding changes. Raises GateDeny on a move the gate refuses."""
    changes = []
    for field, keyname, fields, term in (
            ("glossary", "term", TERM_BINDING, True),
            ("requirements", "id", BINDING, False)):
        bmap = _before_entries(before, field, keyname)
        amap = _entries(after, field, keyname)
        for key in bmap:
            if key not in amap:
                what = "Terms" if term else "IDs"
                raise GateDeny("%s is gone from .claude/requirements.yaml. %s live "
                               "forever, so retire it instead." % (_flat(key), what))
        for key, a in amap.items():
            b = bmap.get(key)
            kind = _kind(key, b, a, fields)
            if kind is None:
                continue
            if not term:
                _check_rev(key, kind, b, a)
            entry = _check_entry(key, kind, b, a, term)
            moved = not term and kind == "update" and _anchor_moved(b, a)
            changes.append(Change(kind, key, _needle(key, kind, b, a, term), entry, term,
                                  moved))
    return changes


# -------------------------------------------------------------------- verify

def _label(change):
    if change.term:
        return "Term %s" % _flat(change.key)
    rev = change.entry.get("rev") if isinstance(change.entry, dict) else None
    return "%s rev %s" % (_flat(change.key), rev)


def _shown(change):
    if change.term and change.needle == change.key:
        return "its name"
    if not change.term and change.needle == "%s@%s" % (
            change.key, (change.entry or {}).get("rev")):
        return change.needle
    return "its exact definition" if change.term else "its exact text"


def _cut(text):
    quote = _flat(text)
    return quote[:57] + "..." if len(quote) > 60 else quote


def _read(transcript):
    """An owner.Transcript, read from a path unless it's one already."""
    if isinstance(transcript, owner.Transcript):
        return transcript
    return owner.Transcript(transcript)


def verify(change, transcript):
    """The deny line for a change whose reply doesn't check out, or None.

    The transcript is a path or an owner.Transcript. Pass a Transcript to check
    many changes against one read."""
    transcript = _read(transcript)
    if not transcript.format_ok:
        return FORMAT_DENY
    label = _label(change)
    entry = change.entry if isinstance(change.entry, dict) else {}
    reply = entry.get("reply")
    text = reply.get("text") if isinstance(reply, dict) else None
    date = reply.get("date") if isinstance(reply, dict) else None
    if not isinstance(text, str) or not text.strip() or not isinstance(date, str) or not date:
        return "%s has no reply with text and date in its new history entry. %s" % (label, NEXT)
    shown = _shown(change)
    when = transcript.latest_showing(change.needle) if change.needle else None
    if when is None:
        return "%s was never shown with %s in this session. %s" % (label, shown, NEXT)
    if not transcript.owner_said(text, after=when, on_date=date):
        return ('%s has no owner reply "%s" on %s after %s was last shown. %s'
                % (label, _cut(text), date, shown, NEXT))
    return None


def verify_all(changes, transcript):
    """The first deny line among the changes, or None. Reads the transcript once.

    The transcript is a path or an owner.Transcript."""
    if not changes:
        return None
    transcript = _read(transcript)
    for c in changes:
        line = verify(c, transcript)
        if line:
            return line
    return None


# ------------------------------------------------------------------- anchors

def anchor_session(where):
    """The session id a `where` names as `session <uuid>`, or None."""
    m = SESSION.search(where) if isinstance(where, str) else None
    return m.group(1) if m else None


def _session_id(path):
    """A transcript's session id: its file name without .jsonl."""
    name = os.path.basename(path) if isinstance(path, str) else ""
    return name[:-len(".jsonl")] if name.endswith(".jsonl") else name


def _items(rec):
    """Items by id, read leniently: a keyless entry or a repeat doesn't raise.

    Call it only after binding_changes has passed the after record, which
    refuses those. The lenient read keeps a broken current record from
    blocking its own repair."""
    return _before_entries(rec, "requirements", "id")


def _anchor_form(it):
    """The anchor with its quote folded, so whitespace and case alone don't move it."""
    a = it.get("anchor") if isinstance(it, dict) else None
    if not isinstance(a, dict) or not isinstance(a.get("quote"), str):
        return a
    a = dict(a)
    a["quote"] = owner._norm(a["quote"])
    return a


def _anchor_moved(b, a):
    return _anchor_form(b) != _anchor_form(a)


def _core(s):
    """Folded text with outer punctuation trimmed, for the reply-equality rule."""
    return re.sub(r"^\W+|\W+$", "", owner._norm(s))


def _anchor(it):
    """The anchor's quote, date and where, or None when the quote or date is missing."""
    a = it.get("anchor") if isinstance(it, dict) else None
    if not isinstance(a, dict):
        return None
    quote, date = a.get("quote"), a.get("date")
    if not isinstance(quote, str) or not quote.strip() or not isinstance(date, str) or not date:
        return None
    return quote, date, a.get("where")


def anchor_changes(before, after):
    """Keys of items that are new, or whose anchor or source changed, in record order.

    A quote that changes only in whitespace or case hasn't changed."""
    bmap = _items(before)
    keys = []
    for key, a in _items(after).items():
        b = bmap.get(key)
        if b is None or b.get("source") != a.get("source") or _anchor_moved(b, a):
            keys.append(key)
    return keys


def verify_anchors(after, keys, transcript):
    """The first deny line for an anchor the owner didn't type, or None.

    The transcript is the current session's, as a path or an owner.Transcript.
    An anchor naming another session reads that session's transcript from the
    same folder, once per session per call."""
    if not keys:
        return None
    current = _read(transcript)
    cid = _session_id(current.path)
    items = _items(after)
    others = {}
    for key in keys:
        label = _flat(key)
        found = _anchor(items.get(key))
        if found is None:
            return NO_ANCHOR % label
        quote, date, where = found
        sid = anchor_session(where)
        if sid is None or sid == cid:
            t, sid = current, cid
        elif sid in others:
            t = others[sid]
        else:
            path = (owner.session_path(current.path, sid)
                    if isinstance(current.path, str) and current.path else None)
            if path is None or not os.path.isfile(path):
                return NO_SESSION % (label, sid)
            t = others[sid] = owner.Transcript(path)
        if not t.format_ok:
            return FORMAT_DENY
        if not t.owner_said(quote, on_date=date, typed_only=True):
            return QUOTE_DENY % (label, _cut(quote), date, sid)
    return None


def verify_anchor_order(after, changes, transcript):
    """The deny line for an item change whose anchor isn't older than its showing, or None.

    It checks an activation, a reinstatement and an update that moves the
    anchor. An anchor equal to the change's reply, both folded and trimmed of
    outer punctuation, is always denied, whatever session it names. Otherwise
    only anchors that name no session, or the current one, get this check.
    The owner's earliest message matching the anchor must come before the
    latest showing of the change, so the reply can't be its own anchor. With
    no match here, the anchor likely came from an earlier session that its
    where doesn't name."""
    todo = [c for c in changes if not c.term and (
        c.kind in ("activate", "reinstate") or (c.kind == "update" and c.anchor_moved))]
    if not todo:
        return None
    t = _read(transcript)
    cid = _session_id(t.path)
    items = _items(after)
    for c in todo:
        label = _flat(c.key)
        found = _anchor(items.get(c.key))
        if found is None:
            return NO_ANCHOR % label
        quote, date, where = found
        # An earlier identical reply, in this session or another, would pass
        # the time order, so equality to the reply is denied first.
        reply = c.entry.get("reply") if isinstance(c.entry, dict) else None
        text = reply.get("text") if isinstance(reply, dict) else None
        if isinstance(text, str) and _core(quote) == _core(text):
            return REPLY_DENY % label
        sid = anchor_session(where)
        if sid is not None and sid != cid:
            continue
        if not t.format_ok:
            return FORMAT_DENY
        typed = owner.parse_ts(t.owner_said_when(quote, on_date=date, typed_only=True))
        if typed is None:
            return UNNAMED % label
        shown = owner.parse_ts(t.latest_showing(c.needle)) if c.needle else None
        if shown is None or not typed < shown:
            return ORDER_DENY % label
    return None
