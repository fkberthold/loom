"""Unit tests for plugin/intent/precommit.py (loom-jjm2)."""
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
SRC = os.path.join(ROOT, "plugin", "intent", "precommit.py")
sys.path.insert(0, os.path.join(ROOT, "plugin", "intent"))

import precommit  # noqa: E402


class DiffFailureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd = os.getcwd()
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir, self.cwd)
        self.saved = precommit._git
        self.addCleanup(setattr, precommit, "_git", self.saved)
        precommit._git = lambda *a, **k: types.SimpleNamespace(
            returncode=128, stdout=b"", stderr=b"fatal: broken")

    def test_failed_diff_refuses_when_the_record_exists(self):
        os.makedirs(".claude")
        open(precommit.RECORD, "w").close()
        self.assertEqual(precommit.run(), 1)

    def test_failed_diff_passes_without_a_record(self):
        self.assertEqual(precommit.run(), 0)


class BrokenImportTest(unittest.TestCase):
    def test_missing_sibling_is_one_line_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            alone = os.path.join(d, "precommit.py")
            shutil.copy(SRC, alone)
            r = subprocess.run([sys.executable, "-I", alone], cwd=d,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("Traceback", r.stderr)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)


if __name__ == "__main__":
    unittest.main()
