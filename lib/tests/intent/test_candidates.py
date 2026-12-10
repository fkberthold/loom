import json
import os
import subprocess
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, os.path.join(ROOT, "plugin", "intent"))
CHECK = os.path.join(ROOT, "plugin", "checks", "20-intent-candidates.py")

import candidates  # noqa: E402

SESSION = "Anchors captured in this session name it in `where` as `session {}`."
WAIT = ("Requirement candidates wait for the owner's yes/no: {}. Bring them to "
        "the owner at the end of the current task, with each one's exact text.")

RECORD = """project: demo
budget: 40
glossary:
  - term: FOO
    status: proposed
    definition: A thing.
requirements:
  - id: demo-REQ-1
    status: active
  - id: demo-REQ-2
    status: proposed
  - id: demo-REQ-3
    status: proposed
  - id: demo-REQ-4
    status: retired
"""

ONE = """project: demo
budget: 40
glossary: []
requirements:
  - id: demo-REQ-2
    status: proposed
"""

NONE = """project: demo
budget: 40
glossary: []
requirements:
  - id: demo-REQ-1
    status: active
"""


INT_ID = """project: demo
budget: 40
glossary:
  - term: 47
    status: proposed
  - term: FOO
    status: proposed
requirements:
  - id: 47
    status: proposed
  - id: demo-REQ-2
    status: proposed
"""


def run_check(text, session="abc", path=None, state="adopted"):
    with tempfile.TemporaryDirectory() as d:
        if text is not None:
            os.makedirs(os.path.join(d, ".claude"))
            with open(os.path.join(d, ".claude", "requirements.yaml"), "w") as f:
                f.write(text)
        env = dict(os.environ, LOOM_REPO_ROOT=d)
        env.pop("LOOM_STATE", None)
        if state is not None:
            env["LOOM_STATE"] = state
        if path is not None:
            env["PATH"] = path
        payload = json.dumps({"session_id": session} if session else {})
        return subprocess.run([sys.executable, "-I", CHECK], input=payload,
                              capture_output=True, text=True, env=env)


class Waiting(unittest.TestCase):
    def test_waiting_lists_proposed_only(self):
        rec = {
            "glossary": [{"term": "FOO", "status": "proposed"},
                         {"term": "BAR", "status": "active"}],
            "requirements": [
                {"id": "a-REQ-1", "status": "active"},
                {"id": "a-REQ-2", "status": "proposed"},
                {"id": "a-REQ-3", "status": "proposed"},
                {"id": "a-REQ-4", "status": "retired"}],
        }
        self.assertEqual(candidates.waiting(rec), (["a-REQ-2", "a-REQ-3"], ["FOO"]))

    def test_waiting_skips_non_string_names(self):
        rec = {
            "glossary": [{"term": 47, "status": "proposed"},
                         {"term": "FOO", "status": "proposed"}],
            "requirements": [{"id": 47, "status": "proposed"},
                             {"id": "a-REQ-2", "status": "proposed"}],
        }
        ids, terms = candidates.waiting(rec)
        self.assertEqual((ids, terms), (["a-REQ-2"], ["FOO"]))
        self.assertEqual(candidates.message(ids, terms, session_id="abc"),
                         SESSION.format("abc") + "\n" + WAIT.format("a-REQ-2 and the term FOO"))


class Message(unittest.TestCase):
    def test_message_empty_when_none(self):
        self.assertEqual(candidates.message([], []), "")

    def test_message_session_line(self):
        self.assertEqual(candidates.message([], [], session_id="abc"), SESSION.format("abc"))

    def test_message_names_items_and_terms(self):
        self.assertEqual(candidates.message(["loom-REQ-47"], ["FOO"]),
                         WAIT.format("loom-REQ-47 and the term FOO"))

    def test_message_session_then_candidates(self):
        self.assertEqual(candidates.message(["x-REQ-1"], [], session_id="s1"),
                         SESSION.format("s1") + "\n" + WAIT.format("x-REQ-1"))

    def test_message_caps_long_lists(self):
        ids = [f"x-REQ-{i}" for i in range(1, 13)]
        out = candidates.message(ids, [], cap=10)
        names = ", ".join(ids[:10]) + " and 2 more"
        self.assertEqual(out, WAIT.format(names))

    def test_message_joins_three_uncapped(self):
        self.assertEqual(candidates.message(["a", "b", "c"], []), WAIT.format("a, b and c"))


class Check(unittest.TestCase):
    def test_check_silent_without_record(self):
        p = run_check(None)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_check_silent_on_bad_yaml(self):
        p = run_check("a: [unclosed\n  - : :\n")
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
        with tempfile.TemporaryDirectory() as empty:
            p = run_check(RECORD, path=empty)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_check_without_session_id(self):
        # loom-6518.7. No session id means no session line, only the list.
        for session in (None, ""):
            p = run_check(ONE, session=session)
            self.assertEqual((p.returncode, p.stdout.rstrip("\n"), p.stderr),
                             (0, WAIT.format("demo-REQ-2"), ""), session)
        p = run_check(NONE, session=None)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_check_silent_when_its_modules_are_missing(self):
        # loom-6518.7. The imports sit inside the fail-open guard too.
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "checks"))
            lone = os.path.join(d, "checks", os.path.basename(CHECK))
            shutil.copy(CHECK, lone)
            env = dict(os.environ, LOOM_REPO_ROOT=d, LOOM_STATE="adopted")
            p = subprocess.run([sys.executable, "-I", lone], input="{}",
                               capture_output=True, text=True, env=env)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_check_prints_message(self):
        p = run_check(ONE)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.rstrip("\n"),
                         SESSION.format("abc") + "\n" + WAIT.format("demo-REQ-2"))

    def test_check_prints_session_line_alone(self):
        p = run_check(NONE)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.rstrip("\n"), SESSION.format("abc"))

    def test_check_skips_non_string_id(self):
        p = run_check(INT_ID)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.rstrip("\n"),
                         SESSION.format("abc") + "\n"
                         + WAIT.format("demo-REQ-2 and the term FOO"))

    def test_check_silent_unless_adopted(self):
        # Guest repos never capture, and neither does a repo Loom doesn't run in.
        for state in ("guest", "off", "", None):
            p = run_check(ONE, state=state)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""), state)


if __name__ == "__main__":
    unittest.main()
