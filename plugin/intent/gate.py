"""The apply gate's logic. The check in plugin/checks/ is a thin wrapper.

Stdlib only. The gate rebuilds the record as an Edit, Write or MultiEdit
would leave it, lists the binding changes between the record now and after,
and checks each change's owner reply against the main session's transcript.
It never re-checks structure, since the checker does that at commit time.
"""
import os
import re
import shlex
import sys
from dataclasses import dataclass
from typing import Optional

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "spine"))

import owner  # noqa: E402

BINDING = ("text", "type", "clarifies", "source", "anchor")
TERM_BINDING = ("definition",)

BASH_DENY = ("Change .claude/requirements.yaml with Edit or Write so the apply "
             "gate can check the owner's replies. Read it with Read.")
FORMAT_DENY = ("Loom can't read this transcript's format, so the apply gate "
               "can't verify replies.")
NEXT = "Show the owner the change, then record their reply word for word."

READERS = ("cat", "grep", "head", "tail", "wc")
GIT_OK = ("add", "diff", "show", "status", "log", "blame", "commit")
# The quote-blind scan, used only on heredoc bodies, where bash reads every
# quote as a literal. Quiet redirects drop out first, since `&` splits.
QUIET = re.compile(r"(?<!\S)(?:2>&1|2>/dev/null|>/dev/null)(?!\S)")
SPLIT = re.compile(r"&&|\|\||\$\(|[;|&\n()`]")
# The shell scan. shlex returns runs of these as operator tokens.
PUNCT = "();<>|&\n`"
SEPS = ";|()\n`"
HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(['\"]?)([A-Za-z_][\w.-]*)\2")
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

def _names_record(tok):
    tok = re.sub(r"^[\d&]*[<>]+[|&]?", "", tok).strip("\"'")
    cands = [tok]
    if "=" in tok:
        cands.append(tok.split("=", 1)[1].strip("\"'"))
    return any(c == "requirements.yaml" or c.endswith("/requirements.yaml")
               for c in cands)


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


def _allowed(toks):
    cmd, args = toks[0], toks[1:]
    if cmd in READERS:
        return True
    if cmd == "yq":
        return _yq_ok(args)
    if cmd == "git":
        return (bool(args) and args[0] in GIT_OK
                and not any(a.startswith("--output") for a in args))
    return False


def _blind_line(text):
    for seg in SPLIT.split(QUIET.sub(" ", text)):
        toks = [t.strip("\"'") for t in seg.split()]
        if not toks or not any(_names_record(t) for t in toks):
            continue
        if ">" in seg or not _allowed(toks):
            return BASH_DENY
    return None


def _heredocs(command):
    """Split out heredoc bodies. Returns the rest of the command and the bodies.

    A marker found inside quotes splits out text that was really code. The
    bodies get the quote-blind scan, which is stricter, so that stays closed."""
    lines = command.split("\n")
    kept, bodies, i = [], [], 0
    while i < len(lines):
        kept.append(lines[i])
        i += 1
        for m in HEREDOC.finditer(kept[-1]):
            body = []
            while i < len(lines):
                line = lines[i]
                i += 1
                if (line.lstrip("\t") if m.group(1) else line) == m.group(3):
                    break
                body.append(line)
            bodies.append("\n".join(body))
    return "\n".join(kept), bodies


def _tokens(text):
    """Shell words and operators. Raises ValueError on an unbalanced quote."""
    lex = shlex.shlex(text, posix=True, punctuation_chars=PUNCT)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    return list(lex)


def _segments(tokens):
    """Each simple command as (words, has_redirect). Quiet redirects drop out."""
    segs, words, redirect, i = [], [], False, 0
    while i < len(tokens):
        t = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        i += 1
        if not t or any(c not in PUNCT for c in t):
            words.append(t)
        elif t == ">" and nxt == "/dev/null":
            i += 1
        elif t == ">&" and nxt == "1" and words and words[-1] == "2":
            words.pop()
            i += 1
        else:
            redirect = redirect or ">" in t
            if any(c in SEPS for c in t) or (">" not in t and "&" in t):
                segs.append((words, redirect))
                words, redirect = [], ">" in t
    segs.append((words, redirect))
    return segs


def bash_line(command, depth=0):
    """The deny line for a Bash command that names the record, or None."""
    if not isinstance(command, str) or depth > MAX_DEPTH:
        return BASH_DENY
    rest, bodies = _heredocs(command)
    if any(_blind_line(b) for b in bodies):
        return BASH_DENY
    try:
        tokens = _tokens(rest)
    except ValueError:
        return BASH_DENY
    for words, redirect in _segments(tokens):
        if words and any(_names_record(w) for w in words):
            if redirect or not _allowed(words):
                return BASH_DENY
    # A $(...) or backtick inside double quotes still runs, so check it too.
    for t in tokens:
        if ("$(" in t or "`" in t) and bash_line(t, depth + 1):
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
            changes.append(Change(kind, key, _needle(key, kind, b, a, term), entry, term))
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


def verify(change, transcript):
    """The deny line for a change whose reply doesn't check out, or None.

    The transcript is a path or an owner.Transcript. Pass a Transcript to check
    many changes against one read."""
    if not isinstance(transcript, owner.Transcript):
        transcript = owner.Transcript(transcript)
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
        quote = _flat(text)
        if len(quote) > 60:
            quote = quote[:57] + "..."
        return ('%s has no owner reply "%s" on %s after %s was last shown. %s'
                % (label, quote, date, shown, NEXT))
    return None


def verify_all(changes, transcript_path):
    """The first deny line among the changes, or None. Reads the transcript once."""
    if not changes:
        return None
    transcript = owner.Transcript(transcript_path)
    for c in changes:
        line = verify(c, transcript)
        if line:
            return line
    return None
