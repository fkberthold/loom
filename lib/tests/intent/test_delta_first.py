import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, os.path.join(ROOT, "plugin", "intent"))
CHECK = os.path.join(ROOT, "plugin", "checks", "15-intent-delta-first.py")

import delta  # noqa: E402

HEAD = "project: demo\nbudget: 40\nglossary: []\nrequirements:\n"


def record_text(items):
    return HEAD + "".join(f"  - id: {i}\n    status: {s}\n" for i, s in items)


SPEC = """# Design

Mentions demo-REQ-9@1 before the section.

## Requirements delta

- demo-REQ-47@1 (ears, agreed): thing.
- demo-REQ-47@2 again.
- demo-REQ-48@1 other.

## Notes

demo-REQ-99@1 is after.
"""


class Unit(unittest.TestCase):
    def test_delta_ids_reads_only_the_section(self):
        self.assertEqual(delta.delta_ids(SPEC, "demo"), ["demo-REQ-47", "demo-REQ-48"])

    def test_unanswered_counts_active_and_retired_as_answered(self):
        rec = {"requirements": [
            {"id": "demo-REQ-1", "status": "active"},
            {"id": "demo-REQ-2", "status": "retired"},
            {"id": "demo-REQ-3", "status": "proposed"}]}
        ids = ["demo-REQ-1", "demo-REQ-2", "demo-REQ-3", "demo-REQ-4"]
        self.assertEqual(delta.unanswered(rec, ids), ["demo-REQ-3", "demo-REQ-4"])

    def _repo(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "docs", "superpowers", "specs"))
        return d

    def _spec(self, d, name, text, mtime):
        p = os.path.join(d, "docs", "superpowers", "specs", name)
        with open(p, "w") as f:
            f.write(text)
        os.utime(p, (mtime, mtime))
        return p

    def test_spec_from_args(self):
        d = self._repo()
        now = time.time()
        self._spec(d, "a.md", SPEC, now)
        self._spec(d, "b.md", SPEC, now - 100)
        got = delta.spec_for("go docs/superpowers/specs/b.md now", d)
        self.assertTrue(got.endswith("b.md"))

    def test_spec_newest_with_delta(self):
        d = self._repo()
        now = time.time()
        self._spec(d, "old.md", SPEC, now - 100)
        self._spec(d, "mid.md", SPEC, now - 50)
        self._spec(d, "new.md", "# no delta here\n", now)
        got = delta.spec_for(None, d)
        self.assertTrue(got.endswith("mid.md"))
        self.assertIsNone(delta.spec_for(None, tempfile.mkdtemp()))


class Check(unittest.TestCase):
    def run_check(self, skill, root, args=None):
        ti = {"skill": skill}
        if args is not None:
            ti["args"] = args
        payload = {"tool_name": "Skill", "tool_input": ti}
        env = dict(os.environ)
        if root is None:
            env.pop("LOOM_REPO_ROOT", None)
        else:
            env["LOOM_REPO_ROOT"] = root
        return subprocess.run([sys.executable, "-I", CHECK], input=json.dumps(payload),
                              capture_output=True, text=True, env=env)

    def repo(self, rec=None, spec=SPEC):
        d = tempfile.mkdtemp()
        if rec is not None:
            os.makedirs(os.path.join(d, ".claude"))
            with open(os.path.join(d, ".claude", "requirements.yaml"), "w") as f:
                f.write(rec)
        sd = os.path.join(d, "docs", "superpowers", "specs")
        os.makedirs(sd)
        with open(os.path.join(sd, "2026-12-03-x-design.md"), "w") as f:
            f.write(spec)
        return d

    def test_other_skill_passes_fast(self):
        p = self.run_check("superpowers:brainstorming", "/nonexistent/nowhere")
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_no_record_passes(self):
        p = self.run_check("superpowers:writing-plans", self.repo())
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_denies_with_unanswered_ids(self):
        d = self.repo(record_text([("demo-REQ-1", "active"), ("demo-REQ-48", "active")]))
        p = self.run_check("superpowers:writing-plans", d)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(p.stderr, (
            "Take the yes/no on docs/superpowers/specs/2026-12-03-x-design.md's "
            "Requirements delta before writing the plan. Bring each item to the "
            "owner in chat, apply the answers to the record with Edit, then "
            "retry. Rules: .claude/rules/loom-process.md, The Requirements "
            "delta. Not in the record yet: demo-REQ-47.\n"))

    def test_unreadable_record_gives_the_fix(self):
        d = self.repo("project: demo\nrequirements: [unclosed\n")
        p = self.run_check("superpowers:writing-plans", d)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertTrue(p.stderr.startswith("The requirements record can't be read: "),
                        p.stderr)
        self.assertIn("Fix .claude/requirements.yaml so it loads, then retry.", p.stderr)
        self.assertIn("docs/reference/intent-record.md", p.stderr)
        self.assertEqual(p.stderr.count("\n"), 1, p.stderr)

    def test_passes_when_all_answered(self):
        d = self.repo(record_text([("demo-REQ-47", "active"), ("demo-REQ-48", "retired")]))
        p = self.run_check("superpowers:writing-plans", d)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_caps_long_list(self):
        spec = "## Requirements delta\n\n" + "".join(
            f"- demo-REQ-{n}@1 x\n" for n in range(100, 112))
        d = self.repo(record_text([("demo-REQ-1", "active")]), spec)
        p = self.run_check("superpowers:writing-plans", d)
        self.assertEqual(p.returncode, 2)
        ids = ", ".join(f"demo-REQ-{n}" for n in range(100, 110))
        self.assertTrue(p.stderr.endswith(f"Not in the record yet: {ids} and 2 more.\n"), p.stderr)


if __name__ == "__main__":
    unittest.main()
