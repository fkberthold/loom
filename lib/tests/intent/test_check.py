import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, os.path.join(ROOT, "plugin", "intent"))
FIX = os.path.join(ROOT, "lib", "tests", "fixtures", "intent")

import check  # noqa: E402
import record  # noqa: E402

# name -> (text the problem must contain, ids a problem may name)
FAILURES = {
    "dup-id": ("repeats", {5}),
    "dangling-by": ("demo-REQ-99", {3, 99}),
    "dangling-clarifies": ("demo-REQ-99", {6, 99}),
    "stale-parent-rev": ("stale", {1, 6}),
    "parent-not-ears": ("isn't ears", {6, 7}),
    "parse-fail": ("NO_SHALL", {5}),
    "no-term": ("names no glossary term", {5}),
    "undefined-caps": ("CACHE", {5}),
    "subject-not-term": ("subject 'cache'", {5}),
    "lowercase-subject": ("write it as SKILL", {1}),
    "bdd-type": ("no checker yet", {6}),
    "retired-parent": ("retired", {6, 3}),
    "anchor-no-where": ("where", {1}),
    "no-verify": ("verify", {4}),
    "activate-no-reply": ("reply", {4}),
    "bad-status": ("status", {4}),
    "retired-term-in-use": ("OLD THING", {4}),
    "retired-no-text": ("'text' is missing", {2}),
    "over-budget": ("budget", set()),
}


def load(name):
    return record.load_path(os.path.join(FIX, name + ".yaml"))


class TestCheck(unittest.TestCase):
    def test_valid_has_no_problems(self):
        self.assertEqual(check.problems(load("valid")), [])

    def test_literal_caps_are_not_terms(self):
        self.assertEqual(check.problems(load("literal-caps")), [])

    def test_failures(self):
        for name, (needle, allowed) in FAILURES.items():
            with self.subTest(name):
                probs = check.problems(load(name))
                self.assertTrue(any(needle in p for p in probs), (needle, probs))
                for p in probs:
                    ids = {int(n) for n in re.findall(r"demo-REQ-(\d+)", p)}
                    self.assertTrue(ids <= allowed, (p, allowed))

    def test_flags_report_weak_words_without_failing(self):
        rec = load("valid")
        rec["requirements"][0]["text"] = "When a SKILL searches memory, the SKILL shall respond quickly."
        self.assertEqual(check.problems(rec), [])
        self.assertTrue(any("demo-REQ-1" in f and "WEAK_WORD" in f for f in check.flags(rec)))

    def run_cli(self, name):
        script = os.path.join(ROOT, "plugin", "intent", "check.py")
        return subprocess.run([sys.executable, "-I", script, os.path.join(FIX, name + ".yaml")],
                              capture_output=True, text=True)

    def test_cli_exit_codes(self):
        ok = self.run_cli("valid")
        self.assertEqual((ok.returncode, ok.stdout), (0, ""))
        bad = self.run_cli("no-verify")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("demo-REQ-4", bad.stdout)

    def test_cli_record_error(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "plugin", "intent", "check.py"), "/nonexistent.yaml"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stdout.strip())


if __name__ == "__main__":
    unittest.main()
