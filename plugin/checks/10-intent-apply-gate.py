#!/usr/bin/env -S python3 -I
# check: intent-apply-gate
# event: PreToolUse
# tools: Edit|Write|MultiEdit|Bash
# match: path *.claude/requirements.yaml command (?i)requirements\.yaml
# fail: closed
# reason: No requirement goes active without the owner's reply on that item.
# added: 2026-11-29, intent layer phase 1
"""Refuse a binding change to the requirements record without the owner's reply.

On Bash it refuses a call whose text names the record and could write it.
Reading the command can't see every path a shell can build, so the record's
approved baseline is what holds the line (plugin/guards/record_guard.py,
loom-mqfw). Each call this check judges leaves a note there: the sha an Edit
or Write will leave, or "any" for a Bash call the owner may grant past a
deny. The PostToolUse for that call takes the record as the new baseline
when it matches. Anything else that changes the record gets the baseline
put back.

It also refuses a new item, or a changed anchor or source, whose anchor doesn't
quote words the owner typed. On an activation, a reinstatement or an update
that moves the anchor, it refuses an anchor that equals the owner's reply. When
the anchor names no session or this one, it also refuses one that isn't older
than the change's last showing.
This check is fail closed, so a crash denies. The
logic lives in plugin/intent/gate.py. This file reads the payload, loads the
record before and after the call, and turns each refusal into one stderr line
and exit 2.
An unexpected error exits 1 with one line, which the dispatcher logs."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "spine"))
sys.path.insert(0, os.path.join(HERE, "..", "intent"))

# The gate's own modules load only when a call needs them.
gate = owner = record = None


def load():
    global gate, owner, record
    if gate is None:
        import gate as g
        import owner as o
        import record as r
        gate, owner, record = g, o, r


WORKER = "Workers can't change the requirements record."
REBUILD = ("The apply gate couldn't rebuild this edit. Read the file again "
           "and retry with an exact old_string.")
READ_PREFIX = "can't read the record: "


class Deny(Exception):
    pass


# Every deny names the rules to read and ends with the bead tail
# (loom-REQ-64). The spine keeps only the first stderr line.
ROUTE = "See docs/reference/intent-record.md for the route."
TAIL = ("If you think this block is wrong, file a bead with what you ran and this "
        "message (bd create ...).")


def with_tail(line):
    return " ".join(line.split()) + " " + ROUTE + " " + TAIL


def parse(text):
    """The record a text holds. Raises RecordError when yq can't read it."""
    rec = record.load_bytes(text.encode("utf-8", "surrogateescape"))
    if rec is None:
        return {}
    if not isinstance(rec, dict):
        raise record.RecordError(READ_PREFIX + "the top level isn't a mapping")
    return rec


def read_current(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Deny("The apply gate can't read %s: %s." % (path, e.strerror))


def committed(path):
    """The record as of HEAD in the edited file's repo, or an empty record."""
    try:
        p = subprocess.run(
            ["git", "-C", os.path.dirname(path), "show",
             "HEAD:./" + os.path.basename(path)],
            capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {}
    if p.returncode != 0:
        return {}
    try:
        return parse(p.stdout.decode("utf-8", "surrogateescape"))
    except record.RecordError:
        return {}


def check_edit(tool, inp, cwd, transcript):
    """Raise Deny, or return (text, path) for an edit the gate allows."""
    path = inp.get("file_path")
    if not isinstance(path, str) or not path:
        raise Deny(REBUILD)
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    current = read_current(path)
    text = gate.after_text(tool, inp, current)
    if text is None:
        raise Deny(REBUILD)
    try:
        after = parse(text)
    except record.RecordError as e:
        msg = str(e)
        if not msg.startswith(READ_PREFIX):
            raise Deny(msg)
        raise Deny("This edit leaves .claude/requirements.yaml unparseable: %s."
                   % msg[len(READ_PREFIX):].rstrip("."))
    if current is None:
        before = {}
    else:
        try:
            before = parse(current)
        except record.RecordError as e:
            if str(e) == record.NEED_YQ:
                raise Deny(str(e))
            before = committed(path)
    try:
        changes = gate.binding_changes(before, after)
    except gate.GateDeny as e:
        raise Deny(e.line)
    keys = gate.anchor_changes(before, after)
    if not changes and not keys:
        return text, path
    # Read the current transcript once for every check below.
    t = owner.Transcript(transcript)
    line = (gate.verify_all(changes, t)
            or gate.verify_anchors(after, keys, t)
            or gate.verify_anchor_order(after, changes, t))
    if line:
        raise Deny(line)
    return text, path


def expect(payload, text, path):
    """Leave the baseline note for this call: the sha an allowed Edit will
    leave, or "any" for a denied Bash call the owner may grant."""
    import hashlib
    from guards import record_guard
    sha = "any" if text is None else hashlib.sha256(
        text.encode("utf-8", "surrogateescape")).hexdigest()
    record_guard.approve(os.environ.get("LOOM_REPO_KEY"), payload, sha, path)


def inspect(payload):
    if not isinstance(payload, dict):
        raise Deny("The apply gate got a hook payload that isn't a JSON object.")
    tool = payload.get("tool_name")
    inp = payload.get("tool_input")
    if not isinstance(inp, dict):
        inp = {}
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        cwd = os.getcwd()
    worker = bool(payload.get("agent_id"))
    if tool == "Bash":
        command = inp.get("command")
        # gate.bash_line passes any text that doesn't name the record, so
        # skip loading it for those.
        load()
        line = gate.bash_line(command, cwd=cwd)
        if line:
            if not worker:
                from guards import record_guard
                expect(payload, None, record_guard.locate(cwd)[0])
            raise Deny(WORKER if worker else line)
        return
    if tool not in ("Edit", "Write", "MultiEdit"):
        return
    if worker:
        raise Deny(WORKER)
    load()
    text, path = check_edit(tool, inp, cwd, os.environ.get("LOOM_TRANSCRIPT", ""))
    # Only an allowed Edit leaves its note. A denied one's bytes, written by
    # another route, then stay pending (third review, 1).
    expect(payload, text, path)


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        inspect(payload)
    except Deny as e:
        sys.stderr.write(with_tail(str(e)) + "\n")
        return 2
    except Exception as e:
        sys.stderr.write("The apply gate failed: %s: %s\n"
                         % (type(e).__name__, " ".join(str(e).split())[:200]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
