"""Unit tests for plugin/rulesys/engine.py and probes.py (loom-myg3)."""
import importlib.util
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin"))

from rulesys import cond, engine, facts, probes, ruleset  # noqa: E402
from memory import hub  # noqa: E402

SID = "sess-1"
LOGGER = os.path.join(REPO, "plugin", "checks", "01-event-log.py")
SAVE = "mcp__mempalace__mempalace_add_drawer"


def pat(fact, *args):
    return {"fact": fact, "args": list(args)}


def rec_with(condition, mode="watch", rid="r1"):
    return {"id": rid, "mode": mode, "duty": "forbid", "condition": condition}


CLOSE_REC = rec_with({"all": [
    {"now": pat("closed", "B")},
    {"not": {"now": pat("declined_close", "B")}},
    {"probe": "hub_up"},
    {"not": {"since": [pat("saved_memory"), pat("claimed", "B")]}},
    {"not": {"since": [pat("declined_text"), pat("claimed", "B")]}},
]}, rid="memory-close-save")


def rec_with_probe(name, mode="watch", args=None):
    node = {"probe": name}
    if args is not None:
        node["args"] = args
    return rec_with(node, mode)


def load_logger():
    spec = importlib.util.spec_from_file_location("test_eval_event_log", LOGGER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stamp(n):
    return "2026-12-16T10:00:%02d.000000Z" % n


def ok_status(*_a, **_kw):
    return hub.Status("ok", "hub healthy")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.root, ".git"))
        patcher = mock.patch.dict(os.environ, {
            "LOOM_EVENT_LOG_DIR": os.path.join(self.tmp.name, "events")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.logger = load_logger()
        self.base = facts.event_log_base(self.root)
        self.n = 0
        hp = mock.patch.object(hub, "status", side_effect=ok_status)
        self.hub_status = hp.start()
        self.addCleanup(hp.stop)

    def log(self, event, tool=None, tool_input=None, tuid=None, **extra):
        self.n += 1
        payload = {"hook_event_name": event, "session_id": SID,
                   "cwd": self.root, "tool_name": tool,
                   "tool_input": tool_input or {}, "tool_use_id": tuid}
        payload.update(extra)
        self.logger.append(self.logger.record(payload, stamp(self.n)),
                           self.base)

    def fb_with(self, commands, current=None):
        """Log each Bash command, then the current one, and build a FactBase."""
        for i, c in enumerate(commands):
            if c == "SAVE":
                self.log("PreToolUse", SAVE, {}, "s%d" % i)
            elif c == "SESSION":
                self.log("SessionStart", source="startup")
            else:
                self.log("PreToolUse", "Bash", {"command": c}, "t%d" % i)
        payload = self.payload(current) if current else {
            "hook_event_name": "PreToolUse", "session_id": SID,
            "tool_use_id": "cur"}
        if current:
            self.log("PreToolUse", "Bash", {"command": current}, "cur")
        return facts.FactBase(facts.read_events(self.base, SID), payload,
                              self.root)

    def payload(self, command):
        return {"hook_event_name": "PreToolUse", "session_id": SID,
                "tool_name": "Bash", "tool_input": {"command": command},
                "tool_use_id": "cur", "cwd": self.root}

    def ctx_for(self, command):
        return engine.Ctx("PreToolUse", self.payload(command), self.root, "k",
                          time.monotonic())


class Evaluate(Base):
    def test_memory_close_fires_without_save(self):
        fb = self.fb_with(["bd update loom-1 --claim"], "bd close loom-1")
        d = engine.evaluate(CLOSE_REC, self.ctx_for("bd close loom-1"), fb, {})
        self.assertIs(d.fired, True)
        self.assertEqual(d.bindings, [{"B": "loom-1"}])
        self.assertEqual(d.rule, "memory-close-save")
        self.assertEqual(d.mode, "watch")
        self.assertTrue(d.why.startswith("fires when the call closes B"))
        self.assertIn("the hub is up", d.why)

    def test_memory_close_passes_after_save(self):
        fb = self.fb_with(["bd update loom-1 --claim", "SAVE"],
                          "bd close loom-1")
        d = engine.evaluate(CLOSE_REC, self.ctx_for("bd close loom-1"), fb, {})
        self.assertIs(d.fired, False)
        self.assertEqual(d.bindings, [])

    def test_save_before_latest_claim_does_not_count(self):
        fb = self.fb_with(["bd update loom-1 --claim", "SAVE",
                           "bd update loom-1 --claim"], "bd close loom-1")
        d = engine.evaluate(CLOSE_REC, self.ctx_for("bd close loom-1"), fb, {})
        self.assertIs(d.fired, True)

    def test_since_falls_back_to_session_start(self):
        fb = self.fb_with(["SESSION", "SAVE"], "bd close loom-9")
        d = engine.evaluate(CLOSE_REC, self.ctx_for("bd close loom-9"), fb, {})
        self.assertIs(d.fired, False)

    def test_since_start_fallback_goes_through_order(self):
        # The session starts at .000900 in the log. A decline typed at .000
        # in the transcript came before it. String order says it came after,
        # since "Z" sorts above "9" (F6).
        events = [{"event": "SessionStart",
                   "time": "2026-12-16T10:00:01.000900Z", "seq": 1}]
        fb = facts.FactBase(events, {"hook_event_name": "PreToolUse",
                                     "tool_use_id": "cur"}, self.root)
        t = "2026-12-16T10:00:01.000Z"
        fb._declines = [(facts.order(t, 0), t, 0, "declined_text", ())]
        tree = {"since": [pat("declined_text"), pat("claimed", "_")]}
        d = engine.evaluate(rec_with(tree), self.ctx_for("ls"), fb, {})
        self.assertIs(d.fired, False)
        t = "2026-12-16T10:00:01.500Z"
        fb._declines = [(facts.order(t, 0), t, 0, "declined_text", ())]
        d = engine.evaluate(rec_with(tree), self.ctx_for("ls"), fb, {})
        self.assertIs(d.fired, True)

    def test_declined_close_passes(self):
        cmd = 'bd close loom-1 --reason "Memory: nothing to save, x"'
        fb = self.fb_with(["bd update loom-1 --claim"], cmd)
        d = engine.evaluate(CLOSE_REC, self.ctx_for(cmd), fb, {})
        self.assertIs(d.fired, False)

    def test_multi_id_close_binds_each(self):
        cmd = "bd close loom-1 loom-2"
        fb = self.fb_with(["bd update loom-1 --claim", "SAVE",
                           "bd update loom-2 --claim"], cmd)
        d = engine.evaluate(CLOSE_REC, self.ctx_for(cmd), fb, {})
        self.assertIs(d.fired, True)
        self.assertEqual(d.bindings, [{"B": "loom-2"}])

    def test_call_that_matches_no_now_pattern_does_not_fire(self):
        fb = self.fb_with([], "ls")
        d = engine.evaluate(CLOSE_REC, self.ctx_for("ls"), fb, {})
        self.assertIs(d.fired, False)

    def test_unknown_propagates(self):
        fb = self.fb_with([], "ls")
        d = engine.evaluate(rec_with_probe("recall_found", args=["B"]),
                            self.ctx_for("ls"), fb, {})
        self.assertIsNone(d.fired)
        self.assertEqual(d.bindings, [{}])

    def test_false_beats_unknown_in_all(self):
        tree = {"all": [{"probe": "recall_found", "args": ["B"]},
                        {"now": pat("session_started")}]}
        fb = self.fb_with([], "ls")
        d = engine.evaluate(rec_with(tree), self.ctx_for("ls"), fb, {})
        self.assertIs(d.fired, False)

    def test_true_beats_unknown_in_any(self):
        tree = {"any": [{"probe": "recall_found", "args": ["B"]},
                        {"probe": "hub_up"}]}
        fb = self.fb_with([], "ls")
        d = engine.evaluate(rec_with(tree), self.ctx_for("ls"), fb, {})
        self.assertIs(d.fired, True)

    def test_not_unknown_is_unknown(self):
        tree = {"not": {"probe": "recall_found", "args": ["B"]}}
        fb = self.fb_with([], "ls")
        d = engine.evaluate(rec_with(tree), self.ctx_for("ls"), fb, {})
        self.assertIsNone(d.fired)

    def test_no_now_pattern_evaluates_on_one_empty_binding(self):
        fb = self.fb_with([], "ls")
        d = engine.evaluate(rec_with({"probe": "hub_up"}),
                            self.ctx_for("ls"), fb, {})
        self.assertIs(d.fired, True)
        self.assertEqual(d.bindings, [{}])

    def test_unbound_probe_argument_is_none(self):
        seen = []
        self.register("echo", lambda ctx, cache, b: seen.append(b) or True,
                      arity=1)
        tree = {"any": [{"now": pat("session_started")},
                        {"now": pat("claimed", "B")}]}
        tree = {"all": [tree, {"probe": "echo", "args": ["B"]}]}
        ss = {"hook_event_name": "SessionStart", "session_id": SID}
        fb = facts.FactBase([], ss, self.root)
        ctx = engine.Ctx("SessionStart", ss, self.root, "k", time.monotonic())
        d = engine.evaluate(rec_with(tree), ctx, fb, {})
        self.assertIs(d.fired, True)
        self.assertEqual(seen, [None])

    def test_exists_and_before(self):
        fb = self.fb_with(["bd update loom-1 --claim", "SAVE"], "ls")
        ctx = self.ctx_for("ls")
        ev = lambda t: engine.evaluate(rec_with(t), ctx, fb, {}).fired  # noqa
        self.assertIs(ev({"exists": pat("claimed", "_")}), True)
        self.assertIs(ev({"exists": pat("closed", "_")}), False)
        self.assertIs(ev({"before": [pat("claimed", "_"), pat("saved_memory")]}),
                      True)
        self.assertIs(ev({"before": [pat("saved_memory"), pat("claimed", "_")]}),
                      False)
        self.assertIs(ev({"before": [pat("saved_memory"), pat("closed", "_")]}),
                      True)

    def test_holds(self):
        fb = self.fb_with(["bd update loom-1 --claim"], "ls")
        d = engine.evaluate(rec_with({"holds": pat("claimed", "_")}),
                            self.ctx_for("ls"), fb, {})
        self.assertIs(d.fired, True)

    def test_record_without_condition_fires(self):
        rec = {"id": "g", "mode": "watch", "duty": "guide"}
        fb = self.fb_with([], "ls")
        d = engine.evaluate(rec, self.ctx_for("ls"), fb, {})
        self.assertIs(d.fired, True)
        self.assertEqual(d.bindings, [{}])

    def test_transcript_overrun_reads_unknown(self):
        fb = self.fb_with(["bd update loom-1 --claim"], "bd close loom-1")
        with mock.patch.object(fb, "occurrences", side_effect=facts.save.Expired):
            d = engine.evaluate(rec_with({"exists": pat("declined_text")}),
                                self.ctx_for("ls"), fb, {})
        self.assertIsNone(d.fired)

    def register(self, name, fn, arity=0, limit=1.0, watch_safe=True):
        probes.PROBES[name] = probes.Probe(fn, arity, limit, watch_safe, name)
        self.addCleanup(probes.PROBES.pop, name, None)


class Probes(Base):
    register = Evaluate.register

    def ctx(self):
        return self.ctx_for("ls")

    def test_hung_probe_is_unknown_within_limit(self):
        self.register("slow", lambda ctx, cache: time.sleep(2) or True,
                      limit=0.2)
        t0 = time.monotonic()
        self.assertIsNone(probes.call("slow", [], self.ctx(), {}, watch=True))
        self.assertLess(time.monotonic() - t0, 0.5)

    def test_probe_called_once_per_hook_call(self):
        calls = []
        self.register("count", lambda ctx, cache, b: calls.append(b) or True,
                      arity=1)
        cache = {}
        for _ in range(3):
            self.assertIs(probes.call("count", ["x"], self.ctx(), cache, True),
                          True)
        probes.call("count", ["y"], self.ctx(), cache, True)
        self.assertEqual(calls, ["x", "y"])

    def test_probe_once_across_bindings_in_evaluate(self):
        calls = []
        self.register("count", lambda ctx, cache: calls.append(1) or False)
        tree = {"all": [{"now": pat("closed", "B")}, {"probe": "count"}]}
        cmd = "bd close loom-1 loom-2"
        fb = self.fb_with([], cmd)
        d = engine.evaluate(rec_with(tree), self.ctx_for(cmd), fb, {})
        self.assertIs(d.fired, False)
        self.assertEqual(calls, [1])

    def test_hub_probes_share_one_status(self):
        cache = {}
        self.assertIs(probes.call("hub_up", [], self.ctx(), cache, True), True)
        self.assertIs(probes.call("hub_down", [], self.ctx(), cache, True),
                      False)
        self.assertIs(probes.call("hub_not_set_up", [], self.ctx(), cache,
                                  True), False)
        self.assertEqual(self.hub_status.call_count, 1)

    def test_hung_hub_read_costs_one_limit(self):
        # Three hub probes share one read. When it hangs, the first probe
        # waits out the limit and the rest return unknown at once.
        self.hub_status.side_effect = lambda *a, **k: time.sleep(5)
        cache = {}
        t = time.monotonic()
        for name in ("hub_up", "hub_down", "proxy_fallback_only"):
            self.assertIsNone(probes.call(name, [], self.ctx(), cache, True))
        self.assertLess(time.monotonic() - t, probes.HUB_LIMIT_S + 0.5)
        self.assertEqual(self.hub_status.call_count, 1)

    def test_hub_status_reads_proc_dir(self):
        with mock.patch.dict(os.environ, {"LOOM_MEMORY_PROC": "/fake/proc"}):
            probes.call("hub_up", [], self.ctx(), {}, True)
        self.assertEqual(self.hub_status.call_args.kwargs.get("proc"),
                         "/fake/proc")

    def test_proxy_probes(self):
        fat = hub.Proxy(7, 90000, "/x")
        only = hub.Status("down", "fat mempalace-mcp proxy running (pid 7)",
                          fat=[fat])
        both = hub.Status("down", "health check failed (URLError)", fat=[fat])
        for st, fallback, fallback_only in ((only, True, True),
                                            (both, True, False)):
            self.hub_status.side_effect = lambda *a, st=st, **k: st
            cache = {}
            self.assertIs(probes.call("proxy_fallback", [], self.ctx(), cache,
                                      True), fallback)
            self.assertIs(probes.call("proxy_fallback_only", [], self.ctx(),
                                      cache, True), fallback_only)
            self.assertIs(probes.call("hub_down", [], self.ctx(), cache, True),
                          True)

    def test_recall_budget_short(self):
        with mock.patch.dict(os.environ, {"LOOM_MEMORY_BUDGET_S": "9"}):
            fresh = engine.Ctx("PreToolUse", {}, self.root, "k",
                               time.monotonic())
            old = engine.Ctx("PreToolUse", {}, self.root, "k",
                             time.monotonic() - 7)
            self.assertIs(probes.call("recall_budget_short", [], fresh, {},
                                      True), False)
            self.assertIs(probes.call("recall_budget_short", [], old, {},
                                      True), True)

    def test_recall_budget_short_times_from_the_memory_check(self):
        # The engine runs after the checks. The budget belongs to the old
        # memory check, so the probe times from that check's start.
        with mock.patch.dict(os.environ, {"LOOM_MEMORY_BUDGET_S": "9"}):
            now = time.monotonic()
            for name in ("memory-session", "memory-claim",
                         "memory-brainstorm"):
                ctx = engine.Ctx("PreToolUse", {}, self.root, "k", now,
                                 check_starts={name: now - 7, "other": now})
                self.assertIs(probes.call("recall_budget_short", [], ctx, {},
                                          True), True, name)
            ctx = engine.Ctx("PreToolUse", {}, self.root, "k", now,
                             check_starts={"other": now - 7})
            self.assertIs(probes.call("recall_budget_short", [], ctx, {},
                                      True), False)

    def test_side_effect_probes_unknown_in_watch(self):
        called = []
        for name in ("hub_restarted", "recall_found", "bug_bead"):
            p = probes.PROBES[name]
            self.assertFalse(p.watch_safe, name)
            with mock.patch.dict(probes.PROBES, {name: p._replace(
                    fn=lambda *a: called.append(a) or True)}):
                args = [None] * p.arity
                self.assertIsNone(probes.call(name, args, self.ctx(), {},
                                              watch=True))
        self.assertEqual(called, [])

    def test_raising_probe_is_unknown(self):
        self.register("boom", lambda ctx, cache: 1 / 0)
        self.assertIsNone(probes.call("boom", [], self.ctx(), {}, True))

    def test_non_bool_probe_result_is_unknown(self):
        self.register("odd", lambda ctx, cache: "yes")
        self.assertIsNone(probes.call("odd", [], self.ctx(), {}, True))

    def test_unknown_probe_name_is_unknown(self):
        self.assertIsNone(probes.call("nope", [], self.ctx(), {}, True))

    def test_probe_table(self):
        self.assertEqual(set(probes.PROBES), {
            "hub_up", "hub_down", "hub_not_set_up", "proxy_fallback",
            "proxy_fallback_only", "recall_budget_short", "hub_restarted",
            "recall_found", "bug_bead"})
        for name in ("hub_up", "hub_down", "hub_not_set_up", "proxy_fallback",
                     "proxy_fallback_only"):
            self.assertTrue(probes.PROBES[name].watch_safe)
            self.assertEqual(probes.PROBES[name].limit_s, 1.0)
        self.assertTrue(probes.PROBES["recall_budget_short"].watch_safe)
        self.assertEqual(probes.PROBES["recall_found"].arity, 1)
        self.assertEqual(probes.PROBES["bug_bead"].arity, 1)

    def test_probes_never_recover(self):
        import memory.gate
        import memory.recovery
        with mock.patch.object(memory.recovery, "recover") as rec, \
                mock.patch.object(memory.gate, "open_hub") as oh:
            cache = {}
            for name, p in probes.PROBES.items():
                probes.call(name, [None] * p.arity, self.ctx(), cache, False)
        rec.assert_not_called()
        oh.assert_not_called()


FNS = '''"""Test fns."""
CALLS = []


def seen(fb, bindings, ctx):
    CALLS.append(dict(bindings))
    import json, os
    with open(os.path.join(os.path.dirname(__file__), "calls.json"), "a") as f:
        f.write(json.dumps(bindings) + "\\n")
    return True


def boom(fb, bindings, ctx):
    raise RuntimeError("no")


def maybe(fb, bindings, ctx):
    return None
'''


class FnHatch(Base):
    def setUp(self):
        super().setUp()
        self.plugin_root = os.path.join(self.tmp.name, "loom")
        rules = os.path.join(self.plugin_root, "plugin", "rules")
        os.makedirs(rules)
        with open(os.path.join(rules, "fns.py"), "w") as f:
            f.write(FNS)
        self.calls = os.path.join(rules, "calls.json")

    def ev(self, name, command="bd close loom-1"):
        tree = {"all": [{"now": pat("closed", "B")},
                        {"fn": "plugin/rules/fns.py:%s" % name}]}
        fb = self.fb_with([], command)
        return engine.evaluate(rec_with(tree), self.ctx_for(command), fb, {},
                               plugin_root=os.path.join(self.plugin_root, "plugin"))

    def test_fn_hatch_called_with_bindings(self):
        d = self.ev("seen")
        self.assertIs(d.fired, True)
        with open(self.calls) as f:
            self.assertEqual(f.read(), '{"B": "loom-1"}\n')

    def test_raising_fn_reads_unknown(self):
        self.assertIsNone(self.ev("boom").fired)

    def test_fn_returning_none_reads_unknown(self):
        self.assertIsNone(self.ev("maybe").fired)

    def test_missing_fn_reads_unknown(self):
        self.assertIsNone(self.ev("absent").fired)

    def test_shipped_fns_has_contract_and_no_functions(self):
        import ast
        path = os.path.join(REPO, "plugin", "rules", "fns.py")
        with open(path) as f:
            tree = ast.parse(f.read())
        doc = ast.get_docstring(tree)
        self.assertIn("fn(fb, bindings, ctx)", doc)
        self.assertFalse([n for n in tree.body
                          if isinstance(n, (ast.FunctionDef,
                                            ast.AsyncFunctionDef))])


class Wiring(unittest.TestCase):
    """F2: the record check and explain use the real probe table."""

    def test_probe_arities(self):
        a = probes.arities()
        self.assertEqual(a["hub_up"], 0)
        self.assertEqual(a["recall_found"], 1)

    def test_ruleset_refuses_unknown_probe_by_default(self):
        rec = {"id": "r1", "statement": "Save it.", "duty": "forbid",
               "boundary": [{"at": "tool", "tool": "Bash"}],
               "condition": {"probe": "nope"}, "level": "nudge",
               "mode": "watch", "route": "R.", "pointer": "P",
               "why": "W.", "portable": True,
               "requirements": ["loom-REQ-48"],
               "messages": {"main": "M. {route}"}}
        self.assertIn("r1: condition: unknown probe: nope",
                      ruleset.problems([rec]))
        self.assertEqual(ruleset.problems([rec], probes=None), [])
        rec["condition"] = {"probe": "recall_found"}
        self.assertIn("r1: condition: probe recall_found takes 1 argument, "
                      "got 0", ruleset.problems([rec]))

    def test_explain_uses_probe_words(self):
        self.assertEqual(cond.explain({"probe": "hub_up"}, probes.words()),
                         "fires when the hub is up")


class Boundary(Base):
    def rec(self, *bnd):
        return {"id": "r", "boundary": list(bnd)}

    def test_tool_command_match(self):
        r = self.rec({"at": "tool", "tool": "Bash",
                      "match": "command \\bbd\\s+close\\b"})
        self.assertIsNotNone(engine.match_boundary(
            r, "PreToolUse", self.payload("bd close loom-1"), self.root))
        self.assertIsNone(engine.match_boundary(
            r, "PreToolUse", self.payload("ls"), self.root))
        self.assertIsNone(engine.match_boundary(
            r, "PreCompact", self.payload("bd close loom-1"), self.root))

    def test_tool_name_is_a_full_match(self):
        r = self.rec({"at": "tool", "tool": "Skill"})
        p = {"tool_name": "SkillX", "tool_input": {}}
        self.assertIsNone(engine.match_boundary(r, "PreToolUse", p, self.root))
        p["tool_name"] = "Skill"
        self.assertIsNotNone(engine.match_boundary(r, "PreToolUse", p,
                                                   self.root))

    def test_path_match_is_relative_to_root(self):
        r = self.rec({"at": "tool", "tool": "Edit|Write",
                      "match": "path docs/*.md"})
        p = {"tool_name": "Edit",
             "tool_input": {"file_path": os.path.join(self.root, "docs/a.md")}}
        self.assertIsNotNone(engine.match_boundary(r, "PreToolUse", p,
                                                   self.root))
        p["tool_input"]["file_path"] = os.path.join(self.root, "src/a.md")
        self.assertIsNone(engine.match_boundary(r, "PreToolUse", p, self.root))

    def test_first_matching_entry_is_returned(self):
        a = {"at": "tool", "tool": "Bash", "match": "command --claim",
             "replaces": "memory-claim"}
        b = {"at": "tool", "tool": "Bash", "match": "command \\bclose\\b",
             "replaces": "memory-close"}
        got = engine.match_boundary(self.rec(a, b), "PreToolUse",
                                    self.payload("bd close x"), self.root)
        self.assertEqual(got["replaces"], "memory-close")

    def test_session_start(self):
        r = self.rec({"at": "session-start"})
        self.assertIsNotNone(engine.match_boundary(r, "SessionStart", {},
                                                   self.root))
        self.assertIsNone(engine.match_boundary(r, "PreToolUse",
                                                self.payload("ls"), self.root))


class RenderArgs(unittest.TestCase):
    """F8: messages say {id}, bindings say B."""

    def test_id_is_the_first_bound_value(self):
        self.assertEqual(engine.render_args({"B": "loom-1"}),
                         {"B": "loom-1", "id": "loom-1"})

    def test_empty_binding(self):
        self.assertEqual(engine.render_args({}), {})

    def test_renders_an_id_message(self):
        rec = {"route": "Save {id}.", "pointer": "P",
               "messages": {"main": "Close {id}. {route}"}}
        self.assertEqual(ruleset.render(rec, **engine.render_args(
            {"B": "loom-1"})), "Close loom-1. Save loom-1.")


if __name__ == "__main__":
    unittest.main()
