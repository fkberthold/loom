"""Tests for plugin/checks/50-context-budget.py (loom-ltnw).

The check ports hooks/context-budget-sensor.sh. It reads the token
high-water mark off the transcript and prints a plain-text nudge once per
tier per session, at 400K and at 700K. It never blocks."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
CHECK = os.path.join(ROOT, "plugin", "checks", "50-context-budget.py")


def usage_row(read, create=0, fresh=0):
    return {"type": "assistant", "message": {"role": "assistant", "usage": {
        "input_tokens": fresh, "cache_read_input_tokens": read,
        "cache_creation_input_tokens": create}}}


class ContextBudgetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.transcript = os.path.join(self.tmp, "t.jsonl")

    def write(self, rows):
        with open(self.transcript, "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

    def run_check(self, session="s1", transcript=None, raw=None, env_extra=None):
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", ""),
               "LOOM_REPO_KEY": "key", "LOOM_STATE": "adopted",
               "LOOM_TRANSCRIPT": ""}
        env.update(env_extra or {})
        payload = {"session_id": session, "tool_name": "Bash",
                   "tool_input": {"command": "ls"},
                   "transcript_path": self.transcript if transcript is None else transcript}
        data = raw if raw is not None else json.dumps(payload).encode()
        return subprocess.run([CHECK], input=data, capture_output=True,
                              env=env, timeout=30)

    def test_header_registers_pretooluse_bash_fail_open(self):
        with open(CHECK) as f:
            head = f.read(2000)
        self.assertIn("# event: PreToolUse", head)
        self.assertIn("# tools: Bash", head)
        self.assertIn("# fail: open", head)

    def test_below_400k_is_silent(self):
        self.write([usage_row(100_000), usage_row(399_000)])
        r = self.run_check()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"")

    def test_400k_nudges_once(self):
        self.write([usage_row(380_000, create=25_000)])
        r = self.run_check()
        self.assertEqual(r.returncode, 0)
        out = r.stdout.decode()
        self.assertIn("405K", out)
        self.assertNotIn("{", out, "plain text, not hook JSON")
        again = self.run_check()
        self.assertEqual(again.returncode, 0)
        self.assertEqual(again.stdout, b"", "same tier fires once per session")

    def test_700k_nudges_after_400k(self):
        self.write([usage_row(410_000)])
        first = self.run_check()
        self.assertIn("410K", first.stdout.decode())
        self.write([usage_row(410_000), usage_row(720_000)])
        second = self.run_check()
        self.assertIn("720K", second.stdout.decode())
        self.assertNotEqual(first.stdout, second.stdout)
        self.assertEqual(self.run_check().stdout, b"")

    def test_straight_to_700k_does_not_later_nudge_400k(self):
        self.write([usage_row(750_000)])
        self.assertIn("750K", self.run_check().stdout.decode())
        self.write([usage_row(750_000), usage_row(450_000)])
        self.assertEqual(self.run_check().stdout, b"")

    def test_new_session_nudges_again(self):
        self.write([usage_row(500_000)])
        self.assertNotEqual(self.run_check(session="a").stdout, b"")
        self.assertNotEqual(self.run_check(session="b").stdout, b"")

    def test_uses_last_usage_row(self):
        self.write([usage_row(800_000), {"type": "user", "message": {}},
                    usage_row(10_000)])
        self.assertEqual(self.run_check().stdout, b"")

    def test_no_state_write_to_workflow_state(self):
        self.write([usage_row(500_000)])
        r = self.run_check()
        self.assertEqual(r.returncode, 0)
        for dirpath, _dirs, files in os.walk(self.tmp):
            self.assertNotIn("workflow-state.json", files, dirpath)

    def test_fails_open(self):
        for raw in (b"", b"not json", b"[]"):
            r = self.run_check(raw=raw)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, b"")
        r = self.run_check(transcript=os.path.join(self.tmp, "missing.jsonl"))
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        with open(self.transcript, "w") as f:
            f.write("garbage\n{\"type\": \"assistant\"}\n")
        r = self.run_check()
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_falls_back_to_loom_transcript(self):
        self.write([usage_row(500_000)])
        r = self.run_check(transcript="", env_extra={"LOOM_TRANSCRIPT": self.transcript})
        self.assertIn("500K", r.stdout.decode())

    def test_large_transcript_reads_tail(self):
        filler = {"type": "user", "message": {"content": "x" * 4000}}
        self.write([usage_row(10_000)] + [filler] * 2000 + [usage_row(600_000)])
        r = self.run_check()
        self.assertIn("600K", r.stdout.decode())


if __name__ == "__main__":
    unittest.main()
