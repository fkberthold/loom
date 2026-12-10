import copy
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, os.path.join(ROOT, "plugin", "intent"))
FIX = os.path.join(ROOT, "lib", "tests", "fixtures", "intent")
GEN = os.path.join(ROOT, "plugin", "intent", "generate.py")
CHECK = os.path.join(ROOT, "plugin", "intent", "check.py")

import check  # noqa: E402
import generate  # noqa: E402
import record  # noqa: E402

STALE = ("generated file is stale. Stage .claude/requirements.yaml and commit, "
         "and the pre-commit regenerates it.")


def valid():
    return record.load_path(os.path.join(FIX, "valid.yaml"))


class GenerateTest(unittest.TestCase):
    def test_render_excludes_inactive(self):
        out = generate.render(valid())
        self.assertIn("demo-REQ-1", out)
        self.assertIn("demo-REQ-4", out)
        self.assertIn("MEMORY HUB", out)
        for gone in ("demo-REQ-2", "demo-REQ-3", "demo-REQ-5", "OLD THING", "A name the project dropped"):
            self.assertNotIn(gone, out)

    def test_render_excludes_anchors_and_history(self):
        out = generate.render(valid())
        self.assertNotIn("Callers ask for about twice", out)
        self.assertNotIn("seed ratification", out)

    def test_render_children_under_parents(self):
        rec = valid()
        child = copy.deepcopy(rec["requirements"][3])
        child.update(id="demo-REQ-6", type="bdd", text="Given a hub, when it starts, then it listens.",
                     clarifies=["demo-REQ-1@1"])
        rec["requirements"].append(child)
        out = generate.render(rec)
        lines = out.splitlines()
        p = next(i for i, l in enumerate(lines) if "demo-REQ-1@1" in l)
        c = next(i for i, l in enumerate(lines) if "demo-REQ-6@1" in l)
        o = next(i for i, l in enumerate(lines) if "demo-REQ-4@1" in l)
        self.assertEqual(c, p + 1)
        self.assertTrue(lines[c].startswith("  "))
        self.assertGreater(o, c)

    def test_render_deterministic(self):
        self.assertEqual(generate.render(valid()), generate.render(valid()))

    def test_render_shape(self):
        out = generate.render(valid())
        self.assertTrue(out.endswith("\n") and not out.endswith("\n\n"))
        self.assertIn("Loom generates this file from `.claude/requirements.yaml`", out.splitlines()[0])
        self.assertIn("Plan tasks cite requirements as `ID@rev` and carry the text inline.", out)
        self.assertIn("Retired and rejected items are in `.claude/requirements.yaml`", out)

    def test_render_skips_non_owner_agreed(self):
        rec = valid()
        rec["requirements"][0].pop("source")
        self.assertNotIn("demo-REQ-1@", generate.render(rec))

    def test_drift_detected(self):
        rec = valid()
        self.assertIn(STALE, check.problems(rec, generate.render(rec) + "x"))

    def test_no_drift_when_current(self):
        rec = valid()
        self.assertEqual(check.problems(rec, generate.render(rec)), [])

    def test_no_drift_check_without_rules(self):
        self.assertEqual(check.problems(valid(), None), [])

    def test_cli_stdout_and_out(self):
        rec_path = os.path.join(FIX, "valid.yaml")
        r = subprocess.run([sys.executable, "-I", GEN, rec_path], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, generate.render(valid())))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.md")
            r = subprocess.run([sys.executable, "-I", GEN, rec_path, "--out", p], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, ""))
            with open(p, encoding="utf-8") as f:
                self.assertEqual(f.read(), generate.render(valid()))

    def test_cli_error_is_one_line(self):
        r = subprocess.run([sys.executable, "-I", GEN, "/nonexistent.yaml"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stdout.strip())
        self.assertEqual(r.stderr, "")

    def test_multi_line_text_stays_one_bullet(self):
        rec = copy.deepcopy(valid())
        first = next(it for it in rec["requirements"] if generate._bound(it))
        first["text"] = "The MEMORY HUB shall\nkeep one copy."
        term = next(t for t in rec["glossary"] if t.get("status") == "active")
        term["definition"] = "One line\nand another."
        out = generate.render(rec)
        self.assertIn("): The MEMORY HUB shall keep one copy.", out)
        self.assertIn(": One line and another.", out)
        self.assertNotIn("\nkeep one copy.", out)
        self.assertNotIn("\nand another.", out)

    def test_cli_bad_bytes_and_unwritable_out(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "bad.yaml")
            with open(bad, "wb") as f:
                f.write(b"project: \xff\xfe\n")
            r = subprocess.run([sys.executable, "-I", GEN, bad], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(len(r.stdout.strip().splitlines()), 1, r.stdout)
            self.assertEqual(r.stderr, "")
            out = os.path.join(d, "no", "such", "r.md")
            r = subprocess.run([sys.executable, "-I", GEN, os.path.join(FIX, "valid.yaml"),
                                "--out", out], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(len(r.stdout.strip().splitlines()), 1, r.stdout)
            self.assertEqual(r.stderr, "")


class RulesFlagTest(unittest.TestCase):
    def run_check(self, *args):
        return subprocess.run([sys.executable, "-I", CHECK, os.path.join(FIX, "valid.yaml"), *args],
                              capture_output=True, text=True)

    def test_cli_detects_drift(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write(generate.render(valid()) + "x")
            r = self.run_check("--rules", p)
            self.assertEqual(r.returncode, 1)
            self.assertIn(STALE, r.stdout)
            with open(p, "w", encoding="utf-8") as f:
                f.write(generate.render(valid()))
            self.assertEqual(self.run_check("--rules", p).returncode, 0)

    def test_unreadable_rules_path_fails(self):
        r = self.run_check("--rules", "/nonexistent/requirements.md")
        self.assertEqual(r.returncode, 1)
        self.assertIn("/nonexistent/requirements.md", r.stdout)
        self.assertEqual(r.stderr, "")

    def test_empty_rules_path_fails(self):
        r = self.run_check("--rules", "")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--rules needs a path", r.stdout)
        self.assertNotIn("file :", r.stdout)
        self.assertEqual(r.stderr, "")

    def test_rules_without_value_fails(self):
        r = self.run_check("--rules")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--rules", r.stdout)
        self.assertNotIn("usage", r.stdout)


if __name__ == "__main__":
    unittest.main()
