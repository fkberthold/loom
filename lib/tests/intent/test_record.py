import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "plugin", "intent"))

import record  # noqa: E402

INSTALL = "yq v4 (mikefarah) is needed to read the requirements record. Install it from https://github.com/mikefarah/yq."


class TestRecord(unittest.TestCase):
    def test_round_trip(self):
        rec = record.load_bytes(b"project: demo\nbudget: 40\nglossary: []\nwhen: 2026-11-28\n")
        self.assertEqual(rec, {"project": "demo", "budget": 40, "glossary": [], "when": "2026-11-28"})

    def test_load_path(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
            f.write("a: 1\n")
            f.flush()
            self.assertEqual(record.load_path(f.name), {"a": 1})

    def test_missing_file(self):
        with self.assertRaises(record.RecordError) as cm:
            record.load_path("/nonexistent/requirements.yaml")
        self.assertNotIn("\n", str(cm.exception))

    def test_bad_yaml(self):
        with self.assertRaises(record.RecordError) as cm:
            record.load_bytes(b"a: [\n")
        self.assertNotIn("\n", str(cm.exception))

    def test_no_yq_on_path(self):
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(os.environ, {"PATH": empty}):
            with self.assertRaises(record.RecordError) as cm:
                record.load_bytes(b"a: 1\n")
        self.assertEqual(str(cm.exception), INSTALL)

    def test_wrong_yq_on_path(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "yq")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\necho 'yq 3.4.1'\n")
            os.chmod(fake, 0o755)
            with mock.patch.dict(os.environ, {"PATH": d}):
                with self.assertRaises(record.RecordError) as cm:
                    record.load_bytes(b"a: 1\n")
        self.assertEqual(str(cm.exception), INSTALL)


if __name__ == "__main__":
    unittest.main()
