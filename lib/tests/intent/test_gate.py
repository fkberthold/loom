import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "plugin", "intent"))

import gate  # noqa: E402

CHECK = os.path.join(ROOT, "plugin", "checks", "10-intent-apply-gate.py")
DAY = "2026-11-29"
TEXT1 = "When a SKILL searches memory, the SKILL shall request twice the drawers it needs."
TEXT2 = "The MEMORY HUB shall listen on port 8765."
TEXT3 = "If the MEMORY HUB is down, then the SKILL shall report the failure."
BASH_DENY = ("Change .claude/requirements.yaml with Edit or Write so the apply "
             "gate can check the owner's replies. Read it with Read.")


def ts(hour, minute=0, day=29):
    """An ISO timestamp at local wall-clock time, so local dates line up."""
    return datetime(2026, 11, day, hour, minute).astimezone().isoformat()


def human(text, at, **extra):
    e = {"type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
         "timestamp": at, "isSidechain": False,
         "message": {"role": "user", "content": text}}
    e.update(extra)
    return e


def assistant(text, at, **extra):
    e = {"type": "assistant", "timestamp": at, "isSidechain": False,
         "message": {"role": "assistant",
                     "content": [{"type": "text", "text": text}]}}
    e.update(extra)
    return e


def propose(rev=1):
    return {"rev": rev, "date": DAY, "change": "propose", "reason": "seed"}


def entry(change, rev=1, reply="Accept.", date=DAY, **extra):
    e = {"date": date, "change": change, "reason": "review"}
    if rev is not None:
        e["rev"] = rev
    if reply is not None:
        e["reply"] = {"text": reply, "date": date}
    e.update(extra)
    return e


def item(n, status="proposed", text=TEXT1, rev=1, history=None, project="loom", **extra):
    it = {"id": "%s-REQ-%d" % (project, n), "type": "ears", "status": status,
          "rev": rev, "text": text, "verify": "none",
          "history": history if history is not None else [propose()]}
    if status != "proposed":
        it.setdefault("source", "agreed")
        it.setdefault("anchor", {"quote": "q", "date": DAY, "where": "chat"})
    it.update(extra)
    return it


def term(name, status="proposed", definition="A thing.", history=None):
    return {"term": name, "status": status, "definition": definition,
            "history": history if history is not None else
            [{"date": DAY, "change": "propose", "reason": "seed"}]}


def record(items=(), terms=()):
    return {"project": "loom", "budget": 40, "glossary": list(terms),
            "requirements": list(items)}


def active(n, text=TEXT1, rev=1, **extra):
    return item(n, "active", text=text, rev=rev,
                history=[propose(), entry("activate", rev=1)], **extra)


class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = os.path.join(self.tmp.name, "t.jsonl")

    def transcript(self, *entries):
        with open(self.t, "w") as f:
            f.write(json.dumps(human("Let's review the batch.", ts(9))) + "\n")
            for e in entries:
                f.write(json.dumps(e) + "\n")
        return self.t

    def activation(self, reply="Accept."):
        before = record([item(1)])
        after = record([item(1, "active", history=[propose(), entry("activate", reply=reply)])])
        changes = gate.binding_changes(before, after)
        self.assertEqual(len(changes), 1)
        return changes[0]

    def test_proposed_items_pass(self):
        after = record([item(1), item(2, text=TEXT2), item(3, text=TEXT3)],
                       [term("SKILL"), term("MEMORY HUB")])
        self.assertEqual(gate.binding_changes({}, after), [])
        self.assertEqual(gate.binding_changes(record(), after), [])

    def test_activate_with_reply_passes(self):
        c = self.activation()
        self.assertEqual((c.kind, c.key, c.needle), ("activate", "loom-REQ-1", TEXT1))
        self.assertEqual(c.entry["change"], "activate")
        t = self.transcript(assistant("1. Proposal: " + TEXT1, ts(10)),
                            human("Accept.", ts(10, 5)))
        self.assertIsNone(gate.verify(c, t))

    def test_activate_without_showing_denied(self):
        c = self.activation()
        t = self.transcript(human("Accept.", ts(10, 5)))
        line = gate.verify(c, t)
        self.assertIsNotNone(line)
        self.assertIn("loom-REQ-1", line)
        self.assertIn("record their reply word for word", line)
        self.assertNotIn("\n", line)

    def test_reply_before_showing_denied(self):
        c = self.activation()
        t = self.transcript(human("Accept.", ts(10)),
                            assistant("Proposal: " + TEXT1, ts(10, 5)))
        line = gate.verify(c, t)
        self.assertIsNotNone(line)
        self.assertIn("loom-REQ-1", line)

    def test_reply_by_assistant_denied(self):
        c = self.activation()
        t = self.transcript(assistant("Proposal: " + TEXT1, ts(10)),
                            assistant("Accept.", ts(10, 5)))
        line = gate.verify(c, t)
        self.assertIsNotNone(line)
        self.assertIn("loom-REQ-1", line)
        self.assertNotIn("format", line)

    def test_reply_on_other_date_denied(self):
        c = self.activation()
        t = self.transcript(assistant("Proposal: " + TEXT1, ts(10, day=28)),
                            human("Accept.", ts(10, 5, day=28)))
        self.assertIsNotNone(gate.verify(c, t))

    def test_unreadable_transcript_format_denied(self):
        c = self.activation()
        with open(self.t, "w") as f:
            f.write(json.dumps({"type": "user", "timestamp": ts(10),
                                "message": {"content": "Accept."}}) + "\n")
        self.assertEqual(gate.verify(c, self.t),
                         "Loom can't read this transcript's format, so the "
                         "apply gate can't verify replies.")
        self.assertIsNotNone(gate.verify(c, ""))

    def test_entry_without_reply_denied(self):
        before = record([item(1)])
        after = record([item(1, "active", history=[propose(), entry("activate", reply=None)])])
        c = gate.binding_changes(before, after)[0]
        t = self.transcript(assistant(TEXT1, ts(10)), human("Accept.", ts(10, 5)))
        line = gate.verify(c, t)
        self.assertIsNotNone(line)
        self.assertIn("loom-REQ-1", line)

    def test_update_needs_rev_bump(self):
        before = record([active(1)])
        changed = active(1, text=TEXT1.replace("twice", "three times"))
        changed["history"].append(entry("update", rev=1))
        with self.assertRaises(gate.GateDeny) as cm:
            gate.binding_changes(before, record([changed]))
        self.assertIn("loom-REQ-1", cm.exception.line)
        self.assertIn("rev", cm.exception.line)

    def test_update_text_needle_is_new_text(self):
        new = TEXT1.replace("twice", "three times")
        before = record([active(1)])
        after = record([active(1, text=new, rev=2)])
        after["requirements"][0]["history"].append(entry("update", rev=2))
        c = gate.binding_changes(before, after)[0]
        self.assertEqual((c.kind, c.needle), ("update", new))

    def test_update_clarifies_needs_id_rev_shown(self):
        parent = active(1)
        child = active(2, text="Given a SKILL that needs 5 drawers", type="bdd",
                       clarifies=["loom-REQ-1@1"])
        after_child = copy.deepcopy(child)
        after_child["clarifies"] = ["loom-REQ-1@2"]
        after_child["rev"] = 2
        after_child["history"].append(entry("update", rev=2))
        before = record([parent, child])
        after = record([parent, after_child])
        changes = gate.binding_changes(before, after)
        self.assertEqual(len(changes), 1)
        c = changes[0]
        self.assertEqual((c.kind, c.key, c.needle), ("update", "loom-REQ-2", "loom-REQ-2@2"))
        shown_text = self.transcript(assistant("Given a SKILL that needs 5 drawers", ts(10)),
                                     human("Accept.", ts(10, 5)))
        self.assertIsNotNone(gate.verify(c, shown_text))
        shown_id = self.transcript(assistant("loom-REQ-2@2 now clarifies loom-REQ-1@2.", ts(10)),
                                   human("Accept.", ts(10, 5)))
        self.assertIsNone(gate.verify(c, shown_id))

    def test_retire_needs_reply(self):
        before = record([active(1)])
        gone = active(1)
        gone["status"] = "retired"
        gone["retired"] = {"date": DAY, "reason": "removed", "why": "done"}
        gone["history"].append(entry("retire", rev=1, reply="Retire it.", reason="removed"))
        changes = gate.binding_changes(before, record([gone]))
        self.assertEqual(len(changes), 1)
        c = changes[0]
        self.assertEqual((c.kind, c.needle), ("retire", "loom-REQ-1@1"))
        t = self.transcript(assistant("Retire loom-REQ-1@1?", ts(10)))
        self.assertIsNotNone(gate.verify(c, t))
        t = self.transcript(assistant("Retire loom-REQ-1@1?", ts(10)),
                            human("Retire it.", ts(10, 5)))
        self.assertIsNone(gate.verify(c, t))

    def test_reject_needs_none(self):
        before = record([item(1)])
        rejected = item(1, "retired", history=[propose(), entry("retire", rev=None, reply="No.", reason="rejected")],
                        retired={"date": DAY, "reason": "rejected", "why": "No."})
        rejected.pop("source")
        rejected.pop("anchor")
        self.assertEqual(gate.binding_changes(before, record([rejected])), [])

    def test_removal_denied(self):
        with self.assertRaises(gate.GateDeny) as cm:
            gate.binding_changes(record([item(1)]), record([]))
        self.assertIn("loom-REQ-1", cm.exception.line)
        with self.assertRaises(gate.GateDeny) as cm:
            gate.binding_changes(record([], [term("SKILL")]), record([]))
        self.assertIn("SKILL", cm.exception.line)

    def test_duplicate_key_denied(self):
        with self.assertRaises(gate.GateDeny) as cm:
            gate.binding_changes({}, record([item(1), item(1, text=TEXT2)]))
        self.assertIn("loom-REQ-1", cm.exception.line)

    def test_entry_must_be_new_and_match(self):
        before = record([item(1, history=[propose(), entry("activate")])])
        reused = record([item(1, "active", history=[propose(), entry("activate")])])
        with self.assertRaises(gate.GateDeny):
            gate.binding_changes(before, reused)
        for bad in (entry("update"), entry("activate", rev=2), propose()):
            after = record([item(1, "active", history=[propose(), bad])])
            with self.assertRaises(gate.GateDeny) as cm:
                gate.binding_changes(record([item(1)]), after)
            self.assertIn("loom-REQ-1", cm.exception.line)
        after = record([item(1, "active", history=[])])
        with self.assertRaises(gate.GateDeny):
            gate.binding_changes(record([item(1)]), after)

    def test_reinstate_needs_rev_bump(self):
        retired = item(1, "retired", history=[propose(), entry("activate"),
                                              entry("retire", reply="Drop it.")])
        back = copy.deepcopy(retired)
        back["status"] = "active"
        back["history"].append(entry("reinstate", rev=1, reply="Bring it back."))
        with self.assertRaises(gate.GateDeny):
            gate.binding_changes(record([retired]), record([back]))
        back["rev"] = 2
        back["history"][-1]["rev"] = 2
        c = gate.binding_changes(record([retired]), record([back]))[0]
        self.assertEqual((c.kind, c.needle), ("reinstate", TEXT1))

    def test_text_change_on_retire_or_reinstate_needs_text(self):
        new = TEXT1.replace("twice", "three times")
        gone = active(1, text=new)
        gone["status"] = "retired"
        gone["history"].append(entry("retire", rev=1, reply="Retire it."))
        c = gate.binding_changes(record([active(1)]), record([gone]))[0]
        self.assertEqual((c.kind, c.needle), ("retire", new))
        retired = item(1, "retired", history=[propose(), entry("activate"),
                                              entry("retire", reply="Drop it.")])
        back = item(1, "active", text=new, rev=2,
                    history=copy.deepcopy(retired["history"]) + [entry("reinstate", rev=2)])
        c = gate.binding_changes(record([retired]), record([back]))[0]
        self.assertEqual((c.kind, c.needle), ("reinstate", new))

    def test_two_step_text_change_shows_text_on_reinstate(self):
        new = TEXT1.replace("twice", "three times")
        retired = item(1, "retired", history=[propose(), entry("activate"),
                                              entry("retire", reply="Drop it.")])
        edited = copy.deepcopy(retired)
        edited["text"] = new
        self.assertEqual(gate.binding_changes(record([retired]), record([edited])), [])
        back = copy.deepcopy(edited)
        back["status"] = "active"
        back["rev"] = 2
        back["history"].append(entry("reinstate", rev=2, reply="Bring it back."))
        c = gate.binding_changes(record([edited]), record([back]))[0]
        self.assertEqual((c.kind, c.needle), ("reinstate", new))
        t = self.transcript(assistant("Reinstate loom-REQ-1@2?", ts(10)),
                            human("Bring it back.", ts(10, 5)))
        self.assertIsNotNone(gate.verify(c, t))
        hist = [{"date": DAY, "change": "propose", "reason": "seed"},
                {"date": DAY, "change": "retire", "reason": "removed",
                 "reply": {"text": "Drop it.", "date": DAY}}]
        old = term("OLD THING", "retired", "Gone.", copy.deepcopy(hist))
        revived = term("OLD THING", "active", "Gone.", copy.deepcopy(hist) + [
            {"date": DAY, "change": "reinstate", "reason": "back",
             "reply": {"text": "Yes.", "date": DAY}}])
        c = gate.binding_changes(record([], [old]), record([], [revived]))[0]
        self.assertEqual((c.kind, c.needle), ("reinstate", "Gone."))

    def test_item_without_rev_names_it(self):
        after = record([item(1, "active", history=[propose(), entry("activate")])])
        del after["requirements"][0]["rev"]
        with self.assertRaises(gate.GateDeny) as cm:
            gate.binding_changes(record([item(1)]), after)
        self.assertEqual(cm.exception.line, "loom-REQ-1 has no rev. Give it a rev of 1 or more.")

    def test_active_back_to_proposed_denied(self):
        demoted = active(1)
        demoted["status"] = "proposed"
        with self.assertRaises(gate.GateDeny) as cm:
            gate.binding_changes(record([active(1)]), record([demoted]))
        self.assertIn("loom-REQ-1", cm.exception.line)

    def test_verify_and_why_not_binding(self):
        before = record([active(1)])
        after = record([active(1, verify="lib/tests/x.test.sh", why="drawer_x")])
        self.assertEqual(gate.binding_changes(before, after), [])

    def test_term_definition_change_binding(self):
        hist = [{"date": DAY, "change": "propose", "reason": "seed"},
                {"date": DAY, "change": "activate", "reason": "seed",
                 "reply": {"text": "Accept both.", "date": DAY}}]
        before = record([], [term("SKILL", "active", "A markdown file.", copy.deepcopy(hist))])
        new_hist = copy.deepcopy(hist) + [{"date": DAY, "change": "update", "reason": "clearer",
                                           "reply": {"text": "Yes.", "date": DAY}}]
        after = record([], [term("SKILL", "active", "A markdown file Claude loads.", new_hist)])
        changes = gate.binding_changes(before, after)
        self.assertEqual(len(changes), 1)
        c = changes[0]
        self.assertEqual((c.kind, c.key, c.needle), ("update", "SKILL", "A markdown file Claude loads."))
        t = self.transcript(assistant("SKILL: A markdown file Claude loads.", ts(10)),
                            human("Yes.", ts(10, 5)))
        self.assertIsNone(gate.verify(c, t))

    def test_term_retire_needle_is_name(self):
        hist = [{"date": DAY, "change": "propose", "reason": "seed"},
                {"date": DAY, "change": "activate", "reason": "seed",
                 "reply": {"text": "Accept.", "date": DAY}}]
        before = record([], [term("OLD THING", "active", "Gone.", copy.deepcopy(hist))])
        new_hist = copy.deepcopy(hist) + [{"date": DAY, "change": "retire", "reason": "removed",
                                           "reply": {"text": "Drop it.", "date": DAY}}]
        after = record([], [term("OLD THING", "retired", "Gone.", new_hist)])
        c = gate.binding_changes(before, after)[0]
        self.assertEqual((c.kind, c.needle), ("retire", "OLD THING"))

    def test_batch_reply_serves_many(self):
        texts = (TEXT1, TEXT2, TEXT3)
        before = record([item(i + 1, text=t) for i, t in enumerate(texts)])
        after = record([item(i + 1, "active", text=t,
                             history=[propose(), entry("activate", reply="Accept all.")])
                        for i, t in enumerate(texts)])
        changes = gate.binding_changes(before, after)
        self.assertEqual(len(changes), 3)
        shown = "\n".join("%d. loom-REQ-%d@1: %s" % (i + 1, i + 1, t) for i, t in enumerate(texts))
        t = self.transcript(assistant(shown, ts(10)), human("Accept all.", ts(10, 5)))
        for c in changes:
            self.assertIsNone(gate.verify(c, t), c.key)

    def test_compact_summary_reply_ignored(self):
        c = self.activation()
        t = self.transcript(assistant("Proposal: " + TEXT1, ts(10)),
                            human("Accept.", ts(10, 5), isCompactSummary=True))
        self.assertIsNotNone(gate.verify(c, t))

    def test_after_text_edit_multiedit_write(self):
        cur = "a: 1\nb: 2\nc: 2\n"
        self.assertEqual(gate.after_text("Write", {"content": "x: 1\n"}, None), "x: 1\n")
        self.assertEqual(gate.after_text("Write", {"content": "x: 1\n"}, cur), "x: 1\n")
        self.assertEqual(gate.after_text("Edit", {"old_string": "a: 1", "new_string": "a: 9"}, cur),
                         "a: 9\nb: 2\nc: 2\n")
        self.assertEqual(gate.after_text("Edit", {"old_string": ": 2", "new_string": ": 3",
                                                  "replace_all": True}, cur),
                         "a: 1\nb: 3\nc: 3\n")
        self.assertEqual(gate.after_text("MultiEdit", {"edits": [
            {"old_string": "a: 1", "new_string": "a: 5"},
            {"old_string": "a: 5", "new_string": "a: 6"},
            {"old_string": "c: 2", "new_string": "c: 7"}]}, cur), "a: 6\nb: 2\nc: 7\n")
        # missing, duplicated without replace_all, absent old_string
        self.assertIsNone(gate.after_text("Edit", {"old_string": "zzz", "new_string": "y"}, cur))
        self.assertIsNone(gate.after_text("Edit", {"old_string": ": 2", "new_string": ": 3"}, cur))
        self.assertIsNone(gate.after_text("Edit", {"new_string": "y"}, cur))
        self.assertIsNone(gate.after_text("Edit", {"old_string": "", "new_string": "y"}, cur))
        self.assertIsNone(gate.after_text("Edit", {"old_string": "a", "new_string": "y"}, None))
        self.assertIsNone(gate.after_text("MultiEdit", {"edits": [
            {"old_string": "a: 1", "new_string": "a: 5"},
            {"old_string": "a: 1", "new_string": "a: 6"}]}, cur))
        self.assertIsNone(gate.after_text("Write", {}, cur))

    def test_bash_line(self):
        F = ".claude/requirements.yaml"
        for ok in ("cat " + F, "yq '.requirements' " + F, "git add " + F, "git diff " + F,
                   "grep -n REQ " + F, "head -5 " + F, "tail " + F, "wc -l " + F,
                   "git log --oneline -- " + F, "git status " + F,
                   "yq -o=json . " + F, "yq -P . " + F,
                   "cat " + F + " 2>/dev/null", "yq . " + F + " 2>&1 | head",
                   "git add " + F + " && git commit -m 'Ratify batch 1'",
                   "ls && cat " + F, "cat " + F + " >/dev/null",
                   "yq '.requirements | length' " + F,
                   "yq '.requirements[] | select(.status == \"active\") | .id' " + F,
                   "grep -nE 'REQ-(1|2)' " + F,
                   "git commit -m \"Ratify loom-REQ-1; see " + F + "\"",
                   "git add " + F + " && git commit -m \"$(cat <<'EOF'\n"
                   "Ratify batch 1. It doesn't change the rules.\nEOF\n)\""):
            self.assertIsNone(gate.bash_line(ok), ok)
        for bad in ("yq -i '.a = 1' " + F, "yq -Pi '.a = 1' " + F, "yq --inplace '.a=1' " + F,
                    "sed -i s/a/b/ " + F, "git checkout -- " + F, "cat " + F + " > x",
                    "echo >> " + F, "echo x > " + F, "rm " + F, "cp x " + F,
                    "git restore " + F, "git stash push " + F, "python3 fix.py " + F,
                    "yq -s '\"x\"' " + F, "git show HEAD:" + F + " --output=" + F,
                    "ls; tee " + F + " < x", "git commit -m \"$(rm " + F + ")\"",
                    "cat " + F + " 1>/tmp/x", "FOO=1 cat " + F, "./cat " + F,
                    "sed -i s/proposed/active/ " + F + ";", "(echo x > " + F + ")",
                    "yq -i '.a=1' " + F + "&&true", "cat " + F + "\nrm " + F,
                    "cat " + F + " #c\nrm " + F, "cat " + F + ";>" + F,
                    "cat " + F + " &>" + F, "echo `rm " + F + "`",
                    "git commit -m \"a `rm " + F + "` b\"", "cat " + F + " 'unclosed",
                    "cat <<EOF > " + F + "\nx\nEOF", "python3 - <<'EOF'\nrm " + F + "\nEOF",
                    "cat " + F + " >| " + F, "cat " + F + " <(rm " + F + ")"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)

    def test_bash_line_word_containing_the_path(self):
        # loom-luvy final review, I3. A word that holds the path names the
        # record, and commands that can't write a file they name pass.
        F = ".claude/requirements.yaml"
        for ok in ('bd update loom-x --notes "Batch 2 landed in ' + F + '"',
                   'bd create "t" --description "Files: ' + F + '"',
                   'echo "next: edit ' + F + '"',
                   "ls -l " + F, "test -f " + F, "stat " + F, "diff " + F + " /tmp/r.yaml",
                   "cmp " + F + " /tmp/r.yaml",
                   "python3 -I plugin/intent/check.py " + F,
                   "python3 -I plugin/intent/check.py " + F + " --rules .claude/rules/requirements.md",
                   "python3 plugin/intent/check.py " + F,
                   "python3 -I /home/u/loom/plugin/intent/check.py " + F,
                   "python3 -I plugin/intent/generate.py " + F,
                   "python3 -I plugin/intent/generate.py " + F + " --out /tmp/rules.md",
                   "git show HEAD:" + F, "cat ./" + F):
            self.assertIsNone(gate.bash_line(ok), ok)
        for bad in ("python3 -c 'open(\"" + F + "\",\"w\").write(\"\")'",
                    "python3 -c 'import pathlib; pathlib.Path(\"" + F + "\").write_text(\"\")'",
                    "node -e \"require('fs').writeFileSync('" + F + "','')\"",
                    "python3 -I plugin/intent/generate.py x.yaml --out " + F,
                    "python3 -I plugin/intent/generate.py x.yaml --out=" + F,
                    "python3 -I plugin/intent/other.py " + F, "python3 -I -c x " + F,
                    "python -I plugin/intent/check.py " + F,
                    "bd export -o " + F, "bd export --output " + F, "bd export --output=" + F,
                    "echo x > " + F, "printf x >> " + F, "bd show x > " + F,
                    "cp /tmp/x " + F + ".tmp && mv " + F + ".tmp " + F,
                    "perl -pi -e s/a/b/ " + F):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)

    def test_bash_line_pipes_and_substitutions(self):
        # A pipe or a substitution can feed the record into a writer, so every
        # command linked to one that names it must pass (second review, A).
        F = ".claude/requirements.yaml"
        for ok in ("yq '.requirements | length' " + F, "cat " + F + " | head -5",
                   "grep -c active " + F + " | cat", "cat " + F + " 2>&1 | grep -n REQ | head",
                   "git diff " + F + " | cat", "cat " + F + " | wc -l && rm -rf /tmp/x",
                   "cat " + F + "; echo x | sh", "rm /tmp/x || cat " + F,
                   "grep ';' " + F, "cat " + F + " '>' x"):
            self.assertIsNone(gate.bash_line(ok), ok)
        for bad in ("echo \"yq -i '.requirements[0].status=\\\"active\\\"' " + F + "\" | bash",
                    "echo 'rm " + F + "' | sh", "echo " + F + " | xargs rm",
                    "ls " + F + " | xargs truncate -s0", "rm $(echo " + F + ")",
                    "rm $(ls " + F + ")", "grep -l . " + F + " | xargs rm", "cat " + F + " | sh",
                    "rm `ls " + F + "`", "rm \"$(ls " + F + ")\"", "(cat " + F + ") | sh",
                    "cat " + F + " | tee /tmp/x", "cat " + F + " | head > /tmp/x",
                    "cat " + F + " |& python3", "cat " + F + " | grep x | bash",
                    "cat " + F + " ';' | sh", "cat " + F + " | cat > $(echo x)",
                    "cat <<EOF\nls " + F + " | xargs rm\nEOF"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)

    def test_bash_line_prose_only_for_bd_echo_printf(self):
        # A bare path word could be a file argument, as --mem-profile's is (second review, B).
        F = ".claude/requirements.yaml"
        for ok in ('bd update loom-x --notes "Batch 2 landed in ' + F + '"',
                   'bd create "t" --description "Files: ' + F + '"',
                   'echo "next: edit ' + F + '"', "printf '%s\\n' 'see " + F + "'",
                   'bd list --mem-profile /tmp/heap --notes "about ' + F + '"'):
            self.assertIsNone(gate.bash_line(ok), ok)
        for bad in ("bd list --mem-profile " + F, "bd list --mem-profile=" + F,
                    "bd init --agents-file " + F, "bd create --body-file " + F,
                    "bd x --cpu-profile " + F, "bd x --file " + F,
                    "bd list --mem-profile '/my dir/" + F + "'",
                    "bd list --mem-profile='/my dir/" + F + "'",
                    "bd export -o'/my dir/" + F + "'", "bd show " + F,
                    "echo " + F, "printf '%s\\n' " + F, "echo ./" + F,
                    "bd x --db " + F, "bd x --db=" + F, "bd x --db '/a b/" + F + "'",
                    "bd x --log-path " + F, "bd x --path '/a b/" + F + "'",
                    "bd x --config-path='/a b/" + F + "'"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)

    def test_bash_line_pipe_carries_past_newline(self):
        # Third review, item 1. bash carries a pipeline on past a newline
        # after `|`, and a heredoc body line joins the same way.
        F = ".claude/requirements.yaml"
        for bad in ("cat " + F + " |\nsh", "echo 'rm " + F + "' |\nsh",
                    "grep -l . " + F + " |\n  xargs rm", "ls " + F + " |\n  xargs truncate -s0",
                    "cat " + F + " |&\nsh", "cat " + F + " |\n\nsh", "cat " + F + " \\\n| sh",
                    "bash <<'EOF'\ncat " + F + " |\nsh\nEOF",
                    "bash <<'EOF'\ncat " + F + " |&\nsh\nEOF",
                    "bash <<'EOF'\ncat " + F + " \\\n| sh\nEOF",
                    "bash <<'EOF'\ncat " + F + " &&\nrm " + F + "\nEOF"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)
        for ok in ("cat " + F + "\necho done | sh", "cat " + F + " ||\necho none | sh"):
            self.assertIsNone(gate.bash_line(ok), ok)

    def test_bash_line_input_descriptor_copy(self):
        # Third review, item 2. The `&` in `<&` doesn't split the command.
        F = ".claude/requirements.yaml"
        for bad in ("echo 'rm " + F + "' <&0 | sh", "echo 'rm " + F + "' <&3 | sh",
                    "ls " + F + " <&- | xargs rm", "cat " + F + " 0<&3 | sh",
                    "bash <<'EOF'\ncat " + F + " <&0 | sh\nEOF",
                    "bash <<'EOF'\ncat " + F + " |& sh\nEOF"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)
        self.assertIsNone(gate.bash_line("cat " + F + " <&0 | head"))

    def test_bash_line_groups_assignments_prose_and_arithmetic(self):
        # Third review, item 3. Each of these passed at 6f0e2ea.
        F = ".claude/requirements.yaml"
        for ok in ("(cd /tmp && cat " + F + ")", "n=$(grep -c active " + F + ")",
                   'echo "count: $(grep -c active ' + F + ')"',
                   'git commit -m "Record has $(grep -c id ' + F + ') items"',
                   "cat " + F + " $((1+2))", "(cd /tmp; cat " + F + " | head)",
                   "if grep -q active " + F + "; then echo yes; fi",
                   "{ cat " + F + "; echo; }"):
            self.assertIsNone(gate.bash_line(ok), ok)
        for bad in ("(cat " + F + " && cd /tmp) | sh", "sh | (cd /tmp; cat " + F + ")",
                    "{ cat " + F + "; } | sh", "if true; then cat " + F + "; fi | sh",
                    "while read l; do echo $l; done < " + F + " | sh",
                    "(cd /tmp && rm " + F + ")", "n=$(rm " + F + ")",
                    'echo "count: $(rm ' + F + ')"', "cat x $(( $(rm " + F + ") + 1 ))",
                    'git commit -m "x $(cat ' + F + ' | sh) y"'):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)


class ArithmeticTest(unittest.TestCase):
    """A `$((` counts as arithmetic only when it closes with `))` (fourth review)."""

    F = ".claude/requirements.yaml"

    def test_command_substitution_that_looks_like_arithmetic_denied(self):
        F = self.F
        for bad in ("echo $((ls " + F + ") | xargs rm)", 'echo "$((ls ' + F + ') | xargs rm)"',
                    "x=$((ls " + F + ") | xargs rm)", "echo $((cat " + F + ")|sh)",
                    "echo $((cat " + F + ") )", 'cat ' + F + ' "$((ls x) )"'):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)
        for ok in ("cat " + F + " $((1+2))", "cat " + F + ' "$((1+2))"',
                   "echo $(( (1+2)*3 ))", "cat " + F + " $(( (1+2)*3 ))"):
            self.assertIsNone(gate.bash_line(ok), ok)

    def test_deep_nesting_denies_fast(self):
        # 1,200 levels used to raise RecursionError, which crashed the check.
        deep = "cat " + self.F + ' "' + "$((" * 1200 + "1" + "))" * 1200 + '"'
        start = time.monotonic()
        self.assertEqual(gate.bash_line(deep), BASH_DENY)
        self.assertLess(time.monotonic() - start, 1.0)


def batch_records(n_items=5, n_terms=15):
    """A record before and after a batch activates n_items items and n_terms terms."""
    texts = ["The SKILL shall log search number %d." % i for i in range(1, n_items + 1)]
    defs = ["The name for thing number %d." % i for i in range(1, n_terms + 1)]
    names = ["THING %d" % i for i in range(1, n_terms + 1)]
    reply = "Accept all twenty."
    before = record([item(i + 1, text=t) for i, t in enumerate(texts)],
                    [term(n, definition=d) for n, d in zip(names, defs)])
    after = record(
        [item(i + 1, "active", text=t, history=[propose(), entry("activate", reply=reply)])
         for i, t in enumerate(texts)],
        [term(n, "active", d, [{"date": DAY, "change": "propose", "reason": "seed"},
                               {"date": DAY, "change": "activate", "reason": "review",
                                "reply": {"text": reply, "date": DAY}}])
         for n, d in zip(names, defs)])
    return before, after, texts + defs, reply


def big_transcript(path, shown, reply, megabytes):
    """Write a transcript of about the given size, with the batch shown and answered.

    Most of the bulk is tool output and long assistant prose, as in a real session."""
    tool = {"type": "user", "timestamp": ts(9, 30), "toolUseResult": {"stdout": "x"},
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t", "content": "output line\n" * 80}]}}
    prose = assistant("Some working notes about the code. " * 10, ts(9, 40))
    filler = json.dumps(tool) + "\n" + json.dumps(prose) + "\n"
    rounds = int(megabytes * 1024 * 1024 / len(filler))
    with open(path, "w") as f:
        f.write(json.dumps(human("Let's review the batch.", ts(9))) + "\n")
        f.write(filler * (rounds // 2))
        f.write(json.dumps(assistant("\n".join(shown), ts(10))) + "\n")
        f.write(json.dumps(human(reply, ts(10, 5))) + "\n")
        f.write(filler * (rounds - rounds // 2))


class CheckTest(unittest.TestCase):
    """The check end to end on one payload, without the dispatcher."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".claude"))
        self.rec = os.path.join(self.repo, ".claude", "requirements.yaml")
        self.t = os.path.join(self.tmp, "t.jsonl")
        with open(self.t, "w") as f:
            f.write(json.dumps(human("hi", ts(9))) + "\n")

    def run_check(self, tool, agent=None, **inp):
        payload = {"cwd": self.repo, "session_id": "s1", "tool_name": tool, "tool_input": inp}
        if agent:
            payload["agent_id"] = agent
        env = {"HOME": self.tmp, "PATH": os.environ.get("PATH", ""),
               "LOOM_STATE": "adopted", "LOOM_REPO_ROOT": self.repo,
               "LOOM_REPO_KEY": "k", "LOOM_TRANSCRIPT": self.t}
        return subprocess.run([CHECK], input=json.dumps(payload).encode(),
                              capture_output=True, env=env)

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo] + list(args), check=True, capture_output=True,
                       env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                                GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))

    def write(self, text):
        with open(self.rec, "w") as f:
            f.write(text)

    def test_seed_write_passes(self):
        r = self.run_check("Write", file_path=self.rec,
                           content="project: loom\nrequirements:\n  - id: loom-REQ-1\n"
                                   "    status: proposed\n    rev: 1\n")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_unverified_activation_denied(self):
        self.write("requirements:\n  - {id: loom-REQ-1, status: proposed, rev: 1, text: \"x y\"}\n")
        r = self.run_check("Edit", file_path=self.rec, old_string="status: proposed, rev: 1,",
                           new_string="status: active, rev: 1, history: [{rev: 1, date: %s, "
                                      "change: activate, reply: {text: Accept., date: %s}}],"
                                      % (DAY, DAY))
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"loom-REQ-1", r.stderr)
        self.assertEqual(r.stderr.count(b"\n"), 1)

    def test_unparseable_after_denied(self):
        self.write("a: 1\n")
        r = self.run_check("Write", file_path=self.rec, content="a: [\n")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith(
            b"This edit leaves .claude/requirements.yaml unparseable: "), r.stderr)
        self.assertEqual(r.stderr.count(b"\n"), 1)

    def test_rebuild_failure_denied(self):
        self.write("a: 1\n")
        r = self.run_check("Edit", file_path=self.rec, old_string="zzz", new_string="b")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.decode().strip(),
                         "The apply gate couldn't rebuild this edit. Read the file again "
                         "and retry with an exact old_string.")

    def test_unparseable_current_uses_head(self):
        self.git("init", "-q")
        self.write("requirements:\n  - {id: loom-REQ-1, status: proposed, rev: 1}\n")
        self.git("add", ".claude/requirements.yaml")
        self.git("commit", "-q", "-m", "seed")
        self.write("requirements: [\n")
        r = self.run_check("Write", file_path=self.rec, content="requirements: []\n")
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"loom-REQ-1", r.stderr)

    def test_bash_write_denied(self):
        r = self.run_check("Bash", command="echo x >> .claude/requirements.yaml")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.decode().strip(), BASH_DENY)
        self.assertEqual(self.run_check("Bash", command="cat .claude/requirements.yaml").returncode, 0)

    def test_worker_denied(self):
        r = self.run_check("Write", agent="a1", file_path=self.rec, content="a: 1\n")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.decode().strip(), "Workers can't change the requirements record.")
        r = self.run_check("Bash", agent="a1", command="rm .claude/requirements.yaml")
        self.assertEqual(r.stderr.decode().strip(), "Workers can't change the requirements record.")
        r = self.run_check("Bash", agent="a1", command="cat .claude/requirements.yaml")
        self.assertEqual(r.returncode, 0)

    def test_batch_against_big_transcript_is_fast(self):
        # Twenty changes against a 16 MB transcript. Reading it three times per
        # change took 3.8 s here and timed out at the dispatcher's 10 s limit on
        # a real 32 MB one (loom-luvy final review, I1).
        before, after, shown, reply = batch_records()
        self.write(json.dumps(before))
        big_transcript(self.t, shown, reply, 16)
        self.assertGreater(os.path.getsize(self.t), 15 * 1024 * 1024)
        start = time.monotonic()
        r = self.run_check("Write", file_path=self.rec, content=json.dumps(after))
        took = time.monotonic() - start
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(took, 3.0)

    def test_batch_verify_all_reads_once(self):
        before, after, shown, reply = batch_records()
        changes = gate.binding_changes(before, after)
        self.assertEqual(len(changes), 20)
        big_transcript(self.t, shown, reply, 1)
        self.assertIsNone(gate.verify_all(changes, self.t))
        opened = []
        real_open = open

        def counting_open(path, *a, **k):
            if path == self.t:
                opened.append(path)
            return real_open(path, *a, **k)
        with mock.patch("builtins.open", counting_open):
            self.assertIsNone(gate.verify_all(changes, self.t))
        self.assertEqual(len(opened), 1)
        big_transcript(self.t, shown[:-1], reply, 1)
        line = gate.verify_all(changes, self.t)
        self.assertIn("Term THING 15 was never shown with its exact definition", line)

    def test_deep_substitution_denies_without_crashing(self):
        deep = 'cat .claude/requirements.yaml "' + "$((" * 1200 + "1" + "))" * 1200 + '"'
        start = time.monotonic()
        r = self.run_check("Bash", command=deep)
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stderr.decode().strip(), BASH_DENY)

    def test_bad_payload_denied(self):
        env = {"PATH": os.environ.get("PATH", ""), "LOOM_TRANSCRIPT": self.t}
        r = subprocess.run([CHECK], input=b"not json", capture_output=True, env=env)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
