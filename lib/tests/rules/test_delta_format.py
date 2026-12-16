"""The Requirements delta presentation format (loom-vpne.4).

RED: INVARIANT: a Write, Edit or MultiEdit that changes a spec's
Requirements delta fires delta-item-format, in watch mode, for each changed
item that skips the format Frank settled on 2026-11-27 (decisions 13 and 17).
The rule never blocks the edit and never logs the file's body.

The item format: a title after `N. `, then the six parts Problem, Proposal,
Effect, My pick, Your call and References, in that order (F1). Proposal holds
Your words, Exact text and Flags. A source tag is owner or agreed (F3). A
cited requirement needs quoted text under References, and a cited bead needs
only an entry (F2).
"""
import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "plugin"))

from intent import rulebook  # noqa: E402
from rulesys import cond, engine, facts, probes, ruleset, watch  # noqa: E402

# Loaded by path, as the engine does. Importing intent.rulefacts by name
# would break test_side_facts' check that nothing does.
_spec = importlib.util.spec_from_file_location(
    "loom_test_delta_rulefacts",
    os.path.join(ROOT, "plugin", "intent", "rulefacts.py"))
rulefacts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rulefacts)

INTENT_JSON = os.path.join(ROOT, "plugin", "rules", "intent.json")
REQUIREMENTS = os.path.join(ROOT, ".claude", "rules", "requirements.md")
CHECK_PY = os.path.join(ROOT, "plugin", "intent", "check.py")
SYS = {"TASK", "LOOM WORKFLOW", "SESSION", "LIVE PALACE"}
RID = "delta-item-format"

GOOD = """1. Save what a task taught when it ends
   - Problem: Closes skip the memory save, so the next session repeats work.
   - Proposal:
     - Your words (2026-12-16): "save what the task taught"
     - Exact text: loom-REQ-71@1 (ears, owner): "When a TASK ends, the LOOM WORKFLOW shall save the TASK's details."
     - Flags: none.
   - Effect: A close with no save is refused.
   - My pick: Accept, because it's the rule we already follow by hand.
   - Your call: accept, change, or reject.
   - References:
     - loom-REQ-47@1 (active, rev 1): "When a TASK starts, the LOOM WORKFLOW shall pull the memory relevant to that TASK from the LIVE PALACE into the SESSION."
"""

TERM = """2. Name the person who answers a delta
   - Problem: Items say "the owner" and nothing defines it.
   - Proposal:
     - Your words (2026-12-16): "the owner reads each one"
     - Exact text: Term OWNER (agreed): "The person who answers a Requirements delta."
     - Flags: none.
   - Effect: Items can name the OWNER.
   - My pick: Accept, because three items already lean on it.
   - Your call: accept, change, or reject.
   - References: none
"""

# The 2026-12-15 spec's Requirements delta, verbatim. It predates the format
# rule, so it fails it, and an edit elsewhere in that spec must stay quiet.
LEGACY_DELTA = """## Requirements delta

Five new items from the discussion in session d8663304-50ad-4645-851a-5f6b79919365. Each anchor quotes Frank's typed words and names that session in `where`. Each text passes the strict EARS check in `plugin/intent/ears.py`. The yes or no happens in chat before any plan is written.

1. loom-REQ-65@1 (EARS, agreed): "The LOOM WORKFLOW shall generate every statement of a rule from that rule's single record."
   - Anchor: "I agree, option 1 is the way to go." That was Frank's reply to Claude's option 1: every rule becomes a record, including the ones nothing enforces. Typed 2026-12-14.
2. loom-REQ-66@1 (EARS, owner): "When an action reaches a hook boundary that a rule forbids, the LOOM WORKFLOW shall block the action."
   - Anchor: "These should actually have the power to block and force actions at the various boundaries." Typed 2026-12-14.
3. loom-REQ-67@1 (EARS, owner): "When a SESSION reaches a hook boundary with a required action still undone, the LOOM WORKFLOW shall hold the boundary until the action is done."
   - Anchor: the same words as loom-REQ-66, split so each item has one behavior.
4. loom-REQ-68@1 (EARS, agreed): "When a rule moves into the rules system, the LOOM WORKFLOW shall log what the rule would decide without blocking, until its decisions match the check it replaces."
   - Anchor: "Agreed. Let's start with watch first." That was Frank's reply to Claude's watch-first rollout. Typed 2026-12-15.
5. loom-REQ-69@1 (EARS, owner): "While work is set aside, the LOOM WORKFLOW shall keep that work's recorded history, however long it is set aside."
   - Anchor: "if I put somethign aside for 6 months, we don't want to lose all the information." Typed 2026-12-15.
6. loom-REQ-70@1 (EARS, owner): "If a rule neither enforces an action nor generates needed text, then the LOOM WORKFLOW shall keep an open bead against the rule until the rule is removed or made to act."
   - Anchor: "is in some fashion a break and we need to have a bead against it to either remove it, or make itdo something." Frank's caveat on loom-REQ-65, typed 2026-12-16. Captured on the spot and answered right away.
"""

LEGACY_SPEC = ("# Rules system design\n\n## Intent\n\nIntro text.\n\n"
               + LEGACY_DELTA + "\n## Calls made while planning step 1\n\n"
               "Later text.\n")

RECORD = """project: loom
budget: 40
glossary:
  - term: TASK
    status: active
  - term: LOOM WORKFLOW
    status: active
  - term: SESSION
    status: active
  - term: LIVE PALACE
    status: active
  - term: OLD THING
    status: retired
requirements:
  - id: loom-REQ-47
    status: active
"""


def drop(text, *names):
    """TEXT without the bullet lines whose label is one of NAMES."""
    keep = []
    for line in text.splitlines(keepends=True):
        s = line.strip()
        if any(s.startswith("- %s:" % n) or s.startswith("- %s " % n)
               for n in names):
            continue
        keep.append(line)
    return "".join(keep)


def swap(text, old, new):
    assert old in text, old
    return text.replace(old, new, 1)


def spec(delta_items, intro="Intro text."):
    return ("# A design\n\n## Intent\n\n%s\n\n## Requirements delta\n\n%s\n"
            "## Next\n\nMore.\n" % (intro, delta_items))


def gaps(section, systems=SYS, beads=()):
    return rulefacts.format_gaps(section, "loom", set(systems), set(beads))


# --- format_gaps ----------------------------------------------------------

class FormatGapsTest(unittest.TestCase):
    def test_conforming_item_has_no_gaps(self):
        self.assertEqual(rulefacts.format_gaps(GOOD, "loom", SYS, set()), [])

    def test_missing_problem_and_flags(self):
        self.assertEqual(
            rulefacts.format_gaps(drop(GOOD, "Problem", "Flags"), "loom", SYS,
                                  set()),
            ["loom-REQ-71@1 needs a Problem part and a Flags line"])

    def test_parts_out_of_order(self):
        effect = "   - Effect: A close with no save is refused.\n"
        moved = swap(GOOD.replace(effect, ""), "   - Proposal:\n",
                     effect + "   - Proposal:\n")
        self.assertEqual(gaps(moved), ["loom-REQ-71@1 needs an Effect part"])

    def test_part_moved_to_the_end_names_only_that_part(self):
        problem = ("   - Problem: Closes skip the memory save, so the next "
                   "session repeats work.\n")
        moved = GOOD.replace(problem, "") + problem
        self.assertEqual(gaps(moved), ["loom-REQ-71@1 needs a Problem part"])

    def test_empty_part(self):
        self.assertEqual(
            gaps(swap(GOOD, "- My pick: Accept, because it's the rule we "
                      "already follow by hand.", "- My pick:")),
            ["loom-REQ-71@1 needs a My pick part"])

    def test_all_parts_missing_in_order(self):
        item = ("1. A bare title\n   - Proposal:\n     - Your words "
                "(2026-12-16): \"x\"\n     - Exact text: loom-REQ-71@1 (ears, "
                "owner): \"When a TASK ends, the LOOM WORKFLOW shall save the "
                "TASK's details.\"\n     - Flags: none.\n")
        self.assertEqual(gaps(item), [
            "loom-REQ-71@1 needs a Problem part, an Effect part, a My pick "
            "part, a Your call part and a References part"])

    def test_ears_failure_names_the_code(self):
        self.assertIn(
            "EARS text that passes plugin/intent/ears.py (UNKNOWN_SYSTEM)",
            rulefacts.format_gaps(GOOD, "loom", {"TASK"}, set())[0])

    def test_ears_type_matches_any_case(self):
        self.assertEqual(gaps(swap(GOOD, "(ears, owner)", "(EARS, owner)")),
                         [])

    def test_bdd_item_skips_ears(self):
        self.assertEqual(
            gaps(swap(GOOD, "(ears, owner): \"When a TASK ends, the LOOM "
                      "WORKFLOW shall save the TASK's details.\"",
                      "(bdd, owner): \"Given a task, when it ends, then the "
                      "save runs.\"")), [])

    def test_unknown_type_is_a_gap(self):
        self.assertEqual(gaps(swap(GOOD, "(ears, owner)", "(prose, owner)")),
                         ["loom-REQ-71@1 needs an exact text with ID and "
                          "source tag"])

    def test_undated_your_words(self):
        self.assertEqual(
            gaps(swap(GOOD, "Your words (2026-12-16):", "Your words:")),
            ["loom-REQ-71@1 needs your words with a date"])

    def test_missing_your_words(self):
        self.assertEqual(gaps(drop(GOOD, "Your words")),
                         ["loom-REQ-71@1 needs your words with a date"])

    def test_none_yet_tolerated_for_any_source(self):
        # F3: "Your words: none yet" is allowed whatever the source tag.
        for source in ("owner", "agreed"):
            item = swap(swap(GOOD, '- Your words (2026-12-16): "save what '
                             'the task taught"', "- Your words: none yet"),
                        "(ears, owner)", "(ears, %s)" % source)
            with self.subTest(source=source):
                self.assertEqual(gaps(item), [])

    def test_proposed_is_a_status_not_a_source(self):
        # F3: the source tag is owner or agreed.
        self.assertEqual(gaps(swap(GOOD, "(ears, owner)", "(ears, proposed)")),
                         ["loom-REQ-71@1 needs an exact text with ID and "
                          "source tag"])

    def test_sources_match_the_record_checker(self):
        with open(CHECK_PY, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        sources = next(ast.literal_eval(n.value) for n in tree.body
                       if isinstance(n, ast.Assign)
                       and getattr(n.targets[0], "id", None) == "SOURCES")
        self.assertEqual(rulefacts.SOURCES, sources)

    def test_your_call_wording(self):
        self.assertEqual(
            gaps(swap(GOOD, "- Your call: accept, change, or reject.",
                      "- Your call: accept or reject.")),
            ['loom-REQ-71@1 needs the your-call line "accept, change, or '
             'reject."'])

    def test_cited_req_needs_reference(self):
        cited = swap(GOOD, "A close with no save is refused.",
                     "A close with no save is refused, as loom-REQ-12 asks.")
        self.assertEqual(gaps(cited), ["loom-REQ-71@1 needs loom-REQ-12 "
                                       "listed under References"])
        listed = cited + "     - loom-REQ-12 (active): no quote here\n"
        self.assertEqual(gaps(listed), ["loom-REQ-71@1 needs loom-REQ-12 "
                                        "listed under References"])
        quoted = cited + ('     - loom-REQ-12@2 (active, rev 2): "The SESSION '
                          'shall save."\n')
        self.assertEqual(gaps(quoted), [])

    def test_bead_citation_needs_reference(self):
        cited = swap(GOOD, "so the next session repeats work.",
                     "so the next session repeats work (loom-ab12).")
        self.assertEqual(gaps(cited, beads={"loom-ab12"}),
                         ["loom-REQ-71@1 needs loom-ab12 listed under "
                          "References"])
        # F2: a bead needs an entry, quoted or not.
        listed = cited + "     - loom-ab12: the bead that added the save check.\n"
        self.assertEqual(gaps(listed, beads={"loom-ab12"}), [])
        # A word that isn't a known bead id is just prose.
        self.assertEqual(gaps(cited, beads=set()), [])

    def test_references_none_when_nothing_cited(self):
        none = GOOD.split("   - References:")[0] + "   - References: none\n"
        self.assertEqual(gaps(none), [])
        cited = swap(none, "A close with no save is refused.",
                     "A close with no save is refused, per loom-REQ-12.")
        self.assertEqual(gaps(cited), ["loom-REQ-71@1 needs loom-REQ-12 "
                                       "listed under References"])

    def test_extra_prose_tolerated(self):
        extra = swap(GOOD, "   - Effect: A close with no save is refused.\n",
                     "   - Effect: A close with no save is refused.\n"
                     "     - The refusal names the missing save.\n"
                     "     It reads as one line in the deny.\n")
        extra = swap(extra, "   - Proposal:\n", "   - Proposal: one line.\n")
        self.assertEqual(gaps(extra), [])

    def test_no_verify_line_needed(self):
        self.assertNotIn("Verify", GOOD)
        self.assertEqual(gaps(GOOD), [])
        verify = GOOD + "   - Verify: a close without a save is refused.\n"
        self.assertEqual(gaps(verify), [])

    def test_term_item_passes_without_ears(self):
        self.assertEqual(gaps(TERM), [])
        self.assertEqual(gaps(TERM, systems=set()), [])

    def test_term_item_with_id_head_is_a_gap(self):
        self.assertEqual(
            gaps(swap(TERM, "Exact text: Term OWNER (agreed)",
                      "Exact text: loom-REQ-72@1 Term OWNER (agreed)")),
            ["the term OWNER needs an exact text with ID and source tag"])

    def test_item_without_title(self):
        item = swap(GOOD, "1. Save what a task taught when it ends", "1.")
        self.assertEqual(gaps(item), ["loom-REQ-71@1 needs a title"])
        bare = swap(item, "Exact text: loom-REQ-71@1 (ears, owner):",
                    "Exact text:")
        self.assertEqual(gaps(bare), ["Item 1 needs a title and an exact "
                                      "text with ID and source tag"])

    def test_one_phrase_per_failing_item_in_order(self):
        second = swap(swap(GOOD, "1. Save", "2. Save"), "loom-REQ-71@1",
                      "loom-REQ-72@1")
        third = swap(TERM, "2. Name", "3. Name")
        section = ("Two items from the session.\n\n" + drop(GOOD, "Flags")
                   + second + drop(third, "Effect"))
        self.assertEqual(gaps(section), [
            "loom-REQ-71@1 needs a Flags line",
            "the term OWNER needs an Effect part"])

    def test_summary_caps_at_three(self):
        five = ["g1", "g2", "g3", "g4", "g5"]
        self.assertEqual(rulefacts.gap_summary(five),
                         "g1. g2. g3. 2 more items have gaps too")
        self.assertEqual(rulefacts.gap_summary(five[:4]),
                         "g1. g2. g3. 1 more item has gaps too")
        self.assertEqual(rulefacts.gap_summary(five[:3]), "g1. g2. g3")
        self.assertEqual(rulefacts.gap_summary(five, cap=1),
                         "g1. 4 more items have gaps too")
        self.assertEqual(rulefacts.GAP_CAP, 3)

    def test_constants(self):
        self.assertEqual(rulefacts.SPEC_GLOB, "docs/superpowers/specs/*.md")
        self.assertEqual(rulefacts.PARTS, ("Problem", "Proposal", "Effect",
                                           "My pick", "Your call",
                                           "References"))


# --- after_text -----------------------------------------------------------

class AfterTextTest(unittest.TestCase):
    """rulefacts rebuilds the file with the apply gate's own after_text, so
    the two can't drift."""

    GATE = os.path.join(ROOT, "plugin", "intent", "gate.py")

    def test_uses_the_apply_gates_function(self):
        gate = rulefacts._gate()
        self.assertEqual(os.path.realpath(gate.__file__),
                         os.path.realpath(self.GATE))
        # A change to gate.after_text reaches rulefacts. A copy would miss it.
        with mock.patch.object(gate, "after_text",
                               return_value="FROM-GATE") as fn:
            self.assertEqual(rulefacts.after_text("Edit", {"x": 1}, "cur"),
                             "FROM-GATE")
        fn.assert_called_once_with("Edit", {"x": 1}, "cur")

    def test_no_copy_of_the_rebuild(self):
        with open(rulefacts.__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        defs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        self.assertNotIn("_replace", defs)

    def test_loading_the_gate_leaves_sys_path_alone(self):
        spec = importlib.util.spec_from_file_location(
            "loom_test_delta_rulefacts_fresh", rulefacts.__file__)
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        before = list(sys.path)
        fresh._gate()
        self.assertEqual(sys.path, before)

    def test_rebuild_cases(self):
        cases = [
            ("Write", {"content": "new"}, None, "new"),
            ("Edit", {"old_string": "a", "new_string": "b"}, "xay", "xby"),
            ("Edit", {"old_string": "a", "new_string": "b"}, "aa", None),
            ("MultiEdit", {"edits": [{"old_string": "a", "new_string": "b"},
                                     {"old_string": "b", "new_string": "c"}]},
             "xa", "xc"),
            ("Edit", {"old_string": "z", "new_string": "b"}, "aa", None),
        ]
        for tool, ti, cur, want in cases:
            with self.subTest(tool=tool, ti=ti):
                self.assertEqual(rulefacts.after_text(tool, ti, cur), want)


# --- the provider ---------------------------------------------------------

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        p = mock.patch.dict(os.environ, {
            "HOME": self.home,
            "LOOM_EVENT_LOG_DIR": os.path.join(self.tmp.name, "events")})
        p.start()
        self.addCleanup(p.stop)
        self.n = 0

    def repo(self, rec=RECORD, specs=None, beads=()):
        self.n += 1
        d = os.path.realpath(os.path.join(self.tmp.name, "repo%d" % self.n))
        os.makedirs(os.path.join(d, ".git"))
        os.makedirs(os.path.join(d, ".beads"))
        os.makedirs(os.path.join(d, ".claude"))
        os.makedirs(os.path.join(d, "docs", "superpowers", "specs"))
        if rec is not None:
            with open(os.path.join(d, ".claude", "requirements.yaml"),
                      "w") as f:
                f.write(rec)
        with open(os.path.join(d, ".beads", "issues.jsonl"), "w") as f:
            for b in beads:
                f.write(json.dumps({"_type": "issue", "id": b}) + "\n")
        for rel, text in (specs or {}).items():
            with open(os.path.join(d, rel), "w") as f:
                f.write(text)
        return d

    def payload(self, root, tool, rel, **ti):
        ti["file_path"] = os.path.join(root, rel)
        return {"hook_event_name": "PreToolUse", "tool_name": tool,
                "session_id": "sess-f", "cwd": root, "tool_use_id": "cur",
                "tool_input": ti}


SPEC_REL = "docs/superpowers/specs/2026-12-16-x-design.md"


class ProviderTest(Base):
    def fact(self, payload, root, state="adopted"):
        return rulefacts.delta_format_gap(payload, root, state, {})

    def test_write_of_new_spec_with_gap_fires(self):
        root = self.repo()
        p = self.payload(root, "Write", SPEC_REL,
                         content=spec(drop(GOOD, "Flags")))
        self.assertEqual(self.fact(p, root),
                         [("loom-REQ-71@1 needs a Flags line",)])

    def test_write_of_conforming_spec_is_quiet(self):
        root = self.repo()
        p = self.payload(root, "Write", SPEC_REL, content=spec(GOOD + TERM))
        self.assertEqual(self.fact(p, root), [])

    def test_edit_outside_delta_of_legacy_spec_is_quiet(self):
        # The legacy delta fails the format, so the quiet comes from the
        # unchanged section, not from a pass.
        self.assertNotEqual(gaps(LEGACY_DELTA), [])
        root = self.repo(specs={SPEC_REL: LEGACY_SPEC})
        edit_payload = self.payload(root, "Edit", SPEC_REL,
                                    old_string="Intro text.",
                                    new_string="Intro text, edited.")
        self.assertEqual(
            rulefacts.delta_format_gap(edit_payload, root, "adopted", {}), [])

    def test_new_item_in_legacy_delta_checks_only_that_item(self):
        root = self.repo(specs={SPEC_REL: LEGACY_SPEC})
        last = LEGACY_DELTA.splitlines(keepends=True)[-1]
        good = swap(GOOD, "1. Save", "7. Save")
        p = self.payload(root, "Edit", SPEC_REL, old_string=last,
                         new_string=last + good)
        self.assertEqual(self.fact(p, root), [])
        p = self.payload(root, "Edit", SPEC_REL, old_string=last,
                         new_string=last + drop(good, "Flags"))
        self.assertEqual(self.fact(p, root),
                         [("loom-REQ-71@1 needs a Flags line",)])

    def test_unchanged_delta_skips_the_record(self):
        root = self.repo(specs={SPEC_REL: spec(drop(GOOD, "Flags"))})
        p = self.payload(root, "Edit", SPEC_REL, old_string="Intro text.",
                         new_string="Intro text, edited.")
        with mock.patch.object(rulefacts.record, "load_path") as lp:
            self.assertEqual(self.fact(p, root), [])
        lp.assert_not_called()

    def test_edit_that_fixes_the_delta_is_quiet(self):
        root = self.repo(specs={SPEC_REL: spec(drop(GOOD, "Flags"))})
        p = self.payload(root, "Edit", SPEC_REL,
                         old_string=("TASK's details.\"\n   - Effect:"),
                         new_string=("TASK's details.\"\n     - Flags: none."
                                     "\n   - Effect:"))
        self.assertEqual(self.fact(p, root), [])

    def test_multiedit_that_breaks_the_delta_fires(self):
        root = self.repo(specs={SPEC_REL: spec(GOOD)})
        p = self.payload(root, "MultiEdit", SPEC_REL, edits=[
            {"old_string": "Intro text.", "new_string": "Intro."},
            {"old_string": "     - Flags: none.\n", "new_string": ""}])
        self.assertEqual(self.fact(p, root),
                         [("loom-REQ-71@1 needs a Flags line",)])

    def test_summary_names_three_and_counts_the_rest(self):
        items = "".join(
            swap(swap(drop(GOOD, "Flags"), "1. Save", "%d. Save" % i),
                 "loom-REQ-71@1", "loom-REQ-%d@1" % (80 + i))
            for i in range(1, 6))
        root = self.repo()
        p = self.payload(root, "Write", SPEC_REL, content=spec(items))
        self.assertEqual(self.fact(p, root), [(
            "loom-REQ-81@1 needs a Flags line. loom-REQ-82@1 needs a Flags "
            "line. loom-REQ-83@1 needs a Flags line. 2 more items have gaps "
            "too",)])

    def test_bead_ids_come_from_the_repo(self):
        cited = swap(GOOD, "so the next session repeats work.",
                     "so the next session repeats work (loom-ab12).")
        root = self.repo(beads=("loom-ab12",))
        p = self.payload(root, "Write", SPEC_REL, content=spec(cited))
        self.assertEqual(self.fact(p, root), [
            ("loom-REQ-71@1 needs loom-ab12 listed under References",)])

    def test_retired_terms_are_not_systems(self):
        root = self.repo()
        old = swap(GOOD, "the LOOM WORKFLOW shall save", "the OLD THING "
                   "shall save")
        p = self.payload(root, "Write", SPEC_REL, content=spec(old))
        self.assertEqual(self.fact(p, root), [(
            "loom-REQ-71@1 needs EARS text that passes plugin/intent/ears.py "
            "(UNKNOWN_SYSTEM)",)])

    def test_non_spec_path_is_quiet(self):
        root = self.repo()
        content = spec(drop(GOOD, "Flags"))
        for rel in ("docs/notes.md", "docs/superpowers/plans/x.md",
                    "docs/superpowers/specs/x.txt"):
            with self.subTest(rel=rel):
                p = self.payload(root, "Write", rel, content=content)
                with mock.patch.object(rulefacts.record, "load_path") as lp:
                    self.assertEqual(self.fact(p, root), [])
                lp.assert_not_called()
        p = self.payload(root, "Write", SPEC_REL, content=content)
        p["tool_name"] = "Read"
        self.assertEqual(self.fact(p, root), [])
        outside = self.payload(root, "Write", SPEC_REL, content=content)
        outside["tool_input"]["file_path"] = os.path.join(
            self.tmp.name, SPEC_REL)
        self.assertEqual(self.fact(outside, root), [])

    def test_no_record_is_quiet(self):
        root = self.repo(rec=None)
        p = self.payload(root, "Write", SPEC_REL,
                         content=spec(drop(GOOD, "Flags")))
        self.assertEqual(self.fact(p, root), [])

    def test_unmatched_old_string_is_quiet(self):
        root = self.repo(specs={SPEC_REL: spec(GOOD)})
        p = self.payload(root, "Edit", SPEC_REL,
                         old_string="not in the file",
                         new_string=drop(GOOD, "Flags"))
        self.assertEqual(self.fact(p, root), [])

    def test_empty_delta_is_quiet(self):
        root = self.repo()
        p = self.payload(root, "Write", SPEC_REL, content="# A design\n\nNo "
                         "delta here.\n")
        self.assertEqual(self.fact(p, root), [])

    def test_relative_file_path_resolves_against_the_root(self):
        root = self.repo()
        p = self.payload(root, "Write", SPEC_REL,
                         content=spec(drop(GOOD, "Flags")))
        p["tool_input"]["file_path"] = SPEC_REL
        self.assertEqual(self.fact(p, root),
                         [("loom-REQ-71@1 needs a Flags line",)])


# --- the record and the engine --------------------------------------------

def _rules():
    with open(INTENT_JSON, encoding="utf-8") as f:
        return json.load(f)["rules"]


class RecordTest(unittest.TestCase):
    def test_record_valid_and_watch(self):
        known = ruleset.known_requirements(REQUIREMENTS)
        self.assertEqual(ruleset.problems(_rules(), known), [])
        rec = rulebook.RECORDS[RID]
        self.assertEqual((rec["duty"], rec["level"], rec["mode"]),
                         ("forbid", "block", "watch"))
        self.assertEqual(rec["boundary"], [{
            "at": "tool", "tool": "Write|Edit|MultiEdit",
            "match": "path docs/superpowers/specs/*.md"}])
        self.assertEqual(rec["condition"], {"now": {
            "fact": "delta_format_gap", "args": ["Gap"]}})
        self.assertEqual(rec["statement"], "Each item a Requirements delta "
                         "brings for a yes or no follows the standard "
                         "presentation format.")
        self.assertEqual(rec["route"], "Give each item a title, then "
                         "Problem, Proposal with your words and exact text "
                         "and flags, Effect, My pick, Your call and "
                         "References.")
        self.assertEqual(rec["pointer"], "docs/reference/intent-rules.md in "
                         "the loom repo, delta-item-format")
        self.assertEqual(rec["why"], "Frank settled the format on 2026-11-27 "
                         "so he can decide each item from what it says. Each "
                         "item gets its own answer.")
        self.assertEqual(rec["requirements"], ["loom-REQ-60"])
        self.assertEqual(rec["messages"], {"main": "A Requirements delta "
                         "item skips the standard format. {Gap}. {route} "
                         "Rules: {pointer}."})
        self.assertTrue(rec["portable"])
        self.assertNotIn("replaces", rec["boundary"][0])

    def test_fact_registered(self):
        self.assertEqual(cond.FACTS["delta_format_gap"], 1)
        self.assertIn("delta_format_gap", cond.NOW_ONLY)
        self.assertEqual(cond.PHRASES["delta_format_gap"], (
            "the write leaves a changed Requirements delta item outside the "
            "standard format",
            "every changed Requirements delta item follows the standard "
            "format",
            "delta format gap", "a delta item skipped the format"))
        self.assertEqual(facts.SIDE_FACTS["delta_format_gap"],
                         "plugin/intent/rulefacts.py:delta_format_gap")
        why = cond.explain(rulebook.RECORDS[RID]["condition"], probes.words())
        self.assertTrue(why.startswith("fires when "), why)

    def test_render_names_the_gap(self):
        rec = rulebook.RECORDS[RID]
        self.assertEqual(
            ruleset.render(rec, Gap="loom-REQ-71@1 needs a Flags line"),
            "A Requirements delta item skips the standard format. "
            "loom-REQ-71@1 needs a Flags line. "
            "Give each item a title, then Problem, Proposal with your words "
            "and exact text and flags, Effect, My pick, Your call and "
            "References. Rules: docs/reference/intent-rules.md "
            "in the loom repo, delta-item-format.")


class EngineTest(Base):
    def watch_lines(self, root):
        path = watch.path(facts.event_log_base(root))
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(x) for x in f if x.strip()]

    def rule_lines(self, root):
        return [x for x in self.watch_lines(root)
                if x.get("kind") == "rule" and x.get("rule") == RID]

    def test_watch_never_blocks_and_logs(self):
        root = self.repo()
        p = self.payload(root, "Write", SPEC_REL,
                         content=spec(drop(GOOD, "Flags")))
        v = engine.run("PreToolUse", p, root, "k", {}, state="adopted")
        self.assertIsNone(v.block)
        lines = self.rule_lines(root)
        self.assertEqual([(x["fired"], x["mode"]) for x in lines],
                         [(True, "watch")])
        self.assertEqual(lines[0]["bindings"],
                         [{"Gap": "loom-REQ-71@1 needs a Flags line"}])
        self.assertIsNone(lines[0]["replaces"])

    def test_conforming_write_logs_not_fired(self):
        root = self.repo()
        p = self.payload(root, "Write", SPEC_REL, content=spec(GOOD))
        v = engine.run("PreToolUse", p, root, "k", {}, state="adopted")
        self.assertIsNone(v.block)
        self.assertEqual([x["fired"] for x in self.rule_lines(root)],
                         [False])

    def test_non_spec_write_logs_nothing(self):
        root = self.repo()
        p = self.payload(root, "Write", "docs/notes.md",
                         content=spec(drop(GOOD, "Flags")))
        engine.run("PreToolUse", p, root, "k", {}, state="adopted")
        self.assertEqual(self.rule_lines(root), [])

    def test_file_body_never_logged(self):
        root = self.repo()
        body = swap(drop(GOOD, "Flags"), "Closes skip the memory save",
                    "SECRET-BODY closes skip the memory save")
        p = self.payload(root, "Write", SPEC_REL, content=spec(body))
        engine.run("PreToolUse", p, root, "k", {}, state="adopted")
        with open(watch.path(facts.event_log_base(root))) as f:
            raw = f.read()
        self.assertIn('"rule":"%s"' % RID, raw)
        self.assertNotIn("SECRET-BODY", raw)


# --- the plugin folder alone ---------------------------------------------

class InstalledLayoutTest(Base):
    """Claude Code installs the plugin folder alone, with no repo around it.

    RED: INVARIANT: with plugin/ copied by itself into an empty folder, the
    delta_format_gap fact fires on a fixture repo, and the spine lets the
    write through."""

    def setUp(self):
        super().setUp()
        self.cache = os.path.join(self.tmp.name, "cache", "loom-plugin")
        shutil.copytree(os.path.join(ROOT, "plugin"), self.cache,
                        ignore=shutil.ignore_patterns("__pycache__"))

    def env(self, **kw):
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", ""),
               "LOOM_EVENT_LOG_DIR": os.path.join(self.tmp.name, "events")}
        env.update(kw)
        return env

    def test_format_fact_from_a_plugin_only_copy(self):
        root = self.repo()
        p = self.payload(root, "Write", SPEC_REL,
                         content=spec(drop(GOOD, "Flags")))
        r = subprocess.run(
            [sys.executable, "-I", "-c",
             "import json, sys\nsys.path.insert(0, %r)\n"
             "from rulesys import facts\n"
             "p = json.loads(sys.stdin.read())\n"
             "fb = facts.FactBase([], p, %r, state='adopted')\n"
             "print(facts.side_provider('delta_format_gap').__code__"
             ".co_filename)\n"
             "print(json.dumps(fb.now({'fact': 'delta_format_gap', "
             "'args': ['Gap']}, {})))" % (self.cache, root)],
            input=json.dumps(p), capture_output=True, text=True,
            env=self.env(), cwd=self.tmp.name, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        where, rows = r.stdout.splitlines()
        self.assertTrue(where.startswith(self.cache), where)
        self.assertEqual(json.loads(rows),
                         [{"Gap": "loom-REQ-71@1 needs a Flags line"}])

    def test_spine_never_blocks_a_real_edit(self):
        root = self.repo()
        with open(os.path.join(root, ".claude", "workflow.json"), "w") as f:
            f.write('{"state":"adopted"}')
        p = self.payload(root, "Write", SPEC_REL,
                         content=spec(drop(GOOD, "Flags")))
        r = subprocess.run(
            [sys.executable, "-I", os.path.join(self.cache, "spine",
                                                "dispatch.py"), "PreToolUse"],
            input=json.dumps(p), capture_output=True, text=True,
            env=self.env(CLAUDE_PLUGIN_ROOT=self.cache), cwd=root,
            timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("skips the standard format", r.stdout + r.stderr)
        lines = []
        path = watch.path(facts.event_log_base(root))
        with open(path) as f:
            lines = [json.loads(x) for x in f if x.strip()]
        fired = [x["fired"] for x in lines
                 if x.get("kind") == "rule" and x.get("rule") == RID]
        self.assertEqual(fired, [True])


if __name__ == "__main__":
    unittest.main()
