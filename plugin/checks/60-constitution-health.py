#!/usr/bin/env -S python3 -I
# check: constitution-health
# event: SessionStart
# fail: open
# reason: A session learns when the constitution can't be enforced because yq is missing or can't read it, or has drifted from the project's tooling. It also learns when the project trails Loom's conventions.
# added: 2026-12-09, split from hooks/constitution-enforce.sh (loom-27ft.4)
# priority: 60
"""Report the health of the project constitution and conventions at session start.

It prints plain text for the session context and never blocks.

Three constitution notes can appear when a constitution sits above the cwd:
yq is missing, yq can't read the front matter (python-yq, or malformed YAML),
so constitution-enforce allows every call, and the constitution is more than
7 days older than the newest tooling manifest (devbox.json, a lockfile,
.tool-versions or flake.nix).

A conventions note replaces hooks/loom-drift-nudge.sh (loom-ltnw). It needs
no constitution. A project is Loom-managed when it has .claude/workflow.json
or a .claude/.loom-sync stamp. For a managed project the note fires when it
never synced, when the stamp's last_synced hash trails the hash of Loom's
templates/ tree, or when a Loom-owned file differs from Loom's copy. A legacy
hash= stamp counts as last_synced. last_checked never silences the note.
LOOM_DRIFT_NUDGE_SKIP=1 (the literal 1) opts a project out, as it did for the
hook. The
hash and owned-file compares need the Loom checkout around plugin/, so a
plugin installed without templates/ skips them.

The conventions note shows once per session id, and only when the session
starts or resumes, never on clear or compact. A marker under
~/.loom/state/<repo key>/drift-note/ records that a session saw it. The
constitution notes still print on every SessionStart."""
import hashlib
import locale
import os
import re
import sys

# Every check fails open. A missing or broken plugin/guards exits 0 here.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
    from guards import common, constitution
except BaseException:
    sys.exit(0)

LOOM_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
APPLY = "Run `/audit-project --apply-drift` to sync it."
OWNED_ENTRY = re.compile(r'^\s*"([^"=]+)=([^"]+)"\s*$')


def _text(path):
    try:
        with open(path, "r", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _bytes(path):
    with open(path, "rb") as f:
        return f.read()


def manifest_hash(loom):
    """The hash scripts/loom-convention-manifest prints, or None.

    It lists every file under templates/, sorted the way `sort -u` sorts
    them in this locale, and hashes "<relpath>  <sha256>\\n" lines."""
    base = os.path.join(loom, "templates")
    if not os.path.isdir(base):
        return None
    rels = set()
    for dirpath, _dirs, files in os.walk(base):
        for name in files:
            rels.add(os.path.relpath(os.path.join(dirpath, name), loom))
    if not rels:
        return None
    try:
        locale.setlocale(locale.LC_COLLATE, "")
        key = locale.strxfrm
    except locale.Error:
        key = None
    out = hashlib.sha256()
    for rel in sorted(rels, key=key):
        digest = hashlib.sha256(_bytes(os.path.join(loom, rel))).hexdigest()
        out.update(("%s  %s\n" % (rel, digest)).encode("utf-8", "surrogateescape"))
    return out.hexdigest()


def owned_templates(loom):
    """(template, target) pairs from scripts/loom-owned-templates' array."""
    pairs, inside = [], False
    for line in _text(os.path.join(loom, "scripts", "loom-owned-templates")).splitlines():
        if line.startswith("OWNED_TEMPLATES=("):
            inside = True
            continue
        if inside:
            if line.strip() == ")":
                break
            m = OWNED_ENTRY.match(line)
            if m:
                pairs.append((m.group(1), m.group(2)))
    return pairs


def stamp_fields(path):
    fields = {}
    for line in _text(path).splitlines():
        k, sep, v = line.partition("=")
        if sep and k not in fields:
            fields[k] = v
    return fields


def owned_drift(loom, root):
    notes = []
    for tmpl, target in owned_templates(loom):
        src = os.path.join(loom, tmpl)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(root, target)
        if not os.path.exists(dst):
            notes.append("%s is absent" % target)
            continue
        try:
            same = _bytes(dst) == _bytes(src)
        except OSError:
            continue
        if not same:
            notes.append("%s differs from Loom's copy" % target)
    if not notes:
        return None
    return ("Conventions: %s. The sync stamp can't vouch for Loom-owned files, "
            "since this compares the bytes. %s" % (" and ".join(notes), APPLY))


def drift_note(root, loom=LOOM_ROOT):
    if os.environ.get("LOOM_DRIFT_NUDGE_SKIP") == "1":
        return None
    stamp =os.path.join(root, ".claude", ".loom-sync")
    has_stamp = os.path.isfile(stamp)
    if not has_stamp:
        if os.path.isfile(os.path.join(root, ".claude", "workflow.json")):
            return ("Conventions: this Loom-managed project never synced Loom's "
                    "conventions (no .claude/.loom-sync stamp). " + APPLY)
        return None
    f = stamp_fields(stamp)
    synced, synced_date = f.get("last_synced"), f.get("last_synced_date")
    if not synced:
        synced, synced_date = f.get("hash"), f.get("date")
    if not synced:
        if f.get("last_checked") or f.get("last_checked_date"):
            return ("Conventions: this project was checked (last on %s) but never "
                    "synced Loom's conventions. %s"
                    % (f.get("last_checked_date") or "an unknown date", APPLY))
        return None
    current = manifest_hash(loom)
    if not current:
        return None
    if synced != current:
        return ("Conventions: this project's sync stamp (hash %s..., synced %s) "
                "is behind Loom's current conventions (hash %s...). %s"
                % (synced[:12], synced_date or "on an unknown date",
                   current[:12], APPLY))
    return owned_drift(loom, root)


def constitution_notes(cwd):
    path = constitution.find(cwd)
    if not path:
        return []
    notes = []
    skew = constitution.age_skew(path)
    if skew:
        notes.append("Constitution: " + skew)
    if constitution.yq_missing():
        notes.append(
            "Constitution: `yq` isn't on PATH, so Loom can't read %s and won't "
            "enforce it. Install yq v4 (mikefarah)." % path)
    elif constitution.front_matter(_text(path)) and constitution.parse(path) is None:
        notes.append(
            "Constitution: `yq` couldn't read the front matter of %s. Loom needs "
            "mikefarah yq v4, or the file's YAML is malformed. Enforcement is off "
            "until it reads." % path)
    return notes


def _drift_marker(payload):
    """The once-per-session marker path, or None without a session id."""
    sid = payload.get("session_id")
    if not isinstance(sid, str) or not sid:
        return None
    home = os.environ.get("HOME") or os.path.expanduser("~")
    key = os.environ.get("LOOM_REPO_KEY") or "_unknown"
    tag = hashlib.sha256(sid.encode("utf-8", "replace")).hexdigest()[:24]
    return os.path.join(home, ".loom", "state", key, "drift-note", tag)


def session_drift_note(payload, root):
    """The drift note, shown once per session and only on startup or resume."""
    if payload.get("source") not in (None, "startup", "resume"):
        return None
    marker = _drift_marker(payload)
    if marker and os.path.exists(marker):
        return None
    note = drift_note(root)
    if note and marker:
        try:
            os.makedirs(os.path.dirname(marker), exist_ok=True)
            open(marker, "w").close()
        except OSError:
            pass
    return note


def body():
    payload = common.read_payload() or {}
    cwd = common.effective_cwd(payload)
    notes = constitution_notes(cwd)
    try:
        note = session_drift_note(payload, os.environ.get("LOOM_REPO_ROOT") or cwd)
    except Exception:
        note = None
    if note:
        notes.append(note)
    if notes:
        print("\n".join(notes))


if __name__ == "__main__":
    sys.exit(common.run(body))
