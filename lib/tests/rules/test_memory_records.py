"""The memory area's 10 records (loom-myg3, Task 7).

RED: INVARIANT: every message the memory checks emit comes from a record in
plugin/rules/memory.json, byte for byte what main printed, and the records
run in watch mode beside checks 25, 30, 31 and 32, which keep deciding.

This file gates the records:
  - each record is valid, and every requirement is a known one
  - each boundary agrees with its check's header
  - each perform record's action names the function that does the work
  - each message renders to the text main printed
  - no check or memory module emits text that isn't in a record, and every
    rulebook.text() call names a real rule, key and placeholders
  - the close rule agrees with check 32 on replayed closes
"""
import ast
import copy
import importlib.util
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
sys.path.insert(0, os.path.join(ROOT, "lib", "tests", "memory"))

import fakehub  # noqa: E402
from memory import gate, hub, recall, recovery, rulebook  # noqa: E402
from rulesys import cond, engine, facts, probes, ruleset  # noqa: E402

MEMORY_JSON = os.path.join(ROOT, "plugin", "rules", "memory.json")
REQUIREMENTS = os.path.join(ROOT, ".claude", "rules", "requirements.md")
LOGGER = os.path.join(ROOT, "plugin", "checks", "01-event-log.py")
CLOSE = os.path.join(ROOT, "plugin", "checks", "32-memory-close.py")
CHECKS = {
    "memory-session": "plugin/checks/25-memory-session.py",
    "memory-claim": "plugin/checks/30-memory-claim.py",
    "memory-brainstorm": "plugin/checks/31-memory-brainstorm.py",
    "memory-close": "plugin/checks/32-memory-close.py",
}
# The modules a check's text can come from. The attribute name is how the
# checks import them (from memory import gate, recovery, recall).
MODULES = {
    "gate": "plugin/memory/gate.py",
    "recovery": "plugin/memory/recovery.py",
    "recall": "plugin/memory/recall.py",
}
# Calls whose result is data, not rule text. recall.recall returns drawer
# entries under the record's header, and test_recall_header_is_the_record
# pins that header.
OPAQUE = {"recall.recall"}
LETTER = re.compile(r"[A-Za-z]")
# The function that does each perform record's work today (F9).
ACTIONS = {
    "memory-recall": "plugin/memory/recall.py:recall",
    "memory-recall-skipped": "plugin/memory/gate.py:time_left",
    "memory-not-set-up": "plugin/checks/25-memory-session.py:main",
    "memory-restarted": "plugin/memory/gate.py:open_hub",
    "memory-down-session": "plugin/memory/recovery.py:instructions",
    "memory-proxy-session": "plugin/memory/recovery.py:instructions",
    "memory-bug-researcher": "plugin/checks/30-memory-claim.py:bug_line",
}
FORBIDS = {"memory-down-block", "memory-down-proxy", "memory-close-save"}
CLAIM = "command \\bbd\\s+update\\b[^\\n]*--claim"
CLOSE_MATCH = "command \\bbd\\s+close\\b"

# --- main's literal text, copied verbatim before the move ----------------

OLD_SKIPPED = ("Recall was skipped to stay inside the check's time limit. "
               "Run /recall <topic> to pull it in.")
OLD_NOT_SET_UP = ("Memory isn't set up on this machine (no MemPalace hub), so "
                  "tasks run without it. To set it up, follow "
                  "memory-server/docs/upstream-hub.md section 1 in the loom "
                  "repo.")
OLD_HEADER = ("Memory for {label}, from MemPalace. Each entry is dated. Check "
              "one against the code or the record before acting on it. Full "
              "text: mempalace_get_drawer with its id.")
OLD_BUG_LINE = ("Bead %s is a bug. Before you design the fix, dispatch the "
                "bug-family-researcher agent to find prior art for its "
                "family.")
OLD_DENY = ("Save what bead {id} taught before closing it, with "
            "mempalace_add_drawer or mempalace_kg_add. If nothing is worth "
            "keeping, close it with --reason \"Memory: nothing to save, "
            "<why>\". Rules: .claude/rules/loom-process.md, What to save.")
OLD_RESTART_TEXT = "systemctl --user restart mempalace-hub.service"
OLD_RUNBOOK = "memory-server/docs/upstream-hub.md"


def old_restarted(was):
    return (f"MemPalace was down ({was}). Loom restarted "
            "mempalace-hub.service and it's back.")


def old_instructions(st):
    if st.state != "down":
        return ""
    lines = [f"MemPalace is down: {st.detail}."]
    if not recovery._fat_only(st):
        lines += [
            "1. systemctl --user status mempalace-hub.service",
            "2. journalctl --user -u mempalace-hub.service -n 100 --no-pager",
            f"3. {OLD_RESTART_TEXT}",
            f"4. The hub runbook is {OLD_RUNBOOK} in the loom repo. "
            "Section 2 lists the four config traps, and section 3 the full "
            "checks.",
        ]
    for p in st.fat:
        lines.append(
            f"A MemPalace proxy fell back to local mode (pid {p.pid}, "
            f"{round(p.rss_kb / 1024)} MB, session in {p.cwd}). "
            "Restart that Claude Code session.")
    return "\n".join(lines)


def old_down_line(st):
    if st.state != "down":
        return ""
    head = (f"MemPalace is down ({st.detail}), and that blocks tasks until "
            "it's fixed.")
    if recovery._fat_only(st) and st.fat:
        return (f"{head} Restart the Claude Code session in {st.fat[0].cwd}. "
                "Rules: .claude/rules/loom-process.md, When memory is down.")
    return (f"{head} Try {OLD_RESTART_TEXT}, and if it stays down see "
            f"{OLD_RUNBOOK} in the loom repo.")


def _rules():
    with open(MEMORY_JSON, encoding="utf-8") as f:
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
    """The memory check whose header this boundary entry matches, or None."""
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


def _load_check(rel):
    """A check file's module, for its functions, with main never run."""
    path = os.path.join(ROOT, rel)
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    # Keep imports, assignments and defs. Drop the try: main() tail.
    tree.body = [n for n in tree.body if not isinstance(n, (ast.Try, ast.Expr))]
    mod = type(sys)("check_" + os.path.basename(rel).split("-")[0])
    mod.__file__ = path
    exec(compile(tree, path, "exec"), mod.__dict__)
    return mod


# --- the emit scan -------------------------------------------------------

def is_rulebook_text(call):
    f = call.func
    return (isinstance(f, ast.Attribute) and f.attr == "text"
            and isinstance(f.value, ast.Name) and f.value.id == "rulebook")


def _assigns(stmts):
    """name -> value nodes assigned in STMTS, outside nested functions.

    x.append(v) counts as an assignment to x, so a list of lines is followed."""
    out = {}

    def visit(n):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                          ast.ClassDef, ast.Lambda)):
            return
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    out.setdefault(t.id, []).append(n.value)
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and n.value:
            if isinstance(n.target, ast.Name):
                out.setdefault(n.target.id, []).append(n.value)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and n.func.attr == "append" \
                and isinstance(n.func.value, ast.Name):
            out.setdefault(n.func.value.id, []).extend(n.args)
        for c in ast.iter_child_nodes(n):
            visit(c)

    for s in stmts:
        visit(s)
    return out


class Module:
    def __init__(self, rel):
        self.rel = rel
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            self.tree = ast.parse(f.read())
        self.funcs = {n.name: n for n in self.tree.body
                      if isinstance(n, ast.FunctionDef)}
        self.top = _assigns([s for s in self.tree.body if not isinstance(
            s, (ast.FunctionDef, ast.ClassDef))])


class Scan:
    """Find literal text that reaches an emitter without a rule record."""

    def __init__(self):
        self.mods = {k: Module(v) for k, v in MODULES.items()}
        self.leaks = []
        self.calls = []

    def emitted(self, node, mod, scope, seen):
        if isinstance(node, ast.Call):
            if is_rulebook_text(node):
                for k in node.keywords:
                    self.emitted(k.value, mod, scope, seen)
                return
            f = node.func
            target = None
            if isinstance(f, ast.Name) and f.id in mod.funcs:
                target = (mod, f.id)
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) \
                    and f.value.id in self.mods:
                qual = "%s.%s" % (f.value.id, f.attr)
                if qual in OPAQUE:
                    return
                m = self.mods[f.value.id]
                if f.attr in m.funcs:
                    target = (m, f.attr)
            if target:
                m, name = target
                if (m.rel, name) in seen:
                    return
                seen = seen | {(m.rel, name)}
                fn = m.funcs[name]
                fscope = _assigns(fn.body)
                for r in ast.walk(fn):
                    if isinstance(r, ast.Return) and r.value is not None:
                        self.emitted(r.value, m, fscope, seen)
                return
            if isinstance(f, ast.Attribute):
                # A str method such as "x".join(...) or .format(...).
                self.emitted(f.value, mod, scope, seen)
                for a in node.args:
                    self.emitted(a, mod, scope, seen)
            return
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str) and LETTER.search(node.value):
                self.leaks.append("%s:%d: %r" % (mod.rel, node.lineno,
                                                 node.value[:60]))
            return
        if isinstance(node, ast.Name):
            key = (mod.rel, "name", node.id, id(scope))
            if key in seen:
                return
            seen = seen | {key}
            for v in scope.get(node.id, []) + (
                    mod.top.get(node.id, []) if scope is not mod.top else []):
                self.emitted(v, mod, scope if node.id in scope else mod.top,
                             seen)
            return
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id in self.mods:
            m = self.mods[node.value.id]
            for v in m.top.get(node.attr, []):
                self.emitted(v, m, m.top, seen)
            return
        for c in ast.iter_child_nodes(node):
            self.emitted(c, mod, scope, seen)

    @staticmethod
    def emitter_args(call):
        f = call.func
        if isinstance(f, ast.Name) and f.id in ("print", "say"):
            return call.args
        if isinstance(f, ast.Attribute) and f.attr == "write" \
                and isinstance(f.value, ast.Attribute) \
                and f.value.attr == "stderr":
            return call.args
        return None

    def scan_file(self, mod):
        scopes = [(mod.top, [s for s in mod.tree.body if not isinstance(
            s, (ast.FunctionDef, ast.ClassDef))])]
        for fn in ast.walk(mod.tree):
            if isinstance(fn, ast.FunctionDef):
                scopes.append((_assigns(fn.body), fn.body))
        for scope, stmts in scopes:
            for s in stmts:
                for n in ast.walk(s):
                    if not isinstance(n, ast.Call):
                        continue
                    args = self.emitter_args(n)
                    if args is None:
                        continue
                    for a in args:
                        self.emitted(a, mod, scope, frozenset())
        for n in ast.walk(mod.tree):
            if isinstance(n, ast.Call) and is_rulebook_text(n):
                self.calls.append((mod.rel, n))

    def run(self):
        for rel in CHECKS.values():
            self.scan_file(Module(rel))
        for m in self.mods.values():
            self.scan_file(m)
        return self


class RecordsTest(unittest.TestCase):
    def setUp(self):
        self.records = rulebook.RECORDS

    def test_records_load(self):
        known = ruleset.known_requirements(REQUIREMENTS)
        self.assertEqual(ruleset.problems(_rules(), known), [])
        self.assertEqual(list(self.records), [r["id"] for r in _rules()])

    def test_ten_records_all_watch(self):
        recs = ruleset.load_area(MEMORY_JSON)
        self.assertEqual(len(recs), 10)
        self.assertEqual({r["mode"] for r in recs.values()}, {"watch"})
        self.assertEqual({r["portable"] for r in recs.values()}, {True})
        for r in recs.values():
            self.assertTrue(r["why"].strip(), r["id"])

    def test_duties(self):
        for rid, r in self.records.items():
            want = "forbid" if rid in FORBIDS else "perform"
            self.assertEqual(r["duty"], want, rid)

    def test_boundaries_match_check_headers(self):
        reached = set()
        for r in self.records.values():
            for b in r["boundary"]:
                name = _check_for(b)
                self.assertIsNotNone(name, "%s: %r" % (r["id"], b))
                reached.add(name)
                if r["duty"] == "forbid":
                    self.assertEqual(b.get("replaces"), name, r["id"])
                else:
                    self.assertNotIn("replaces", b, r["id"])
            self.assertNotIn("replaces", r, r["id"])
        self.assertEqual(reached, set(CHECKS))

    def test_boundary_sets(self):
        session = {"at": "session-start", "tool": None, "match": None}
        claim = {"at": "tool", "tool": "Bash", "match": CLAIM}
        skill = {"at": "tool", "tool": "Skill", "match": None}
        close = {"at": "tool", "tool": "Bash", "match": CLOSE_MATCH}
        want = {
            "memory-recall": [session, claim, skill],
            "memory-recall-skipped": [session, claim, skill],
            "memory-not-set-up": [session],
            "memory-restarted": [session, claim, skill, close],
            "memory-down-block": [claim, skill, close],
            "memory-down-proxy": [claim, skill, close],
            "memory-down-session": [session],
            "memory-proxy-session": [session],
            "memory-bug-researcher": [claim],
            "memory-close-save": [close],
        }
        for rid, bnd in want.items():
            got = [{k: v for k, v in b.items() if k != "replaces"}
                   for b in self.records[rid]["boundary"]]
            self.assertEqual(got, bnd, rid)

    def test_actions_name_the_function_that_does_the_work(self):
        got = {rid: r["action"] for rid, r in self.records.items()
               if "action" in r}
        self.assertEqual(got, ACTIONS)

    def test_requirements_are_known(self):
        known = ruleset.known_requirements(REQUIREMENTS)
        for r in self.records.values():
            for q in r["requirements"]:
                self.assertIn(q, known, r["id"])

    def test_restart_route_is_the_command_recovery_runs(self):
        cmd = " ".join(recovery.RESTART)
        self.assertIn(cmd, self.records["memory-down-block"]["route"])
        self.assertIn(cmd, self.records["memory-down-session"]["route"])

    def test_recall_header_is_the_record(self):
        out = recall.render([{"drawer_id": "d1", "text": "x"}], "bead b")
        self.assertTrue(out.startswith(
            rulebook.text("memory-recall", label="bead b") + "\n"))

    def test_rulebook_uses_the_rulesys_loader(self):
        self.assertIs(rulebook.ruleset, ruleset)


class ByteIdenticalTest(unittest.TestCase):
    """Each message renders to the literal it replaced on main."""

    def test_messages_byte_identical_to_main(self):
        self.assertEqual(rulebook.text("memory-close-save", id="loom-1"),
            'Save what bead loom-1 taught before closing it, with mempalace_add_drawer or '
            'mempalace_kg_add. If nothing is worth keeping, close it with --reason '
            '"Memory: nothing to save, <why>". Rules: .claude/rules/loom-process.md, What to save.')
        self.assertEqual(rulebook.text("memory-close-save", id="loom-1"),
                         OLD_DENY.format(id="loom-1"))
        self.assertEqual(rulebook.text("memory-recall-skipped"), OLD_SKIPPED)
        self.assertEqual(rulebook.text("memory-not-set-up"), OLD_NOT_SET_UP)
        for label in ("bead loom-1", "a bead in flight", "the {topic}"):
            self.assertEqual(rulebook.text("memory-recall", label=label),
                             OLD_HEADER.format(label=label))
        self.assertEqual(rulebook.text("memory-restarted", was="no hub"),
                         old_restarted("no hub"))
        self.assertEqual(rulebook.text("memory-bug-researcher", id="loom-a"),
                         OLD_BUG_LINE % "loom-a")

    def test_module_constants_match_main(self):
        self.assertEqual(gate.SKIPPED, OLD_SKIPPED)
        self.assertEqual(gate.NOT_SET_UP, OLD_NOT_SET_UP)

    def statuses(self):
        fat = [hub.Proxy(4242, 230000, "/some/where"),
               hub.Proxy(77, 61000, "/else")]
        return [
            hub.Status("ok", "hub healthy"),
            hub.Status("not_set_up", "no hub"),
            hub.Status("down", "no serverinfo.json"),
            hub.Status("down", "health check failed", fat=fat[:1]),
            hub.Status("down", "fat mempalace-mcp proxy running (pid 4242)",
                       fat=fat[:1]),
            hub.Status("down", "fat mempalace-mcp proxy running (pid 4242, 77)",
                       fat=fat),
            hub.Status("down", "fat mempalace-mcp proxy running (pid 1)"),
        ]

    def test_instructions_match_main(self):
        for st in self.statuses():
            self.assertEqual(recovery.instructions(st), old_instructions(st),
                             st.detail)

    def test_down_line_matches_main(self):
        for st in self.statuses():
            self.assertEqual(recovery.down_line(st), old_down_line(st),
                             st.detail)

    def test_restart_line_matches_main(self):
        said = []
        down = hub.Status("down", "no serverinfo.json")
        with mock.patch.object(hub, "status", return_value=down), \
                mock.patch.object(recovery, "recover",
                                  return_value=(hub.Status("ok", "ok"), True)):
            gate.open_hub(say=said.append)
        self.assertEqual(said, [old_restarted("no serverinfo.json")])

    def test_recall_render_matches_main(self):
        out = recall.render([{"drawer_id": "d1", "text": "x"}], "bead b")
        self.assertEqual(out.split("\n")[0], OLD_HEADER.format(label="bead b"))

    def test_bug_line_matches_main(self):
        mod = _load_check(CHECKS["memory-claim"])
        for bead in ("loom-a", "loom- spaced\tid", "x" * 120):
            self.assertEqual(mod.bug_line({"issue_type": "bug"}, bead),
                             OLD_BUG_LINE % " ".join(bead.split())[:80])
        self.assertIsNone(mod.bug_line({"issue_type": "task"}, "loom-a"))

    def test_close_deny_matches_main(self):
        src = open(CLOSE, encoding="utf-8").read()
        self.assertNotIn("DENY =", src)
        self.assertIn('rulebook.text("memory-close-save", id=missing)', src)


class EmitTest(unittest.TestCase):
    def test_no_check_emits_text_outside_a_record(self):
        scan = Scan().run()
        self.assertEqual(scan.leaks, [], "message text that isn't in "
                         "plugin/rules/memory.json")

    def test_every_rulebook_call_names_a_real_message(self):
        used = set()
        for rel, call in Scan().run().calls:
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
                 for k in rec["messages"]}
        self.assertEqual(every - used, set(), "records no check emits")


# --- evaluating the conditions -------------------------------------------

def _logger():
    spec = importlib.util.spec_from_file_location("t7_event_log", LOGGER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SID = "sess-7"
SAVE_TOOL = "mcp__mempalace__mempalace_add_drawer"


class EvalBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.root, ".git"))
        p = mock.patch.dict(os.environ, {
            "LOOM_EVENT_LOG_DIR": os.path.join(self.tmp.name, "events")})
        p.start()
        self.addCleanup(p.stop)
        self.logger = _logger()
        self.base = facts.event_log_base(self.root)
        self.n = 0

    def log(self, payload):
        self.n += 1
        full = {"session_id": SID, "cwd": self.root}
        full.update(payload)
        self.logger.append(self.logger.record(
            full, "2026-12-16T10:00:%02d.000000Z" % self.n), self.base)

    def evaluate(self, rid, payload, past=(), seed=None, mode="enforce"):
        """Decide record RID for PAYLOAD after the PAST payloads.

        SEED maps (probe, args) to a result. The record runs in enforce mode
        by default, so a probe that's unknown in watch mode can be seeded."""
        for p in past:
            self.log(p)
        self.log(payload)
        rec = dict(rulebook.RECORDS[rid], mode=mode)
        fb = facts.FactBase(facts.read_events(self.base, SID),
                            dict(payload, session_id=SID), self.root)
        cache = {}
        for (name, args), val in (seed or {}).items():
            cache[probes._key(name, list(args))] = val
        ctx = engine.Ctx(payload.get("hook_event_name"), payload, self.root,
                         "k", time.monotonic())
        return engine.evaluate(rec, ctx, fb, cache)


def bash(command, tuid="cur"):
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_input": {"command": command}, "tool_use_id": tuid}


def skill(name, tuid="cur"):
    return {"hook_event_name": "PreToolUse", "tool_name": "Skill",
            "tool_input": {"skill": name, "args": "x"}, "tool_use_id": tuid}


START = {"hook_event_name": "SessionStart", "source": "startup"}


class ConditionTest(EvalBase):
    def test_down_block_fires_on_claim_brainstorm_and_close(self):
        seed = {("hub_down", ()): True, ("proxy_fallback_only", ()): False}
        for p in (bash("bd update loom-1 --claim"),
                  skill("superpowers:brainstorming"), bash("bd close loom-1")):
            d = self.evaluate("memory-down-block", p, seed=seed)
            self.assertIs(d.fired, True, p)

    def test_down_block_quiet_when_up_or_proxy_only_or_other_skill(self):
        claim = bash("bd update loom-1 --claim")
        d = self.evaluate("memory-down-block", claim, seed={
            ("hub_down", ()): False, ("proxy_fallback_only", ()): False})
        self.assertIs(d.fired, False)
        d = self.evaluate("memory-down-block", claim, seed={
            ("hub_down", ()): True, ("proxy_fallback_only", ()): True})
        self.assertIs(d.fired, False)
        d = self.evaluate("memory-down-block", skill("other:thing"), seed={
            ("hub_down", ()): True, ("proxy_fallback_only", ()): False})
        self.assertIs(d.fired, False)

    def test_down_proxy_fires_only_for_proxy_only(self):
        claim = bash("bd update loom-1 --claim")
        d = self.evaluate("memory-down-proxy", claim, seed={
            ("hub_down", ()): True, ("proxy_fallback_only", ()): True})
        self.assertIs(d.fired, True)
        d = self.evaluate("memory-down-proxy", claim, seed={
            ("hub_down", ()): True, ("proxy_fallback_only", ()): False})
        self.assertIs(d.fired, False)

    def test_recall_binds_the_claim_and_runs_at_session_start(self):
        d = self.evaluate("memory-recall", bash("bd update loom-1 --claim"),
                          seed={("hub_up", ()): True,
                                ("recall_found", ("loom-1",)): True})
        self.assertIs(d.fired, True)
        self.assertEqual(d.bindings, [{"B": "loom-1"}])
        d = self.evaluate("memory-recall", START,
                          seed={("hub_up", ()): True,
                                ("recall_found", (None,)): True})
        self.assertIs(d.fired, True)
        d = self.evaluate("memory-recall", skill("other:thing"),
                          seed={("hub_up", ()): True,
                                ("recall_found", (None,)): True})
        self.assertIs(d.fired, False)

    def test_recall_found_is_unknown_in_watch(self):
        d = self.evaluate("memory-recall", START, mode="watch",
                          seed={("hub_up", ()): True})
        self.assertIsNone(d.fired)

    def test_bug_researcher_binds_the_claim(self):
        d = self.evaluate("memory-bug-researcher",
                          bash("bd update loom-2 --claim"),
                          seed={("bug_bead", ("loom-2",)): True})
        self.assertIs(d.fired, True)
        self.assertEqual(d.bindings, [{"B": "loom-2"}])

    def test_single_probe_records(self):
        for rid, probe in (("memory-not-set-up", "hub_not_set_up"),
                           ("memory-restarted", "hub_restarted"),
                           ("memory-down-session", "hub_down"),
                           ("memory-proxy-session", "proxy_fallback")):
            self.assertIs(self.evaluate(rid, START, seed={
                (probe, ()): True}).fired, True, rid)
            self.assertIs(self.evaluate(rid, START, seed={
                (probe, ()): False}).fired, False, rid)

    def test_recall_skipped_ignores_other_skills_without_a_hub_read(self):
        with mock.patch.object(hub, "status") as st:
            d = self.evaluate("memory-recall-skipped", skill("other:thing"),
                              mode="watch")
        self.assertIs(d.fired, False)
        st.assert_not_called()

    def test_recall_skipped_fires_on_claim_and_brainstorm(self):
        seed = {("hub_up", ()): True, ("recall_budget_short", ()): True}
        for p in (bash("bd update loom-1 --claim"),
                  skill("superpowers:brainstorming")):
            self.assertIs(self.evaluate("memory-recall-skipped", p,
                                        seed=seed).fired, True, p)

    def test_recall_skipped(self):
        seed = {("hub_up", ()): True, ("recall_budget_short", ()): True}
        self.assertIs(self.evaluate("memory-recall-skipped", START,
                                    seed=seed).fired, True)
        seed[("recall_budget_short", ())] = False
        self.assertIs(self.evaluate("memory-recall-skipped", START,
                                    seed=seed).fired, False)

    def test_every_condition_explains(self):
        for rid, r in rulebook.RECORDS.items():
            why = cond.explain(r["condition"], probes.words())
            self.assertTrue(why.startswith("fires when "), rid)
        why = cond.explain(rulebook.RECORDS["memory-close-save"]["condition"],
                           probes.words())
        self.assertTrue(why.startswith("fires when the call closes B"), why)
        self.assertIn("the hub is up", why)


# --- check 32 against the close rule, replayed --------------------------

T0 = "2026-12-16T09:00:00.000Z"
T1 = "2026-12-16T09:01:00.000Z"
T2 = "2026-12-16T09:05:00.000Z"


def asst(ts, blocks):
    return {"type": "assistant", "timestamp": ts, "isSidechain": False,
            "message": {"content": blocks}}


def tool(name, inp):
    return {"type": "tool_use", "name": name, "input": inp}


class ReplayTest(EvalBase):
    """The same session, replayed to check 32 and to memory-close-save."""

    def setUp(self):
        super().setUp()
        t = self.tmp.name
        self.home = os.path.join(t, "home")
        self.bin = os.path.join(t, "bin")
        self.proc = os.path.join(t, "proc")
        for d in (self.home, self.bin, self.proc):
            os.makedirs(d)
        for name in ("cat", "sleep", "cp", "mkdir"):
            real = shutil.which(name)
            if real:
                os.symlink(real, os.path.join(self.bin, name))
        self.fake = fakehub.FakeHub()
        self.addCleanup(self.fake.stop)
        fakehub.write_home(self.home, port=self.fake.port)

    def old(self, steps, close):
        """Check 32's decision: deny or pass."""
        entries = [asst(T0, [{"type": "text", "text": "hi"}])]
        for kind, arg in steps:
            if kind == "claim":
                entries.append(asst(T1, [tool("Bash", {
                    "command": "bd update %s --claim" % arg})]))
            elif kind == "save":
                entries.append(asst(T2, [tool(SAVE_TOOL, {})]))
        path = os.path.join(self.tmp.name, "t.jsonl")
        with open(path, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
        env = {"HOME": self.home, "PATH": self.bin,
               "LOOM_REPO_ROOT": self.root, "LOOM_MEMORY_PROC": self.proc,
               "LOOM_TRANSCRIPT": path}
        r = subprocess.run([sys.executable, "-I", CLOSE],
                           input=json.dumps(bash(close)), capture_output=True,
                           text=True, env=env, timeout=30)
        return {0: "pass", 2: "deny"}[r.returncode]

    def new(self, steps, close):
        """The record's decision in watch mode, with the hub up."""
        past = []
        for i, (kind, arg) in enumerate(steps):
            if kind == "claim":
                past.append(bash("bd update %s --claim" % arg, "t%d" % i))
            elif kind == "save":
                past.append({"hook_event_name": "PreToolUse",
                             "tool_name": SAVE_TOOL, "tool_input": {},
                             "tool_use_id": "s%d" % i})
        d = self.evaluate("memory-close-save", bash(close), past=past,
                          seed={("hub_up", ()): True}, mode="watch")
        return d.fired

    def test_watch_agrees_with_check_32_on_replayed_closes(self):
        cases = [
            ([("claim", "loom-1"), ("save", None)], "bd close loom-1",
             "pass", False),
            ([("claim", "loom-1")], "bd close loom-1", "deny", True),
            ([("claim", "loom-1")],
             'bd close loom-1 --reason "Memory: nothing to save, a typo"',
             "pass", False),
        ]
        for steps, close, old, fired in cases:
            with self.subTest(close=close, steps=steps):
                self.assertEqual(self.old(steps, close), old)
                self.assertIs(self.new(steps, close), fired)
                # Fresh log for the next case.
                self.setUp_log()

    def setUp_log(self):
        for suffix in (".jsonl", ".jsonl.1"):
            try:
                os.remove(self.base + suffix)
            except OSError:
                pass


class InstalledLayoutTest(ReplayTest):
    """Claude Code installs the plugin folder alone, with no repo around it.

    RED: INVARIANT: with plugin/ copied by itself into an empty folder, the
    memory records load, every rule area validates, and check 32 still
    denies a close with no save."""

    def setUp(self):
        super().setUp()
        self.cache = os.path.join(self.tmp.name, "cache", "loom-plugin")
        shutil.copytree(os.path.join(ROOT, "plugin"), self.cache,
                        ignore=shutil.ignore_patterns("__pycache__"))

    def py(self, code):
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", "")}
        return subprocess.run([sys.executable, "-I", "-c", code],
                              capture_output=True, text=True, env=env,
                              cwd=self.tmp.name, timeout=30)

    def test_copy_has_no_repo_around_it(self):
        parent = os.path.dirname(self.cache)
        self.assertEqual(os.listdir(parent), ["loom-plugin"])

    def test_memory_records_load_from_the_copy(self):
        r = self.py("import sys; sys.path.insert(0, %r)\n"
                    "from memory import gate, rulebook\n"
                    "print(rulebook.ruleset.__file__)\n"
                    "print(len(rulebook.RECORDS))\n"
                    "print(gate.SKIPPED)" % self.cache)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertTrue(lines[0].startswith(self.cache), lines[0])
        self.assertEqual(lines[1:], ["10", OLD_SKIPPED])

    def test_every_area_validates_from_the_copy(self):
        r = self.py("import sys; sys.path.insert(0, %r)\n"
                    "from rulesys import ruleset\n"
                    "print(sorted(ruleset.load_all()))" % self.cache)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("memory-close-save", r.stdout)
        self.assertIn("handoff-before-compact", r.stdout)

    def test_close_save_deny_fires_from_the_copy(self):
        global CLOSE
        real = CLOSE
        CLOSE = os.path.join(self.cache, "checks", "32-memory-close.py")
        try:
            self.assertEqual(self.old([("claim", "loom-1")],
                                      "bd close loom-1"), "deny")
            self.assertEqual(self.old([("claim", "loom-1"), ("save", None)],
                                      "bd close loom-1"), "pass")
        finally:
            CLOSE = real


class ValidatorTest(unittest.TestCase):
    def setUp(self):
        self.good = copy.deepcopy(rulebook.RECORDS["memory-close-save"])

    def test_good_record_passes(self):
        self.assertEqual(ruleset.problems([self.good]), [])

    def test_a_missing_field_fails(self):
        for f in ruleset.FIELDS:
            rec = copy.deepcopy(self.good)
            del rec[f]
            self.assertTrue(ruleset.problems([rec]), f)

    def test_a_block_message_without_route_or_pointer_fails(self):
        self.good["messages"]["main"] = "Save what bead {id} taught."
        self.assertTrue(ruleset.problems([self.good]))

    def test_a_perform_record_without_its_function_fails(self):
        rec = copy.deepcopy(rulebook.RECORDS["memory-recall"])
        rec["action"] = "plugin/memory/recall.py:no_such_function"
        self.assertTrue(ruleset.problems([rec]))


if __name__ == "__main__":
    unittest.main()
