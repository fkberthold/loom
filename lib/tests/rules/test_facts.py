"""Unit tests for plugin/rulesys/facts.py (loom-myg3)."""
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin"))

from rulesys import facts  # noqa: E402

SID = "sess-1"
LOGGER = os.path.join(REPO, "plugin", "checks", "01-event-log.py")
SAVE = "mcp__mempalace__mempalace_add_drawer"


def load_logger():
    spec = importlib.util.spec_from_file_location("test_event_log", LOGGER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pat(fact, *args):
    return {"fact": fact, "args": list(args)}


def stamp(n, micro=0):
    return "2026-12-16T10:00:%02d.%06dZ" % (n, micro)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.root, ".git"))
        self.logdir = os.path.join(self.tmp.name, "events")
        old = os.environ.get("LOOM_EVENT_LOG_DIR")
        os.environ["LOOM_EVENT_LOG_DIR"] = self.logdir
        self.addCleanup(lambda: os.environ.pop("LOOM_EVENT_LOG_DIR", None)
                        if old is None else os.environ.update(
                            LOOM_EVENT_LOG_DIR=old))
        self.logger = load_logger()
        self.base = facts.event_log_base(self.root)
        self.n = 0

    def log(self, event, tool=None, tool_input=None, tuid=None, sid=SID,
            agent=None, time=None, **extra):
        """Append one event through check 01's own append()."""
        self.n += 1
        payload = {"hook_event_name": event, "session_id": sid,
                   "cwd": self.root, "tool_name": tool,
                   "tool_input": tool_input or {}, "tool_use_id": tuid}
        if agent:
            payload["agent_id"] = agent
        payload.update(extra)
        rec = self.logger.record(payload, time or stamp(self.n))
        self.logger.append(rec, self.base)

    def bash(self, command, tuid, **kw):
        self.log("PreToolUse", "Bash", {"command": command}, tuid, **kw)

    def fb(self, payload=None, transcript=None, session=SID):
        payload = payload or {"hook_event_name": "PreToolUse",
                              "session_id": session, "tool_use_id": "cur"}
        return facts.FactBase(facts.read_events(self.base, session), payload,
                              self.root, transcript)

    def occ(self, fb, pattern, b=None):
        return [(t, s, bind) for t, s, bind in fb.occurrences(pattern, b or {})]


class BashFacts(unittest.TestCase):
    def test_claim_behind_cd_prefix(self):
        self.assertIn(("claimed", ("loom-1",)), facts.bash_facts(
            "cd /x/.worktrees/w && bd update loom-1 --claim"))

    def test_claim_in_subshell(self):
        self.assertIn(("claimed", ("loom-1",)),
                      facts.bash_facts("(bd update loom-1 --claim)"))

    def test_claim_after_var_prefix(self):
        self.assertIn(("claimed", ("loom-1",)),
                      facts.bash_facts("BD_X=1 bd update loom-1 --claim"))

    def test_update_without_claim_is_not_a_claim(self):
        self.assertEqual([], facts.bash_facts("bd update loom-1 --status open"))

    def test_status_value_is_not_an_id(self):
        f = facts.bash_facts('bd update loom-1 --title "a-b" --claim')
        self.assertEqual([("claimed", ("loom-1",))], f)

    def test_close_states_closed(self):
        f = facts.bash_facts("bd close loom-1 loom-2 --reason done")
        self.assertIn(("closed", ("loom-1",)), f)
        self.assertIn(("closed", ("loom-2",)), f)
        self.assertNotIn(("declined_close", ("loom-1",)), f)

    def test_decline_reason_declines(self):
        f = facts.bash_facts('bd close a-1 --reason "Memory: nothing to save, x"')
        self.assertIn(("declined_close", ("a-1",)), f)

    def test_short_and_equals_reason_forms(self):
        d = "Memory: nothing to save, x"
        self.assertIn(("declined_close", ("a-1",)),
                      facts.bash_facts('bd close a-1 -r "%s"' % d))
        self.assertIn(("declined_close", ("a-1",)),
                      facts.bash_facts('bd close a-1 --reason="%s"' % d))

    def test_mixed_reasons_decline_neither(self):
        f = facts.bash_facts('bd close a-1 b-2 --reason "Memory: nothing to '
                             'save, x" --reason "done"')
        self.assertNotIn(("declined_close", ("a-1",)), f)
        self.assertNotIn(("declined_close", ("b-2",)), f)
        self.assertIn(("closed", ("a-1",)), f)

    def test_quoted_text_is_not_a_command(self):
        self.assertEqual([], facts.bash_facts('echo "bd close a-1"'))


class Log(Base):
    def test_event_log_base_path(self):
        key = hashlib.sha1(os.path.realpath(
            os.path.join(self.root, ".git")).encode()).hexdigest()[:16]
        self.assertEqual(os.path.join(self.logdir, key), self.base)

    def test_event_log_base_outside_repo(self):
        self.assertIsNone(facts.event_log_base(self.tmp.name))

    def test_other_sessions_ignored(self):
        self.bash("bd update loom-1 --claim", "t1", sid="other")
        self.bash("bd update loom-2 --claim", "t2")
        fb = self.fb()
        got = [b["B"] for _t, _s, b in fb.occurrences(pat("claimed", "B"), {})]
        self.assertEqual(["loom-2"], got)

    def test_reads_rotated_file_then_current_in_seq_order(self):
        self.bash("bd update loom-1 --claim", "t1")
        os.replace(self.base + ".jsonl", self.base + ".jsonl.1")
        self.bash("bd update loom-2 --claim", "t2")
        evs = facts.read_events(self.base, SID)
        self.assertEqual([1, 2], [e["seq"] for e in evs])

    def test_unparsable_line_skipped(self):
        self.bash("bd update loom-1 --claim", "t1")
        with open(self.base + ".jsonl", "a") as f:
            f.write('{"session_id":"%s" broken\n' % SID)
        self.bash("bd update loom-2 --claim", "t2")
        self.assertEqual(2, len(facts.read_events(self.base, SID)))

    def test_substring_match_does_not_leak_a_longer_id(self):
        self.bash("bd update loom-1 --claim", "t1", sid="sess-12")
        self.assertEqual([], facts.read_events(self.base, SID))

    def test_missing_log_is_empty(self):
        self.assertEqual([], facts.read_events(self.base, SID))

    def test_reread_sees_a_late_line(self):
        self.assertEqual([], facts.read_events(self.base, SID))
        self.bash("bd update loom-1 --claim", "t1")
        self.assertEqual(1, len(facts.reread(self.base, SID, delay=0)))


class Facts(Base):
    def test_non_bd_bash_is_not_tokenized(self):
        # Every logged Bash command used to be shell-parsed on each close.
        from unittest import mock
        for i in range(50):
            self.bash("git status && ls -la /tmp", "t%d" % i)
        self.bash("bd close loom-1", "tb")
        with mock.patch.object(facts, "bash_facts",
                               wraps=facts.bash_facts) as spy:
            found = self.occ(self.fb(), pat("closed", "B"))
        self.assertEqual(1, len(found))
        self.assertEqual(1, spy.call_count)

    def test_large_session_past_facts_stay_fast(self):
        import time as _t
        lines = []
        for i in range(6000):
            rec = self.logger.record(
                {"hook_event_name": "PreToolUse", "session_id": SID,
                 "cwd": self.root, "tool_name": "Bash",
                 "tool_input": {"command": "cd /x && grep -rn 'a b' . | head -5"},
                 "tool_use_id": "u%d" % i}, stamp(i % 60, i))
            self.logger.append(rec, self.base)
        fb = self.fb()
        t0 = _t.monotonic()
        self.occ(fb, pat("closed", "B"))
        self.assertLess(_t.monotonic() - t0, 0.5)

    def test_worker_claim_is_not_a_claim(self):
        self.bash("bd update loom-1 --claim", "t1", agent="agent-9")
        self.assertEqual([], self.occ(self.fb(), pat("claimed", "B")))

    def test_worker_close_still_closes(self):
        self.bash("bd close loom-1", "t1", agent="agent-9")
        self.assertEqual(1, len(self.occ(self.fb(), pat("closed", "B"))))

    def test_failed_save_does_not_count(self):
        self.log("PreToolUse", SAVE, {}, "s1")
        self.log("PostToolUse", SAVE, {}, "s1",
                 tool_response={"success": False})
        self.assertEqual([], self.occ(self.fb(), pat("saved_memory")))

    def test_failure_event_save_does_not_count(self):
        self.log("PreToolUse", SAVE, {}, "s1")
        self.log("PostToolUseFailure", SAVE, {}, "s1")
        self.assertEqual([], self.occ(self.fb(), pat("saved_memory")))

    def test_good_save_counts(self):
        self.log("PreToolUse", SAVE, {}, "s1")
        self.log("PostToolUse", SAVE, {}, "s1", tool_response={"ok": 1})
        self.assertEqual(1, len(self.occ(self.fb(), pat("saved_memory"))))

    def test_pending_save_counts(self):
        self.log("PreToolUse", SAVE, {}, "s1")
        self.assertEqual(1, len(self.occ(self.fb(), pat("saved_memory"))))

    def test_worker_save_counts(self):
        self.log("PreToolUse", "mcp__mempalace__mempalace_kg_add", {}, "s1",
                 agent="agent-9")
        self.assertEqual(1, len(self.occ(self.fb(), pat("saved_memory"))))

    def test_other_mcp_tool_is_not_a_save(self):
        self.log("PreToolUse", "mcp__mempalace__mempalace_search", {}, "s1")
        self.log("PreToolUse", "xmempalace_add_drawer", {}, "s2")
        self.assertEqual([], self.occ(self.fb(), pat("saved_memory")))

    def test_skill_called(self):
        self.log("PreToolUse", "Skill", {"skill": "loom:recall"}, "k1")
        got = self.occ(self.fb(), pat("skill_called", "S"))
        self.assertEqual("loom:recall", got[0][2]["S"])

    def test_edited_is_relative_to_root(self):
        self.log("PreToolUse", "Edit",
                 {"file_path": self.root + "/plugin/x.py"}, "e1")
        self.log("PreToolUse", "NotebookEdit",
                 {"notebook_path": self.root + "/n.ipynb"}, "e2")
        got = [b["P"] for _t, _s, b in self.occ(self.fb(), pat("edited", "P"))]
        self.assertEqual(["plugin/x.py", "n.ipynb"], got)

    def test_edited_glob(self):
        self.log("PreToolUse", "Write", {"file_path": self.root + "/a/b.md"}, "e1")
        self.log("PreToolUse", "Write", {"file_path": self.root + "/a/b.py"}, "e2")
        got = self.occ(self.fb(), {"fact": "edited", "args": [{"glob": "a/*.md"}]})
        self.assertEqual(1, len(got))

    def test_variable_bound_by_caller_filters(self):
        self.bash("bd update loom-1 --claim", "t1")
        self.bash("bd update loom-2 --claim", "t2")
        got = self.occ(self.fb(), pat("claimed", "B"), {"B": "loom-2"})
        self.assertEqual(1, len(got))
        self.assertEqual("loom-2", got[0][2]["B"])

    def test_wildcard_binds_nothing(self):
        self.bash("bd update loom-1 --claim", "t1")
        got = self.occ(self.fb(), pat("claimed", "_"))
        self.assertEqual([{}], [b for _t, _s, b in got])

    def test_since_uses_latest_claim(self):
        self.bash("bd update loom-1 --claim", "t1")
        self.log("PreToolUse", SAVE, {}, "s1")
        self.bash("bd update loom-1 --claim", "t2")
        fb = self.fb()
        claims = self.occ(fb, pat("claimed", "B"))
        saves = self.occ(fb, pat("saved_memory"))
        self.assertEqual(2, len(claims))
        newest = max(facts.order(t, s) for t, s, _b in claims)
        self.assertFalse(any(facts.order(t, s) > newest for t, s, _b in saves))

    def test_since_falls_back_to_session_start(self):
        self.log("SessionStart", source="startup")
        self.log("PreToolUse", SAVE, {}, "s1")
        fb = self.fb()
        self.assertEqual([], self.occ(fb, pat("claimed", "B")))
        self.assertEqual(stamp(1), fb.start()[0])

    def test_current_call_left_out(self):
        self.bash("bd update loom-1 --claim", "cur")
        self.bash("bd update loom-2 --claim", "old")
        got = [b["B"] for _t, _s, b in self.occ(self.fb(), pat("claimed", "B"))]
        self.assertEqual(["loom-2"], got)

    def test_precompact_does_not_count_itself(self):
        self.log("PreCompact")
        self.log("PreCompact")
        payload = {"hook_event_name": "PreCompact", "session_id": SID}
        fb = self.fb(payload)
        self.assertEqual(1, len(self.occ(fb, pat("compacted"))))

    def test_first_precompact_is_not_a_past_one(self):
        self.log("PreCompact")
        fb = self.fb({"hook_event_name": "PreCompact", "session_id": SID})
        self.assertEqual([], self.occ(fb, pat("compacted")))

    def test_earlier_compaction_counts_for_a_later_tool_call(self):
        self.log("PreCompact")
        self.assertEqual(1, len(self.occ(self.fb(), pat("compacted"))))

    def test_session_started_is_current_event_only(self):
        self.log("SessionStart", source="startup")
        self.assertEqual([], self.occ(self.fb(), pat("session_started")))
        fb = self.fb({"hook_event_name": "SessionStart", "session_id": SID})
        self.assertEqual([{}], fb.now(pat("session_started"), {}))
        self.assertEqual([], self.fb().now(pat("session_started"), {}))

    def test_microsecond_log_time_sorts_against_millisecond_transcript(self):
        a = facts.order("2026-12-16T10:00:01.500000Z", 5)
        b = facts.order("2026-12-16T10:00:01.5Z", 6)
        c = facts.order("2026-12-16T10:00:01.499Z", 9)
        self.assertLess(a, b)
        self.assertLess(c, a)


class Now(Base):
    def payload(self, command, **kw):
        p = {"hook_event_name": "PreToolUse", "session_id": SID,
             "tool_name": "Bash", "tool_input": {"command": command},
             "tool_use_id": "cur"}
        p.update(kw)
        return p

    def test_now_binds_from_the_payload(self):
        fb = self.fb(self.payload("bd close a-1 b-2"))
        got = fb.now(pat("closed", "B"), {})
        self.assertEqual(["a-1", "b-2"], [b["B"] for b in got])

    def test_now_respects_bound_variable(self):
        fb = self.fb(self.payload("bd close a-1 b-2"))
        self.assertEqual([{"B": "b-2"}], fb.now(pat("closed", "B"), {"B": "b-2"}))

    def test_now_worker_claim_is_not_a_claim(self):
        fb = self.fb(self.payload("bd update a-1 --claim", agent_id="w"))
        self.assertEqual([], fb.now(pat("claimed", "B"), {}))

    def test_now_declined_close(self):
        fb = self.fb(self.payload('bd close a-1 --reason "Memory: nothing to '
                                  'save, x"'))
        self.assertEqual([{"B": "a-1"}], fb.now(pat("declined_close", "B"), {}))

    def test_now_edit_and_skill(self):
        p = {"hook_event_name": "PreToolUse", "session_id": SID,
             "tool_name": "Edit", "tool_use_id": "cur",
             "tool_input": {"file_path": self.root + "/x.py"}}
        self.assertEqual([{"P": "x.py"}], self.fb(p).now(pat("edited", "P"), {}))
        p = dict(p, tool_name="Skill", tool_input={"skill": "s"})
        self.assertEqual([{"S": "s"}], self.fb(p).now(pat("skill_called", "S"), {}))

    def test_now_save(self):
        p = {"hook_event_name": "PreToolUse", "session_id": SID,
             "tool_name": SAVE, "tool_use_id": "cur", "tool_input": {}}
        self.assertEqual([{}], self.fb(p).now(pat("saved_memory"), {}))

    def test_now_compacted_on_precompact(self):
        fb = self.fb({"hook_event_name": "PreCompact", "session_id": SID})
        self.assertEqual([{}], fb.now(pat("compacted"), {}))

    def test_now_post_events_state_nothing(self):
        p = self.payload("bd close a-1", hook_event_name="PostToolUse")
        self.assertEqual([], self.fb(p).now(pat("closed", "B"), {}))


class Holds(Base):
    def test_holds_claimed_ends_at_close(self):
        self.bash("bd update loom-1 --claim", "t1")
        self.assertTrue(self.fb().holds(pat("claimed", "B"), {}))
        self.bash("bd close loom-1", "t2")
        self.assertFalse(self.fb().holds(pat("claimed", "B"), {}))

    def test_close_of_another_bead_keeps_the_claim(self):
        self.bash("bd update loom-1 --claim", "t1")
        self.bash("bd close loom-2", "t2")
        self.assertTrue(self.fb().holds(pat("claimed", "B"), {}))
        self.assertTrue(self.fb().holds(pat("claimed", "B"), {"B": "loom-1"}))

    def test_reclaim_after_close_holds_again(self):
        self.bash("bd update loom-1 --claim", "t1")
        self.bash("bd close loom-1", "t2")
        self.bash("bd update loom-1 --claim", "t3")
        self.assertTrue(self.fb().holds(pat("claimed", "B"), {}))

    def test_edited_ends_at_compaction(self):
        self.log("PreToolUse", "Edit", {"file_path": self.root + "/x.py"}, "e1")
        self.assertTrue(self.fb().holds(pat("edited", "P"), {}))
        self.log("PreCompact")
        self.assertFalse(self.fb().holds(pat("edited", "P"), {}))

    def test_other_facts_never_end(self):
        self.log("PreToolUse", "Skill", {"skill": "s"}, "k1")
        self.bash("bd close loom-1", "t2")
        self.log("PreCompact")
        self.assertTrue(self.fb().holds(pat("skill_called", "S"), {}))


class DeclinedText(Base):
    def transcript(self, entries):
        path = os.path.join(self.tmp.name, SID + ".jsonl")
        with open(path, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
        return path

    def asst(self, ts, text):
        return {"type": "assistant", "timestamp": ts, "isSidechain": False,
                "message": {"content": [{"type": "text", "text": text}]}}

    def test_declined_text_read_only_when_asked(self):
        self.bash("bd update loom-1 --claim", "t1")
        fb = self.fb(transcript=os.path.join(self.tmp.name, "missing.jsonl"))
        self.assertEqual(1, len(self.occ(fb, pat("claimed", "B"))))
        self.assertFalse(fb.read_transcript)

    def test_declined_text_from_transcript(self):
        t = self.transcript([
            self.asst("2026-12-16T10:00:00.250Z", "Memory: nothing to save, x"),
            self.asst("2026-12-16T10:00:01.000Z", "just talking"),
        ])
        fb = self.fb(transcript=t)
        got = self.occ(fb, pat("declined_text"))
        self.assertEqual(["2026-12-16T10:00:00.250Z"], [g[0] for g in got])
        self.assertTrue(fb.read_transcript)

    def test_transcript_read_once(self):
        t = self.transcript([
            self.asst("2026-12-16T10:00:00.250Z", "Memory: nothing to save, x")])
        fb = self.fb(transcript=t)
        self.occ(fb, pat("declined_text"))
        os.remove(t)
        self.assertEqual(1, len(self.occ(fb, pat("declined_text"))))

    def test_no_transcript_means_no_decline(self):
        self.assertEqual([], self.occ(self.fb(), pat("declined_text")))

    def test_decline_sorts_among_log_events(self):
        self.bash("bd update loom-1 --claim", "t1", time=stamp(1))
        t = self.transcript([
            self.asst("2026-12-16T10:00:02.500Z", "Memory: nothing to save, x")])
        fb = self.fb(transcript=t)
        d = self.occ(fb, pat("declined_text"))[0]
        c = self.occ(fb, pat("claimed", "B"))[0]
        self.assertGreater(facts.order(d[0], d[1]), facts.order(c[0], c[1]))


if __name__ == "__main__":
    unittest.main()
