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

    def test_adopt_sets_auto_update_on_loom_marketplace_only(self):
        wf = os.path.join(self.dir, "workflow.json")
        settings.adopt_project(self.path, wf)
        mk = _read(self.path)["extraKnownMarketplaces"]
        self.assertIs(mk["loom"]["autoUpdate"], True)
        self.assertNotIn("autoUpdate", mk["beadpowers-dev"])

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


class SafetyTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "settings.json")

    def _raw(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def _bytes(self):
        with open(self.path, "rb") as f:
            return f.read()

    def test_unparseable_file_left_alone(self):
        for text in ('{"a": 1,}\n', '[1, 2]\n', '\ufeff{"a": 1}\n', ''):
            self._raw(text)
            before = self._bytes()
            with self.assertRaises(settings.BadFile):
                settings.set_plugins(self.path, {"loom@loom": True})
            with self.assertRaises(settings.BadFile):
                settings.workflow_set(self.path, "state", "adopted")
            self.assertEqual(self._bytes(), before)

    def test_cli_names_the_bad_file_and_exits_1(self):
        self._raw('{"a": 1,}\n')
        before = self._bytes()
        self.assertEqual(settings.main(["settings.py", "plugins", self.path, "x@y=true"]), 1)
        self.assertEqual(self._bytes(), before)

    def test_non_ascii_survives(self):
        text = json.dumps({"permissions": {"allow": ["Bash(echo caf\u00e9)"]}},
                          indent=2, ensure_ascii=False) + "\n"
        self._raw(text)
        before = self._bytes()
        settings.set_plugins(self.path, {"loom@loom": True})
        settings.set_plugins(self.path, {"loom@loom": None})
        self.assertEqual(self._bytes(), before)

    def test_adopt_records_only_added_keys(self):
        wf = os.path.join(self.dir, "workflow.json")
        _write(self.path, {"enabledPlugins": {"superpowers@claude-plugins-official": True}})
        settings.adopt_project(self.path, wf)
        rec = _read(wf)["loom_added"]
        self.assertNotIn("superpowers@claude-plugins-official", rec["enabledPlugins"])
        self.assertIn("loom@loom", rec["enabledPlugins"])
        before = (self._bytes(), open(wf, "rb").read())
        settings.adopt_project(self.path, wf)
        self.assertEqual((self._bytes(), open(wf, "rb").read()), before)
        settings.unadopt_project(self.path, wf)
        self.assertEqual(_read(self.path),
                         {"enabledPlugins": {"superpowers@claude-plugins-official": True}})
        self.assertFalse(os.path.exists(wf))

    def test_off_restores_replaced_values(self):
        wf = os.path.join(self.dir, "workflow.json")
        fork = {"source": {"source": "github", "repo": "someone/fork"}}
        start = {"enabledPlugins": {"superpowers@claude-plugins-official": False},
                 "extraKnownMarketplaces": {"beadpowers-dev": fork}}
        _write(self.path, start)
        settings.adopt_project(self.path, wf)
        rec = _read(wf)["loom_replaced"]
        self.assertEqual(rec["enabledPlugins"], {"superpowers@claude-plugins-official": False})
        self.assertEqual(rec["extraKnownMarketplaces"], {"beadpowers-dev": fork})
        settings.adopt_project(self.path, wf)
        self.assertEqual(_read(wf)["loom_replaced"], rec)
        settings.unadopt_project(self.path, wf)
        self.assertEqual(_read(self.path), start)
        self.assertFalse(os.path.exists(wf))

    def test_guest_off_restores_replaced_values(self):
        wf = os.path.join(self.dir, "workflow.json")
        start = {"enabledPlugins": {"loom@loom": False}}
        _write(self.path, start)
        settings.guest_project(self.path, wf, {"active": True})
        self.assertEqual(_read(wf)["loom_replaced"], {"enabledPlugins": {"loom@loom": False}})
        settings.unguest_project(self.path, wf)
        self.assertEqual(_read(self.path), start)
        self.assertFalse(os.path.exists(wf))

    def _mangle(self, wf, key, bad):
        data = _read(wf)
        data["loom_added"][key] = bad
        _write(wf, data)

    def _quiet(self, fn, *args):
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            fn(*args)
        return err.getvalue()

    def test_mangled_entry_keeps_keys_the_user_set_before_adopt(self):
        wf = os.path.join(self.dir, "workflow.json")
        loom_market = settings.MARKETS["loom"]
        start = {"enabledPlugins": {"loom@loom": True},
                 "extraKnownMarketplaces": {"loom": loom_market}}
        for bad in (None, "loom@loom", 7, {"a": 1}):
            for key in ("enabledPlugins", "extraKnownMarketplaces"):
                _write(self.path, start)
                if os.path.exists(wf):
                    os.remove(wf)
                settings.adopt_project(self.path, wf)
                self._mangle(wf, key, bad)
                err = self._quiet(settings.unadopt_project, self.path, wf)
                got = _read(self.path)
                self.assertTrue(got["enabledPlugins"].get("loom@loom"), (bad, key))
                self.assertEqual(got["extraKnownMarketplaces"].get("loom"),
                                 loom_market, (bad, key))
                self.assertIn("loom_added." + key, err)
                self.assertEqual(len(err.strip().splitlines()), 1, err)

    def test_mangled_entry_puts_back_replaced_values(self):
        wf = os.path.join(self.dir, "workflow.json")
        start = {"enabledPlugins": {"loom@loom": False, "other@x": True}}
        _write(self.path, start)
        settings.adopt_project(self.path, wf)
        self._mangle(wf, "enabledPlugins", None)
        self._quiet(settings.unadopt_project, self.path, wf)
        got = _read(self.path)["enabledPlugins"]
        self.assertIs(got["loom@loom"], False)
        self.assertIs(got["other@x"], True)
        _write(self.path, start)
        if os.path.exists(wf):
            os.remove(wf)
        settings.guest_project(self.path, wf, {"active": True})
        self._mangle(wf, "enabledPlugins", "loom@loom")
        err = self._quiet(settings.unguest_project, self.path, wf)
        self.assertIs(_read(self.path)["enabledPlugins"]["loom@loom"], False)
        self.assertIn("loom_added.enabledPlugins", err)

    def test_missing_record_still_removes_loom_keys(self):
        wf = os.path.join(self.dir, "workflow.json")
        plugs = {"other@x": True, **{i: True for i in settings.PLUGIN_IDS}}
        _write(self.path, {"enabledPlugins": plugs,
                           "extraKnownMarketplaces": dict(settings.MARKETS)})
        _write(wf, {"state": "adopted"})
        settings.unadopt_project(self.path, wf)
        self.assertEqual(_read(self.path), {"enabledPlugins": {"other@x": True}})


if __name__ == "__main__":
    unittest.main()
