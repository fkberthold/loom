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
    "text-not-text": ("text must be text", {5}),
    "id-list": ("id must be text", set()),
    "term-not-text": ("term must be text", set()),
    "bad-id": ("doesn't match", set()),
    "rev-zero": ("rev must be", {4}),
    "budget-not-int": ("budget must be an integer", set()),
    "superseded-no-by": ("needs a non-empty 'by'", {3}),
    "by-not-list": ("'by' must be a list", {3}),
    "no-source": ("source", {4}),
    "active-uses-proposed-term": ("PENDING' that isn't active", {4}),
    "subject-term-not-active": ("is a term that isn't active", {4}),
    "bad-source": ("source 'frank'", {4}),
    "bad-change": ("history change 'approve'", {4}),
    "bad-reason": ("retired reason 'dropped'", {2}),
    "bad-outcome": ("revisit outcome 'maybe'", {3}),
    "glossary-not-list": ("glossary must be a list", set()),
    "requirements-not-list": ("requirements must be a list", set()),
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

    def test_over_budget_is_a_warning_not_a_problem(self):
        rec = load("over-budget")
        self.assertEqual(check.problems(rec), [])
        warns = check.warnings(rec)
        self.assertEqual(len(warns), 1)
        self.assertIn("41", warns[0])
        self.assertIn("40", warns[0])

    def test_cli_warning_exits_zero(self):
        r = self.run_cli("over-budget")
        self.assertEqual(r.returncode, 0)
        self.assertTrue(any(l.startswith("warning: record: 41") for l in r.stdout.splitlines()), r.stdout)

    def test_malformed_fields_never_crash_the_cli(self):
        for name in ("text-not-text", "id-list", "term-not-text", "by-not-list",
                     "glossary-not-list", "requirements-not-list"):
            with self.subTest(name):
                r = self.run_cli(name)
                self.assertEqual(r.returncode, 1)
                self.assertTrue(r.stdout.strip())
                self.assertNotIn("crashed", r.stdout)
                self.assertEqual(r.stderr, "")

    def test_main_backstop_prints_one_line(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        buf = io.StringIO()
        with mock.patch.object(check, "problems", side_effect=TypeError("boom")), redirect_stdout(buf):
            rc = check.main(["check.py", os.path.join(FIX, "valid.yaml")])
        self.assertEqual((rc, buf.getvalue()), (1, "check.py crashed: TypeError: boom\n"))

    def test_both_lists_reported(self):
        probs = check.problems({"project": "demo", "budget": 40,
                                "glossary": {"SKILL": "x"}, "requirements": "none"})
        self.assertEqual(probs, ["record: glossary must be a list",
                                 "record: requirements must be a list"])

    def test_cli_record_error(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "plugin", "intent", "check.py"), "/nonexistent.yaml"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stdout.strip())


if __name__ == "__main__":
    unittest.main()
