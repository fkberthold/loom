"""The rules engine wired into the spine dispatcher (loom-myg3)."""
import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin", "spine"))

import dispatch  # noqa: E402
import exceptions  # noqa: E402
import log  # noqa: E402
import state as state_mod  # noqa: E402

SID = "sess-d"


def human(text, ts):
    return {"type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
            "timestamp": ts, "message": {"role": "user", "content": text}}


def record(rid="fixture-close", mode="enforce", replaces=None, level="block",
           duty="forbid", at="tool", condition=None):
    b = {"at": at}
    if at == "tool":
        b.update({"tool": "Bash", "match": r"command \bbd\s+close\b"})
    if replaces:
        b["replaces"] = replaces
    rec = {"id": rid, "statement": "A fixture rule.", "duty": duty,
           "boundary": [b], "level": level, "mode": mode,
           "route": "ROUTE-TEXT for {id}.", "pointer": "POINTER-TEXT",
           "why": "A fixture.", "portable": True,
           "requirements": ["loom-REQ-66"],
           "messages": {"main": "You can't close {id}. {route} See {pointer}."}}
    rec["condition"] = condition or {"now": {"fact": "closed", "args": ["B"]}}
    return rec


class Base(unittest.TestCase):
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
        self.rules_dir = os.path.join(t, "rules")
        os.makedirs(self.rules_dir)
        env = {"HOME": os.path.join(t, "home"),
               "CLAUDE_PLUGIN_ROOT": self.plugin,
               "LOOM_RULES_DIR": self.rules_dir,
               "LOOM_EVENT_LOG_DIR": os.path.join(t, "events")}
        os.makedirs(env["HOME"])
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.key = state_mod.resolve(self.repo).repo_key
        self.transcript = os.path.join(t, "t.jsonl")
        self.rules([record()])

    def rules(self, recs, raw=None):
        with open(os.path.join(self.rules_dir, "fixture.json"), "w") as f:
            if raw is not None:
                f.write(raw)
            else:
                json.dump({"area": "fixture", "title": "Fixture",
                           "rules": recs}, f)

    def check(self, name, body):
        path = os.path.join(self.plugin, "checks", "20-%s.sh" % name)
        with open(path, "w") as f:
            f.write("#!/usr/bin/env bash\n# check: %s\n# event: PreToolUse\n"
                    "# tools: Bash\n# fail: open\n# reason: r\n"
                    "# added: 2026-12-16\n%s\n" % (name, body))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def payload(self, command, event="PreToolUse"):
        return {"hook_event_name": event, "session_id": SID, "cwd": self.repo,
                "tool_name": "Bash", "tool_input": {"command": command},
                "tool_use_id": "cur", "transcript_path": self.transcript}

    def run_dispatch(self, event, payload):
        data = io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode()))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", data), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = dispatch.main(["dispatch.py", event])
        self.out = out.getvalue()
        return rc, err.getvalue()

    def hooks_log(self):
        return list(log.read(self.key))

    def hooks_log_errors(self):
        return [r.get("check") for r in self.hooks_log()
                if r.get("kind") == "error"]


class DispatchRules(Base):
    def test_enforce_forbid_denies_with_route_pointer_footer(self):
        rc, err = self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        self.assertEqual(rc, 2)
        self.assertIn("Loom check fixture-close blocked this.", err)
        self.assertIn("You can't close loom-1.", err)
        self.assertIn("ROUTE-TEXT for loom-1.", err)
        self.assertIn("POINTER-TEXT", err)
        self.assertIn("file a bead", err)
        self.assertIn("loom allow fixture-close", err)
        denies = [r for r in self.hooks_log() if r.get("kind") == "check"
                  and r.get("outcome") == "deny"]
        self.assertEqual(denies[-1]["check"], "fixture-close")
        self.assertEqual(denies[-1]["target_sha"],
                         exceptions.target_sha("bd close loom-1"))

    def test_unmatched_call_passes(self):
        rc, err = self.run_dispatch("PreToolUse", self.payload("ls"))
        self.assertEqual((rc, err), (0, ""))

    def test_worker_gets_worker_deny(self):
        p = dict(self.payload("bd close loom-1"), agent_id="a1")
        rc, err = self.run_dispatch("PreToolUse", p)
        self.assertEqual(rc, 2)
        self.assertIn("You're a worker", err)

    def test_engine_crash_fails_open(self):
        self.rules(None, raw="{ not json")
        rc, err = self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("_rules", self.hooks_log_errors())

    def test_engine_crash_keeps_old_check_deny(self):
        self.rules(None, raw="{ not json")
        self.check("old", "echo 'old says no' >&2; exit 2")
        rc, err = self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        self.assertEqual(rc, 2)
        self.assertIn("Loom check old blocked this. old says no", err)

    def test_old_check_deny_wins(self):
        self.check("old", "echo 'old says no' >&2; exit 2")
        rc, err = self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        self.assertEqual(rc, 2)
        self.assertIn("Loom check old blocked this.", err)
        self.assertNotIn("fixture-close", err)

    def test_watch_rule_sees_old_check_outcome(self):
        self.rules([record(mode="watch", replaces="old")])
        self.check("old", "echo 'old says no' >&2; exit 2")
        rc, err = self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        self.assertIn("Loom check old blocked this.", err)
        sys.path.insert(0, os.path.join(REPO, "plugin"))
        from rulesys import facts, watch
        base = facts.event_log_base(self.repo)
        with open(watch.path(base)) as f:
            lines = [json.loads(x) for x in f]
        cmp = [x for x in lines if x["kind"] == "compare"]
        self.assertEqual((cmp[0]["check"], cmp[0]["old"], cmp[0]["agree"]),
                         ("old", "deny", True))

    def test_event_log_off_writes_no_watch_lines(self):
        self.rules([record(mode="watch", replaces="old")])
        self.check("old", "echo 'old says no' >&2; exit 2")
        with mock.patch.dict(os.environ, {"LOOM_EVENT_LOG": "0"}):
            self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        sys.path.insert(0, os.path.join(REPO, "plugin"))
        from rulesys import facts, watch
        base = facts.event_log_base(self.repo)
        self.assertFalse(os.path.exists(watch.path(base)))

    def test_engine_gets_each_check_start(self):
        # recall_budget_short times from the old check's own start, so the
        # dispatcher hands each check's start to the engine.
        sys.path.insert(0, os.path.join(REPO, "plugin"))
        from rulesys import engine
        self.check("old", "exit 0")
        seen = {}

        def spy(*a, **kw):
            seen.update(kw)
            return engine.Verdict()
        before = time.monotonic()
        with mock.patch.object(engine, "run", side_effect=spy):
            self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        start = seen["starts"]["old"]
        self.assertTrue(before <= start <= time.monotonic(), start)

    def test_engine_gets_repo_state(self):
        # Side facts such as capture_session read the repo's Loom state.
        sys.path.insert(0, os.path.join(REPO, "plugin"))
        from rulesys import engine
        seen = {}

        def spy(*a, **kw):
            seen.update(kw)
            return engine.Verdict()
        with mock.patch.object(engine, "run", side_effect=spy):
            self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        self.assertEqual(seen["state"], "adopted")

    def test_watch_rule_never_denies(self):
        self.rules([record(mode="watch")])
        rc, err = self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        self.assertEqual((rc, err), (0, ""))

    def test_rule_exception_grant_lets_call_through(self):
        rc, _err = self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        self.assertEqual(rc, 2)
        exceptions.add_from_last_deny(self.key, "fixture-close", SID)
        with open(self.transcript, "w") as f:
            for e in (human("hi", "2000-01-01T00:00:00.000Z"),
                      human("loom allow fixture-close",
                            "2999-01-01T00:00:00.000Z")):
                f.write(json.dumps(e) + "\n")
        rc, err = self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        self.assertEqual((rc, err), (0, ""))
        outs = [r.get("outcome") for r in self.hooks_log()
                if r.get("kind") == "check" and r.get("check") == "fixture-close"]
        self.assertEqual(outs, ["deny", "exception"])

    def test_exceptions_known_accepts_rule_id(self):
        self.assertTrue(exceptions._known("fixture-close"))
        self.assertFalse(exceptions._known("no-such-rule"))

    def test_exceptions_known_survives_broken_rules(self):
        self.rules(None, raw="{ not json")
        self.assertFalse(exceptions._known("fixture-close"))

    def test_exception_cli_records_rule_request(self):
        self.run_dispatch("PreToolUse", self.payload("bd close loom-1"))
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SID}), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = exceptions.main(["exceptions.py", "add", "--repo-key",
                                  self.key, "--check", "fixture-close",
                                  "--last-deny"])
        self.assertEqual(rc, 0)

    def test_session_start_adds_rule_context(self):
        rec = record(rid="fixture-guide", duty="guide", level="context",
                     at="session-start")
        del rec["condition"]
        rec["route"] = ""
        rec["messages"] = {"main": "FIXTURE-GUIDE-TEXT"}
        self.rules([rec])
        p = {"hook_event_name": "SessionStart", "session_id": SID,
             "cwd": self.repo, "source": "startup"}
        rc, _err = self.run_dispatch("SessionStart", p)
        self.assertEqual(rc, 0)
        self.assertIn("FIXTURE-GUIDE-TEXT", self.out)

    def test_session_start_survives_engine_crash(self):
        self.rules(None, raw="{ not json")
        p = {"hook_event_name": "SessionStart", "session_id": SID,
             "cwd": self.repo, "source": "startup"}
        rc, _err = self.run_dispatch("SessionStart", p)
        self.assertEqual(rc, 0)
        self.assertIn("Loom:", self.out)
        self.assertIn("_rules", self.hooks_log_errors())


if __name__ == "__main__":
    unittest.main()
