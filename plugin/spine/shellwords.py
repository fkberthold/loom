"""Quote-aware reading of a Bash command, shared by the checks.

Stdlib only. A check that reads a command with these helpers sees the simple
commands bash would run, not the words inside quotes or heredoc bodies. Every
helper is a plain function over strings, so a check can fall back to a
quote-blind scan when one raises.
"""
import re
import shlex

# shlex returns runs of these as operator tokens.
PUNCT = "();<>|&\n`"
SEPS = ";|()\n`"
HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*\\?(['\"]?)([A-Za-z_][\w.-]*)\2")
# Characters that can open or close a quote, a substitution, a comment or a
# heredoc. The scan copies everything between them in one step.
SPECIAL = re.compile(r"[\\'\"`$()<#\n]")
WORD_START = " \t\n;&|()"


def heredocs(command):
    """Split out heredoc bodies the way bash reads them.

    Returns the rest of the command and a list of (body, line) pairs, where
    line is the command line that opened the heredoc. A `<<` counts only
    outside quotes, comments and arithmetic, so a marker inside a quoted
    string leaves the text in place. A body starts after the newline that
    ends its line and runs to its terminator, or to the end."""
    out, docs, pending, stack = [], [], [], []
    line_start = 0
    i, n = 0, len(command)
    while i < n:
        top = stack[-1] if stack else ""
        if top == "'":
            j = command.find("'", i)
            if j < 0:
                out.append(command[i:])
                break
            out.append(command[i:j + 1])
            stack.pop()
            i = j + 1
            continue
        m = SPECIAL.search(command, i)
        if m is None:
            out.append(command[i:])
            break
        j = m.start()
        if j > i:
            out.append(command[i:j])
            i = j
        c = command[i]
        if c == "\\":
            # A backslash-newline joins the lines, as bash does.
            if command[i + 1:i + 2] != "\n":
                out.append(command[i:i + 2])
            i += 2
            continue
        if top == '"':
            if c == '"':
                stack.pop()
            elif command.startswith("$(", i):
                stack.append("$((" if command.startswith("$((", i) else "$(")
                out.append(command[i:i + len(stack[-1])])
                i += len(stack[-1])
                continue
            elif c == "`":
                stack.append("`")
            out.append(c)
            i += 1
            continue
        if c in "'\"":
            stack.append(c)
        elif command.startswith("$((", i):
            stack.append("$((")
            out.append("$((")
            i += 3
            continue
        elif command.startswith("$(", i):
            stack.append("$(")
            out.append("$(")
            i += 2
            continue
        elif c == "(":
            stack.append("(")
        elif c == ")":
            if top == "$((" and command.startswith("))", i):
                stack.pop()
                out.append("))")
                i += 2
                continue
            if top in ("(", "$("):
                stack.pop()
        elif c == "`":
            if top == "`":
                stack.pop()
            else:
                stack.append("`")
        elif c == "#" and (i == 0 or command[i - 1] in WORD_START) and top != "$((":
            j = command.find("\n", i)
            j = n if j < 0 else j
            out.append(command[i:j])
            i = j
            continue
        elif c == "<" and top != "$((":
            hd = HEREDOC.match(command, i)
            if hd:
                pending.append((bool(hd.group(1)), hd.group(3)))
                out.append(hd.group(0))
                i = hd.end()
                continue
        elif c == "\n":
            out.append(c)
            i += 1
            if pending:
                line = "".join(out[line_start:])
                for strip, delim in pending:
                    body = []
                    while i < n:
                        j = command.find("\n", i)
                        j = n if j < 0 else j
                        text = command[i:j]
                        i = j + 1
                        if (text.lstrip("\t") if strip else text) == delim:
                            break
                        body.append(text)
                    docs.append(("\n".join(body), line))
                pending = []
            line_start = len(out)
            continue
        out.append(c)
        i += 1
    return "".join(out), docs


def _lexer(text):
    lex = shlex.shlex(text, posix=True, punctuation_chars=PUNCT)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    return lex


def tokens(text):
    """Shell words and operators. Raises ValueError on an unbalanced quote.

    A quoted operator, like the ">" in grep ">", comes back looking like an
    operator. Use marked_tokens to tell the two apart."""
    return list(_lexer(text))


def is_op(token):
    return bool(token) and all(c in PUNCT for c in token)


def marked_tokens(text):
    """Shell tokens as (token, is_operator) pairs.

    An operator is punctuation outside quotes, so a quoted ">" is a word.
    shlex doesn't say whether a token was quoted, so this reads the source
    span each token came from. That needs shlex's lookahead buffer, which is
    private. Without it the spans run one character long, so this raises
    ValueError and callers take their conservative path. Also raises
    ValueError on an unbalanced quote."""
    lex = _lexer(text)
    if not hasattr(lex, "_pushback_chars"):
        raise ValueError("shlex has no _pushback_chars, so token spans can't be read")
    out, start = [], 0
    while True:
        tok = lex.get_token()
        if tok is None:
            break
        # shlex reads one character ahead and keeps it after a punctuation run.
        end = lex.instream.tell() - len(lex._pushback_chars)
        raw = text[start:end]
        out.append((tok, is_op(tok) and not any(q in raw for q in "'\"\\")))
        start = end
    return out


# The operators a run of shell punctuation can hold, longest first.
OPS = ("&>>", "<<<", "||", "&&", "|&", ";;", ">>", ">&", "&>", ">|", "<<", "<&", "<>",
       ">", "<", "|", "&", ";", "(", ")", "\n", "`")
REDIRECT_OPS = (">", ">>", ">|", "&>", "&>>", ">&", "<>")
INPUT_OPS = ("<", "<<", "<<<", "<&")
SEQUENCE_OPS = (";", "&", "&&", "||", ";;")
# Words that open a compound command, and the word that closes it.
GROUP_WORDS = {"{": "}", "if": "fi", "while": "done", "until": "done", "for": "done",
               "select": "done", "case": "esac"}
# Openers whose block stays one chain, with the opener kept as its first word.
# A for or select header binds a variable, and a case pattern sits in front of
# its arm's command, so neither block can be split safely.
KEPT_WORDS = ("for", "select", "case")
# Reserved words that can start a command inside a compound one.
LEAD_WORDS = ("then", "do", "else", "elif", "!")
MAX_NEST = 50


def _split_op(t):
    out, k = [], 0
    while k < len(t):
        op = next((o for o in OPS if t.startswith(o, k)), t[k])
        out.append(op)
        k += len(op)
    return out


def _items(marked):
    """Words and single operators, with `$(` and `$((` joined into one item.

    Also returns the indexes of each `)` that touches the `)` after it, with
    no space between, since only that pair closes a `$((`."""
    items, glued = [], set()
    for t, is_op_token in marked:
        if not is_op_token:
            items.append(("w", t))
            continue
        subs = _split_op(t)
        k = 0
        while k < len(subs):
            sub = subs[k]
            k += 1
            if sub == ")" and k < len(subs) and subs[k] == ")":
                glued.add(len(items))
            if (sub == "(" and k == 1 and items and items[-1][0] == "w"
                    and items[-1][1].endswith("$")):
                # The `$` closes the word before it. A NAME= left over stays
                # as a word, so a reader can tell the command is an assignment.
                word = items.pop()[1][:-1]
                if word:
                    items.append(("w", word))
                if k < len(subs) and subs[k] == "(":
                    k += 1
                    sub = "$(("
                else:
                    sub = "$("
            items.append(("op", sub))
    return items, glued


class _Cmd:
    def __init__(self):
        self.words, self.redirect, self.groups, self.subs = [], False, [], []


class _Parser:
    """A recursive reader of lists, pipelines, groups and substitutions."""

    def __init__(self, items, glued):
        self.items, self.glued, self.i = items, glued, 0

    def _peek_word(self):
        if self.i < len(self.items) and self.items[self.i][0] == "w":
            return self.items[self.i][1]
        return None

    def parse(self, stop_op=None, stop_word=None, depth=0):
        """A list of pipelines, each a list of _Cmd, up to its closer."""
        if depth > MAX_NEST:
            raise ValueError("commands nest too deeply")
        pipelines, pipe, cmd = [], [], _Cmd()
        piping, drop = False, False
        while self.i < len(self.items):
            kind, v = self.items[self.i]
            self.i += 1
            fresh = not cmd.words and not cmd.groups and not cmd.subs
            if kind == "w":
                if drop:
                    drop = False
                elif fresh and stop_word is not None and v == stop_word:
                    break
                elif fresh and v in GROUP_WORDS:
                    if v in KEPT_WORDS:
                        cmd.words.append(v)
                    cmd.groups.append(self.parse(stop_word=GROUP_WORDS[v], depth=depth + 1))
                elif not (fresh and v in LEAD_WORDS):
                    cmd.words.append(v)
                piping = False
                continue
            drop = False
            if v in REDIRECT_OPS or v in INPUT_OPS:
                if v[0] in "<>" and cmd.words and cmd.words[-1].isdigit():
                    cmd.words.pop()
                nxt = self._peek_word()
                if v in (">", ">>", "&>", "&>>") and nxt == "/dev/null":
                    drop = True
                elif v in (">&", "<&") and nxt is not None and (nxt.isdigit() or nxt == "-"):
                    drop = True
                elif v in REDIRECT_OPS:
                    cmd.redirect = True
                continue
            if v == stop_op:
                break
            if v in ("|", "|&"):
                pipe.append(cmd)
                cmd, piping = _Cmd(), True
            elif v in SEQUENCE_OPS or (v == "\n" and not piping):
                pipe.append(cmd)
                pipelines.append(pipe)
                pipe, cmd, piping = [], _Cmd(), False
            elif v == "(":
                cmd.groups.append(self.parse(stop_op=")", depth=depth + 1))
                piping = False
            elif v == "$(":
                cmd.subs.append(self.parse(stop_op=")", depth=depth + 1))
                piping = False
            elif v == "$((":
                cmd.subs.append(self._arith(depth + 1))
                piping = False
            elif v == "`":
                cmd.subs.append(self.parse(stop_op="`", depth=depth + 1))
                piping = False
            # A newline after a pipe carries the pipeline on. A stray `)`, as
            # in a case pattern, closes nothing.
        pipe.append(cmd)
        pipelines.append(pipe)
        return pipelines

    def _arith(self, depth):
        """Skip a `$((...))`. Its words are numbers, but a substitution inside runs.

        bash reads `$((` as arithmetic only when it closes with a `))` that
        has no space in it. Otherwise it's a command substitution that opens
        with a subshell, as in `$((ls f) | xargs rm)`. That reading is left
        alone: this raises ValueError, so a caller takes its conservative
        path."""
        if depth > MAX_NEST:
            raise ValueError("commands nest too deeply")
        inner, level = _Cmd(), 0
        while True:
            if self.i >= len(self.items):
                raise ValueError("a $(( never closes with ))")
            kind, v = self.items[self.i]
            self.i += 1
            if kind == "w":
                continue
            if v == "(":
                level += 1
            elif v == ")":
                if level == 0:
                    if self.i - 1 not in self.glued:
                        raise ValueError("a $(( closes with ) alone, so bash reads a command")
                    self.i += 1
                    break
                level -= 1
            elif v == "$(":
                inner.subs.append(self.parse(stop_op=")", depth=depth + 1))
            elif v == "$((":
                inner.subs.append(self._arith(depth + 1))
            elif v == "`":
                inner.subs.append(self.parse(stop_op="`", depth=depth + 1))
        return [[inner]]


def _flatten(cmd, out):
    out.append((cmd.words, cmd.redirect))
    for pipelines in cmd.groups + cmd.subs:
        for pipe in pipelines:
            for c in pipe:
                _flatten(c, out)


def _collect(pipelines, out):
    for pipe in pipelines:
        only = pipe[0] if len(pipe) == 1 else None
        if (only is not None and len(only.groups) == 1 and not only.words
                and not only.redirect and not only.subs):
            # A group on its own splits into its own chains, as at the top.
            _collect(only.groups[0], out)
            continue
        segs = []
        for c in pipe:
            _flatten(c, segs)
        out.append(segs)


def chains(marked):
    """Simple commands from marked_tokens, grouped by data flow.

    Returns a list of chains, each a list of (words, has_redirect). A
    pipeline is one chain, and a newline after its `|` doesn't end it. A
    `$(...)`, backtick or `<(...)` belongs to the chain of the command that
    uses it. A subshell or brace group, or an if, while or until block, that
    stands alone splits at `;`, `&&` and the rest like the top level. Once
    it's piped, everything in it joins the pipeline. A for, select or case
    block never splits, and its opener stays as its first word. A `NAME=`
    before `$(` stays as a word of its own. Redirects to
    /dev/null and descriptor copies like 2>&1 or <&0 drop out. Raises
    ValueError when commands nest too deeply to read, or when a `$((` isn't
    clean arithmetic."""
    out = []
    _collect(_Parser(*_items(marked)).parse(), out)
    return out


def substitutions(text, depth=0):
    """The contents of each `$(...)` and backtick substitution in a word.

    A `$((...))` that closes with `))` is arithmetic, not a substitution, but
    one nested inside it still counts. A `$((` that doesn't close that way is
    one bash reads as a command, and this raises ValueError for it, as it
    does past MAX_NEST levels of nesting. An unclosed `$(` runs to the end."""
    if depth > MAX_NEST:
        raise ValueError("substitutions nest too deeply")
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif text.startswith("$((", i):
            j = _arith_end(text, i + 3)
            out.extend(substitutions(text[i + 3:j], depth + 1))
            i = j + 2
        elif text.startswith("$(", i):
            j = _close(text, i + 2)
            out.append(text[i + 2:j])
            i = j + 1
        elif c == "`":
            j = i + 1
            while j < n and text[j] != "`":
                j += 2 if text[j] == "\\" else 1
            out.append(text[i + 1:j])
            i = j + 1
        else:
            i += 1
    return out


def _close(text, i):
    """The index of the `)` that matches at paren depth 0, or the end."""
    level, quote, n = 0, "", len(text)
    while i < n:
        c = text[i]
        if quote:
            if c == quote:
                quote = ""
            elif c == "\\" and quote == '"':
                i += 1
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == "(":
            level += 1
        elif c == ")":
            if level == 0:
                return i
            level -= 1
        i += 1
    return n


def _arith_end(text, i):
    """The index of the `))` that closes a `$((` started before i.

    The first `)` at depth 0 must touch a second one. If it doesn't, or the
    span never closes, bash reads a command substitution, so this raises
    ValueError."""
    level, quote, n = 0, "", len(text)
    while i < n:
        c = text[i]
        if quote:
            if c == quote:
                quote = ""
            elif c == "\\" and quote == '"':
                i += 1
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == "(":
            level += 1
        elif c == ")":
            if level == 0:
                if text.startswith("))", i):
                    return i
                raise ValueError("a $(( closes with ) alone, so bash reads a command")
            level -= 1
        i += 1
    raise ValueError("a $(( never closes with ))")


def commands(marked):
    """Each simple command, from marked_tokens, as (words, targets).

    Words leave out redirects. Targets are the words a `>` style redirect
    writes to. The word after an input redirect (`<`, `<<`, `<<<`) is input,
    so it drops out, and so does a digit word just before any redirect,
    which is its file descriptor."""
    cmds, words, targets, want, drop = [], [], [], False, False
    for t, op_token in marked:
        if not op_token:
            if want:
                targets.append(t)
            elif not drop:
                words.append(t)
            want = drop = False
            continue
        op = t.replace(">|", ">").replace("<&", "<")
        if op[0] in "<>" and words and words[-1].isdigit():
            words.pop()
        if op[0] == "(" and words and words[-1] == "$":
            words.pop()
        if any(c in SEPS for c in op) or ("&" in op and ">" not in op):
            cmds.append((words, targets))
            words, targets = [], []
        # A `>(` or `<(` opens a process substitution, which is a command.
        want = ">" in op and not op.endswith("(")
        drop = not want and "<" in op and not op.endswith("(")
    cmds.append((words, targets))
    return cmds
