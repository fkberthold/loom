"""Side facts: values the current call binds from outside the event log
(loom-vpne.2).

A side fact is known only for the current call. Its provider lives in
plugin/intent/rulefacts.py and runs at most once per fact base, in a daemon
thread with a time limit.
"""
import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
PLUGIN = os.path.join(REPO, "plugin")
sys.path.insert(0, PLUGIN)

from rulesys import cond, engine, facts, watch  # noqa: E402

ASK = {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion",
       "session_id": "sess-s",
       "tool_input": {"questions": [{"question": "Which?", "options": [
           {"label": "a"}, {"label": "b"}, {"label": "c"}]}]}}
OVER_CAP = {"fact": "options_over_cap", "args": ["Most", "Cap"]}


def rec_with(condition, mode="watch", rid="r1"):
    return {"id": rid, "mode": mode, "duty": "forbid", "condition": condition}


def ctx(payload=ASK):
    return engine.Ctx("PreToolUse", payload, "/r", "", time.monotonic())


class GrammarTest(unittest.TestCase):
    def test_now_only_fact_refused_under_since(self):
        tree = {"since": [{"fact": "record_unreadable", "args": ["E"]},
                          {"fact": "compacted"}]}
        self.assertIn("fact record_unreadable is known only for the current "
                      "call, so it goes under now",
                      cond.problems(tree, {}, PLUGIN))

    def test_now_only_fact_refused_under_exists_and_holds(self):
        for op in ("exists", "holds"):
            tree = {"all": [{"now": OVER_CAP},
                            {op: {"fact": "capture_session", "args": ["S"]}}]}
            with self.subTest(op=op):
                self.assertIn("fact capture_session is known only for the "
                              "current call, so it goes under now",
                              cond.problems(tree, {}, PLUGIN))

    def test_side_fact_under_now_is_valid(self):
        for name in sorted(cond.NOW_ONLY):
            args = ["V%d" % i for i in range(cond.FACTS[name])]
            tree = {"now": {"fact": name, "args": args}}
            with self.subTest(name=name):
                self.assertEqual(cond.problems(tree, {}, PLUGIN), [])

    def test_arities_and_phrases(self):
        self.assertEqual({n: cond.FACTS[n] for n in cond.NOW_ONLY}, {
            "delta_unanswered": 2, "record_unreadable": 1,
            "options_over_cap": 2, "capture_session": 1,
            "candidates_waiting": 1, "delta_format_gap": 1})
        self.assertEqual(cond.PHRASES["options_over_cap"], (
            "a question carries more authored options than the cap",
            "no question carries more authored options than the cap",
            "over-cap question", "a question went over the cap"))
        for name in cond.NOW_ONLY:
            self.assertEqual(len(cond.PHRASES[name]), 4, name)

    def test_explain_reads_a_side_fact(self):
        tree = {"all": [{"now": OVER_CAP},
                        {"not": {"now": {"fact": "record_unreadable",
                                         "args": ["E"]}}}]}
        self.assertEqual(
            cond.explain(tree),
            "fires when a question carries more authored options than the "
            "cap and the requirements record reads")

    def test_side_facts_used(self):
        tree = {"all": [{"now": OVER_CAP},
                        {"not": {"now": {"fact": "record_unreadable",
                                         "args": ["E"]}}},
                        {"now": {"fact": "closed", "args": ["B"]}},
                        {"now": OVER_CAP}]}
        self.assertEqual(cond.side_facts_used(tree),
                         ["options_over_cap", "record_unreadable"])


class FactBaseTest(unittest.TestCase):
    def test_side_fact_binds_values(self):
        fake = lambda payload, root, state, memo: [("3", "2")]  # noqa: E731
        with mock.patch.object(facts, "side_provider", return_value=fake):
            fb = facts.FactBase([], ASK, "/r")
            self.assertEqual(fb.now(OVER_CAP, {}),
                             [{"Most": "3", "Cap": "2"}])

    def test_side_fact_has_no_past(self):
        fake = lambda payload, root, state, memo: [("3", "2")]  # noqa: E731
        with mock.patch.object(facts, "side_provider", return_value=fake):
            fb = facts.FactBase([], ASK, "/r")
            self.assertEqual(fb.occurrences(OVER_CAP, {}), [])
            self.assertIs(fb.holds(OVER_CAP, {}), False)

    def test_provider_called_once_per_fact_base(self):
        calls = []

        def fake(payload, root, state, memo):
            calls.append(memo)
            return [("3", "2")]
        with mock.patch.object(facts, "side_provider", return_value=fake):
            fb = facts.FactBase([], ASK, "/r")
            fb.now(OVER_CAP, {})
            fb.now(OVER_CAP, {"Most": "3"})
            fb.unknown("options_over_cap")
            fb.side("options_over_cap")
            fb.side("record_unreadable")
        self.assertEqual(len(calls), 2)
        # One memo dict, shared across providers.
        self.assertIs(calls[0], calls[1])

    def test_raising_provider_reads_unknown(self):
        def boom(payload, root, state, memo):
            raise RuntimeError("SECRET-RECORD-LINE")
        with mock.patch.object(facts, "side_provider", return_value=boom):
            fb = facts.FactBase([], ASK, "/r")
            d = engine.evaluate(rec_with({"now": OVER_CAP}), ctx(), fb, {})
        self.assertIsNone(d.fired)
        self.assertTrue(fb.unknown("options_over_cap"))

    def test_non_list_reads_unknown(self):
        for bad in ("3", None, {"a": 1}, [["3", 2]]):
            fake = lambda payload, root, state, memo, bad=bad: bad  # noqa: E731
            with self.subTest(bad=bad), \
                    mock.patch.object(facts, "side_provider",
                                      return_value=fake):
                fb = facts.FactBase([], ASK, "/r")
                self.assertIsNone(fb.side("options_over_cap"))

    def test_empty_list_is_known_and_false(self):
        fake = lambda payload, root, state, memo: []  # noqa: E731
        with mock.patch.object(facts, "side_provider", return_value=fake):
            fb = facts.FactBase([], ASK, "/r")
            d = engine.evaluate(rec_with({"now": OVER_CAP}), ctx(), fb, {})
        self.assertIs(d.fired, False)
        self.assertFalse(fb.unknown("options_over_cap"))

    def test_unknown_under_not_stays_unknown(self):
        def boom(payload, root, state, memo):
            raise RuntimeError("x")
        with mock.patch.object(facts, "side_provider", return_value=boom):
            fb = facts.FactBase([], ASK, "/r")
            d = engine.evaluate(rec_with({"not": {"now": OVER_CAP}}), ctx(),
                                fb, {})
        self.assertIsNone(d.fired)

    def test_hung_provider_is_unknown_within_limit(self):
        def hang(payload, root, state, memo):
            time.sleep(5)
            return [("3", "2")]
        with mock.patch.object(facts, "side_provider", return_value=hang):
            fb = facts.FactBase([], ASK, "/r")
            t0 = time.monotonic()
            d = engine.evaluate(rec_with({"now": OVER_CAP}), ctx(), fb, {})
            took = time.monotonic() - t0
        self.assertIsNone(d.fired)
        self.assertLess(took, 2.0)

    def test_wait_is_clamped_to_the_deadline(self):
        # F5: a side fact never waits past the run's own deadline.
        def hang(payload, root, state, memo):
            time.sleep(5)
        with mock.patch.object(facts, "side_provider", return_value=hang):
            fb = facts.FactBase([], ASK, "/r",
                                deadline=time.monotonic() + 0.2)
            t0 = time.monotonic()
            self.assertIsNone(fb.side("options_over_cap"))
            self.assertLess(time.monotonic() - t0, 0.6)

    def test_past_deadline_runs_no_provider(self):
        calls = []

        def fake(payload, root, state, memo):
            calls.append(1)
            return []
        with mock.patch.object(facts, "side_provider", return_value=fake):
            fb = facts.FactBase([], ASK, "/r",
                                deadline=time.monotonic() - 1)
            self.assertIsNone(fb.side("options_over_cap"))
        self.assertEqual(calls, [])

    def test_a_hang_makes_later_side_facts_unknown(self):
        # F5: the hung thread may still hold the shared memo, so the next
        # provider never starts a second load beside it.
        calls = []

        def fake(payload, root, state, memo):
            calls.append(1)
            if len(calls) == 1:
                time.sleep(5)
            return []
        with mock.patch.object(facts, "side_provider", return_value=fake), \
                mock.patch.object(facts, "SIDE_LIMIT_S", 0.2):
            fb = facts.FactBase([], ASK, "/r")
            self.assertIsNone(fb.side("delta_unanswered"))
            self.assertIsNone(fb.side("record_unreadable"))
        self.assertEqual(len(calls), 1)

    def test_state_reaches_the_provider(self):
        seen = {}

        def fake(payload, root, state, memo):
            seen.update(payload=payload, root=root, state=state)
            return []
        with mock.patch.object(facts, "side_provider", return_value=fake):
            fb = facts.FactBase([], ASK, "/r", state="adopted")
            fb.side("capture_session")
        self.assertEqual(seen, {"payload": ASK, "root": "/r",
                                "state": "adopted"})

    def test_provider_runs_off_the_calling_thread(self):
        seen = []

        def fake(payload, root, state, memo):
            seen.append(threading.current_thread())
            return []
        with mock.patch.object(facts, "side_provider", return_value=fake):
            facts.FactBase([], ASK, "/r").side("options_over_cap")
        self.assertIsNot(seen[0], threading.current_thread())
        self.assertTrue(seen[0].daemon)

    def test_real_provider_through_the_fact_base(self):
        fb = facts.FactBase([], ASK, "/r")
        self.assertEqual(fb.now(OVER_CAP, {}), [{"Most": "3", "Cap": "2"}])

    def test_engine_ctx_and_run_take_state(self):
        self.assertEqual(engine.Ctx("x", {}, "/r", "", 0.0).state, "")
        captured = {}
        real = facts.FactBase

        def spy(*a, **kw):
            captured.update(kw)
            return real(*a, **kw)
        rec = rec_with({"now": OVER_CAP})
        rec["boundary"] = [{"at": "tool", "tool": "AskUserQuestion"}]
        with mock.patch.object(engine.ruleset, "load_all",
                               return_value={"r1": rec}), \
                mock.patch.object(facts, "FactBase", side_effect=spy):
            engine.run("PreToolUse", ASK, "", "", {}, state="adopted")
        self.assertEqual(captured.get("state"), "adopted")


class TableTest(unittest.TestCase):
    def test_side_facts_table_matches_now_only(self):
        self.assertEqual(set(facts.SIDE_FACTS), set(cond.NOW_ONLY))
        self.assertEqual(facts.SIDE_LIMIT_S, 1.5)
        for name, ref in facts.SIDE_FACTS.items():
            self.assertEqual(ref, "plugin/intent/rulefacts.py:%s" % name)

    def test_every_side_provider_exists(self):
        path = os.path.join(PLUGIN, "intent", "rulefacts.py")
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=path)
        defined = {n.name: len(n.args.args) for n in tree.body
                   if isinstance(n, ast.FunctionDef)}
        for name, ref in facts.SIDE_FACTS.items():
            fn = ref.split(":")[1]
            with self.subTest(name=name):
                self.assertIn(fn, defined)
                self.assertEqual(defined[fn], 4)

    def test_side_provider_loads_by_path_once(self):
        a = facts.side_provider("options_over_cap")
        b = facts.side_provider("capture_session")
        self.assertIs(sys.modules.get("intent.rulefacts"), None)
        self.assertIs(a.__globals__, b.__globals__)
        self.assertEqual(os.path.realpath(a.__code__.co_filename),
                         os.path.realpath(os.path.join(
                             PLUGIN, "intent", "rulefacts.py")))


class RereadTest(unittest.TestCase):
    """The F7 reread pass shares the first pass's side facts, memo and hang
    flag, so a hung provider costs one limit per hook call."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.root, ".git"))
        rules_dir = os.path.join(self.tmp.name, "rules")
        os.makedirs(rules_dir)
        patcher = mock.patch.dict(os.environ, {
            "LOOM_EVENT_LOG_DIR": os.path.join(self.tmp.name, "events"),
            "LOOM_RULES_DIR": rules_dir})
        patcher.start()
        self.addCleanup(patcher.stop)
        spec = importlib.util.spec_from_file_location(
            "test_side_event_log",
            os.path.join(PLUGIN, "checks", "01-event-log.py"))
        self.logger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.logger)
        self.base = facts.event_log_base(self.root)
        rec = {"id": "r-side", "statement": "A fixture rule.",
               "duty": "forbid", "level": "block", "mode": "watch",
               "boundary": [{"at": "tool", "tool": "Bash",
                             "match": r"command \bbd\s+close\b",
                             "replaces": "memory-close"}],
               "route": "ROUTE-TEXT for {id}.", "pointer": "POINTER-TEXT",
               "why": "A fixture.", "portable": True,
               "requirements": ["loom-REQ-66"],
               "condition": {"any": [{"now": OVER_CAP},
                                     {"now": {"fact": "closed",
                                              "args": ["B"]}}]},
               "messages": {"main": "You can't close {id}. {route} "
                                    "See {pointer}."}}
        with open(os.path.join(rules_dir, "fixture.json"), "w") as f:
            json.dump({"area": "fixture", "title": "Fixture",
                       "rules": [rec]}, f)

    def test_hung_side_provider_runs_once_across_reread(self):
        cmd = "bd close loom-1"
        payload = {"hook_event_name": "PreToolUse", "session_id": "sess-s",
                   "tool_name": "Bash", "tool_input": {"command": cmd},
                   "tool_use_id": "cur", "cwd": self.root}
        self.logger.append(self.logger.record(
            payload, "2026-12-16T10:00:01.000000Z"), self.base)
        calls, memos = [], []

        def hang(payload, root, state, memo):
            calls.append(1)
            memos.append(memo)
            time.sleep(5)
        rereads = []
        real = facts.reread

        def spy(*a, **kw):
            rereads.append(1)
            return real(*a, **kw)
        with mock.patch.object(facts, "side_provider", return_value=hang), \
                mock.patch.object(facts, "SIDE_LIMIT_S", 1.0), \
                mock.patch.object(facts, "reread", side_effect=spy):
            t0 = time.monotonic()
            v = engine.run("PreToolUse", payload, self.root, "k",
                           {"memory-close": "allow"})
            took = time.monotonic() - t0
        self.assertEqual(rereads, [1])
        self.assertEqual(len(calls), 1)
        self.assertLess(took, 2.0)
        self.assertEqual([d.fired for d in v.decisions], [True])
        with open(watch.path(self.base)) as f:
            lines = [json.loads(x) for x in f if x.strip()]
        compares = [x for x in lines if x.get("kind") == "compare"]
        self.assertEqual([c["agree"] for c in compares], [False])

    def test_fact_bases_sharing_a_cache_share_side_state(self):
        calls = []

        def fake(payload, root, state, memo):
            calls.append(memo)
            return [("3", "2")]
        shared = {}
        with mock.patch.object(facts, "side_provider", return_value=fake):
            a = facts.FactBase([], ASK, "/r", shared=shared)
            b = facts.FactBase([], ASK, "/r", shared=shared)
            a.side("options_over_cap")
            self.assertEqual(b.now(OVER_CAP, {}),
                             [{"Most": "3", "Cap": "2"}])
            a.side("record_unreadable")
        self.assertEqual(len(calls), 2)
        self.assertIs(calls[0], calls[1])


class PluginOnlyCopyTest(unittest.TestCase):
    def test_side_fact_resolves_from_a_plugin_only_copy(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cache = os.path.join(tmp.name, "cache", "loom-plugin")
        shutil.copytree(PLUGIN, cache,
                        ignore=shutil.ignore_patterns("__pycache__"))
        home = os.path.join(tmp.name, "home")
        os.makedirs(home)
        code = ("import sys; sys.path.insert(0, %r)\n"
                "from rulesys import facts\n"
                "fb = facts.FactBase([], %r, %r)\n"
                "print(fb.now(%r, {}))\n"
                "print(facts.__file__)\n" % (cache, ASK, tmp.name, OVER_CAP))
        env = {"HOME": home, "PATH": os.environ.get("PATH", "")}
        r = subprocess.run([sys.executable, "-I", "-c", code],
                           capture_output=True, text=True, env=env,
                           cwd=tmp.name, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "[{'Most': '3', 'Cap': '2'}]")
        self.assertTrue(lines[1].startswith(cache), lines[1])


if __name__ == "__main__":
    unittest.main()
