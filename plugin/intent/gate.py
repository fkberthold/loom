"""The apply gate's logic. The check in plugin/checks/ is a thin wrapper.

Stdlib only. The gate rebuilds the record as an Edit, Write or MultiEdit
would leave it, lists the binding changes between the record now and after,
and checks each change's owner reply against the main session's transcript.
It also checks that each new item, or one whose anchor or source changed,
quotes words the owner typed. It never re-checks structure, since the checker
does that at commit time.
"""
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
READERS = ("ls", "test", "stat", "diff", "cmp", "wc", "head", "tail", "cat", "grep")
# Commands that may mention the record in prose but not take it as a file.
# A bare path word could be a file argument, so only a word with whitespace
# in it, as in a quoted note, may name the record.
PROSE = ("bd", "echo", "printf")
# Commands that only write a heredoc body to a file or stdout. Their body is data.
DATA_SINKS = ("cat", "tee")
# The only commands that may share a call with a data heredoc. None runs a file.
QUIET_CMDS = ("cat", "tee", "echo", "printf", "ls", "true", "mkdir", "cd")
# bd flags that write the file they're given, such as --mem-profile.
BD_FILE_FLAG = re.compile(
    r"^(?:-o|--output|--db|--(?:[\w-]*-)?file|--(?:[\w-]*-)?path|--[\w-]*profile)$")
GIT_OK = ("add", "diff", "show", "status", "log", "blame", "commit")
# Loom's own scripts that only read the record. generate.py writes only to
# its --out path.
READ_SCRIPTS = ("plugin/intent/check.py", "plugin/intent/generate.py")
# The quote-blind scan, used only on heredoc bodies, where bash reads every
# quote as a literal. Quiet redirects drop out first, since `&` splits.
QUIET = re.compile(r"(?<!\S)(?:2>&1|2>/dev/null|>/dev/null)(?!\S)")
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
    # Any word holding the path names it, so code like
    # open(".claude/requirements.yaml","w") counts as well as a bare path.
    return RECORD in tok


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


def _allowed(toks):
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
        return (bool(args) and args[0] in GIT_OK
                and not any(a.startswith("--output") for a in args))
    return False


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
            if toks and (">" in piece or not _allowed(toks)):
                return BASH_DENY
    return None


MARKER = re.compile(r"<<-?\s*(?:'([^']*)'|\"([^\"]*)\"|([^\s;&|<>]+))")
DOC_EXT = (".md", ".txt", ".json", ".jsonl", ".csv", ".log")


def _data_heredoc(line, rest):
    """True when the heredoc a line opens is plain data in a doc file.

    Every command on the line must be cat or tee writing a file, so a pipe
    into python3 or sh doesn't qualify, and no word on the line may name the
    record, so a redirect into it doesn't either. Each target file must have
    a doc extension and sit outside .git. A body can be a script that a later
    command runs without naming it, so the rest of the command (heredoc
    bodies removed) may hold only non-executing commands and no glob or
    expansion. A line or rest the reader can't parse isn't data."""
    if any(c in rest for c in "*?[`$"):
        return False
    try:
        for chain in shellwords.chains(shellwords.marked_tokens(rest)):
            for words, _ in chain:
                if words and words[0] not in QUIET_CMDS:
                    return False
    except (ValueError, RecursionError):
        return False
    try:
        chains = shellwords.chains(shellwords.marked_tokens(line))
    except (ValueError, RecursionError):
        return False
    markers = {g for m in MARKER.findall(line) for g in m if g}
    for chain in chains:
        for words, redirect in chain:
            if not words:
                continue
            if words[0] not in DATA_SINKS or any(_names_record(w) for w in words):
                return False
            # It has to write a file: a redirect, or a tee with a file word
            # besides the heredoc marker. A bare cat only prints the body.
            targets = [w for w in words[1:] if not w.startswith("-") and w not in markers]
            if not (redirect or (words[0] == "tee" and targets)):
                return False
            for t in targets:
                if not t.lower().endswith(DOC_EXT) or ".git" in t.split("/"):
                    return False
    return True


def bash_line(command, depth=0):
    """The deny line for a Bash command that names the record, or None."""
    if not isinstance(command, str) or depth > MAX_DEPTH:
        return BASH_DENY
    rest, docs = shellwords.heredocs(command)
    # A heredoc body gets the quote-blind scan, which reads every quote as a
    # literal, the way bash does there. A body that only feeds cat or tee is
    # data, so it isn't scanned.
    if any(_blind_line(body) for body, line in docs if not _data_heredoc(line, rest)):
        return BASH_DENY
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
    for chain in chains:
        if not any(_names_record(w) for words, _ in chain for w in words):
            continue
        for words, redirect in chain:
            if redirect or (words and not _allowed(words)):
                return BASH_DENY
    # A $(...) or backtick inside double quotes still runs, so check what's
    # inside it. The prose around it is part of the word, not a command.
    for t, _ in marked:
        if "$(" in t or "`" in t:
            try:
                inners = shellwords.substitutions(t)
            except (ValueError, RecursionError):
                return BASH_DENY
            for inner in inners:
                if bash_line(inner, depth + 1):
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
    return _before_entries(rec, "requirements", "id")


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
    """Keys of items that are new, or whose anchor or source changed, in record order."""
    bmap = _items(before)
    keys = []
    for key, a in _items(after).items():
        b = bmap.get(key)
        if b is None or any(b.get(f) != a.get(f) for f in ("anchor", "source")):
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
    """The deny line for an activation whose anchor isn't older than its showing, or None.

    An anchor equal to the activation's reply, both folded, is always denied,
    whatever session it names. Otherwise only item activations whose anchor
    names no session, or the current one, get this check. The owner's earliest
    message matching the anchor must come before the latest showing of the
    item's text, so the reply can't be its own anchor. With no match here, the
    anchor likely came from an earlier session that its where doesn't name."""
    todo = [c for c in changes if c.kind == "activate" and not c.term]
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
        if isinstance(text, str) and owner._norm(quote) == owner._norm(text):
            return ORDER_DENY % label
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
