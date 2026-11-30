import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
CHECK = os.path.join(ROOT, "plugin", "checks", "05-loom-state-guard.py")
KEY = "repo-key"


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.cwd = os.path.join(self.tmp, "repo")
        os.makedirs(self.cwd)
        self.log = os.path.join(self.home, ".loom", "logs", KEY, "hooks.jsonl")

    def run_check(self, payload, raw=None):
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", ""),
               "LOOM_REPO_KEY": KEY, "LOOM_STATE": "adopted",
               "LOOM_REPO_ROOT": self.cwd, "LOOM_TRANSCRIPT": ""}
        data = raw if raw is not None else json.dumps(payload).encode()
        return subprocess.run([CHECK], input=data, capture_output=True, env=env)

    def tool(self, name, **inp):
        return self.run_check({"cwd": self.cwd, "session_id": "s1",
                               "tool_name": name, "tool_input": inp})

    def bash(self, cmd):
        return self.tool("Bash", command=cmd)

    def records(self):
        try:
            with open(self.log) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def test_edit_transcript_denied(self):
        r = self.tool("Edit", file_path=self.home + "/.claude/projects/p/s.jsonl")
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"Loom's own state files are off limits to tools.", r.stderr)

    def test_write_state_denied(self):
        r = self.tool("Write", file_path=self.home + "/.loom/state/k/exceptions.jsonl")
        self.assertEqual(r.returncode, 2)

    def test_edit_workflow_json_denied(self):
        r = self.tool("MultiEdit", file_path=self.cwd + "/.claude/workflow.json")
        self.assertEqual(r.returncode, 2)

    def test_bash_append_transcript_denied(self):
        r = self.bash("echo x >> ~/.claude/projects/p/s.jsonl")
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"This command would write", r.stderr)

    def test_bash_sed_i_exceptions_denied(self):
        r = self.bash("sed -i '/used/d' ~/.loom/state/k/exceptions.jsonl")
        self.assertEqual(r.returncode, 2)

    def test_bash_loom_off_denied(self):
        for cmd in ("loom off --remove-tracked", "cd x && plugin/bin/loom off"):
            r = self.bash(cmd)
            self.assertEqual(r.returncode, 2, cmd)
            self.assertIn(b"Ask them to run ! loom off.", r.stderr)

    def test_bash_read_transcript_noted(self):
        r = self.bash("python3 -I scan.py ~/.claude/projects/p/s.jsonl")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"")
        recs = self.records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["kind"], "note")
        self.assertEqual(recs[0]["check"], "loom-state-guard")
        self.assertEqual(recs[0]["note"], "names-protected")

    def test_bash_cp_from_transcript_noted(self):
        r = self.bash("cp ~/.claude/projects/p/s.jsonl /tmp/x")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(self.records()), 1)

    def test_bash_cp_to_state_denied(self):
        self.assertEqual(self.bash("cp /tmp/x $HOME/.loom/state/k/e.jsonl").returncode, 2)

    def test_edit_project_memory_md_allowed(self):
        r = self.tool("Edit", file_path=self.home + "/.claude/projects/p/memory/MEMORY.md")
        self.assertEqual(r.returncode, 0)

    def test_bash_loom_exception_allowed(self):
        r = self.bash("loom exception intent-apply-gate --last-deny")
        self.assertEqual(r.returncode, 0)

    def test_unrelated_calls_silent(self):
        for r in (self.bash("ls"), self.tool("Edit", file_path="src/a.py")):
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, b"")
        self.assertEqual(self.records(), [])

    def link_dir(self, name):
        """Make ~/<name> a symlink to a directory outside HOME."""
        real = os.path.join(self.tmp, "dotfiles", name)
        os.makedirs(real)
        os.symlink(real, os.path.join(self.home, name))

    def test_symlinked_claude_dir_still_protected(self):
        self.link_dir(".claude")
        path = self.home + "/.claude/projects/p/s.jsonl"
        self.assertEqual(self.tool("Edit", file_path=path).returncode, 2)
        self.assertEqual(self.bash("echo x >> ~/.claude/projects/p/s.jsonl").returncode, 2)
        r = self.tool("Edit", file_path=self.home + "/.claude/projects/p/memory/MEMORY.md")
        self.assertEqual(r.returncode, 0)

    def test_symlinked_loom_dir_still_protected(self):
        self.link_dir(".loom")
        path = self.home + "/.loom/state/k/exceptions.jsonl"
        self.assertEqual(self.tool("Write", file_path=path).returncode, 2)
        self.assertEqual(self.bash("echo x >> ~/.loom/state/k/exceptions.jsonl").returncode, 2)

    def test_malformed_payloads_never_crash(self):
        cases = [
            {"tool_name": "Bash"},
            {"tool_name": "Bash", "tool_input": {"command": ["rm", "x"]}},
            {"tool_name": "Edit", "tool_input": {"file_path": None}},
            {"tool_name": "Bash", "tool_input": {"command": "echo \x00 ~/.loom/state/x"}},
            {"tool_name": "Bash", "tool_input": {"command": "a" * 1000000}},
            {"tool_name": "Bash", "tool_input": {"command": "a/ " * 250000}},
            {"tool_name": "Bash", "tool_input": "oops"},
            {"tool_name": None, "tool_input": None, "cwd": 5},
            [1, 2],
        ]
        for c in cases:
            r = self.run_check(c)
            self.assertIn(r.returncode, (0, 2), str(c)[:80])
        for raw in (b"", b"not json", b"\xff\xfe"):
            r = self.run_check(None, raw=raw)
            self.assertIn(r.returncode, (0, 2), raw)


if __name__ == "__main__":
    unittest.main()
