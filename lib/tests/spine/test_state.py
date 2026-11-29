import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "plugin", "spine"))

import state  # noqa: E402

GIT_ENV = dict(
    os.environ,
    GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
    GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com",
    GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
)


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def write_config(root, data):
    os.makedirs(os.path.join(root, ".claude"), exist_ok=True)
    with open(os.path.join(root, ".claude", "workflow.json"), "w") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


class StateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.realpath(self.tmp.name)

    def make_repo(self, name="proj"):
        root = os.path.join(self.base, name)
        os.makedirs(root)
        git(root, "init", "-q", "-b", "main")
        return root

    def test_main_checkout_off(self):
        root = self.make_repo()
        s = state.resolve(root)
        self.assertEqual(s.name, "off")
        self.assertEqual(s.root, root)

    def test_adopted_from_committed_config(self):
        root = self.make_repo()
        write_config(root, {"state": "adopted"})
        s = state.resolve(root)
        self.assertEqual(s.name, "adopted")
        self.assertRegex(s.repo_key, r"^proj-[0-9a-f]{8}$")

    def test_guest_from_main_root_in_linked_worktree(self):
        root = self.make_repo()
        write_config(root, {"guest": {"active": True}})
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "init")
        wt = os.path.join(self.base, "wt")
        git(root, "worktree", "add", "-q", "-b", "feat", wt)
        os.remove(os.path.join(wt, ".claude", "workflow.json"))
        sub = os.path.join(wt, "sub")
        os.makedirs(sub)
        s = state.resolve(sub)
        self.assertEqual(s.name, "guest")
        self.assertEqual(s.main_root, root)
        self.assertEqual(s.root, wt)
        self.assertEqual(s.repo_key, state.repo_key(root))

    def test_repo_key_matches_old_formula(self):
        root = self.make_repo()
        expected = "proj-" + hashlib.sha1(root.encode()).hexdigest()[:8]
        self.assertEqual(state.repo_key(root), expected)

    def test_non_repo_is_off(self):
        plain = os.path.join(self.base, "plain")
        os.makedirs(plain)
        for p in (plain, os.path.join(self.base, "missing")):
            s = state.resolve(p)
            self.assertEqual(s.name, "off")
            self.assertIsNone(s.root)

    def test_bad_json_is_absent(self):
        root = self.make_repo()
        write_config(root, "{")
        self.assertEqual(state.resolve(root).name, "off")

    def test_cli_prints_json(self):
        root = self.make_repo()
        out = subprocess.run(
            [sys.executable, "-I", os.path.join(HERE, "..", "..", "..", "plugin", "spine", "state.py"), root],
            capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out)["name"], "off")


if __name__ == "__main__":
    unittest.main()
