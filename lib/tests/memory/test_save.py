import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "plugin"))

from memory import save  # noqa: E402

SID = "sess-1"
T0 = "2026-11-26T06:00:00.000Z"
T1 = "2026-11-26T06:01:41.555Z"
T2 = "2026-11-26T06:05:00.000Z"
T3 = "2026-11-26T06:09:00.000Z"


def asst(ts, blocks, side=False, type_="assistant"):
    return {"type": type_, "timestamp": ts, "isSidechain": side,
            "sessionId": SID, "message": {"content": blocks}}


def bash(cmd):
    return {"type": "tool_use", "name": "Bash", "input": {"command": cmd}}


def tool(name):
    return {"type": "tool_use", "name": name, "input": {}}


def text(t):
    return {"type": "text", "text": t}


PREAMBLE = [{"type": "last-prompt"}, {"type": "mode"},
            {"type": "permission-mode"}]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.main = os.path.join(self.tmp.name, SID + ".jsonl")

    def write(self, path, entries, raw=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
            if raw:
                f.write(raw)

    def sub(self, name="agent-a.jsonl"):
        return os.path.join(self.tmp.name, SID, "subagents", name)


class TaskStart(Base):
    def test_task_start_finds_claim(self):
        self.write(self.main, PREAMBLE + [
            asst(T0, [text("hi")]),
            asst(T1, [bash("cd /x && bd update loom-7kyr.2 --claim 2>&1 | tail -1")]),
            asst(T2, [text("later")]),
        ])
        self.assertEqual(save.task_start(self.main, "loom-7kyr.2"), T1)

    def test_latest_claim_wins(self):
        self.write(self.main, [
            asst(T0, [bash("bd update loom-a --claim")]),
            asst(T2, [bash("bd update loom-a --claim")]),
        ])
        self.assertEqual(save.task_start(self.main, "loom-a"), T2)

    def test_task_start_falls_back_to_session_start(self):
        self.write(self.main, PREAMBLE + [
            asst(T0, [text("hi")]),
            asst(T1, [bash("bd update other --claim")]),
        ])
        self.assertEqual(save.task_start(self.main, "loom-a"), T0)

    def test_claim_is_whole_word(self):
        self.write(self.main, [
            asst(T0, [text("hi")]),
            asst(T1, [bash("bd update loom-7kyr.20 --claim")]),
            asst(T2, [bash("bd update loom-7kyr --claim")]),
        ])
        self.assertEqual(save.task_start(self.main, "loom-7kyr.2"), T0)

    def test_flags_first_form(self):
        self.write(self.main, [
            asst(T0, [text("hi")]),
            asst(T1, [bash("bd update --claim loom-7kyr.2")]),
        ])
        self.assertEqual(save.task_start(self.main, "loom-7kyr.2"), T1)

    def test_quoted_id_and_split_commands(self):
        self.write(self.main, [
            asst(T0, [text("hi")]),
            asst(T1, [bash("echo go\nbd update 'loom-a' --claim; true")]),
        ])
        self.assertEqual(save.task_start(self.main, "loom-a"), T1)

    def test_words_in_different_commands_do_not_claim(self):
        self.write(self.main, [
            asst(T0, [text("hi")]),
            asst(T1, [bash("bd update x && echo loom-a --claim")]),
        ])
        self.assertEqual(save.task_start(self.main, "loom-a"), T0)

    def test_echo_or_grep_of_a_claim_does_not_claim(self):
        for c in ('echo "bd update loom-a --claim"',
                  "grep 'bd update loom-a --claim' notes.md",
                  "FOO=1 echo bd update loom-a --claim"):
            self.write(self.main, [
                asst(T0, [text("hi")]),
                asst(T1, [bash(c)]),
            ])
            self.assertEqual(save.task_start(self.main, "loom-a"), T0, c)

    def test_commit_body_naming_a_claim_does_not_claim(self):
        self.write(self.main, [
            asst(T0, [text("hi")]),
            asst(T1, [bash('git commit -m "Fix it\n\nbd update loom-a --claim"')]),
        ])
        self.assertEqual(save.task_start(self.main, "loom-a"), T0)

    def test_assignment_prefix_still_claims(self):
        self.write(self.main, [
            asst(T0, [text("hi")]),
            asst(T1, [bash("BD_ACTOR=me bd update loom-a --claim")]),
        ])
        self.assertEqual(save.task_start(self.main, "loom-a"), T1)

    def test_claim_in_user_or_other_type_ignored(self):
        self.write(self.main, [
            asst(T0, [text("hi")]),
            asst(T1, [bash("bd update loom-a --claim")], type_="api-request"),
        ])
        self.assertEqual(save.task_start(self.main, "loom-a"), T0)

    def test_bad_lines_and_timestamps_skipped(self):
        self.write(self.main, [
            asst("garbage", [bash("bd update loom-a --claim")]),
            asst(T1, [text("hi")]),
        ], raw="not json\n[1,2]\n")
        self.assertEqual(save.task_start(self.main, "loom-a"), T1)

    def test_missing_file(self):
        self.assertIsNone(save.task_start(self.main, "loom-a"))


class Transcripts(Base):
    def test_lists_main_and_subagents_jsonl_only(self):
        self.write(self.main, [asst(T0, [text("x")])])
        self.write(self.sub("agent-a.jsonl"), [])
        self.write(self.sub("agent-a.meta.json"), [])
        got = save.transcripts(self.main)
        self.assertEqual(got[0], self.main)
        self.assertEqual(got[1:], [self.sub("agent-a.jsonl")])

    def test_no_subagents(self):
        self.assertEqual(save.transcripts(self.main), [self.main])


class Saved(Base):
    W = "mcp__mempalace__mempalace_add_drawer"

    def test_saved_by_main_session(self):
        self.write(self.main, [asst(T2, [tool(self.W)])])
        self.assertTrue(save.saved_since([self.main], T1))

    def test_saved_by_subagent(self):
        self.write(self.main, [asst(T2, [text("done")])])
        self.write(self.sub(), [asst(T2, [tool(self.W)], side=True)])
        self.assertTrue(save.saved_since(save.transcripts(self.main), T1))

    def test_save_before_claim_ignored(self):
        self.write(self.main, [asst(T0, [tool(self.W)])])
        self.assertFalse(save.saved_since([self.main], T1))

    def test_save_at_since_counts(self):
        self.write(self.main, [asst(T1, [tool(self.W)])])
        self.assertTrue(save.saved_since([self.main], T1))

    def test_update_drawer_does_not_count(self):
        self.write(self.main, [asst(
            T2, [tool("mcp__mempalace__mempalace_update_drawer")])])
        self.assertFalse(save.saved_since([self.main], T1))

    def test_other_write_tools_and_bare_names(self):
        for name in ("mempalace_kg_add", "mcp__mempalace__mempalace_kg_supersede",
                     "mempalace_add_drawer"):
            self.write(self.main, [asst(T2, [tool(name)])])
            self.assertTrue(save.saved_since([self.main], T1), name)

    def test_lookalike_suffix_does_not_count(self):
        self.write(self.main, [asst(T2, [tool("xmempalace_add_drawer")])])
        self.assertFalse(save.saved_since([self.main], T1))

    def test_copies_in_other_entry_types_ignored(self):
        self.write(self.main, [asst(T2, [tool(self.W)], type_="api-request")])
        self.assertFalse(save.saved_since([self.main], T1))

    def test_since_none_counts_everything(self):
        self.write(self.main, [asst(T0, [tool(self.W)])])
        self.assertTrue(save.saved_since([self.main], None))

    def test_missing_path_is_false(self):
        self.assertFalse(save.saved_since([self.main], T1))

    def test_timezone_compared_as_datetimes(self):
        self.write(self.main, [asst("2026-11-26T06:05:00+00:00", [tool(self.W)])])
        self.assertTrue(save.saved_since([self.main], "2026-11-26T06:04:59.999Z"))


def tool_id(name, tid):
    return {"type": "tool_use", "id": tid, "name": name, "input": {}}


def result(ts, tid, content="ok", is_error=None):
    b = {"type": "tool_result", "tool_use_id": tid, "content": content}
    if is_error is not None:
        b["is_error"] = is_error
    return {"type": "user", "timestamp": ts, "message": {"content": [b]}}


class SavedResults(Base):
    W = "mcp__mempalace__mempalace_add_drawer"

    def test_failed_save_does_not_count(self):
        self.write(self.main, [asst(T2, [tool_id(self.W, "t1")]),
                               result(T3, "t1", "boom", is_error=True)])
        self.assertFalse(save.saved_since([self.main], T1))

    def test_unsuccessful_reply_body_does_not_count(self):
        body = json.dumps({"success": False, "error": "no such room"})
        self.write(self.main, [asst(T2, [tool_id(self.W, "t1")]),
                               result(T3, "t1", [{"type": "text", "text": body}])])
        self.assertFalse(save.saved_since([self.main], T1))

    def test_successful_save_counts(self):
        body = json.dumps({"success": True, "drawer_id": "d1"})
        self.write(self.main, [asst(T2, [tool_id(self.W, "t1")]),
                               result(T3, "t1", [{"type": "text", "text": body}],
                                      is_error=False)])
        self.assertTrue(save.saved_since([self.main], T1))

    def test_null_error_with_success_true_counts(self):
        body = json.dumps({"success": True, "error": None})
        self.write(self.main, [asst(T2, [tool_id(self.W, "t1")]),
                               result(T3, "t1", [{"type": "text", "text": body}])])
        self.assertTrue(save.saved_since([self.main], T1))

    def test_truthy_error_without_success_does_not_count(self):
        body = json.dumps({"error": "nope"})
        self.write(self.main, [asst(T2, [tool_id(self.W, "t1")]),
                               result(T3, "t1", [{"type": "text", "text": body}])])
        self.assertFalse(save.saved_since([self.main], T1))

    def test_save_without_a_result_yet_counts(self):
        self.write(self.main, [asst(T2, [tool_id(self.W, "t1")])])
        self.assertTrue(save.saved_since([self.main], T1))

    def test_failed_then_retried_save_counts(self):
        self.write(self.main, [asst(T2, [tool_id(self.W, "t1")]),
                               result(T2, "t1", "boom", is_error=True),
                               asst(T3, [tool_id(self.W, "t2")]),
                               result(T3, "t2", "ok", is_error=False)])
        self.assertTrue(save.saved_since([self.main], T1))

    def test_failed_save_in_a_subagent_does_not_count(self):
        self.write(self.main, [asst(T2, [text("done")])])
        self.write(self.sub(), [asst(T2, [tool_id(self.W, "t1")], side=True),
                                result(T3, "t1", "boom", is_error=True)])
        self.assertFalse(save.saved_since(save.transcripts(self.main), T1))


class Deadline(Base):
    def test_past_deadline_raises(self):
        self.write(self.main, [asst(T2, [text("hi")])])
        late = time.monotonic() - 1
        for call in (lambda: save.task_start(self.main, "loom-a", deadline=late),
                     lambda: save.saved_since([self.main], T1, deadline=late),
                     lambda: save.declined_since(self.main, T1, deadline=late)):
            with self.assertRaises(save.Expired):
                call()

    def test_future_deadline_changes_nothing(self):
        self.write(self.main, [asst(T2, [tool("mempalace_add_drawer")])])
        soon = time.monotonic() + 60
        self.assertTrue(save.saved_since([self.main], T1, deadline=soon))

    def test_unparsable_since_counts_everything(self):
        # task_start only returns a parsable stamp, so this can't happen live.
        # The check fails open, and this pins it.
        self.write(self.main, [asst(T0, [tool("mempalace_add_drawer")])])
        self.assertTrue(save.saved_since([self.main], "not a time"))


class IsDecline(unittest.TestCase):
    def test_word_boundary(self):
        self.assertTrue(save.is_decline("Memory: nothing to save"))
        self.assertTrue(save.is_decline("Memory: nothing to save, typo"))
        self.assertTrue(save.is_decline("Memory: nothing to save."))
        self.assertFalse(save.is_decline("Memory: nothing to saved"))
        self.assertFalse(save.is_decline("Memory: nothing to save2"))

    def test_leading_whitespace_is_allowed(self):
        self.assertTrue(save.is_decline("  Memory: nothing to save, x"))


class Declined(Base):
    LINE = "Memory: nothing to save, it was a typo fix."

    def test_declined_line(self):
        self.write(self.main, [asst(T2, [text("Done.\n" + self.LINE)])])
        self.assertTrue(save.declined_since(self.main, T1))

    def test_user_entry_does_not_count(self):
        e = asst(T2, [text(self.LINE)], type_="user")
        self.write(self.main, [e])
        self.assertFalse(save.declined_since(self.main, T1))

    def test_user_string_content_does_not_count(self):
        self.write(self.main, [{"type": "user", "timestamp": T2,
                                "message": {"content": self.LINE}}])
        self.assertFalse(save.declined_since(self.main, T1))

    def test_mid_line_does_not_count(self):
        self.write(self.main, [asst(
            T2, [text("I said " + self.LINE)])])
        self.assertFalse(save.declined_since(self.main, T1))

    def test_sidechain_does_not_count(self):
        self.write(self.main, [asst(T2, [text(self.LINE)], side=True)])
        self.assertFalse(save.declined_since(self.main, T1))

    def test_tool_use_block_does_not_count(self):
        self.write(self.main, [asst(T2, [bash("echo '" + self.LINE + "'")])])
        self.assertFalse(save.declined_since(self.main, T1))

    def test_before_since_ignored(self):
        self.write(self.main, [asst(T0, [text(self.LINE)])])
        self.assertFalse(save.declined_since(self.main, T1))

    def test_missing_file(self):
        self.assertFalse(save.declined_since(self.main, T1))

    def test_indented_line_does_not_count(self):
        for pre in ("    ", "\t"):
            self.write(self.main, [asst(T2, [text("Code:\n" + pre + self.LINE)])])
            self.assertFalse(save.declined_since(self.main, T1), repr(pre))

    def test_up_to_three_spaces_still_count(self):
        self.write(self.main, [asst(T2, [text("   " + self.LINE)])])
        self.assertTrue(save.declined_since(self.main, T1))

    def test_fenced_line_does_not_count(self):
        for fence in ("```", "~~~", "```text"):
            t = f"Example:\n{fence}\n{self.LINE}\n{fence[:3]}\nDone."
            self.write(self.main, [asst(T2, [text(t)])])
            self.assertFalse(save.declined_since(self.main, T1), fence)

    def test_line_after_a_closed_fence_counts(self):
        t = f"```\ncode\n```\n{self.LINE}"
        self.write(self.main, [asst(T2, [text(t)])])
        self.assertTrue(save.declined_since(self.main, T1))

    def test_no_word_boundary_does_not_count(self):
        self.write(self.main, [asst(T2, [text("Memory: nothing to saved")])])
        self.assertFalse(save.declined_since(self.main, T1))


class DeclineTimes(Base):
    def test_decline_times_from_transcript(self):
        self.write(self.main, PREAMBLE + [
            asst(T0, [text("hi")]),
            asst(T1, [text("Memory: nothing to save, x")]),
            asst(T2, [text("```\nMemory: nothing to save, y\n```")]),
            asst(T3, [text("Memory: nothing to save, z")], side=True),
            asst(T3, [text("a"), text("Memory: nothing to save, w"),
                      text("Memory: nothing to save, v")]),
        ])
        self.assertEqual([T1, T3], save.decline_times(self.main))

    def test_decline_times_unreadable_is_empty(self):
        self.assertEqual([], save.decline_times(self.main))

    def test_decline_times_honors_deadline(self):
        self.write(self.main, [asst(T0, [text("hi")])])
        with self.assertRaises(save.Expired):
            save.decline_times(self.main, deadline=time.monotonic() - 1)


if __name__ == "__main__":
    unittest.main()
