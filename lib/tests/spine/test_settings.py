"""Unit tests for plugin/spine/settings.py (loom-4xuv)."""
import json
import os
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin", "spine"))

import settings  # noqa: E402


def _write(path, data):
    with open(path, "w") as f:
        f.write(json.dumps(data, indent=2) + "\n")


def _read(path):
    with open(path) as f:
        return json.load(f)


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, ".claude", "settings.json")

    def test_set_plugins_preserves_other_keys(self):
        os.makedirs(os.path.dirname(self.path))
        _write(self.path, {"permissions": {"allow": ["Bash(ls)"]},
                           "enabledPlugins": {"other@x": True}})
        settings.set_plugins(self.path, {"loom@loom": True})
        got = _read(self.path)
        self.assertEqual(got["permissions"], {"allow": ["Bash(ls)"]})
        self.assertEqual(got["enabledPlugins"], {"other@x": True, "loom@loom": True})
        with open(self.path) as f:
            self.assertTrue(f.read().endswith("}\n"))

    def test_none_removes_and_empty_map_dropped(self):
        os.makedirs(os.path.dirname(self.path))
        _write(self.path, {"a": 1, "enabledPlugins": {"loom@loom": True}})
        settings.set_plugins(self.path, {"loom@loom": None})
        self.assertEqual(_read(self.path), {"a": 1})

    def test_file_deleted_when_empty(self):
        settings.set_plugins(self.path, {"loom@loom": True})
        self.assertTrue(os.path.exists(self.path))
        settings.set_plugins(self.path, {"loom@loom": None})
        self.assertFalse(os.path.exists(self.path))

    def test_key_order_kept(self):
        os.makedirs(os.path.dirname(self.path))
        _write(self.path, {"z": 1, "enabledPlugins": {"b@x": True}, "a": 2})
        settings.set_plugins(self.path, {"c@x": False})
        got = _read(self.path)
        self.assertEqual(list(got), ["z", "enabledPlugins", "a"])
        self.assertEqual(list(got["enabledPlugins"]), ["b@x", "c@x"])

    def test_marketplaces_and_workflow(self):
        src = {"source": {"source": "github", "repo": "o/r"}}
        settings.set_marketplaces(self.path, {"loom": src})
        self.assertEqual(_read(self.path)["extraKnownMarketplaces"]["loom"], src)
        settings.set_marketplaces(self.path, {"loom": None})
        self.assertFalse(os.path.exists(self.path))
        wf = os.path.join(self.dir, "workflow.json")
        settings.workflow_set(wf, "state", "adopted")
        self.assertEqual(_read(wf), {"state": "adopted"})
        settings.workflow_del(wf, "state")
        self.assertFalse(os.path.exists(wf))


if __name__ == "__main__":
    unittest.main()
