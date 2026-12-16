"""PreCompact, the oblige path and the handoff rule (loom-myg3, Task 6).

RED: INVARIANT: an auto PreCompact never blocks, and custom_instructions
never reaches a log."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
PLUGIN = os.path.join(REPO, "plugin")
RECORD = os.path.join(PLUGIN, "rules", "compaction.json")
EVENT_LOG = os.path.join(PLUGIN, "checks", "01-event-log.py")
sys.path.insert(0, os.path.join(PLUGIN, "spine"))
sys.path.append(PLUGIN)

import dispatch  # noqa: E402
import log  # noqa: E402
import registry  # noqa: E402
import state as state_mod  # noqa: E402
from rulesys import engine, facts, ruleset, watch  # noqa: E402

SID = "sess-c"
RID = "handoff-before-compact"
SECRET = "SECRET-WORDS"


def event_log_module():
    spec = importlib.util.spec_from_file_location("t6_event_log", EVENT_LOG)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    mode = "watch"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.repo = os.path.realpath(os.path.join(t, "repo"))
        os.makedirs(os.path.join(self.repo, ".git"))
        os.makedirs(os.path.join(self.repo, ".beads"))
        os.makedirs(os.path.join(self.repo, ".claude"))
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            f.write('{"state":"adopted"}')
        self.plugin = os.path.join(t, "plugin")
        os.makedirs(os.path.join(self.plugin, "checks"))
        # The real check 01, so the dispatcher logs each event before the
        # rules run, as it does live (F1).
        shutil.copy2(EVENT_LOG, os.path.join(self.plugin, "checks",
                                              "01-event-log.py"))
        self.rules_dir = os.path.join(t, "rules")
        os.makedirs(self.rules_dir)
        self.home = os.path.join(t, "home")
        self.events = os.path.join(t, "events")
        os.makedirs(self.home)
        env = {"HOME": self.home, "CLAUDE_PLUGIN_ROOT": self.plugin,
               "LOOM_RULES_DIR": self.rules_dir,
               "LOOM_EVENT_LOG_DIR": self.events}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.key = state_mod.resolve(self.repo).repo_key
        self.transcript = os.path.join(t, "t.jsonl")
        self.use_record(self.mode)

    def use_record(self, mode):
        with open(RECORD) as f:
            data = json.load(f)
        for rec in data["rules"]:
            rec["mode"] = mode
        with open(os.path.join(self.rules_dir, "compaction.json"), "w") as f:
            json.dump(data, f)

    def check(self, name, body, event="PreCompact"):
        path = os.path.join(self.plugin, "checks", "20-%s.sh" % name)
        with open(path, "w") as f:
            f.write("#!/usr/bin/env bash\n# check: %s\n# event: %s\n"
                    "# fail: open\n# reason: r\n# added: 2026-12-16\n%s\n"
                    % (name, event, body))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def run_dispatch(self, event, payload):
        data = io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode()))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", data), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = dispatch.main(["dispatch.py", event])
        self.out, self.err = out.getvalue(), err.getvalue()
        return rc

    def compact(self, trigger="manual", custom=None):
        return self.run_dispatch("PreCompact", {
            "hook_event_name": "PreCompact", "session_id": SID,
            "cwd": self.repo, "transcript_path": self.transcript,
            "trigger": trigger, "custom_instructions": custom})

    def edit(self, rel):
        return self.run_dispatch("PreToolUse", {
            "hook_event_name": "PreToolUse", "session_id": SID,
            "cwd": self.repo, "transcript_path": self.transcript,
            "tool_name": "Edit", "tool_use_id": "toolu_%s" % rel,
            "tool_input": {"file_path": os.path.join(self.repo, rel),
                           "old_string": "a", "new_string": "b"}})

    def base(self):
        return facts.event_log_base(self.repo)

    def rule_lines(self):
        return [x for x in watch.read(self.base())
                if x.get("kind") == "rule" and x.get("rule") == RID]


class Registration(unittest.TestCase):
    def test_precompact_registered(self):
        self.assertIn("PreCompact", registry.EVENTS)
        self.assertEqual(registry.LISTEN_EVENTS,
                         ("Stop", "SubagentStop", "PreCompact"))

    def test_hooks_json_routes_precompact_to_dispatch(self):
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as f:
            hooks = json.load(f)["hooks"]
        self.assertEqual(hooks.get("PreCompact"), [{
            "matcher": "manual|auto",
            "hooks": [{"type": "command",
                       "command": "python3 -I \"${CLAUDE_PLUGIN_ROOT}/spine/"
                                  "dispatch.py\" PreCompact",
                       "timeout": 60}]}])

    def test_event_log_listens_on_precompact(self):
        self.assertIn("PreCompact", registry.parse_header(EVENT_LOG).events)

    def test_event_log_target_is_trigger_only(self):
        mod = event_log_module()
        p = {"trigger": "manual", "custom_instructions": SECRET}
        self.assertEqual(mod.target(p, "PreCompact"), "manual")
        rec = mod.record(dict(p, hook_event_name="PreCompact"), "t")
        self.assertNotIn(SECRET, json.dumps(rec))

    def test_give_up_and_refusals_path(self):
        self.assertEqual(engine.GIVE_UP, 2)
        self.assertEqual(engine.refusals_path("k1"),
                         os.path.join(log.state_dir("k1"), "oblige.json"))


class Record(unittest.TestCase):
    def test_record_is_valid_and_verbatim(self):
        reqs = ruleset.known_requirements(
            os.path.join(REPO, ".claude", "rules", "requirements.md"))
        recs = ruleset.load_area(RECORD, requirements=reqs)
        with open(RECORD) as f:
            data = json.load(f)
        self.assertEqual((data["area"], data["title"]),
                         ("compaction", "Compaction rules"))
        rec = recs[RID]
        self.assertEqual(rec["statement"],
                         "A session writes a handoff note before it compacts.")
        self.assertEqual((rec["duty"], rec["level"], rec["mode"]),
                         ("oblige", "block", "watch"))
        self.assertEqual(rec["boundary"],
                         [{"at": "compact", "tool": None, "match": None}])
        self.assertEqual(rec["condition"], {"not": {"since": [
            {"fact": "edited", "args": [{"glob": "handoffs/*.md"}]},
            {"fact": "compacted"}]}})
        self.assertEqual(rec["route"],
                         "Write what's merged, pushed, claimed and in flight "
                         "to a handoffs/ note, then compact again.")
        self.assertEqual(rec["pointer"], "docs/reference/compaction-rules.md")
        self.assertEqual(rec["why"],
                         "On 2026-12-14 a session compacted with a stale "
                         "handoff note and lost track of its state.")
        self.assertIs(rec["portable"], False)
        self.assertEqual(rec["requirements"], ["loom-REQ-67"])
        self.assertEqual(rec["messages"], {
            "main": "Write a handoff note before compacting. {route} "
                    "Rules: {pointer}."})


class WatchMode(Base):
    def test_handoff_rule_in_watch_never_blocks(self):
        rc = self.compact("manual")
        self.assertEqual((rc, self.out, self.err), (0, "", ""))
        lines = self.rule_lines()
        self.assertEqual(len(lines), 1)
        self.assertIs(lines[0]["fired"], True)
        self.assertEqual((lines[0]["mode"], lines[0]["at"]),
                         ("watch", "compact"))

    def test_handoff_written_since_session_start_passes(self):
        self.edit("handoffs/2026-12-16-note.md")
        rc = self.compact("manual")
        self.assertEqual(rc, 0)
        self.assertIs(self.rule_lines()[-1]["fired"], False)

    def test_other_edit_does_not_count(self):
        self.edit("notes/2026-12-16-note.md")
        self.compact("manual")
        self.assertIs(self.rule_lines()[-1]["fired"], True)

    def test_handoff_before_last_compaction_does_not_count(self):
        self.edit("handoffs/2026-12-16-note.md")
        self.compact("auto")
        self.compact("manual")
        lines = self.rule_lines()
        self.assertEqual([x["fired"] for x in lines], [False, True])

    def test_current_precompact_logged_before_rules_run(self):
        """F1 rests on check 01 logging this compaction before the engine."""
        seen = []
        real = engine.run

        def spy(event, payload, *a, **kw):
            evs = facts.read_events(self.base(), SID)
            seen.append([e.get("event") for e in evs])
            return real(event, payload, *a, **kw)
        with mock.patch.object(engine, "run", spy):
            self.compact("manual")
        self.assertEqual(seen, [["PreCompact"]])

    def test_auto_in_watch_logs_auto_skipped(self):
        rc = self.compact("auto")
        self.assertEqual((rc, self.out), (0, ""))
        line = self.rule_lines()[-1]
        self.assertIs(line["fired"], True)
        self.assertIs(line.get("auto_skipped"), True)

    def test_plain_check_deny_on_precompact_is_dropped(self):
        self.check("nope", "echo 'plain says no' >&2; exit 2")
        rc = self.compact("manual")
        self.assertEqual((rc, self.out, self.err), (0, "", ""))

    def test_plain_check_context_on_precompact_is_dropped(self):
        self.check("talk", "echo 'some context'")
        rc = self.compact("manual")
        self.assertEqual((rc, self.out, self.err), (0, "", ""))


class EnforceMode(Base):
    mode = "enforce"

    def last(self):
        return self.rule_lines()[-1]

    def test_oblige_block_has_route_and_footer(self):
        rc = self.compact("manual")
        self.assertEqual(rc, 2)
        self.assertEqual(self.out, "")
        self.assertIn("Write a handoff note before compacting.", self.err)
        self.assertIn("Write what's merged, pushed, claimed and in flight "
                      "to a handoffs/ note, then compact again.", self.err)
        self.assertIn("Rules: docs/reference/compaction-rules.md.", self.err)
        self.assertIn("file a bead", self.err)
        self.assertIn(RID, self.err)
        denies = [r for r in log.read(self.key) if r.get("kind") == "check"
                  and r.get("outcome") == "deny"]
        self.assertEqual(denies[-1]["check"], RID)

    def test_enforce_oblige_refuses_twice_then_gives_up(self):
        rcs = [self.compact("manual") for _ in range(3)]
        self.assertEqual(rcs, [2, 2, 0])
        self.assertIs(self.last()["gave_up"], True)
        # F5: the count resets on the give-up, so the rule isn't inert after.
        self.assertEqual(self.compact("manual"), 2)

    def test_refusal_count_resets_when_rule_passes(self):
        self.assertEqual(self.compact("manual"), 2)
        self.edit("handoffs/2026-12-16-note.md")
        self.assertEqual(self.compact("manual"), 0)
        self.assertIs(self.last()["fired"], False)
        # Without the reset, the count of 1 would give up one try early.
        rcs = [self.compact("manual") for _ in range(3)]
        self.assertEqual(rcs, [2, 2, 0])

    def test_refusals_file_is_private(self):
        self.compact("manual")
        path = engine.refusals_path(self.key)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_auto_precompact_with_duty_unmet_exits_zero(self):
        for _ in range(3):
            rc = self.compact("auto")
            self.assertEqual((rc, self.out, self.err), (0, "", ""))
            line = self.last()
            self.assertIs(line["fired"], True)
            self.assertIs(line.get("auto_skipped"), True)
        # An auto skip isn't a refusal, so the manual count starts fresh.
        self.assertEqual([self.compact("manual") for _ in range(3)],
                         [2, 2, 0])

    def use_forbid(self):
        """A forbid record at compact beside the oblige one, enforced."""
        with open(os.path.join(self.rules_dir, "forbid.json"), "w") as f:
            json.dump({"area": "fixture", "title": "Fixture", "rules": [{
                "id": "fixture-forbid-compact",
                "statement": "A fixture forbids compaction.",
                "duty": "forbid", "level": "block", "mode": "enforce",
                "boundary": [{"at": "compact", "tool": None, "match": None}],
                "condition": {"not": {"exists": {"fact": "edited",
                                                 "args": ["_"]}}},
                "route": "ROUTE-TEXT.", "pointer": "POINTER-TEXT",
                "why": "A fixture.", "portable": True,
                "requirements": ["loom-REQ-66"],
                "messages": {"main": "No compacting. {route} {pointer}."}}]},
                f)

    def test_enforced_forbid_at_compact_never_blocks_auto(self):
        self.use_record("watch")
        self.use_forbid()
        rc = self.compact("auto")
        self.assertEqual((rc, self.out, self.err), (0, "", ""))
        line = [x for x in watch.read(self.base())
                if x.get("rule") == "fixture-forbid-compact"][-1]
        self.assertIs(line["fired"], True)
        self.assertIs(line.get("auto_skipped"), True)
        # The same record still holds a manual compaction.
        self.assertEqual(self.compact("manual"), 2)
        self.assertIn("No compacting.", self.err)

    def test_dispatch_never_blocks_auto_whatever_the_engine_says(self):
        v = engine.Verdict(block=("fake-rule", "FAKE-BLOCK"))
        with mock.patch.object(engine, "run", return_value=v):
            for trigger in ("auto", None, "other"):
                rc = self.compact(trigger)
                self.assertEqual((rc, self.out, self.err), (0, "", ""),
                                 trigger)
            self.assertEqual(self.compact("manual"), 2)
            self.assertIn("FAKE-BLOCK", self.err)

    def test_missing_trigger_never_blocks(self):
        rc = self.run_dispatch("PreCompact", {
            "hook_event_name": "PreCompact", "session_id": SID,
            "cwd": self.repo})
        self.assertEqual(rc, 0)

    def test_custom_instructions_never_logged(self):
        self.compact("manual", custom=SECRET)
        self.compact("auto", custom=SECRET)
        self.use_record("watch")
        self.compact("manual", custom=SECRET)
        found = []
        for root in (self.home, self.events):
            for d, _sub, names in os.walk(root):
                for n in names:
                    p = os.path.join(d, n)
                    with open(p, "rb") as f:
                        found.append(p)
                        self.assertNotIn(SECRET.encode(), f.read(), p)
        # The logs were written, so the check above read something.
        self.assertTrue(any(p.endswith(".jsonl") for p in found))
        evs = facts.read_events(self.base(), SID)
        self.assertEqual([e["target"] for e in evs],
                         ["manual", "auto", "manual"])


if __name__ == "__main__":
    unittest.main()
