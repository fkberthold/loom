"""Read central's final replies for unsourced command citations (loom-fr2i).

A standard-library port of `scripts/loom-claim-provenance --central`, so a
marketplace install that carries only plugin/ can run it. The two must agree.
lib/tests/claim-provenance-central.test.sh checks that on a shared fixture.

Rules, matching the script:
- A final reply is an assistant record with text and no tool_use block. Read
  the last 10.
- A slot is a bracketed token anywhere on a line, or a line-leading
  `evidence:` field. Fenced code and headings are skipped.
- A payload with an arrow (` -> ` or ` → `) is a command citation. Every
  quote-balanced split by position is a candidate, and any candidate found as
  a substring of the session's tool-call commands passes.
- INFERRED markers and file citations are never reported.
"""
import collections
import json
import re

LAST_REPLIES = 10

RE_FIELD = re.compile(r"^\s*evidence:\s*(.*)$")
RE_SLOT = re.compile(r"\[([^\[\]]+)\]")
RE_FENCE = re.compile(r"^\s*(```|~~~)")
RE_INFERRED = re.compile(r"^INFERRED($|[^A-Za-z0-9_])")
RE_HEADING = re.compile(r"^\s*#{1,6}(\s|$)")
RE_TRIPLE_FIELD = re.compile(r"^\s*(valid_from|source_closet|evidence)\s*:")
RE_WHY = re.compile(r"^\s*\*Why\*")
RE_PUNCT_ONLY = re.compile(r"^[\s!-/:-@\[-`{-~]*$")

# Bounds, so one huge transcript or one pathological reply stays cheap.
MAX_REPLY_CHARS = 100 * 1024
MAX_SLOTS = 200


def _blocks(rec):
    msg = rec.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def read_transcript(path):
    """(tool-call commands, last 10 final replies), streamed line by line.

    Memory stays at the commands plus 10 capped replies, whatever the file size.
    """
    cmds = []
    replies = collections.deque(maxlen=LAST_REPLIES)
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return cmds, []
    with f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict) or rec.get("type") != "assistant":
                continue
            blocks = _blocks(rec)
            tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
            for b in tool_uses:
                inp = b.get("input")
                c = inp.get("command") if isinstance(inp, dict) else None
                if isinstance(c, str):
                    cmds.append(c)
            if tool_uses:
                continue
            texts = [b.get("text") if isinstance(b.get("text"), str) else ""
                     for b in blocks if b.get("type") == "text"]
            if texts:
                replies.append("\n".join(texts)[:MAX_REPLY_CHARS])
    return cmds, list(replies)



def _clean_slot(s):
    return s.replace("`", "").strip()


def _clean_claim(s):
    s = s.strip()
    while True:
        prev = s
        if s.startswith("`"):
            s = s[1:]
        if s.endswith("`"):
            s = s[:-1]
        s = s.strip()
        if s == prev:
            break
    return "" if RE_PUNCT_ONLY.match(s) else s


def _strip_slots(s):
    while True:
        m = RE_SLOT.search(s)
        if not m:
            return s
        s = s[:m.start()] + " " + s[m.end():]


def _scan_brackets(line):
    payloads, claims = [], []
    rest = line
    while len(payloads) < MAX_SLOTS:
        m = RE_SLOT.search(rest)
        if not m:
            break
        before, after = rest[:m.start()], rest[m.end():]
        claim = _clean_claim(before)
        if not claim:
            claim = _clean_claim(after[1:] if after.startswith("`") else after)
        payloads.append(m.group(1))
        claims.append(claim)
        rest = after
    return payloads, claims


def _prose_header(lines, idx):
    for j in range(idx - 1, -1, -1):
        line = lines[j]
        if not line.strip() or RE_HEADING.match(line) or RE_FENCE.match(line):
            continue
        rest = _clean_claim(_strip_slots(line))
        if rest:
            return rest
    return ""


def _field_header(lines, idx):
    for j in range(idx - 1, -1, -1):
        line = lines[j]
        if not line.strip() or RE_TRIPLE_FIELD.match(line) or RE_WHY.match(line):
            continue
        return line.strip()
    return ""


def _quotes_balanced(s):
    q = ""
    for ch in s:
        if not q:
            if ch in ("'", '"'):
                q = ch
        elif ch == q:
            q = ""
    return not q


def split_arrow(payload):
    """Quote-balanced command candidates, or [] when there is no arrow."""
    rest, consumed = payload, ""
    raw, cands = [], []
    while True:
        a, b = " -> ", " → "
        ia, ib = rest.find(a), rest.find(b)
        if ia < 0 and ib < 0:
            break
        if ia >= 0 and (ib < 0 or ia < ib):
            pre, sep = rest[:ia], a
        else:
            pre, sep = rest[:ib], b
        consumed += pre
        cand = consumed.strip()
        if cand:
            raw.append(cand)
            if _quotes_balanced(cand):
                cands.append(cand)
        consumed += sep
        rest = rest[len(pre) + len(sep):]
    if not cands and raw:
        cands = [raw[-1]]
    return cands


def unsourced(reply, blob):
    """(claim, command) pairs for each cited command absent from blob."""
    lines = reply.rstrip("\n").split("\n")
    misses = []
    in_fence = False
    slots = 0
    for i, line in enumerate(lines):
        if slots >= MAX_SLOTS:
            break
        if RE_FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence or RE_HEADING.match(line):
            continue
        m = RE_FIELD.match(line)
        if m:
            payloads, claims, bracket = [m.group(1)], [_field_header(lines, i)], False
        else:
            payloads, claims = _scan_brackets(line)
            bracket = True
        for payload, claim in zip(payloads, claims):
            payload = _clean_slot(payload)
            if not payload:
                continue
            slots += 1
            if not claim and bracket:
                claim = _prose_header(lines, i)
            if RE_INFERRED.match(payload):
                continue
            cands = split_arrow(payload)
            if cands and not any(c in blob for c in cands):
                misses.append((claim, cands[-1]))
    return misses


def nudge_lines(transcript_path):
    cmds, replies = read_transcript(transcript_path)
    blob = "\n".join(cmds)
    lines = []
    for reply in replies:
        for claim, cmd in unsourced(reply, blob):
            lines.append(
                "Provenance: a reply cited a command with no matching tool call: "
                "%s (claim: %s)" % (cmd, claim or "none"))
    return lines
