"""JSON merges for Claude settings files and workflow.json (loom-4xuv).

Every writer keeps other keys and their order, writes 2-space indent with a
trailing newline, makes parent dirs, and deletes a file that ends up empty.
A write that changes nothing leaves the file alone.
"""
import json
import os
import sys


def _load(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(path, old, new):
    if new == old and (os.path.exists(path) or not new):
        return
    if not new:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as f:
        f.write(json.dumps(new, indent=2) + "\n")


def _merge_map(path, key, changes):
    old = _load(path)
    new = json.loads(json.dumps(old))
    cur = new.get(key)
    if not isinstance(cur, dict):
        cur = {}
    for k, v in changes.items():
        if v is None:
            cur.pop(k, None)
        else:
            cur[k] = v
    if cur:
        new[key] = cur
    else:
        new.pop(key, None)
    _save(path, old, new)


def set_plugins(path, changes):
    _merge_map(path, "enabledPlugins", changes)


def set_marketplaces(path, changes):
    _merge_map(path, "extraKnownMarketplaces", changes)


def workflow_set(path, key, value):
    old = _load(path)
    new = json.loads(json.dumps(old))
    new[key] = value
    _save(path, old, new)


def workflow_del(path, key):
    old = _load(path)
    new = json.loads(json.dumps(old))
    new.pop(key, None)
    _save(path, old, new)


def _usage():
    print("usage: settings.py plugins PATH id=true|false|none ...\n"
          "       settings.py marketplaces PATH name=github:owner/repo|none ...\n"
          "       settings.py workflow PATH set KEY JSON\n"
          "       settings.py workflow PATH del KEY", file=sys.stderr)
    return 2


def _pairs(items):
    for item in items:
        k, sep, v = item.rpartition("=")
        if not sep or not k:
            raise ValueError(item)
        yield k, v


def main(argv):
    if len(argv) < 3:
        return _usage()
    cmd, path, rest = argv[1], argv[2], argv[3:]
    try:
        if cmd == "plugins":
            vals = {"true": True, "false": False, "none": None}
            set_plugins(path, {k: vals[v] for k, v in _pairs(rest)})
        elif cmd == "marketplaces":
            changes = {}
            for k, v in _pairs(rest):
                if v == "none":
                    changes[k] = None
                elif v.startswith("github:"):
                    changes[k] = {"source": {"source": "github", "repo": v[len("github:"):]}}
                else:
                    raise ValueError(v)
            set_marketplaces(path, changes)
        elif cmd == "workflow" and rest[:1] == ["set"] and len(rest) == 3:
            workflow_set(path, rest[1], json.loads(rest[2]))
        elif cmd == "workflow" and rest[:1] == ["del"] and len(rest) == 2:
            workflow_del(path, rest[1])
        else:
            return _usage()
    except (ValueError, KeyError):
        return _usage()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
