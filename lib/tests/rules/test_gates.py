"""Tests for the REQ-70 gate in plugin/rulesys/generate.py (loom-myg3)."""
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
PLUGIN = os.path.join(REPO, "plugin")
ISSUES = os.path.join(REPO, ".beads", "issues.jsonl")
sys.path.insert(0, PLUGIN)

from rulesys import generate, ruleset  # noqa: E402

MSG = "g: does nothing and names no open bead (loom-REQ-70)"


def guide_rec(**kw):
    rec = {"id": "g", "duty": "guide", "level": "context", "mode": "watch"}
    rec.update(kw)
    return rec


class Req70Test(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        self.issues = os.path.join(d, "issues.jsonl")
        rows = [
            {"_type": "issue", "id": "loom-open", "status": "open"},
            {"_type": "issue", "id": "loom-wip", "status": "in_progress"},
            {"_type": "issue", "id": "loom-done", "status": "closed"},
            {"_type": "memory", "key": "note"},
        ]
        with open(self.issues, "w") as f:
            f.write("\n".join(json.dumps(r) for r in rows) + "\n")

    def problems(self, rec, consumers=()):
        return generate.req70_problems({rec["id"]: rec}, set(consumers),
                                       self.issues)

    def test_guide_record_without_bead_fails(self):
        self.assertEqual(self.problems(guide_rec()), [MSG])

    def test_guide_record_with_open_bead_passes(self):
        self.assertEqual(self.problems(guide_rec(bead="loom-open")), [])
        self.assertEqual(self.problems(guide_rec(bead="loom-wip")), [])

    def test_guide_record_with_closed_bead_fails(self):
        self.assertEqual(
            self.problems(guide_rec(bead="loom-done")),
            ["g: names bead loom-done, which is closed (loom-REQ-70)"])

    def test_unknown_bead_fails(self):
        self.assertEqual(
            self.problems(guide_rec(bead="loom-nope")),
            ["g: names bead loom-nope, which isn't in issues.jsonl"
             " (loom-REQ-70)"])

    def test_text_consumer_needs_no_bead(self):
        self.assertEqual(self.problems(guide_rec(), {"g"}), [])

    def test_enforcing_duty_needs_no_bead(self):
        for duty in ("forbid", "oblige", "perform"):
            self.assertEqual(self.problems(guide_rec(duty=duty)), [])

    def test_missing_issues_file_fails_a_beaded_record(self):
        out = generate.req70_problems({"g": guide_rec(bead="loom-open")},
                                      set(), self.issues + ".none")
        self.assertEqual(len(out), 1)
        self.assertIn("loom-open", out[0])

    def test_problems_come_in_id_order(self):
        recs = {"b": guide_rec(id="b"), "a": guide_rec(id="a")}
        out = generate.req70_problems(recs, set(), self.issues)
        self.assertEqual([p.split(":")[0] for p in out], ["a", "b"])


class TextConsumersTest(unittest.TestCase):
    def test_finds_first_literal_argument_in_nested_files(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        os.makedirs(os.path.join(d, "sub"))
        with open(os.path.join(d, "sub", "a.py"), "w") as f:
            f.write(textwrap.dedent('''
                from memory import rulebook
                x = rulebook.text("one", "head", a=1)
                y = rulebook.text(
                    "two",
                    k=2)
                z = rulebook.text(name)
                w = other.text("three")
                '''))
        with open(os.path.join(d, "broken.py"), "w") as f:
            f.write("def (:\n")
        self.assertEqual(generate.text_consumers(d), {"one", "two"})

    def test_live_consumers_include_the_memory_records(self):
        found = generate.text_consumers(PLUGIN)
        self.assertIn("memory-close-save", found)
        self.assertIn("memory-down-session", found)


class LiveTest(unittest.TestCase):
    def test_live_records_pass_req70(self):
        recs = ruleset.load_all()
        self.assertEqual(
            generate.req70_problems(recs, generate.text_consumers(PLUGIN),
                                    ISSUES), [])


if __name__ == "__main__":
    unittest.main()
