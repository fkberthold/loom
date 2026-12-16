import ast
import importlib.util
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "plugin", "intent"))

import delta  # noqa: E402
import candidates  # noqa: E402


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rulefacts = load("plugin/intent/rulefacts.py", "test_rulefacts_mod")

SPEC = """# Design

## Requirements delta

- demo-REQ-47@1 (ears, agreed): thing.
- demo-REQ-48@1 other.

## Notes
"""
REL = "docs/superpowers/specs/2026-12-03-x-design.md"


def rec(*items):
    return ("project: demo\nbudget: 40\nglossary: []\nrequirements:\n"
            + "".join("  - id: %s\n    status: %s\n" % i for i in items))


def skill_payload(skill="superpowers:writing-plans"):
    return {"hook_event_name": "PreToolUse", "tool_name": "Skill",
            "tool_input": {"skill": skill}}


def ask(counts):
    qs = [{"question": "q", "options": [{"label": str(i)} for i in range(n)]} for n in counts]
    return {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion",
            "tool_input": {"questions": qs}}


def start(sid):
    return {"hook_event_name": "SessionStart", "session_id": sid}


class Base(unittest.TestCase):
    def repo(self, rec_text=None, spec=SPEC):
        d = tempfile.mkdtemp()
        if rec_text is not None:
            os.makedirs(os.path.join(d, ".claude"))
            with open(os.path.join(d, ".claude", "requirements.yaml"), "w") as f:
                f.write(rec_text)
        sd = os.path.join(d, "docs", "superpowers", "specs")
        os.makedirs(sd)
        with open(os.path.join(sd, "2026-12-03-x-design.md"), "w") as f:
            f.write(spec)
        return d


class Helpers(unittest.TestCase):
    def test_summary_caps_at_ten(self):
        self.assertEqual(delta.summary(["a%d" % i for i in range(12)]),
                         ", ".join("a%d" % i for i in range(10)) + " and 2 more")

    def test_summary_under_cap(self):
        self.assertEqual(delta.summary(["a", "b"]), "a, b")
        self.assertEqual(delta.MAX_IDS, 10)

    def test_error_line(self):
        self.assertEqual(delta.error_line(Exception("one\ntwo")), "one")
        self.assertEqual(delta.error_line(Exception("")), "unknown error")
        self.assertEqual(len(delta.error_line(Exception("x" * 400))), 150)

    def test_section_is_public(self):
        self.assertIn("demo-REQ-47@1", delta.section(SPEC))

    def test_names_shown(self):
        self.assertEqual(candidates.names_shown(["demo-REQ-2"], ["FOO"]),
                         "demo-REQ-2 and the term FOO")
        self.assertEqual(candidates.names_shown([], []), "")
        self.assertEqual(candidates.names_shown(["a%d" % i for i in range(12)], []),
                         ", ".join("a%d" % i for i in range(10)) + " and 2 more")

    def test_message_unchanged(self):
        self.assertEqual(
            candidates.message(["demo-REQ-2"], ["FOO"], session_id="s1"),
            "Anchors captured in this session name it in `where` as `session s1`.\n"
            "Requirement candidates wait for the owner's yes/no: demo-REQ-2 and the term FOO. "
            "Bring them to the owner at the end of the current task, with each one's exact text.")


class Delta(Base):
    def test_delta_unanswered_matches_check_15_text(self):
        root = self.repo(rec(("demo-REQ-1", "active")))
        self.assertEqual(rulefacts.delta_unanswered(skill_payload(), root, "adopted", {}),
                         [(REL, "demo-REQ-47, demo-REQ-48")])

    def test_delta_unanswered_quiet_for_other_skill(self):
        root = self.repo(rec(("demo-REQ-1", "active")))
        self.assertEqual(rulefacts.delta_unanswered(skill_payload("x:y"), root, None, {}), [])

    def test_other_payloads_never_load_the_record(self):
        root = self.repo(rec(("demo-REQ-1", "active")))
        with mock.patch.object(rulefacts.record, "load_path") as lp:
            rulefacts.delta_unanswered(skill_payload("x:y"), root, None, {})
            rulefacts.record_unreadable(skill_payload("x:y"), root, None, {})
            rulefacts.options_over_cap(skill_payload("x:y"), root, None, {})
            rulefacts.capture_session(skill_payload("x:y"), root, "adopted", {})
            rulefacts.capture_session(start("s1"), root, "guest", {})
            rulefacts.candidates_waiting(start("s1"), root, "guest", {})
        lp.assert_not_called()

    def test_delta_unanswered_quiet_without_record(self):
        root = self.repo()
        self.assertEqual(rulefacts.delta_unanswered(skill_payload(), root, None, {}), [])
        self.assertEqual(rulefacts.delta_unanswered(skill_payload(), "", None, {}), [])

    def test_delta_unanswered_quiet_when_answered(self):
        root = self.repo(rec(("demo-REQ-47", "active"), ("demo-REQ-48", "retired")))
        self.assertEqual(rulefacts.delta_unanswered(skill_payload(), root, None, {}), [])

    def test_delta_unanswered_quiet_without_spec(self):
        root = self.repo(rec(("demo-REQ-1", "active")), spec="# none\n")
        self.assertEqual(rulefacts.delta_unanswered(skill_payload(), root, None, {}), [])

    def test_record_unreadable_gives_the_check_line(self):
        root = self.repo("project: demo\nrequirements: [unclosed\n")
        got = rulefacts.record_unreadable(skill_payload(), root, None, {})
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0][:23], "can't read the record: ")
        self.assertEqual(rulefacts.delta_unanswered(skill_payload(), root, None, {}), [])

    def test_record_unreadable_quiet_when_fine(self):
        root = self.repo(rec(("demo-REQ-1", "active")))
        self.assertEqual(rulefacts.record_unreadable(skill_payload(), root, None, {}), [])

    def test_record_loaded_once_per_memo(self):
        root = self.repo(rec(("demo-REQ-1", "active")))
        memo = {}
        with mock.patch.object(rulefacts.record, "load_path",
                               return_value={"project": "demo"}) as lp:
            rulefacts.delta_unanswered(skill_payload(), root, None, memo)
            rulefacts.record_unreadable(skill_payload(), root, None, memo)
        self.assertEqual(lp.call_count, 1)

    def test_load_record_states(self):
        self.assertEqual(rulefacts.load_record("", {}), ("absent", None))
        self.assertEqual(rulefacts.load_record(self.repo(), {}), ("absent", None))
        root = self.repo(rec(("demo-REQ-1", "active")))
        kind, r = rulefacts.load_record(root, {})
        self.assertEqual((kind, r["project"]), ("ok", "demo"))
        root = self.repo("- a\n- b\n")
        self.assertEqual(rulefacts.load_record(root, {}), ("absent", None))


class Ask(unittest.TestCase):
    def test_options_over_cap(self):
        self.assertEqual(rulefacts.options_over_cap(ask([3, 2]), "", None, {}), [("3", "2")])

    def test_two_questions_of_two_pass(self):
        self.assertEqual(rulefacts.options_over_cap(ask([2, 2]), "", None, {}), [])

    def test_other_tool_passes(self):
        self.assertEqual(rulefacts.options_over_cap(skill_payload(), "", None, {}), [])

    def test_ask_cap_equals_check_16_cap(self):
        path = os.path.join(ROOT, "plugin", "checks", "16-askuserquestion-option-cap.py")
        with open(path) as f:
            tree = ast.parse(f.read())
        cap = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
               and n.targets[0].id == "CAP"]
        self.assertEqual(cap, [rulefacts.ASK_CAP])

    def test_writing_plans_name(self):
        self.assertEqual(rulefacts.WRITING_PLANS, "superpowers:writing-plans")


class Capture(Base):
    def root(self):
        return self.repo(rec(("demo-REQ-2", "proposed")))

    def test_capture_session(self):
        self.assertEqual(rulefacts.capture_session(start("s1"), self.root(), "adopted", {}),
                         [("s1",)])

    def test_capture_session_needs_adopted(self):
        self.assertEqual(rulefacts.capture_session(start("s1"), self.root(), "guest", {}), [])

    def test_capture_session_needs_id_and_event(self):
        r = self.root()
        self.assertEqual(rulefacts.capture_session(start(""), r, "adopted", {}), [])
        self.assertEqual(rulefacts.capture_session(skill_payload(), r, "adopted", {}), [])
        self.assertEqual(rulefacts.capture_session(start("s1"), "", "adopted", {}), [])

    def test_capture_session_quiet_for_bad_record(self):
        r = self.repo("project: demo\nrequirements: [unclosed\n")
        self.assertEqual(rulefacts.capture_session(start("s1"), r, "adopted", {}), [])

    def test_candidates_waiting_with_term(self):
        text = ("project: demo\nbudget: 40\nglossary:\n  - term: FOO\n    status: proposed\n"
                "requirements:\n  - id: demo-REQ-2\n    status: proposed\n")
        r = self.repo(text)
        self.assertEqual(rulefacts.candidates_waiting(start("s1"), r, "adopted", {}),
                         [("demo-REQ-2 and the term FOO",)])

    def test_candidates_waiting_needs_no_session_id(self):
        self.assertEqual(rulefacts.candidates_waiting(start(""), self.root(), "adopted", {}),
                         [("demo-REQ-2",)])

    def test_candidates_waiting_none(self):
        r = self.repo(rec(("demo-REQ-2", "active")))
        self.assertEqual(rulefacts.candidates_waiting(start("s1"), r, "adopted", {}), [])


if __name__ == "__main__":
    unittest.main()
