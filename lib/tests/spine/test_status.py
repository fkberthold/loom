"""Unit tests for the yq issue in plugin/spine/status.py (loom-luvy.7)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin", "spine"))

import state as state_mod  # noqa: E402
import status  # noqa: E402

LINE = ("This repo has a requirements record, and yq v4 (mikefarah) is missing. "
        "Install it from https://github.com/mikefarah/yq.")


def _repo(with_record):
    root = os.path.realpath(tempfile.mkdtemp())
    os.makedirs(os.path.join(root, ".claude"))
    if with_record:
        with open(os.path.join(root, ".claude", "requirements.yaml"), "w") as f:
            f.write("project: demo\n")
    return state_mod.State("adopted", root, root, "demo-ab12cd34", {})


class YqIssueTest(unittest.TestCase):
    def test_yq_missing_issue(self):
        st = _repo(True)
        empty = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"PATH": empty}):
            self.assertIn(LINE, status.issues(st))

    def test_no_record_no_issue(self):
        st = _repo(False)
        empty = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"PATH": empty}):
            self.assertNotIn(LINE, status.issues(st))

    def test_yq_present_no_issue(self):
        st = _repo(True)
        self.assertNotIn(LINE, status.issues(st))


if __name__ == "__main__":
    unittest.main()
