#!/usr/bin/env python3
"""A stand-in for `yq -o=json .` for hosts without mikefarah yq (loom-27ft.4).

It reads a YAML document from a file argument or stdin and prints it as JSON.
Only the constitution shape is supported: top-level scalars, nested maps,
sequences of scalars, a sequence of maps (invariants:) and the empty flow
forms [] and {}. A document holding the marker __MALFORMED_YAML__ fails the
way yq does, with a message on stderr and exit 1. Any other invocation exits 1.
"""
import json
import os
import re
import sys

args = sys.argv[1:]
if "-o=json" not in args:
    sys.stderr.write("yq stub: only -o=json is supported\n")
    sys.exit(1)
paths = [a for a in args if not a.startswith("-") and a != "."]
if paths:
    if not os.path.isfile(paths[0]):
        sys.exit(1)
    fm = open(paths[0]).read()
else:
    fm = sys.stdin.read()
if re.search(r"^---[ \t]*$", fm, re.M):
    inner, n = [], 0
    for line in fm.splitlines():
        if re.match(r"^---[ \t]*$", line):
            n += 1
            if n >= 2:
                break
            continue
        if n == 1:
            inner.append(line)
    fm = "\n".join(inner)
if "__MALFORMED_YAML__" in fm:
    sys.stderr.write("Error: bad YAML\n")
    sys.exit(1)

def strip_q(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        # Double-quoted: unescape standard YAML escapes the way real yq
        # does, so a fixture's "open\\(" becomes the string  open\(  and
        # downstream re.compile sees a single backslash (a literal `(`).
        inner = v[1:-1]
        out = []
        k = 0
        while k < len(inner):
            c = inner[k]
            if c == "\\" and k + 1 < len(inner):
                nxt = inner[k + 1]
                out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, nxt))
                k += 2
            else:
                out.append(c)
                k += 1
        return "".join(out)
    if len(v) >= 2 and v[0] == "'" and v[-1] == "'":
        return v[1:-1]
    if v == "[]":
        return []
    if v == "{}":
        return {}
    return v

# Tokenize into (indent, stripped_text), dropping blanks and comments.
toks = []
for raw in fm.splitlines():
    if not raw.strip() or raw.lstrip().startswith("#"):
        continue
    toks.append((len(raw) - len(raw.lstrip()), raw.strip()))

KV = re.compile(r"^([A-Za-z0-9_]+):\s*(.*)$")

def parse_block(idx, indent):
    """Parse a mapping at >= `indent`. Returns (dict, next_idx)."""
    node = {}
    while idx < len(toks):
        ind, text = toks[idx]
        if ind < indent:
            break
        if text.startswith("- "):
            # A sequence appearing where a mapping was expected: caller
            # should have routed it to parse_seq. Stop.
            break
        m = KV.match(text)
        if not m:
            idx += 1
            continue
        key, val = m.group(1), m.group(2)
        if val != "":
            node[key] = strip_q(val)
            idx += 1
            continue
        # Empty value → nested block (map or sequence) at deeper indent.
        if idx + 1 < len(toks) and toks[idx + 1][0] > ind:
            child_ind = toks[idx + 1][0]
            if toks[idx + 1][1].startswith("- "):
                seq, idx = parse_seq(idx + 1, child_ind)
                node[key] = seq
            else:
                sub, idx = parse_block(idx + 1, child_ind)
                node[key] = sub
        else:
            node[key] = ""   # empty scalar / empty inline (e.g. `foo:`)
            idx += 1
    return node, idx

def parse_seq(idx, indent):
    """Parse a sequence at `indent`. Items are scalars or maps."""
    items = []
    while idx < len(toks):
        ind, text = toks[idx]
        if ind < indent or not text.startswith("- "):
            break
        rest = text[2:].strip()
        mm = KV.match(rest)
        if mm:
            # sequence-of-maps: the dash line carries the first key.
            item = {}
            key, val = mm.group(1), mm.group(2)
            if val != "":
                item[key] = strip_q(val)
                idx += 1
            else:
                # nested block under this key
                if idx + 1 < len(toks) and toks[idx + 1][0] > ind:
                    cind = toks[idx + 1][0]
                    if toks[idx + 1][1].startswith("- "):
                        sub, idx = parse_seq(idx + 1, cind)
                    else:
                        sub, idx = parse_block(idx + 1, cind)
                    item[key] = sub
                else:
                    item[key] = ""
                    idx += 1
            # Continuation keys of this map item live at indent > ind
            # (the dash column), as plain `key:` lines.
            while idx < len(toks) and toks[idx][0] > ind and not toks[idx][1].startswith("- "):
                cind, ctext = toks[idx]
                cm = KV.match(ctext)
                if not cm:
                    idx += 1
                    continue
                ck, cv = cm.group(1), cm.group(2)
                if cv != "":
                    item[ck] = strip_q(cv)
                    idx += 1
                else:
                    if idx + 1 < len(toks) and toks[idx + 1][0] > cind:
                        ccind = toks[idx + 1][0]
                        if toks[idx + 1][1].startswith("- "):
                            sub, idx = parse_seq(idx + 1, ccind)
                        else:
                            sub, idx = parse_block(idx + 1, ccind)
                        item[ck] = sub
                    else:
                        item[ck] = ""
                        idx += 1
            items.append(item)
        else:
            # scalar item
            items.append(strip_q(rest))
            idx += 1
    return items, idx

root, _ = parse_block(0, 0)
print(json.dumps(root))
