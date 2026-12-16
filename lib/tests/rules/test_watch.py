"""Unit tests for plugin/rulesys/watch.py and engine.run (loom-myg3)."""
import fcntl
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin"))

from rulesys import engine, facts, watch  # noqa: E402

SID = "sess-1"
LOGGER = os.path.join(REPO, "plugin", "checks", "01-event-log.py")
WATCH_PY = os.path.join(REPO, "plugin", "rulesys", "watch.py")
SAVE = "mcp__mempalace__mempalace_add_drawer"


def pat(fact, *args):
    return {"fact": fact, "args": list(args)}


def record(rid, condition, mode="watch", duty="forbid", replaces="memory-close",
           level="block", at="tool"):
    b = {"at": at}
    if at == "tool":
        b.update({"tool": "Bash", "match": r"command \bbd\s+close\b"})
    if replaces:
        b["replaces"] = replaces
    return {"id": rid, "statement": "A fixture rule.", "duty": duty,
            "boundary": [b], "level": level, "mode": mode,
            "route": "ROUTE-TEXT for {id}.", "pointer": "POINTER-TEXT",
            "why": "A fixture.", "portable": True,
            "requirements": ["loom-REQ-66"], "condition": condition,
            "messages": {"main": "You can't close {id}. {route} See {pointer}."}}


CLOSE_SAVE = {"all": [
    {"now": pat("closed", "B")},
    {"not": {"since": [pat("saved_memory"), pat("claimed", "B")]}},
]}


def load_logger():
    spec = importlib.util.spec_from_file_location("test_watch_event_log", LOGGER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stamp(n):
    return "2026-12-16T10:00:%02d.000000Z" % n


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.root, ".git"))
        self.rules_dir = os.path.join(self.tmp.name, "rules")
        os.makedirs(self.rules_dir)
        patcher = mock.patch.dict(os.environ, {
            "LOOM_EVENT_LOG_DIR": os.path.join(self.tmp.name, "events"),
            "LOOM_RULES_DIR": self.rules_dir})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.logger = load_logger()
        self.base = facts.event_log_base(self.root)
        self.n = 0
        self.rules([record("memory-close-save", CLOSE_SAVE)])

    def rules(self, recs):
        with open(os.path.join(self.rules_dir, "fixture.json"), "w") as f:
            json.dump({"area": "fixture", "title": "Fixture", "rules": recs}, f)

    def log(self, event, tool=None, tool_input=None, tuid=None):
        self.n += 1
        payload = {"hook_event_name": event, "session_id": SID,
                   "cwd": self.root, "tool_name": tool,
                   "tool_input": tool_input or {}, "tool_use_id": tuid}
        self.logger.append(self.logger.record(payload, stamp(self.n)),
                           self.base)

    def close_payload(self, bead, claim=True, save=False):
        """Log a claim (and a save), then the close itself, as check 01 does."""
        if claim:
            self.log("PreToolUse", "Bash",
                     {"command": "bd update %s --claim" % bead}, "t1")
        if save:
            self.log("PreToolUse", SAVE, {}, "t2")
        cmd = "bd close %s" % bead
        self.log("PreToolUse", "Bash", {"command": cmd}, "cur")
        return {"hook_event_name": "PreToolUse", "session_id": SID,
                "tool_name": "Bash", "tool_input": {"command": cmd},
                "tool_use_id": "cur", "cwd": self.root}

    def run_engine(self, payload, outcomes, **kw):
        return engine.run("PreToolUse", payload, self.root, "k", outcomes, **kw)

    def lines(self, kind=None):
        try:
            with open(watch.path(self.base)) as f:
                out = [json.loads(x) for x in f if x.strip()]
        except FileNotFoundError:
            return []
        return [x for x in out if kind is None or x.get("kind") == kind]

    def rule_lines(self):
        return self.lines("rule")

    def compare_lines(self):
        return self.lines("compare")


class WatchMode(Base):
    def test_watch_rule_never_blocks(self):
        v = self.run_engine(self.close_payload("loom-1"),
                            {"memory-close": "deny"})
        self.assertIsNone(v.block)
        self.assertEqual(v.contexts, [])
        self.assertEqual([d.fired for d in v.decisions], [True])

    def test_watch_line_side_by_side(self):
        self.run_engine(self.close_payload("loom-1"), {"memory-close": "deny"})
        line = self.rule_lines()[0]
        self.assertEqual((line["rule"], line["fired"], line["old"]),
                         ("memory-close-save", True, "deny"))
        self.assertEqual(line["mode"], "watch")
        self.assertEqual(line["at"], "tool")
        self.assertEqual(line["replaces"], "memory-close")
        self.assertEqual(line["bindings"], [{"B": "loom-1"}])
        self.assertEqual(line["session_id"], SID)
        self.assertTrue(line["why"].startswith("fires when"))
        cmp = self.compare_lines()[0]
        self.assertEqual(cmp["agree"], True)
        self.assertEqual((cmp["check"], cmp["old"], cmp["new"]),
                         ("memory-close", "deny", "deny"))
        self.assertEqual(cmp["rules_fired"], ["memory-close-save"])

    def test_watch_log_mode_0600(self):
        self.run_engine(self.close_payload("loom-1"), {"memory-close": "deny"})
        mode = stat.S_IMODE(os.stat(watch.path(self.base)).st_mode)
        self.assertEqual(mode, 0o600)

    def test_watch_line_has_no_command_text(self):
        self.run_engine(self.close_payload("loom-1"), {"memory-close": "deny"})
        text = open(watch.path(self.base)).read()
        self.assertNotIn("bd close", text)
        self.assertNotIn("tool_input", text)
        self.assertNotIn(self.root, text)

    def test_stats_counts_disagreement(self):
        # Old check passed, the rule fires: a disagreement.
        with mock.patch.object(facts, "reread",
                               side_effect=lambda b, s, delay=0.25:
                               facts.read_events(b, s)):
            self.run_engine(self.close_payload("loom-1"),
                            {"memory-close": "allow"})
        # Old check denied, the rule fires: they agree.
        self.run_engine(self.close_payload("loom-2"), {"memory-close": "deny"})
        st = watch.stats(self.base)
        self.assertEqual(st["memory-close-save"],
                         {"firings": 2, "disagreements": 1, "unknown": 0})

    def test_stats_counts_unknown(self):
        self.rules([record("r-unknown", {"all": [
            {"now": pat("closed", "B")}, {"probe": "bug_bead", "args": ["B"]}]})])
        self.run_engine(self.close_payload("loom-1"), {"memory-close": "deny"})
        st = watch.stats(self.base)
        self.assertEqual(st["r-unknown"],
                         {"firings": 0, "disagreements": 0, "unknown": 1})
        self.assertIsNone(self.rule_lines()[0]["fired"])
        cmp = self.compare_lines()[0]
        self.assertEqual((cmp["new"], cmp["agree"]), ("unknown", None))

    def test_over_budget_returns_empty_verdict(self):
        self.rules([record("r-block", CLOSE_SAVE, mode="enforce")])
        v = self.run_engine(self.close_payload("loom-1"), {}, budget_s=0.0)
        self.assertIsNone(v.block)
        self.assertEqual((v.contexts, v.decisions), ([], []))
        self.assertEqual(self.rule_lines(), [])

    def test_no_compare_line_when_old_check_did_not_run(self):
        self.run_engine(self.close_payload("loom-1"), {})
        self.assertEqual(self.rule_lines()[0]["old"], "not-run")
        self.assertEqual(self.compare_lines(), [])

    def test_unmatched_call_reads_no_log(self):
        payload = {"hook_event_name": "PreToolUse", "session_id": SID,
                   "tool_name": "Bash", "tool_input": {"command": "ls"},
                   "tool_use_id": "cur", "cwd": self.root}
        with mock.patch.object(facts, "read_events") as rd:
            v = self.run_engine(payload, {})
        rd.assert_not_called()
        self.assertEqual(v.decisions, [])
        self.assertEqual(self.lines(), [])

    def test_event_with_no_boundary_loads_no_records(self):
        with mock.patch("rulesys.ruleset.load_all") as la:
            v = engine.run("PostToolUse", self.close_payload("loom-1"),
                           self.root, "k", {})
        la.assert_not_called()
        self.assertEqual(v.decisions, [])

    def test_no_rules_folder_is_empty_verdict(self):
        os.remove(os.path.join(self.rules_dir, "fixture.json"))
        v = self.run_engine(self.close_payload("loom-1"), {})
        self.assertIsNone(v.block)
        self.assertEqual(v.decisions, [])


class Reread(Base):
    """F7: a save sent beside the close reaches the log a moment late."""

    def test_reread_when_old_check_passed_and_rule_fired(self):
        payload = self.close_payload("loom-1")
        calls = []

        def late_save(b, s, delay=0.25):
            calls.append(delay)
            self.log("PreToolUse", SAVE, {}, "late")
            return facts.read_events(b, s)

        with mock.patch.object(facts, "reread", side_effect=late_save):
            self.run_engine(payload, {"memory-close": "allow"})
        self.assertEqual(calls, [0.25])
        self.assertEqual(self.rule_lines()[0]["fired"], False)
        self.assertEqual(self.compare_lines()[0]["agree"], True)

    def test_hung_hub_read_once_across_reread(self):
        # The reread pass shares the first pass's probe cache, so a hung hub
        # costs one limit and the call stays inside its budget.
        from memory import hub
        self.rules([record("r-hub", {"any": [
            {"probe": "hub_down"}, {"now": pat("closed", "B")}]})])
        with mock.patch.object(hub, "status",
                               side_effect=lambda *a, **k: time.sleep(5)) as st:
            t = time.monotonic()
            v = self.run_engine(self.close_payload("loom-1"),
                                {"memory-close": "allow"})
            took = time.monotonic() - t
        self.assertEqual(st.call_count, 1)
        self.assertLess(took, 2.0)
        self.assertEqual([d.fired for d in v.decisions], [True])
        self.assertEqual(self.compare_lines()[0]["agree"], False)

    def test_no_reread_when_they_agree(self):
        with mock.patch.object(facts, "reread") as rr:
            self.run_engine(self.close_payload("loom-1"),
                            {"memory-close": "deny"})
        rr.assert_not_called()


class Enforce(Base):
    def test_enforce_forbid_blocks_with_route_and_pointer(self):
        self.rules([record("r-block", CLOSE_SAVE, mode="enforce")])
        v = self.run_engine(self.close_payload("loom-1"), {})
        rid, line = v.block
        self.assertEqual(rid, "r-block")
        self.assertEqual(line, "You can't close loom-1. ROUTE-TEXT for loom-1. "
                               "See POINTER-TEXT.")

    def test_unknown_never_blocks(self):
        self.rules([record("r-block", {"all": [
            {"now": pat("closed", "B")}, {"probe": "bug_bead", "args": ["B"]}]},
            mode="enforce")])
        v = self.run_engine(self.close_payload("loom-1"), {})
        self.assertIsNone(v.block)
        self.assertIsNone(v.decisions[0].fired)

    def test_message_that_fails_to_render_drops_only_that_record(self):
        bad = record("r-bad", {"probe": "hub_down"}, mode="enforce",
                     replaces=None)
        bad["messages"] = {"main": "No {id} here. {route}"}
        good = record("r-good", CLOSE_SAVE, mode="enforce")
        self.rules([bad, good])
        with mock.patch("rulesys.probes.call", return_value=True):
            v = self.run_engine(self.close_payload("loom-1"), {})
        self.assertEqual(v.block[0], "r-good")
        flags = {x["rule"]: x.get("render_failed") for x in self.rule_lines()}
        self.assertEqual(flags, {"r-bad": True, "r-good": None})

    def test_nul_path_drops_only_the_record_with_a_path_boundary(self):
        # realpath raises ValueError on a NUL. That is a non-match for the
        # record with the path boundary, and the others still evaluate.
        pathy = record("r-path", CLOSE_SAVE)
        pathy["boundary"] = [{"at": "tool", "tool": "Bash",
                              "match": "path docs/*.md"}]
        good = record("r-good", CLOSE_SAVE)
        self.rules([pathy, good])
        payload = self.close_payload("loom-1")
        payload["tool_input"]["file_path"] = "a\x00b"
        v = self.run_engine(payload, {"memory-close": "deny"})
        self.assertEqual([d.fired for d in v.decisions], [True])
        self.assertEqual([x["rule"] for x in self.rule_lines()], ["r-good"])

    def test_rule_that_passes_does_not_block(self):
        self.rules([record("r-block", CLOSE_SAVE, mode="enforce")])
        v = self.run_engine(self.close_payload("loom-1", save=True), {})
        self.assertIsNone(v.block)

    def test_enforce_context_rule_adds_context(self):
        rec = record("r-ctx", None, mode="enforce", duty="guide",
                     level="context", replaces=None, at="session-start")
        del rec["condition"]
        rec["route"] = ""
        rec["messages"] = {"main": "Remember the fixture."}
        self.rules([rec])
        v = engine.run("SessionStart", {"hook_event_name": "SessionStart",
                                        "session_id": SID, "cwd": self.root},
                       self.root, "k", {})
        self.assertEqual(v.contexts, ["Remember the fixture."])
        self.assertIsNone(v.block)

    def test_watch_context_rule_adds_nothing(self):
        rec = record("r-ctx", None, mode="watch", duty="guide",
                     level="context", replaces=None, at="session-start")
        del rec["condition"]
        rec["route"] = ""
        rec["messages"] = {"main": "Remember the fixture."}
        self.rules([rec])
        v = engine.run("SessionStart", {"hook_event_name": "SessionStart",
                                        "session_id": SID, "cwd": self.root},
                       self.root, "k", {})
        self.assertEqual(v.contexts, [])


class WatchFile(Base):
    def test_path(self):
        self.assertEqual(watch.path("/x/y"), "/x/y.watch.jsonl")

    def test_write_appends(self):
        watch.write(self.base, {"kind": "rule", "rule": "a"})
        watch.write(self.base, {"kind": "rule", "rule": "b"})
        self.assertEqual([x["rule"] for x in self.lines()], ["a", "b"])

    def test_write_takes_the_seq_lock(self):
        # F13: retention prunes under the seq lock, so a write waits on it,
        # and drops the line when it can't be had in time.
        os.makedirs(os.path.dirname(self.base), exist_ok=True)
        fd = os.open(self.base + ".seq", os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        t = time.monotonic()
        watch.write(self.base, {"kind": "rule", "rule": "a"})
        self.assertLess(time.monotonic() - t, 1.0)
        self.assertEqual(self.lines(), [])
        fcntl.flock(fd, fcntl.LOCK_UN)
        watch.write(self.base, {"kind": "rule", "rule": "b"})
        self.assertEqual([x["rule"] for x in self.lines()], ["b"])

    def test_stats_cli_prints_one_line_per_rule(self):
        self.run_engine(self.close_payload("loom-1"), {"memory-close": "deny"})
        env = dict(os.environ)
        r = subprocess.run([sys.executable, "-I", WATCH_PY, "stats", self.root],
                           env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines(),
                         ["memory-close-save firings=1 disagreements=0 "
                          "unknown=0"])


if __name__ == "__main__":
    unittest.main()
