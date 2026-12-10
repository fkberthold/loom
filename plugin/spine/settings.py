"""JSON merges for Claude settings files and workflow.json (loom-4xuv).

Every writer keeps other keys and their order, writes 2-space indent with a
trailing newline, makes parent dirs, and deletes a file that ends up empty.
A write that changes nothing leaves the file alone.
"""
import json
import os
import sys


class BadFile(Exception):
    pass


def _load(path):
    """A missing file is {}. A file that isn't a JSON object is refused."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.loads(f.read())
    except (OSError, ValueError):
        raise BadFile(path)
    if not isinstance(data, dict):
        raise BadFile(path)
    return data


def _save(path, old, new):
    if new == old and (os.path.exists(path) or not new):
        return
    if not new:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(new, indent=2, ensure_ascii=False) + "\n")


def _with_map(old, key, changes):
    """Returns a copy of OLD with CHANGES applied to its KEY map."""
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
    return new


def _merge_map(path, key, changes):
    old = _load(path)
    _save(path, old, _with_map(old, key, changes))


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


PLUGIN_IDS = ("loom@loom", "superpowers@claude-plugins-official",
              "beadpowers@beadpowers-dev")
MARKETS = {
    "loom": {"source": {"source": "github", "repo": "fkberthold/loom"},
             "autoUpdate": True},
    "beadpowers-dev": {"source": {"source": "github", "repo": "fkberthold/beadpowers"}},
}


def _sub(data, key):
    v = data.get(key)
    return v if isinstance(v, dict) else {}


def _replaced(cur, keys):
    """Old values of the KEYS in map CUR that exist with a different value."""
    return {k: cur[k] for k in keys if k in cur}


def _rec_map(rec, key):
    v = rec.get(key)
    return v if isinstance(v, dict) else {}


def _added(wf, key, default):
    """The names workflow.json WF says Loom added under KEY.

    With no record at all, this falls back to DEFAULT, every key Loom could
    have added. A record without KEY means Loom added nothing there. A KEY
    entry that isn't a list is hand-mangled. Then only the names in
    loom_replaced[KEY] are sure to be Loom's, so off removes just those, and
    a key the user set before adopt stays."""
    rec = wf.get("loom_added")
    if not isinstance(rec, dict):
        return list(default)
    v = rec.get(key, [])
    if not isinstance(v, list):
        sys.stderr.write("loom_added.%s in workflow.json isn't a list, so off "
                         "removed only the keys Loom replaced.\n" % key)
        return list(_rec_map(_rec_map(wf, "loom_replaced"), key))
    return [k for k in v if isinstance(k, str)]


def _restore(sold, rec, key, names):
    """Removes NAMES from the KEY map, putting back any value loom_replaced holds."""
    old = _rec_map(_rec_map(rec, "loom_replaced"), key)
    changes = {k: old.get(k) for k in names}
    return _with_map(sold, key, changes)


def adopt_project(settings_path, wf_path):
    """Step 4 and 5 of adopt. Records in workflow.json which keys Loom added,
    and in loom_replaced the old value of any key it overwrote, so off can put
    it back. The earliest recorded value wins on a re-adopt, so a value you
    change by hand between two adopts is lost on off. Off rewrites files as 2-space JSON with a trailing newline, so
    byte identity after adopt then off holds only for files already in that
    shape."""
    sold, wold = _load(settings_path), _load(wf_path)
    plug, mk = _sub(sold, "enabledPlugins"), _sub(sold, "extraKnownMarketplaces")
    added_p = [i for i in PLUGIN_IDS if plug.get(i) is not True]
    added_m = [k for k, v in MARKETS.items() if mk.get(k) != v]
    rec = wold.get("loom_added") if isinstance(wold.get("loom_added"), dict) else {}
    rrec = wold.get("loom_replaced") if isinstance(wold.get("loom_replaced"), dict) else {}
    merged, replaced = {}, {}
    for key, added, cur in (("enabledPlugins", added_p, plug),
                            ("extraKnownMarketplaces", added_m, mk)):
        prior = rec.get(key) if isinstance(rec.get(key), list) else []
        merged[key] = prior + [a for a in added if a not in prior]
        # An earlier record wins. The value now on disk may be Loom's own.
        rep = dict(_rec_map(rrec, key))
        for k, v in _replaced(cur, added).items():
            rep.setdefault(k, v)
        if rep:
            replaced[key] = rep
    # The record goes to disk before the keys it describes, so a failure
    # between the two writes leaves a record that over-lists, never one that
    # misses a key Loom added.
    new = json.loads(json.dumps(wold))
    new["state"] = "adopted"
    new["loom_added"] = merged
    if replaced:
        new["loom_replaced"] = replaced
    _save(wf_path, wold, new)
    snew = _with_map(sold, "enabledPlugins", {i: True for i in PLUGIN_IDS})
    snew = _with_map(snew, "extraKnownMarketplaces", MARKETS)
    _save(settings_path, sold, snew)


def unadopt_project(settings_path, wf_path):
    """Remove what adopt added. With no record, remove all of Loom's keys."""
    sold = _load(settings_path)
    wold = _load(wf_path)
    plugs = _added(wold, "enabledPlugins", PLUGIN_IDS)
    marks = _added(wold, "extraKnownMarketplaces", MARKETS)
    snew = _restore(sold, wold, "enabledPlugins", plugs)
    snew = _restore(snew, wold, "extraKnownMarketplaces", marks)
    _save(settings_path, sold, snew)
    new = json.loads(json.dumps(wold))
    new.pop("state", None)
    new.pop("loom_added", None)
    new.pop("loom_replaced", None)
    _save(wf_path, wold, new)


def guest_project(settings_path, wf_path, guest):
    """Guest steps 3 and 5. Records the plugin keys it adds, before adding them."""
    sold, wold = _load(settings_path), _load(wf_path)
    plug = _sub(sold, "enabledPlugins")
    added = [i for i in PLUGIN_IDS if plug.get(i) is not True]
    rec = wold.get("loom_added") if isinstance(wold.get("loom_added"), dict) else {}
    prior = rec.get("enabledPlugins") if isinstance(rec.get("enabledPlugins"), list) else []
    rep = dict(_rec_map(_rec_map(wold, "loom_replaced"), "enabledPlugins"))
    for k, v in _replaced(plug, added).items():
        rep.setdefault(k, v)
    new = json.loads(json.dumps(wold))
    new["guest"] = guest
    new["loom_added"] = {"enabledPlugins": prior + [a for a in added if a not in prior]}
    if rep:
        new["loom_replaced"] = {"enabledPlugins": rep}
    _save(wf_path, wold, new)
    _save(settings_path, sold, _with_map(sold, "enabledPlugins", {i: True for i in PLUGIN_IDS}))


def unguest_project(settings_path, wf_path):
    """Remove what guest added. With no record, remove all of Loom's plugin keys."""
    sold, wold = _load(settings_path), _load(wf_path)
    plugs = _added(wold, "enabledPlugins", PLUGIN_IDS)
    _save(settings_path, sold, _restore(sold, wold, "enabledPlugins", plugs))
    new = json.loads(json.dumps(wold))
    new.pop("guest", None)
    new.pop("loom_added", None)
    new.pop("loom_replaced", None)
    _save(wf_path, wold, new)


def _usage():
    print("usage: settings.py plugins PATH id=true|false|none ...\n"
          "       settings.py marketplaces PATH name=github:owner/repo|none ...\n"
          "       settings.py workflow PATH set KEY JSON\n"
          "       settings.py workflow PATH del KEY\n"
          "       settings.py adopt-project SETTINGS WORKFLOW\n"
          "       settings.py unadopt-project SETTINGS WORKFLOW\n"
          "       settings.py guest-project SETTINGS WORKFLOW GUEST_JSON\n"
          "       settings.py unguest-project SETTINGS WORKFLOW", file=sys.stderr)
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
        elif cmd == "adopt-project" and len(rest) == 1:
            adopt_project(path, rest[0])
        elif cmd == "unadopt-project" and len(rest) == 1:
            unadopt_project(path, rest[0])
        elif cmd == "guest-project" and len(rest) == 2:
            guest_project(path, rest[0], json.loads(rest[1]))
        elif cmd == "unguest-project" and len(rest) == 1:
            unguest_project(path, rest[0])
        elif cmd == "workflow" and rest[:1] == ["set"] and len(rest) == 3:
            workflow_set(path, rest[1], json.loads(rest[2]))
        elif cmd == "workflow" and rest[:1] == ["del"] and len(rest) == 2:
            workflow_del(path, rest[1])
        else:
            return _usage()
    except BadFile as e:
        print("%s isn't a JSON object, so Loom left it alone. Fix or remove it, then run again."
              % e.args[0], file=sys.stderr)
        return 1
    except OSError as e:
        print("Loom couldn't write %s." % (e.filename or "a settings file"), file=sys.stderr)
        return 1
    except (ValueError, KeyError):
        return _usage()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
