import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "plugin", "spine"))

import log  # noqa: E402


class RotationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "hooks.jsonl")
        self.saved = log.ROTATE_BYTES
        log.ROTATE_BYTES = 500
        self.addCleanup(setattr, log, "ROTATE_BYTES", self.saved)

    def test_rotation(self):
        for i in range(10):
            log.append("k", {"n": i, "pad": "x" * 60}, path=self.path)
        self.assertTrue(os.path.exists(self.path))
        self.assertTrue(os.path.exists(self.path + ".1"))
        got = [r["n"] for r in log.read("k", path=self.path)]
        self.assertEqual(got, sorted(got))
        self.assertEqual(got[-1], 9)
        self.assertGreater(len(got), 1)
        with open(self.path + ".1", "rb") as f:
            record = len(f.readline())
        self.assertLessEqual(os.path.getsize(self.path + ".1"),
                             log.ROTATE_BYTES + record)

    def test_default_limit(self):
        self.assertEqual(self.saved, 2_000_000)


if __name__ == "__main__":
    unittest.main()
