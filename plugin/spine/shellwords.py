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


def _flat(op):
    """An operator with its redirect forms folded to `>`, and `|&` to `|`."""
    return op.replace(">|", ">").replace(">&", ">").replace("&>", ">").replace("|&", "|")


def chains(marked):
    """Simple commands from marked_tokens, grouped by data flow.

    Returns a list of chains, each a list of (words, has_redirect). A chain
    ends only at `;`, `&`, `&&`, `||` or a newline outside parentheses and
    backticks. A pipe, a subshell or a substitution keeps its commands in
    the chain around it, since one can feed the next. Redirects to
    /dev/null and file descriptor copies like 2>&1 drop out, and so does
    the `$` before a `$(`."""
    out, chain, words, redirect = [], [], [], False
    depth, tick, i = 0, False, 0
    while i < len(marked):
        t, op = marked[i]
        nxt = marked[i + 1][0] if i + 1 < len(marked) and not marked[i + 1][1] else None
        i += 1
        if not op:
            words.append(t)
            continue
        if t[0] in "<>" and words and words[-1].isdigit():
            words.pop()
        if t in (">", ">>", "&>", "&>>") and nxt == "/dev/null":
            i += 1
            continue
        if t == ">&" and nxt is not None and nxt.isdigit():
            i += 1
            continue
        if t[0] == "(" and words and words[-1] == "$":
            words.pop()
        flat = _flat(t)
        redirect = redirect or ">" in flat
        if any(c in SEPS for c in flat) or "&" in flat:
            chain.append((words, redirect))
            words, redirect = [], ">" in flat
        end = False
        for k, c in enumerate(flat):
            if c == "(":
                depth += 1
            elif c == ")":
                depth = max(0, depth - 1)
            elif c == "`":
                tick = not tick
            elif depth == 0 and not tick and (
                    c in ";\n&" or (c == "|" and "||" in flat[max(0, k - 1):k + 2])):
                end = True
        if end:
            out.append(chain)
            chain = []
    chain.append((words, redirect))
    out.append(chain)
    return out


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
        op = t.replace(">|", ">")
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
