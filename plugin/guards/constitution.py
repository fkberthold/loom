"""Constitution reader the two constitution checks share (loom-27ft.4).

A marketplace install carries only plugin/, so nothing here reaches into
hooks/ or lib/. The YAML front-matter is read with one `yq -o=json .` call,
the way plugin/intent/record.py reads the requirements record. Every helper
fails soft: a value it can't read comes back as None or empty.
"""
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile

CONSTITUTION = os.path.join(".claude", "project-constitution.md")
FENCE = re.compile(r"^---\s*$")
YQ_TIMEOUT_S = 5
SKEW_S = 7 * 86400

# Mutating verbs. A competing manager is denied only with one of these.
PKG_VERBS = {"install", "i", "add", "remove", "rm", "uninstall",
             "update", "upgrade", "ci", "exec", "dlx", "run"}
COMPETING = {"pnpm", "npm", "yarn", "pip", "pip3", "poetry", "uv",
             "cargo", "go", "bun"}
# Bare language runtimes that should go through the shell run_prefix.
RUNTIME_BINS = {
    "python": ["python", "python3"],
    "node": ["node"],
    "go": ["go"],
    "rust": ["cargo"],
    "bash": [],
}
INSTALL_HINTS = {
    "pnpm": "pnpm install", "npm": "npm install", "yarn": "yarn add",
    "pip": "pip install", "uv": "uv pip install",
    "poetry": "poetry add", "cargo": "cargo add", "go": "go get",
    "bun": "bun install",
}


def find(cwd):
    """Path of the nearest .claude/project-constitution.md at or above cwd."""
    d = os.path.abspath(cwd)
    while True:
        cand = os.path.join(d, CONSTITUTION)
        if os.path.isfile(cand):
            return cand
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def front_matter(text):
    """The lines between the first two --- fences, or from the first to the end."""
    out, n = [], 0
    for line in text.split("\n"):
        if FENCE.match(line):
            n += 1
            if n == 1:
                continue
            if n == 2:
                break
        if n == 1:
            out.append(line)
    return "\n".join(out) + "\n" if out else ""


def parse(path):
    """The front-matter as a dict, or None when it can't be read as one."""
    try:
        with open(path, "r", errors="replace") as f:
            fm = front_matter(f.read())
        if not fm:
            return None
        p = subprocess.run(["yq", "-o=json", "."], input=fm.encode(),
                           capture_output=True, timeout=YQ_TIMEOUT_S)
        if p.returncode != 0:
            return None
        data = json.loads(p.stdout.decode("utf-8", "replace"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return data if isinstance(data, dict) else None


def scalar(v):
    """A scalar the way `yq -r` prints it. Maps and lists read as empty."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return json.dumps(v)
    return ""


def _section(data, parent, key):
    node = data.get(parent)
    return node.get(key) if isinstance(node, dict) else None


def _lines(v):
    """A list of scalars as one non-blank line per entry."""
    if not isinstance(v, list):
        return []
    return [l for l in "\n".join(scalar(x) for x in v).splitlines() if l.strip()]


def _managers(v):
    """The package managers a constitution names: one string or a list of them."""
    items = v if isinstance(v, list) else [v]
    out = [m for m in (scalar(x).strip() for x in items) if m]
    # "none" means no manager, so beside a real one it must not switch the
    # competing-manager block off.
    return [m for m in out if m != "none"] if len(out) > 1 else out


def profile_of(data):
    """The fields the checks read, from the parsed front-matter."""
    invariants = []
    raw = data.get("invariants")
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        applies = item.get("applies_to")
        invariants.append({
            "applies": ",".join(scalar(x) for x in applies)
            if isinstance(applies, list) else "",
            "id": scalar(item.get("id")),
            "deny": scalar(item.get("deny_pattern")),
            "message": scalar(item.get("message")),
        })
    managers = _managers(data.get("package_manager"))
    return {
        "run_prefix": scalar(_section(data, "shell", "run_prefix")),
        "package_manager": (managers or [""])[0],
        "package_managers": managers,
        "runtime": scalar(_section(data, "language", "runtime")),
        "forbidden": _lines(data.get("forbidden")),
        "bypass": _lines(data.get("bypass_patterns")),
        "invariants": invariants,
    }


def _cache_path(path):
    base = os.environ.get("XDG_RUNTIME_DIR") or os.environ.get("TMPDIR") or "/tmp"
    key = hashlib.sha256(path.encode()).hexdigest()
    return os.path.join(base, "loom-constitution-profile-%s.json" % key)


def load_profile(path):
    """The profile for a constitution file, or None when it can't be read.

    The profile is cached per path and keyed on the file's mtime, size and
    inode, so yq runs once per change. A cache that can't be read or written is ignored.
    """
    try:
        st = os.stat(path)
    except OSError:
        return None
    stamp = [st.st_mtime_ns, st.st_size, st.st_ino]
    cache = _cache_path(path)
    try:
        with open(cache) as f:
            rec = json.load(f)
        if isinstance(rec, dict) and rec.get("stamp") == stamp \
                and isinstance(rec.get("profile"), dict):
            return rec["profile"]
    except (OSError, ValueError):
        pass
    data = parse(path)
    if data is None:
        return None
    prof = profile_of(data)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(cache), prefix=".loom-cache-")
        with os.fdopen(fd, "w") as f:
            json.dump({"stamp": stamp, "profile": prof}, f)
        os.replace(tmp, cache)
        tmp = None
    except OSError:
        pass
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return prof


def yq_missing():
    return shutil.which("yq") is None


def invariant_text(tool, ti):
    """What an invariant's deny_pattern is matched against for this call."""
    def s(v):
        return v if isinstance(v, str) else ""
    if tool == "Bash":
        parts = [s(ti.get("command"))]
    else:
        parts = [s(ti.get("file_path")), s(ti.get("content")), s(ti.get("new_string"))]
        edits = ti.get("edits")
        for e in edits if isinstance(edits, list) else []:
            if isinstance(e, dict):
                parts.append(s(e.get("new_string")))
    return "\n".join(p for p in parts if p)


def violated_invariant(profile, tool, text):
    """The first invariant for this tool whose deny_pattern matches the text."""
    for iv in profile.get("invariants", []):
        if ",%s," % tool not in ",%s," % iv.get("applies", ""):
            continue
        deny = iv.get("deny", "")
        if not deny:
            continue
        try:
            rx = re.compile(deny)
        except re.error:
            continue
        if rx.search(text):
            return iv
    return None


def _install_hint(mgr):
    return INSTALL_HINTS.get(mgr, "%s <verb>" % mgr)


def _first_real_token(argv):
    """Skip leading VAR=value words and `env`, then give (program basename, tail)."""
    i = 0
    while i < len(argv):
        a = argv[i]
        if "=" in a and not a.startswith("-") and "/" not in a.split("=")[0]:
            i += 1
            continue
        if a == "env":
            i += 1
            continue
        break
    if i >= len(argv):
        return None, []
    return argv[i].rsplit("/", 1)[-1], argv[i + 1:]


def _has_run(argv, phrase):
    """True when the phrase's words appear as adjacent argv tokens."""
    words = phrase.split()
    if not words:
        return False
    n = len(words)
    return any(argv[k:k + n] == words for k in range(len(argv) - n + 1))


def tooling_violation(cmd, profile):
    """Why a Bash command breaks the pinned tooling profile, or None.

    Rules match on shlex argv tokens, never on substrings of the command, so
    `cat tipping.py` and a quoted commit message stay clear.
    """
    run_prefix = profile.get("run_prefix", "").strip()
    pkg = profile.get("package_manager", "").strip()
    pkgs = profile.get("package_managers") or ([pkg] if pkg else [])
    runtime = profile.get("runtime", "").strip()
    forbidden = profile.get("forbidden", [])
    bypass = profile.get("bypass", [])
    try:
        toks = shlex.split(cmd, posix=True)
    except ValueError:
        return None
    ops = {";", "&&", "||", "|", "&"}
    subcmds, cur = [], []
    for t in toks:
        if t in ops:
            if cur:
                subcmds.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        subcmds.append(cur)
    for argv in subcmds:
        if any(_has_run(argv, pat) for pat in bypass):
            continue
        prog, tail = _first_real_token(argv)
        if prog is None:
            continue
        for phrase in forbidden:
            if _has_run(argv, phrase):
                return ("`%s` is forbidden by this project's constitution. " % phrase
                        + ("Use `%s` instead." % _install_hint(pkg)
                           if pkg and pkg != "none"
                           else "Run the project's canonical command from the "
                           "constitution instead (see Source)."))
        if pkg and pkg != "none" and prog in COMPETING and prog not in pkgs:
            verb = tail[0] if tail and not tail[0].startswith("-") else ""
            if verb in PKG_VERBS:
                return ("`%s %s` uses a package manager other than the project's "
                        "pinned `%s`. Use `%s` (or the matching `%s` subcommand) instead."
                        % (prog, verb, pkg, _install_hint(pkg), pkg))
        if run_prefix and runtime in RUNTIME_BINS and prog in RUNTIME_BINS[runtime]:
            pre = run_prefix.split()
            if argv[:len(pre)] != pre:
                return ("`%s` should be run through this project's shell envelope. "
                        "Use `%s %s ...` (constitution shell.run_prefix = `%s`)."
                        % (prog, run_prefix, prog, run_prefix))
    return None


def age_skew(path):
    """A one-line note when the constitution trails a tooling manifest by over 7 days."""
    try:
        cmtime = int(os.stat(path).st_mtime)
    except OSError:
        return None
    root = os.path.dirname(os.path.dirname(path))
    cands = ([os.path.join(root, "devbox.json")]
             + sorted(glob.glob(os.path.join(glob.escape(root), "*.lock")))
             + [os.path.join(root, ".tool-versions"), os.path.join(root, "flake.nix")])
    newest, name = 0, ""
    for f in cands:
        if not os.path.isfile(f):
            continue
        try:
            m = int(os.stat(f).st_mtime)
        except OSError:
            continue
        if m > newest:
            newest, name = m, os.path.basename(f)
    if newest > 0 and cmtime > 0 and newest - cmtime > SKEW_S:
        days = (newest - cmtime) // 86400
        return ("%s is about %d days older than %s. The project's tooling may have "
                "drifted from the pinned profile. Consider running "
                "`/audit-project --check=constitution` to refresh it." % (path, days, name))
    return None
