"""Unit tests for plugin/rulesys/cond.py (loom-myg3)."""
import os
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin"))

from rulesys import cond  # noqa: E402

ROOT = os.path.join(REPO, "plugin")  # the plugin root, as installed


def now(fact, *args):
    return {"now": {"fact": fact, "args": list(args)}}


def pat(fact, *args):
    return {"fact": fact, "args": list(args)}


MEMORY_CLOSE_TREE = {"all": [
    now("closed", "B"),
    {"not": now("declined_close", "B")},
    {"not": {"any": [
        {"since": [pat("saved_memory"), pat("claimed", "B")]},
        {"since": [pat("declined_text"), pat("claimed", "B")]},
    ]}},
    {"probe": "hub_up"},
]}
EXPECTED = ("fires when the call closes B, the close doesn't decline B, "
            "and no memory save and no typed decline happened since B was "
            "claimed, and the hub is up")


class CondTest(unittest.TestCase):
    def test_valid_tree_has_no_problems(self):
        self.assertEqual(cond.problems(MEMORY_CLOSE_TREE, {"hub_up": 0}, ROOT), [])

    def test_unknown_fact_refused(self):
        self.assertIn("unknown fact: closd", cond.problems(
            {"now": {"fact": "closd", "args": ["B"]}}, {}, ROOT))

    def test_arity_checked(self):
        self.assertIn("fact claimed takes 1 argument, got 0",
                      cond.problems({"now": {"fact": "claimed"}}, {}, ROOT))

    def test_arity_zero_may_omit_args(self):
        self.assertEqual(cond.problems(now("saved_memory"), {}, ROOT), [])

    def test_fn_must_exist(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "plugin", "rules"))
            with open(os.path.join(d, "plugin", "rules", "fns.py"), "w") as f:
                f.write("def ok(facts):\n    return True\n")
            # The plugin root is the plugin folder itself, as installed.
            plug = os.path.join(d, "plugin")
            self.assertEqual(cond.problems({"fn": "plugin/rules/fns.py:ok"}, {}, plug), [])
            self.assertIn("fn plugin/rules/fns.py:nope doesn't exist",
                          cond.problems({"fn": "plugin/rules/fns.py:nope"}, {}, plug))
            self.assertTrue(callable(cond.resolve_fn("plugin/rules/fns.py:ok", plug)))

    def test_fn_outside_rules_fns_refused(self):
        bad = cond.problems({"fn": "plugin/checks/x.py:main"}, {}, ROOT)
        self.assertEqual(bad, ["fn plugin/checks/x.py:main must be "
                               "plugin/rules/fns.py:<name>"])

    def test_unknown_probe_refused(self):
        self.assertIn("unknown probe: nope",
                      cond.problems({"probe": "nope"}, {"hub_up": 0}, ROOT))

    def test_probe_arity_checked(self):
        self.assertIn("probe recall takes 1 argument, got 0",
                      cond.problems({"probe": "recall"}, {"recall": 1}, ROOT))

    def test_probes_none_skips_probe_checks(self):
        self.assertEqual(cond.problems({"probe": "anything"}, None, ROOT), [])

    def test_variable_in_since_must_be_bound_by_now(self):
        tree = {"since": [pat("saved_memory"), pat("claimed", "B")]}
        self.assertIn("variable B is never bound by a now pattern",
                      cond.problems(tree, {}, ROOT))

    def test_now_under_not_does_not_bind(self):
        tree = {"all": [{"not": now("closed", "B")},
                        {"exists": pat("claimed", "B")}]}
        self.assertIn("variable B is never bound by a now pattern",
                      cond.problems(tree, {}, ROOT))

    def test_underscore_and_literals_need_no_binding(self):
        tree = {"exists": pat("skill_called", "brainstorming")}
        self.assertEqual(cond.problems(tree, {}, ROOT), [])
        self.assertEqual(cond.problems(
            {"exists": pat("edited", {"glob": "handoffs/*.md"})}, {}, ROOT), [])
        self.assertEqual(cond.problems({"exists": pat("claimed", "_")}, {}, ROOT), [])

    def test_bad_shapes_refused(self):
        self.assertTrue(cond.problems({}, {}, ROOT))
        self.assertTrue(cond.problems({"all": []}, {}, ROOT))
        self.assertTrue(cond.problems({"all": [now("compacted")], "any": []}, {}, ROOT))
        self.assertTrue(cond.problems({"since": [pat("compacted")]}, {}, ROOT))
        self.assertTrue(cond.problems(now("claimed", 5), {}, ROOT))

    def test_explain_memory_close(self):
        self.assertEqual(
            cond.explain(MEMORY_CLOSE_TREE, {"hub_up": "the hub is up"}), EXPECTED)

    def test_explain_probe_without_words(self):
        self.assertEqual(cond.explain({"probe": "hub_up"}),
                         "fires when probe hub_up passes")

    def test_explain_other_operators(self):
        self.assertEqual(
            cond.explain({"any": [now("session_started"),
                                  {"exists": pat("compacted")}]}),
            "fires when (the session starts or a compaction happened "
            "earlier in the session)")
        self.assertEqual(
            cond.explain({"before": [pat("edited", {"glob": "a/*.md"}),
                                     pat("claimed", "B")]}),
            "fires when an edit of a path matching a/*.md happened before "
            "any claim of B")

    def test_explain_nested_negations_keep_their_meaning(self):
        self.assertEqual(
            cond.explain({"not": {"any": [{"not": now("closed", "B")},
                                          now("claimed", "B")]}}),
            "fires when it isn't true that (the call doesn't close B "
            "or the call claims B)")
        self.assertEqual(
            cond.explain({"not": {"all": [now("closed", "B"),
                                          now("claimed", "B")]}}),
            "fires when it isn't true that the call closes B and "
            "the call claims B")
        self.assertEqual(
            cond.explain({"not": {"any": [{"any": [now("closed", "B"),
                                                   now("claimed", "B")]},
                                          now("compacted")]}}),
            "fires when it isn't true that ((the call closes B or "
            "the call claims B) or the session compacts)")

    def test_non_string_fact_name_refused(self):
        self.assertTrue(cond.problems({"now": {"fact": ["x"]}}, {}, ROOT))

    def test_explain_has_no_semicolon_or_em_dash(self):
        text = cond.explain(MEMORY_CLOSE_TREE, {"hub_up": "the hub is up"})
        self.assertNotIn(";", text)
        self.assertNotIn("—", text)

    def test_probes_and_fns_used(self):
        tree = {"all": [{"probe": "a"}, {"not": {"probe": "b"}},
                        {"probe": "a"}, {"fn": "plugin/rules/fns.py:f"}]}
        self.assertEqual(cond.probes_used(tree), ["a", "b"])
        self.assertEqual(cond.fns_used(tree), ["plugin/rules/fns.py:f"])


if __name__ == "__main__":
    unittest.main()
