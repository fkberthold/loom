"""Unit tests for plugin/rulesys/ruleset.py (loom-myg3)."""
import json
import os
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin"))

from rulesys import ruleset  # noqa: E402


def good(**kw):
    rec = {
        "id": "r1",
        "statement": "Save what a task taught before it closes.",
        "duty": "oblige",
        "boundary": [{"at": "tool", "tool": "Bash",
                      "match": "command \\bbd\\s+close\\b"}],
        "condition": {"now": {"fact": "session_started"}},
        "level": "nudge",
        "mode": "watch",
        "route": "Save it with mempalace_add_drawer.",
        "pointer": ".claude/rules/loom-process.md, Memory",
        "why": "Memory carries across sessions.",
        "portable": True,
        "requirements": ["loom-REQ-48"],
        "messages": {"main": "Save first. {route}"},
    }
    rec.update(kw)
    return rec


def area_file(folder, name, records):
    path = os.path.join(folder, name + ".json")
    with open(path, "w") as f:
        json.dump({"area": name, "title": name.title(), "rules": records}, f)
    return path


class RulesetTest(unittest.TestCase):
    def test_good_record_has_no_problems(self):
        self.assertEqual(ruleset.problems([good()], {"loom-REQ-48"}), [])

    def test_block_needs_route_and_pointer(self):
        r = good(level="block", route="")
        self.assertIn("r1: a block rule needs a route", ruleset.problems([r]))
        r = good(level="block", pointer=" ")
        self.assertIn("r1: a block rule needs a pointer", ruleset.problems([r]))

    def test_block_message_names_route_or_pointer(self):
        r = good(level="block", messages={"main": "No."})
        self.assertIn("r1: block message main gives neither {route} nor {pointer}",
                      ruleset.problems([r]))

    def test_fragment_is_exempt_from_route_rule(self):
        r = good(level="block", messages={"main": "Stop. {route}", "bit": "No."},
                 fragments=["bit"])
        self.assertEqual(ruleset.problems([r]), [])

    def test_semicolon_and_em_dash_refused(self):
        self.assertTrue(any("semicolon" in p
                            for p in ruleset.problems([good(why="a; b.")])))
        self.assertTrue(any("em dash" in p for p in
                            ruleset.problems([good(statement="A — b.")])))
        self.assertTrue(any("semicolon" in p for p in ruleset.problems(
            [good(messages={"main": "a; b {route}"})])))

    def test_semicolon_inside_backticks_allowed(self):
        self.assertEqual(ruleset.problems([good(route="Run `a; b`.")]), [])

    def test_statement_over_25_words_refused(self):
        ok = " ".join(["word"] * 25) + "."
        self.assertEqual(ruleset.problems([good(statement=ok)]), [])
        long = " ".join(["word"] * 26) + "."
        self.assertIn("r1: statement is over 25 words",
                      ruleset.problems([good(statement=long)]))

    def test_statement_must_be_one_sentence(self):
        self.assertTrue(ruleset.problems([good(statement="One. Two.")]))
        self.assertTrue(ruleset.problems([good(statement="No period")]))

    def test_unknown_requirement_refused(self):
        r = good(requirements=["loom-REQ-999"])
        self.assertIn("r1: unknown requirement: loom-REQ-999",
                      ruleset.problems([r], {"loom-REQ-48"}))
        self.assertEqual(ruleset.problems([r]), [])

    def test_enforce_perform_refused_in_step_1(self):
        r = good(duty="perform", mode="enforce",
                 action="plugin/rulesys/ruleset.py:render")
        self.assertIn("r1: perform enforcement lands in step 2",
                      ruleset.problems([r]))

    def test_enforce_at_stop_refused_in_step_1(self):
        for at in ("stop", "subagent-stop"):
            r = good(mode="enforce", boundary=[{"at": at}])
            self.assertIn("r1: stop enforcement lands in step 2",
                          ruleset.problems([r]))
        r = good(mode="watch", boundary=[{"at": "stop"}])
        self.assertEqual(ruleset.problems([r]), [])

    def test_enforce_allowed_for_tool_forbid(self):
        r = good(duty="forbid", mode="enforce")
        self.assertEqual(ruleset.problems([r]), [])

    def test_perform_action_must_exist(self):
        r = good(duty="perform", action="plugin/rulesys/ruleset.py:render")
        self.assertEqual(ruleset.problems([r]), [])
        r = good(duty="perform", action="plugin/rulesys/ruleset.py:nope")
        self.assertTrue(any("action nope" in p for p in ruleset.problems([r])))
        r = good(duty="perform", action="plugin/missing.py:main")
        self.assertTrue(any("action main" in p for p in ruleset.problems([r])))
        r = good(duty="perform")
        self.assertTrue(any("needs an action" in p for p in ruleset.problems([r])))
        r = good(action="plugin/rulesys/ruleset.py:render")
        self.assertIn("r1: only a perform rule has an action",
                      ruleset.problems([r]))

    def test_action_found_without_importing(self):
        # A check file runs main() on import, so the parse must not import.
        r = good(duty="perform", action="plugin/checks/25-memory-session.py:main")
        if os.path.exists(os.path.join(REPO, "plugin/checks/25-memory-session.py")):
            self.assertEqual(ruleset.problems([r]), [])

    def test_condition_needed_except_for_guide(self):
        r = good()
        del r["condition"]
        self.assertIn("r1: a oblige rule needs a condition", ruleset.problems([r]))
        g = good(duty="guide")
        del g["condition"]
        self.assertEqual(ruleset.problems([g]), [])

    def test_boundary_checks(self):
        self.assertTrue(ruleset.problems([good(boundary=[])]))
        self.assertTrue(ruleset.problems([good(boundary=[{"at": "nowhere"}])]))
        self.assertTrue(ruleset.problems(
            [good(boundary=[{"at": "stop", "tool": "Bash"}])]))
        self.assertTrue(ruleset.problems(
            [good(boundary=[{"at": "tool", "match": "grep x"}])]))
        self.assertTrue(ruleset.problems(
            [good(boundary=[{"at": "tool", "match": "command ("}])]))
        self.assertEqual(ruleset.problems([good(boundary=[
            {"at": "tool", "tool": "Edit|Write", "match": "path docs/**",
             "replaces": "old-check"}])]), [])

    def test_missing_and_unknown_fields(self):
        r = good()
        del r["why"]
        self.assertIn("r1: missing field: why", ruleset.problems([r]))
        self.assertIn("r1: unknown field: extra",
                      ruleset.problems([good(extra=1)]))

    def test_duplicate_id_in_one_list(self):
        self.assertIn("r1: id is given twice",
                      ruleset.problems([good(), good()]))

    def test_load_area_lists_every_problem(self):
        with tempfile.TemporaryDirectory() as d:
            path = area_file(d, "a", [good(why=""), good(id="r2", level="x")])
            with self.assertRaises(ruleset.RuleError) as cm:
                ruleset.load_area(path)
            self.assertIn("r1: why is empty", str(cm.exception))
            self.assertIn("r2: level must be one of", str(cm.exception))
            self.assertNotIn("; ", str(cm.exception))
            self.assertIn("\n", str(cm.exception))

    def test_malformed_area_file_raises_rule_error(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "bad.json")
            with open(bad, "w") as f:
                f.write("{not json")
            with self.assertRaises(ruleset.RuleError) as cm:
                ruleset.load_area(bad)
            self.assertIn(bad, str(cm.exception))
            with self.assertRaises(ruleset.RuleError):
                ruleset.load_all(d)
            with self.assertRaises(ruleset.RuleError):
                ruleset.load_area(os.path.join(d, "missing.json"))
            with open(bad, "wb") as f:
                f.write(b"\xff\xfe")
            with self.assertRaises(ruleset.RuleError):
                ruleset.load_area(bad)

    def test_condition_problems_surface_with_the_record(self):
        out = ruleset.problems([good(condition={"now": {"fact": "closd"}})])
        self.assertIn("r1: condition: unknown fact: closd", out)

    def test_probes_are_passed_to_the_condition_check(self):
        rec = good(condition={"probe": "hub_up"})
        self.assertEqual(ruleset.problems([rec]), [])
        self.assertIn("r1: condition: unknown probe: hub_up",
                      ruleset.problems([rec], probes={}))

    def test_load_area_is_id_ordered_dict(self):
        with tempfile.TemporaryDirectory() as d:
            path = area_file(d, "a", [good(id="b"), good(id="a")])
            self.assertEqual(list(ruleset.load_area(path)), ["b", "a"])

    def test_duplicate_id_across_areas_raises(self):
        with tempfile.TemporaryDirectory() as d:
            area_file(d, "one", [good()])
            area_file(d, "two", [good()])
            with self.assertRaises(ruleset.RuleError) as cm:
                ruleset.load_all(d)
            self.assertIn("r1", str(cm.exception))

    def test_load_all_tags_area(self):
        with tempfile.TemporaryDirectory() as d:
            area_file(d, "one", [good()])
            area_file(d, "two", [good(id="r2")])
            recs = ruleset.load_all(d)
            self.assertEqual(recs["r1"]["_area"], "one")
            self.assertEqual(recs["r2"]["_area"], "two")

    def test_load_all_reads_env_at_call_time(self):
        old = os.environ.get("LOOM_RULES_DIR")
        try:
            for name in ("one", "two"):
                with tempfile.TemporaryDirectory() as d:
                    area_file(d, name, [good(id=name)])
                    os.environ["LOOM_RULES_DIR"] = d
                    self.assertEqual(list(ruleset.load_all()), [name])
        finally:
            if old is None:
                os.environ.pop("LOOM_RULES_DIR", None)
            else:
                os.environ["LOOM_RULES_DIR"] = old

    def test_known_requirements_reads_rules_md(self):
        reqs = ruleset.known_requirements(
            os.path.join(REPO, ".claude/rules/requirements.md"))
        self.assertIn("loom-REQ-64", reqs)
        self.assertIn("loom-REQ-70", reqs)

    def test_enforces(self):
        for duty, want in (("forbid", True), ("oblige", True),
                           ("perform", True), ("guide", False)):
            self.assertEqual(ruleset.enforces({"duty": duty}), want)

    def test_render_and_shown(self):
        r = good(route="Open {cwd}.", messages={"main": "Go. {route} {pointer}"})
        self.assertEqual(ruleset.render(r, cwd="/x"),
                         "Go. Open /x. .claude/rules/loom-process.md, Memory")
        self.assertEqual(ruleset.shown_route(r), "Open <cwd>.")
        self.assertIn("Open <cwd>.", ruleset.shown(r))


if __name__ == "__main__":
    unittest.main()
