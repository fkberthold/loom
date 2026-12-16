"""The intent area's records (loom-vpne.3).

RED: INVARIANT: every message checks 15, 16 and 20 emit comes from a record
in plugin/rules/intent.json, byte for byte what main printed, and the records
run in watch mode beside those checks, which keep deciding.

This file gates the records:
  - each record is valid, in watch mode and portable
  - each boundary agrees with its check's header
  - each message renders to the text main printed
  - no check or intent module emits text that isn't in a record, and every
    rulebook.text() call names a real rule, key and placeholders
  - each record agrees with its check on replayed calls
  - the records load and the checks run from a plugin-only copy
"""
import json
import os
import re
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
sys.path.insert(0, HERE)

import emitscan  # noqa: E402
from intent import rulebook  # noqa: E402
from rulesys import cond, engine, facts, probes, ruleset, watch  # noqa: E402

INTENT_JSON = os.path.join(ROOT, "plugin", "rules", "intent.json")
REQUIREMENTS = os.path.join(ROOT, ".claude", "rules", "requirements.md")
CHECK15 = os.path.join(ROOT, "plugin", "checks", "15-intent-delta-first.py")
CHECK16 = os.path.join(ROOT, "plugin", "checks",
                       "16-askuserquestion-option-cap.py")
CHECK20 = os.path.join(ROOT, "plugin", "checks", "20-intent-candidates.py")
CHECKS = {
    "intent-delta-first": "plugin/checks/15-intent-delta-first.py",
    "askuserquestion-option-cap":
        "plugin/checks/16-askuserquestion-option-cap.py",
    "intent-candidates": "plugin/checks/20-intent-candidates.py",
}
# The modules a check's text can come from, by the name the checks use.
MODULES = {
    "candidates": "plugin/intent/candidates.py",
    "delta": "plugin/intent/delta.py",
}
# Calls whose result is data bound into a message, not rule text: a path,
# a joined id list, an error's first line and the joined candidate names.
OPAQUE = {"os.path.relpath", "delta.summary", "delta.error_line",
          "candidates.names_shown"}
FORBIDS = {"delta-answered-before-plan", "delta-needs-readable-record",
           "ask-two-options", "delta-item-format"}
# Records with no old check. They run in watch mode on their own, and only
# the engine renders their text (loom-vpne.4).
NEW_RULES = {"delta-item-format"}
ACTION = "plugin/intent/candidates.py:message"

# --- main's literal text, copied verbatim before the move ----------------

OLD_ASK = ("This question carries %d authored options and the cap is %d. A "
           "third means it needs research or holds more than one problem, "
           "so research more or split it, then ask again with %d at most. "
           "Rules: the `loom:conventions` skill, The ask contract.")
OLD_DELTA = ("Take the yes/no on %s's Requirements delta before writing the "
             "plan. Bring each item to the owner in chat, apply the answers "
             "to the record with Edit, then retry. Rules: "
             ".claude/rules/loom-process.md, The Requirements delta. Not in "
             "the record yet: %s.")
OLD_UNREADABLE = ("The requirements record can't be read: %s. Fix "
                  ".claude/requirements.yaml so it loads, then retry. Its "
                  "fields are in docs/reference/intent-record.md in the loom "
                  "repo.")
OLD_SESSION = ("Anchors captured in this session name it in `where` as "
               "`session {}`.")
OLD_WAIT = ("Requirement candidates wait for the owner's yes/no: {}. Bring "
            "them to the owner at the end of the current task, with each "
            "one's exact text.")

SPEC = """# Design

## Requirements delta

- demo-REQ-47@1 (ears, agreed): thing.
- demo-REQ-48@1 other.

## Notes
"""
SPEC_REL = "docs/superpowers/specs/2026-12-03-x-design.md"
BAD_YAML = "project: demo\nrequirements: [unclosed\n"


def record_text(items, terms=()):
    out = "project: demo\nbudget: 40\n"
    if terms:
        out += "glossary:\n" + "".join(
            "  - term: %s\n    status: %s\n" % t for t in terms)
    else:
        out += "glossary: []\n"
    return out + "requirements:\n" + "".join(
        "  - id: %s\n    status: %s\n" % i for i in items)


def _rules():
    with open(INTENT_JSON, encoding="utf-8") as f:
        return json.load(f)["rules"]


def _header(path):
    fields = {}
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i == 0 and line.startswith("#!"):
                continue
            m = re.match(r"^#\s*([A-Za-z_][\w-]*):\s?(.*)$", line.rstrip("\n"))
            if not m:
                break
            fields[m.group(1)] = m.group(2).strip()
    return fields


def _check_for(entry):
    """The intent check whose header this boundary entry matches, or None."""
    for name, rel in CHECKS.items():
        h = _header(os.path.join(ROOT, rel))
        if entry["at"] == "session-start":
            if h.get("event") == "SessionStart":
                return name
        elif entry["at"] == "tool" and h.get("event") == "PreToolUse" \
                and h.get("tools") == entry.get("tool") \
                and h.get("match") == entry.get("match"):
            return name
    return None


def scan():
    return emitscan.Scan(ROOT, CHECKS, MODULES, OPAQUE)


def writing_plans(root, skill="superpowers:writing-plans", sid="sess-i"):
    return {"hook_event_name": "PreToolUse", "tool_name": "Skill",
            "session_id": sid, "cwd": root, "tool_use_id": "cur",
            "tool_input": {"skill": skill}}


def ask(counts, label="opt", sid="sess-i", root=None):
    qs = [{"question": "SECRET-QUESTION", "header": "h",
           "options": [{"label": "%s%d" % (label, i)} for i in range(n)]}
          for n in counts]
    p = {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion",
         "session_id": sid, "tool_use_id": "cur",
         "tool_input": {"questions": qs}}
    if root:
        p["cwd"] = root
    return p


def start(sid="s1"):
    return {"hook_event_name": "SessionStart", "session_id": sid,
            "source": "startup"}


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

    def repo(self, rec=None, spec=SPEC):
        self.n += 1
        d = os.path.realpath(os.path.join(self.tmp.name, "repo%d" % self.n))
        os.makedirs(os.path.join(d, ".git"))
        os.makedirs(os.path.join(d, ".beads"))
        os.makedirs(os.path.join(d, ".claude"))
        with open(os.path.join(d, ".claude", "workflow.json"), "w") as f:
            f.write('{"state":"adopted"}')
        if rec is not None:
            with open(os.path.join(d, ".claude", "requirements.yaml"),
                      "w") as f:
                f.write(rec)
        sd = os.path.join(d, "docs", "superpowers", "specs")
        os.makedirs(sd)
        with open(os.path.join(sd, "2026-12-03-x-design.md"), "w") as f:
            f.write(spec)
        return d

    def env(self, **kw):
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", "")}
        env.update(kw)
        return env

    def run_check(self, path, payload, **env):
        return subprocess.run([sys.executable, "-I", path],
                              input=json.dumps(payload), capture_output=True,
                              text=True, env=self.env(**env), timeout=30)

    def fired(self, rid, payload, root, state="adopted"):
        fb = facts.FactBase([], payload, root, state=state)
        ctx = engine.Ctx(payload.get("hook_event_name"), payload, root, "k",
                         time.monotonic(), state=state or "")
        return engine.evaluate(rulebook.RECORDS[rid], ctx, fb, {}).fired


# --- the records ---------------------------------------------------------

class RecordsTest(unittest.TestCase):
    def test_records_load(self):
        known = ruleset.known_requirements(REQUIREMENTS)
        self.assertEqual(ruleset.problems(_rules(), known), [])
        self.assertEqual(list(rulebook.RECORDS), [r["id"] for r in _rules()])
        with open(INTENT_JSON, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual((data["area"], data["title"]),
                         ("intent", "Intent rules"))

    def test_six_records_all_watch(self):
        self.assertEqual(len(rulebook.RECORDS), 6)
        self.assertEqual({r["mode"] for r in rulebook.RECORDS.values()},
                         {"watch"})
        self.assertEqual({r["portable"] for r in rulebook.RECORDS.values()},
                         {True})
        for r in rulebook.RECORDS.values():
            self.assertTrue(r["why"].strip(), r["id"])

    def test_duties_levels_and_actions(self):
        for rid, r in rulebook.RECORDS.items():
            if rid in FORBIDS:
                self.assertEqual((r["duty"], r["level"]), ("forbid", "block"))
                self.assertNotIn("action", r, rid)
            else:
                self.assertEqual((r["duty"], r["level"]),
                                 ("perform", "context"))
                self.assertEqual(r["action"], ACTION, rid)

    def test_requirements(self):
        want = {"delta-answered-before-plan": ["loom-REQ-60"],
                "delta-needs-readable-record": ["loom-REQ-60"],
                "ask-two-options": [], "capture-session-id": [],
                "candidates-come-back": [],
                "delta-item-format": ["loom-REQ-60"]}
        self.assertEqual({rid: r["requirements"]
                          for rid, r in rulebook.RECORDS.items()}, want)

    def test_conditions(self):
        def now(fact, *args):
            return {"now": {"fact": fact, "args": list(args)}}
        plans = now("skill_called", "superpowers:writing-plans")
        want = {
            "delta-answered-before-plan": {"all": [
                plans, now("delta_unanswered", "Spec", "Missing")]},
            "delta-needs-readable-record": {"all": [
                plans, now("record_unreadable", "Error")]},
            "ask-two-options": now("options_over_cap", "Most", "Cap"),
            "capture-session-id": now("capture_session", "Session"),
            "candidates-come-back": now("candidates_waiting", "Names"),
        }
        for rid, tree in want.items():
            self.assertEqual(rulebook.RECORDS[rid]["condition"], tree, rid)
            why = cond.explain(tree, probes.words())
            self.assertTrue(why.startswith("fires when "), rid)

    def test_boundaries_match_check_headers(self):
        want = {
            "delta-answered-before-plan": ("tool", "Skill",
                                           "intent-delta-first"),
            "delta-needs-readable-record": ("tool", "Skill",
                                            "intent-delta-first"),
            "ask-two-options": ("tool", "AskUserQuestion",
                                "askuserquestion-option-cap"),
            "capture-session-id": ("session-start", None,
                                   "intent-candidates"),
            "candidates-come-back": ("session-start", None,
                                     "intent-candidates"),
        }
        reached = set()
        for rid, r in rulebook.RECORDS.items():
            if rid in NEW_RULES:
                continue
            self.assertEqual(len(r["boundary"]), 1, rid)
            b = r["boundary"][0]
            self.assertEqual((b["at"], b["tool"], b["replaces"]), want[rid])
            self.assertIsNone(b["match"], rid)
            name = _check_for(b)
            self.assertEqual(name, b["replaces"], rid)
            reached.add(name)
        self.assertEqual(reached, set(CHECKS))

    def test_rulebook_uses_the_rulesys_loader(self):
        self.assertIs(rulebook.ruleset, ruleset)
        self.assertEqual(rulebook.INTENT_JSON, INTENT_JSON)


class ByteIdenticalTest(unittest.TestCase):
    def test_messages_byte_identical_to_main(self):
        self.assertEqual(rulebook.text("ask-two-options", Most=3, Cap=2),
                         OLD_ASK % (3, 2, 2))
        self.assertEqual(rulebook.text("delta-answered-before-plan",
                                       Spec="docs/x.md", Missing="a, b"),
                         OLD_DELTA % ("docs/x.md", "a, b"))
        self.assertEqual(rulebook.text("delta-needs-readable-record",
                                       Error="boom"), OLD_UNREADABLE % "boom")
        self.assertEqual(rulebook.text("capture-session-id", Session="s1"),
                         OLD_SESSION.format("s1"))
        self.assertEqual(rulebook.text("candidates-come-back",
                                       Names="a and b"),
                         OLD_WAIT.format("a and b"))

    def test_checks_carry_no_literal_text(self):
        for path in (CHECK15, CHECK16):
            with open(path, encoding="utf-8") as f:
                src = f.read()
            self.assertIn("rulebook.text(", src, path)
            self.assertNotIn("Rules:", src, path)


class EmitTest(unittest.TestCase):
    def test_no_check_emits_text_outside_a_record(self):
        found = scan().run()
        self.assertEqual(found.leaks, [], "message text that isn't in "
                         "plugin/rules/intent.json")

    def test_every_rulebook_call_names_a_real_message(self):
        used = set()
        for rel, call in scan().run().calls:
            args = [a.value for a in call.args]
            where = "%s:%d" % (rel, call.lineno)
            self.assertTrue(args and args[0] in rulebook.RECORDS, where)
            rec = rulebook.RECORDS[args[0]]
            key = args[1] if len(args) > 1 else "main"
            self.assertIn(key, rec["messages"], where)
            used.add((args[0], key))
            need = set(ruleset.placeholders(rec["messages"][key])) | set(
                ruleset.placeholders(rec["route"]))
            need -= set(ruleset.RECORD_NAMES)
            given = {k.arg for k in call.keywords}
            self.assertEqual(need, given, where)
        every = {(r, k) for r, rec in rulebook.RECORDS.items()
                 for k in rec["messages"] if r not in NEW_RULES}
        self.assertEqual(every - used, set(), "records no check emits")

    def test_scan_flags_a_known_literal(self):
        # The scan is a gate, so prove it isn't passing for lack of looking.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "leaky.py")
            with open(path, "w") as f:
                f.write("import sys\nsys.stderr.write('A known leaked "
                        "message.')\n")
            found = emitscan.Scan(ROOT, {"leaky": path}, MODULES,
                                  OPAQUE).run()
        self.assertEqual(len(found.leaks), 1, found.leaks)
        self.assertIn("A known leaked message.", found.leaks[0])

    def test_deny_is_an_emitter(self):
        # A literal handed to deny() or X.deny() is a leak, so the move of
        # check 16's text is pinned by the scan.
        import ast
        for src in ('common.deny("Plain text.")', 'deny("Plain text.")'):
            call = ast.parse(src).body[0].value
            self.assertIsNotNone(emitscan.Scan.emitter_args(call), src)


# --- replay: the old check against the record ----------------------------

class DeltaReplayTest(Base):
    def old(self, root, skill="superpowers:writing-plans", **env):
        p = self.run_check(CHECK15, writing_plans(root, skill),
                           LOOM_REPO_ROOT=root, **env)
        return {0: "pass", 2: "deny"}[p.returncode], p.stderr

    def new(self, root, skill="superpowers:writing-plans"):
        payload = writing_plans(root, skill)
        return (self.fired("delta-answered-before-plan", payload, root),
                self.fired("delta-needs-readable-record", payload, root))

    def test_delta_rules_agree_with_check_15(self):
        unanswered = self.repo(record_text([("demo-REQ-1", "active")]))
        self.assertEqual(self.old(unanswered)[0], "deny")
        self.assertEqual(self.new(unanswered), (True, False))

        answered = self.repo(record_text([("demo-REQ-47", "active"),
                                          ("demo-REQ-48", "retired")]))
        self.assertEqual(self.old(answered)[0], "pass")
        self.assertEqual(self.new(answered), (False, False))

        bad = self.repo(BAD_YAML)
        self.assertEqual(self.old(bad)[0], "deny")
        self.assertEqual(self.new(bad), (False, True))

        none = self.repo()
        self.assertEqual(self.old(none)[0], "pass")
        self.assertEqual(self.new(none), (False, False))

        self.assertEqual(self.old(unanswered, "superpowers:brainstorming"),
                         ("pass", ""))
        self.assertEqual(self.new(unanswered, "superpowers:brainstorming"),
                         (False, False))

    def test_deny_text_is_the_record(self):
        root = self.repo(record_text([("demo-REQ-1", "active"),
                                      ("demo-REQ-48", "active")]))
        self.assertEqual(self.old(root), (
            "deny", OLD_DELTA % (SPEC_REL, "demo-REQ-47") + "\n"))

    def test_missing_yq_agrees_with_check_15(self):
        root = self.repo(record_text([("demo-REQ-1", "active")]))
        empty = os.path.join(self.tmp.name, "nobin")
        os.makedirs(empty)
        verdict, err = self.old(root, PATH=empty)
        self.assertEqual(verdict, "deny")
        self.assertTrue(err.startswith("The requirements record can't be "
                                       "read: yq v4"), err)
        with mock.patch.dict(os.environ, {"PATH": empty}):
            self.assertEqual(self.new(root), (False, True))


class AskReplayTest(Base):
    def test_ask_rule_agrees_with_check_16(self):
        odd = ask([1])
        odd["tool_input"]["questions"] = "not a list"
        for payload, old, new in ((ask([3]), 2, True),
                                  (ask([2, 2]), 0, False),
                                  (odd, 0, False)):
            with self.subTest(payload=payload["tool_input"]):
                p = self.run_check(CHECK16, payload)
                self.assertEqual(p.returncode, old, p.stderr)
                self.assertIs(self.fired("ask-two-options", payload, ""), new)
        p = self.run_check(CHECK16, ask([3]))
        self.assertEqual(p.stderr, OLD_ASK % (3, 2, 2) + "\n")


class SessionReplayTest(Base):
    def old(self, root, state):
        p = self.run_check(CHECK20, start("s1"), LOOM_REPO_ROOT=root,
                           LOOM_STATE=state)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        return p.stdout

    def test_session_records_agree_with_check_20(self):
        waiting = record_text([("demo-REQ-1", "active"),
                               ("demo-REQ-2", "proposed")],
                              terms=[("FOO", "proposed")])
        quiet = record_text([("demo-REQ-1", "active")])
        cases = [
            (waiting, "adopted", True, True),
            (quiet, "adopted", True, False),
            (waiting, "guest", False, False),
            (BAD_YAML, "adopted", False, False),
        ]
        for text, state, session, cands in cases:
            with self.subTest(state=state, text=text):
                root = self.repo(text)
                out = self.old(root, state)
                self.assertEqual(OLD_SESSION.format("s1") in out, session)
                self.assertEqual("Requirement candidates wait" in out, cands)
                self.assertIs(self.fired("capture-session-id", start("s1"),
                                         root, state), session)
                self.assertIs(self.fired("candidates-come-back", start("s1"),
                                         root, state), cands)
        root = self.repo(waiting)
        self.assertEqual(self.old(root, "adopted"), OLD_SESSION.format("s1")
                         + "\n" + OLD_WAIT.format(
                             "demo-REQ-2 and the term FOO") + "\n")


class EngineRunTest(Base):
    def watch_lines(self, root):
        with open(watch.path(facts.event_log_base(root))) as f:
            return [json.loads(x) for x in f if x.strip()]

    def compare_lines(self, root):
        return [x for x in self.watch_lines(root)
                if x.get("kind") == "compare"]

    def test_compare_line_agrees_for_each_forbid_check(self):
        root = self.repo(record_text([("demo-REQ-1", "active")]))
        engine.run("PreToolUse", writing_plans(root), root, "k",
                   {"intent-delta-first": "deny"}, state="adopted")
        self.assertEqual([c["agree"] for c in self.compare_lines(root)],
                         [True])
        root = self.repo(record_text([("demo-REQ-1", "active")]))
        engine.run("PreToolUse", ask([3], root=root), root, "k",
                   {"askuserquestion-option-cap": "deny"}, state="adopted")
        self.assertEqual([(c["check"], c["agree"])
                          for c in self.compare_lines(root)],
                         [("askuserquestion-option-cap", True)])

    def test_question_text_never_logged(self):
        root = self.repo(record_text([("demo-REQ-1", "active")]))
        engine.run("PreToolUse", ask([3], label="SECRET-OPTION", root=root),
                   root, "k", {"askuserquestion-option-cap": "deny"},
                   state="adopted")
        with open(watch.path(facts.event_log_base(root))) as f:
            raw = f.read()
        self.assertIn('"rule":"ask-two-options"', raw)
        self.assertNotIn("SECRET-OPTION", raw)
        self.assertNotIn("SECRET-QUESTION", raw)


# --- the plugin folder alone ---------------------------------------------

class InstalledLayoutTest(Base):
    """Claude Code installs the plugin folder alone, with no repo around it.

    RED: INVARIANT: with plugin/ copied by itself into an empty folder, the
    intent records load, checks 15, 16 and 20 print main's text, and a broken
    intent.json leaves 16 and 20 silent and 15 denying writing-plans only
    through the spine's crash line."""

    def setUp(self):
        super().setUp()
        self.cache = os.path.join(self.tmp.name, "cache", "loom-plugin")
        shutil.copytree(os.path.join(ROOT, "plugin"), self.cache,
                        ignore=shutil.ignore_patterns("__pycache__"))

    def copy(self, rel):
        return os.path.join(self.cache, "checks", os.path.basename(rel))

    def break_rules(self):
        with open(os.path.join(self.cache, "rules", "intent.json"), "w") as f:
            f.write("{")

    def test_intent_records_load_from_the_copy(self):
        r = subprocess.run(
            [sys.executable, "-I", "-c",
             "import sys; sys.path.insert(0, %r)\n"
             "from intent import rulebook\n"
             "print(rulebook.ruleset.__file__)\n"
             "print(len(rulebook.RECORDS))\n"
             "print(rulebook.text('capture-session-id', Session='s'))"
             % self.cache],
            capture_output=True, text=True, env=self.env(),
            cwd=self.tmp.name, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertTrue(lines[0].startswith(self.cache), lines[0])
        self.assertEqual(lines[1:], ["6", OLD_SESSION.format("s")])

    def test_checks_15_16_20_from_the_copy(self):
        root = self.repo(record_text([("demo-REQ-1", "active"),
                                      ("demo-REQ-2", "proposed")]))
        p = self.run_check(self.copy(CHECK15), writing_plans(root),
                           LOOM_REPO_ROOT=root)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (
            2, "", OLD_DELTA % (SPEC_REL, "demo-REQ-47, demo-REQ-48") + "\n"))
        bad = self.repo(BAD_YAML)
        p = self.run_check(self.copy(CHECK15), writing_plans(bad),
                           LOOM_REPO_ROOT=bad)
        self.assertEqual(p.returncode, 2)
        self.assertTrue(p.stderr.startswith(
            "The requirements record can't be read: "), p.stderr)
        self.assertTrue(p.stderr.endswith(
            ". Fix .claude/requirements.yaml so it loads, then retry. Its "
            "fields are in docs/reference/intent-record.md in the loom "
            "repo.\n"), p.stderr)
        p = self.run_check(self.copy(CHECK16), ask([3]))
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         (2, "", OLD_ASK % (3, 2, 2) + "\n"))
        p = self.run_check(self.copy(CHECK20), start("s1"),
                           LOOM_REPO_ROOT=root, LOOM_STATE="adopted")
        self.assertEqual((p.returncode, p.stdout, p.stderr), (
            0, OLD_SESSION.format("s1") + "\n"
            + OLD_WAIT.format("demo-REQ-2") + "\n", ""))

    def test_broken_intent_json_in_the_copy(self):
        self.break_rules()
        root = self.repo(record_text([("demo-REQ-1", "active"),
                                      ("demo-REQ-2", "proposed")]))
        p = self.run_check(self.copy(CHECK16), ask([3]))
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
        p = self.run_check(self.copy(CHECK20), start("s1"),
                           LOOM_REPO_ROOT=root, LOOM_STATE="adopted")
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
        p = self.run_check(self.copy(CHECK15),
                           writing_plans(root, "superpowers:brainstorming"),
                           LOOM_REPO_ROOT=root)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_broken_intent_json_denies_writing_plans_through_the_crash_line(
            self):
        # F9: check 15 is fail-closed, so a writing-plans call that reaches
        # the rulebook crashes it, and the spine denies with its crash line
        # and the file-a-bead footer (loom-REQ-64).
        self.break_rules()
        root = self.repo(record_text([("demo-REQ-47", "active"),
                                      ("demo-REQ-48", "active")]))
        env = self.env(CLAUDE_PLUGIN_ROOT=self.cache,
                       LOOM_EVENT_LOG_DIR=os.path.join(self.tmp.name,
                                                       "events"))
        p = subprocess.run(
            [sys.executable, "-I", os.path.join(self.cache, "spine",
                                                "dispatch.py"), "PreToolUse"],
            input=json.dumps(writing_plans(root)), capture_output=True,
            text=True, env=env, cwd=self.tmp.name, timeout=60)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("Check intent-delta-first crashed, so this call is "
                      "blocked.", p.stderr)
        self.assertIn("file a bead", p.stderr)


if __name__ == "__main__":
    unittest.main()
