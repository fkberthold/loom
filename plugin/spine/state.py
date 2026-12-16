"""Repo discovery and Loom state resolution. Reads files only, no git."""
import dataclasses
import hashlib
import json
import os
import sys
from typing import Optional


@dataclasses.dataclass
class Repo:
    toplevel: str
    common_dir: str
    main_root: str


@dataclasses.dataclass
class State:
    name: str
    root: Optional[str]
    main_root: Optional[str]
    repo_key: Optional[str]
    guest: dict


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def find_repo(cwd):
    try:
        cur = os.path.realpath(cwd)
    except (OSError, TypeError, ValueError):
        return None
    if not os.path.isdir(cur):
        return None
    while True:
        dot = os.path.join(cur, ".git")
        if os.path.isdir(dot):
            common = os.path.realpath(dot)
            return Repo(cur, common, _main_root(cur, common))
        if os.path.isfile(dot):
            text = _read(dot) or ""
            if text.startswith("gitdir:"):
                gitdir = os.path.realpath(os.path.join(cur, text[len("gitdir:"):].strip()))
                cd = _read(os.path.join(gitdir, "commondir"))
                common = os.path.realpath(os.path.join(gitdir, cd.strip())) if cd else gitdir
                return Repo(cur, common, _main_root(cur, common))
            return None
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def _main_root(toplevel, common):
    if os.path.basename(common) == ".git":
        return os.path.dirname(common)
    return toplevel


def repo_key(main_root):
    digest = hashlib.sha1(main_root.encode()).hexdigest()[:8]
    return "%s-%s" % (os.path.basename(main_root), digest)


def _config(root):
    text = _read(os.path.join(root, ".claude", "workflow.json"))
    if text is None:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def resolve(cwd):
    repo = find_repo(cwd)
    if repo is None:
        return State("off", None, None, None, {})
    main_cfg = _config(repo.main_root)
    top_cfg = _config(repo.toplevel)
    guest = main_cfg.get("guest")
    if isinstance(guest, dict) and guest.get("active") is True:
        name, g = "guest", guest
    elif main_cfg.get("state") == "adopted" or top_cfg.get("state") == "adopted":
        name, g = "adopted", {}
    else:
        name, g = "off", {}
    return State(name, repo.toplevel, repo.main_root, repo_key(repo.main_root), g)


def beads_dir(st):
    """The BEADS_DIR a personal-mode guest's bd reads, else None.

    Loom keeps such a guest's database outside the repo, under
    ~/.loom/guests/<repo key>/.beads. The dispatcher exports it for the
    session, and checks that call bd pass it themselves."""
    if (st.name == "guest" and st.guest.get("bd_mode") == "personal"
            and st.repo_key):
        home = os.environ.get("HOME") or os.path.expanduser("~")
        return os.path.join(home, ".loom", "guests", st.repo_key, ".beads")
    return None


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    target = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    print(json.dumps(dataclasses.asdict(resolve(target))))
