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
# Session ids for transcripts written beside the current one. MISSING has no file.
OTHER = "0b5e7c1a-2f3d-4e5f-8a9b-0c1d2e3f4a5b"
CURRENT = "6c1f0e2d-3a4b-4c5d-9e6f-7a8b9c0d1e2f"
MISSING = "11111111-2222-4333-8444-555555555555"
NO_ANCHOR = ("loom-REQ-1 has no anchor quoting the owner. Quote the owner's words in "
             "anchor.quote, with anchor.date, or ask the owner to state the intent.")
ORDER_DENY = ("loom-REQ-1's anchor comes from a message typed after its text was last "
              "shown, so the reply can't be its own anchor. Anchor it to what the owner "
              "said before.")
UNNAMED = ("loom-REQ-1's anchor quote isn't in this session's transcript. Name the session "
           "it came from in anchor.where, as `session <id>`.")
REPLY_DENY = ("loom-REQ-1's anchor matches the owner's reply to this change, so the reply "
              "would be its own anchor. An earlier reply in the same words counts too. "
              "Anchor it to what the owner said before.")


def quote_deny(quote, date=DAY, session="t", key="loom-REQ-1"):
    return ('%s\'s anchor quote "%s" isn\'t in anything the owner typed on %s in session '
            "%s. Quote the owner's words exactly, or ask the owner to state the intent."
            % (key, quote, date, session))


def anchor(quote, date=DAY, where="chat"):
    return {"quote": quote, "date": date, "where": where}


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

    def transcript(self, *entries, sid=None):
        """Write the current transcript, or session sid's beside it, and return its path."""
        path = self.t if sid is None else os.path.join(self.tmp.name, sid + ".jsonl")
        with open(path, "w") as f:
            f.write(json.dumps(human("Let's review the batch.", ts(9))) + "\n")
            for e in entries:
                f.write(json.dumps(e) + "\n")
        return path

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

    # ---------------------------------------------------------------- anchors

    def new_item(self, anchored, transcript=None):
        """The anchor check's line for a record that adds one proposed item."""
        it = item(1, source="owner")
        if anchored is not None:
            it["anchor"] = anchored
        after = record([it])
        keys = gate.anchor_changes(record(), after)
        self.assertEqual(keys, ["loom-REQ-1"])
        return gate.verify_anchors(after, keys, transcript or self.t)

    def test_new_item_without_anchor_denied(self):
        self.transcript(human("The SKILL should ask for twice the drawers.", ts(9, 30)))
        self.assertEqual(self.new_item(None), NO_ANCHOR)
        self.assertEqual(self.new_item({"quote": "ask for twice the drawers", "where": "chat"}),
                         NO_ANCHOR)
        self.assertEqual(self.new_item(anchor("  ")), NO_ANCHOR)

    def test_new_item_anchor_typed_passes(self):
        self.transcript(human("The SKILL should ask for twice the drawers.", ts(9, 30)))
        self.assertIsNone(self.new_item(anchor("ask for twice the drawers")))

    def test_anchor_inside_paste_denied(self):
        quote = "The SKILL asks for twice the drawers."
        self.transcript(human('Here is the design doc.\n<pasted_content id="1">\n# Design\n\n'
                              + quote + '\nIt keeps the rest.\n</pasted_content id="1">\n'
                              "What do you think?", ts(9, 30)))
        # Pasted text still counts for replies. Only the anchor check skips it.
        self.assertTrue(gate.owner.Transcript(self.t).owner_said(quote, on_date=DAY))
        self.assertEqual(self.new_item(anchor(quote)), quote_deny(quote))
        self.assertIsNone(self.new_item(anchor("What do you think?")))

    def test_anchor_curly_quote_denied(self):
        self.transcript(human("Don't drop a decision drawer.", ts(9, 30)))
        curly = "Don’t drop a decision drawer."
        self.assertEqual(self.new_item(anchor(curly)), quote_deny(curly))
        self.assertIsNone(self.new_item(anchor("Don't drop a decision drawer.")))

    def test_anchor_rewrapped_passes(self):
        self.transcript(human("The SKILL should ask for twice\nthe drawers it needs.", ts(9, 30)))
        self.assertIsNone(self.new_item(anchor("ask for\ntwice the drawers it needs.")))

    def test_anchor_wrong_date_denied(self):
        self.transcript(human("Log every search.", ts(9, 30, day=28)))
        self.assertEqual(self.new_item(anchor("Log every search.")),
                         quote_deny("Log every search."))
        self.assertIsNone(self.new_item(anchor("Log every search.", date="2026-11-28")))

    def test_anchor_names_other_session(self):
        self.assertEqual(gate.anchor_session("chat, session " + OTHER), OTHER)
        self.assertEqual(gate.anchor_session("session %s, after lunch" % OTHER), OTHER)
        for no in ("chat", "docs/design.md@74a5e97", "session " + OTHER.upper(),
                   "session " + OTHER[:-1], "session %s0" % OTHER, None, 7):
            self.assertIsNone(gate.anchor_session(no), no)
        other = self.transcript(human("Log every search.", ts(9, 30)), sid=OTHER)
        self.transcript(assistant("Noted.", ts(10)))
        where = "chat, session " + OTHER
        self.assertIsNone(self.new_item(anchor("Log every search.", where=where)))
        self.assertEqual(self.new_item(anchor("Log every search.")),
                         quote_deny("Log every search."))
        self.assertEqual(self.new_item(anchor("Never said.", where=where)),
                         quote_deny("Never said.", session=OTHER))
        # Two anchors naming one session read its transcript once.
        both = record([item(1, source="owner", anchor=anchor("Log every search.", where=where)),
                       item(2, text=TEXT2, source="owner",
                            anchor=anchor("Log every search.", where=where))])
        opened = []
        real_open = open

        def counting_open(path, *a, **k):
            if path == other:
                opened.append(path)
            return real_open(path, *a, **k)
        with mock.patch("builtins.open", counting_open):
            self.assertIsNone(gate.verify_anchors(both, ["loom-REQ-1", "loom-REQ-2"], self.t))
        self.assertEqual(len(opened), 1)

    def test_anchor_missing_session_denied(self):
        self.transcript(human("Log every search.", ts(9, 30)))
        self.assertEqual(
            self.new_item(anchor("Log every search.", where="chat, session " + MISSING)),
            "loom-REQ-1's anchor names session %s, and Loom can't find its transcript in "
            "this project. Name a session from this project, or quote the owner from this "
            "one." % MISSING)

    def test_anchor_change_rechecked(self):
        typed = "Log every search."
        self.transcript(human(typed, ts(9, 30)))
        before = record([item(1, source="owner", anchor=anchor(typed))])
        never = "The SKILL shall always ask the hub for three times the drawers it wants."
        after = record([item(1, source="owner", anchor=anchor(never))])
        self.assertEqual(gate.binding_changes(before, after), [])
        keys = gate.anchor_changes(before, after)
        self.assertEqual(keys, ["loom-REQ-1"])
        self.assertEqual(gate.verify_anchors(after, keys, self.t), quote_deny(never[:57] + "..."))
        moved = record([item(1, source="agreed", anchor=anchor(typed))])
        self.assertEqual(gate.anchor_changes(before, moved), ["loom-REQ-1"])
        self.assertEqual(gate.anchor_changes(before, copy.deepcopy(before)), [])

    def test_reply_as_anchor_denied(self):
        # Where naming this session's own id counts as this session.
        for sid, where in ((None, "chat"), (CURRENT, "chat, session " + CURRENT)):
            t = self.transcript(assistant("1. loom-REQ-1@1: " + TEXT1, ts(10)),
                                human("Accept all.", ts(10, 5)), sid=sid)
            before = record([item(1)])
            after = record([item(1, "active", source="agreed",
                                 anchor=anchor("Accept all.", where=where),
                                 history=[propose(), entry("activate", reply="Accept all.")])])
            changes = gate.binding_changes(before, after)
            self.assertIsNone(gate.verify_all(changes, t), where)
            self.assertIsNone(gate.verify_anchors(after, gate.anchor_changes(before, after), t),
                              where)
            self.assertEqual(gate.verify_anchor_order(after, changes, t), REPLY_DENY, where)

    def test_anchor_before_showing_passes(self):
        t = self.transcript(human("That feels right.", ts(9, 30)),
                            assistant("1. loom-REQ-1@1: " + TEXT1, ts(10)),
                            human("Accept.", ts(10, 5)))
        before = record([item(1)])
        after = record([item(1, "active", source="agreed", anchor=anchor("That feels right."),
                             history=[propose(), entry("activate", reply="Accept.")])])
        changes = gate.binding_changes(before, after)
        self.assertIsNone(gate.verify_all(changes, t))
        self.assertIsNone(gate.verify_anchors(after, gate.anchor_changes(before, after), t))
        self.assertIsNone(gate.verify_anchor_order(after, changes, t))

    def test_anchor_order_skipped_for_other_session(self):
        self.transcript(human("Log every search.", ts(9, 30)), sid=OTHER)
        t = self.transcript(assistant("1. loom-REQ-1@1: " + TEXT1, ts(10)),
                            human("Accept.", ts(10, 5)))
        before = record([item(1)])
        after = record([item(1, "active", source="owner",
                             anchor=anchor("Log every search.", where="chat, session " + OTHER),
                             history=[propose(), entry("activate")])])
        changes = gate.binding_changes(before, after)
        self.assertIsNone(gate.verify_all(changes, t))
        self.assertIsNone(gate.verify_anchors(after, gate.anchor_changes(before, after), t))
        self.assertIsNone(gate.verify_anchor_order(after, changes, t))

    def test_anchor_from_earlier_unnamed_session_denied(self):
        # Captured on the spot in an earlier session with where: chat, then
        # activated here. No owner row here matches, so the line asks for the
        # session, not the order line.
        self.transcript(human("Log every search.", ts(9, 30)), sid=OTHER)
        t = self.transcript(assistant("1. loom-REQ-1@1: " + TEXT1, ts(10)),
                            human("Accept.", ts(10, 5)))
        before = record([item(1, source="owner", anchor=anchor("Log every search."))])
        after = record([item(1, "active", source="owner", anchor=anchor("Log every search."),
                             history=[propose(), entry("activate")])])
        changes = gate.binding_changes(before, after)
        self.assertEqual(gate.anchor_changes(before, after), [])
        self.assertIsNone(gate.verify_all(changes, t))
        self.assertEqual(gate.verify_anchor_order(after, changes, t), UNNAMED)
        # Naming the session it came from passes both anchor checks.
        named = copy.deepcopy(after)
        named["requirements"][0]["anchor"]["where"] = "chat, session " + OTHER
        self.assertIsNone(gate.verify_anchors(named, gate.anchor_changes(before, named), t))
        self.assertIsNone(gate.verify_anchor_order(named, changes, t))

    def test_second_batch_reply_as_anchor_denied(self):
        # Both batches get "Accept all." The batch 1 reply is an earlier
        # identical row, so only the equality rule catches batch 2's anchor.
        t = self.transcript(assistant("Batch 1. 1. loom-REQ-1@1: " + TEXT1, ts(10)),
                            human("Accept all.", ts(10, 5)),
                            assistant("Batch 2. 1. loom-REQ-2@1: " + TEXT2, ts(11)),
                            human("Accept all.", ts(11, 5)))
        done = active(1, source="agreed", anchor=anchor("Let's review the batch."))
        before = record([done, item(2, text=TEXT2)])
        after = record([done, item(2, "active", text=TEXT2, source="agreed",
                                   anchor=anchor("Accept all."),
                                   history=[propose(), entry("activate", reply="Accept all.")])])
        changes = gate.binding_changes(before, after)
        self.assertIsNone(gate.verify_all(changes, t))
        self.assertIsNone(gate.verify_anchors(after, gate.anchor_changes(before, after), t))
        self.assertEqual(gate.verify_anchor_order(after, changes, t),
                         REPLY_DENY.replace("loom-REQ-1", "loom-REQ-2"))

    def test_other_session_reply_as_anchor_denied(self):
        # "Accept." typed in another session can't anchor today's activation
        # when today's reply is "Accept." too.
        self.transcript(human("Accept.", ts(9, 30)), sid=OTHER)
        t = self.transcript(assistant("1. loom-REQ-1@1: " + TEXT1, ts(10)),
                            human("Accept.", ts(10, 5)))
        before = record([item(1)])
        after = record([item(1, "active", source="agreed",
                             anchor=anchor("accept.", where="chat, session " + OTHER),
                             history=[propose(), entry("activate", reply="Accept.")])])
        changes = gate.binding_changes(before, after)
        self.assertIsNone(gate.verify_all(changes, t))
        self.assertIsNone(gate.verify_anchors(after, gate.anchor_changes(before, after), t))
        self.assertEqual(gate.verify_anchor_order(after, changes, t), REPLY_DENY)

    def test_reply_containing_anchor_passes(self):
        # Equality is the rule, not containment.
        t = self.transcript(human("That feels right", ts(9, 30)),
                            assistant("1. loom-REQ-1@1: " + TEXT1, ts(10)),
                            human("Yes, that feels right", ts(10, 5)))
        before = record([item(1)])
        after = record([item(1, "active", source="agreed", anchor=anchor("That feels right"),
                             history=[propose(),
                                      entry("activate", reply="Yes, that feels right")])])
        changes = gate.binding_changes(before, after)
        self.assertIsNone(gate.verify_all(changes, t))
        self.assertIsNone(gate.verify_anchors(after, gate.anchor_changes(before, after), t))
        self.assertIsNone(gate.verify_anchor_order(after, changes, t))

    def test_trimmed_reply_as_anchor_denied(self):
        # loom-6518.7. "Accept all" trims the reply "Accept all." and matches
        # batch 1's identical reply, which came before batch 2 was shown.
        t = self.transcript(assistant("Batch 1. 1. loom-REQ-2@1: " + TEXT2, ts(10)),
                            human("Accept all.", ts(10, 5)),
                            assistant("Batch 2. 1. loom-REQ-1@1: " + TEXT1, ts(11)),
                            human("Accept all.", ts(11, 5)))
        done = active(2, text=TEXT2, source="agreed", anchor=anchor("Let's review the batch."))
        before = record([done, item(1)])
        for quote in ("Accept all", "ACCEPT ALL", " Accept all. "):
            after = record([done, item(1, "active", source="agreed", anchor=anchor(quote),
                                       history=[propose(), entry("activate", reply="Accept all.")])])
            changes = gate.binding_changes(before, after)
            self.assertIsNone(gate.verify_all(changes, t))
            self.assertIsNone(gate.verify_anchors(after, gate.anchor_changes(before, after), t))
            self.assertEqual(gate.verify_anchor_order(after, changes, t), REPLY_DENY, quote)

    def anchor_update(self, quote, reply):
        """The changes for an active item whose update moves its anchor to quote."""
        base = active(1, source="agreed", anchor=anchor("Let's review the batch."))
        moved = copy.deepcopy(base)
        moved.update(rev=2, anchor=anchor(quote))
        moved["history"].append(entry("update", rev=2, reply=reply))
        after = record([moved])
        changes = gate.binding_changes(record([base]), after)
        self.assertEqual([(c.kind, c.needle) for c in changes], [("update", "loom-REQ-1@2")])
        return after, changes

    def test_update_anchor_order_checked(self):
        # loom-6518.7. An update that moves the anchor gets the order check.
        t = self.transcript(assistant("loom-REQ-1@2 moves its anchor.", ts(10)),
                            human("Keep it short and plain.", ts(10, 5)),
                            human("Yes.", ts(10, 6)))
        after, changes = self.anchor_update("Keep it short and plain.", "Keep it short and plain.")
        self.assertIsNone(gate.verify_all(changes, t))
        self.assertEqual(gate.verify_anchor_order(after, changes, t), REPLY_DENY)
        after, changes = self.anchor_update("Keep it short and plain.", "Yes.")
        self.assertIsNone(gate.verify_all(changes, t))
        self.assertEqual(gate.verify_anchor_order(after, changes, t), ORDER_DENY)
        after, changes = self.anchor_update("Let's review the batch now", "Yes.")
        self.assertEqual(gate.verify_anchor_order(after, changes, t), UNNAMED)

    def test_update_keeping_anchor_skips_order(self):
        # A text update keeps an anchor from long ago, which this session needn't hold.
        base = active(1, source="agreed", anchor=anchor("Words from another day."))
        moved = copy.deepcopy(base)
        moved.update(rev=2, text=TEXT2)
        moved["history"].append(entry("update", rev=2, reply="Yes."))
        t = self.transcript(assistant("1. " + TEXT2, ts(10)), human("Yes.", ts(10, 5)))
        changes = gate.binding_changes(record([base]), record([moved]))
        self.assertIsNone(gate.verify_all(changes, t))
        self.assertIsNone(gate.verify_anchor_order(record([moved]), changes, t))

    def test_reinstate_order_checked(self):
        retired = item(1, "retired", source="agreed", anchor=anchor("Let's review the batch."),
                       history=[propose(), entry("activate"), entry("retire")])
        t = self.transcript(assistant("Bring back: " + TEXT1, ts(10)),
                            human("Bring it back.", ts(10, 5)))
        for quote, want in (("Let's review the batch.", None), ("Bring it back.", REPLY_DENY)):
            back = copy.deepcopy(retired)
            back.update(status="active", rev=2, anchor=anchor(quote))
            back["history"].append(entry("reinstate", rev=2, reply="Bring it back."))
            changes = gate.binding_changes(record([retired]), record([back]))
            self.assertEqual([c.kind for c in changes], ["reinstate"])
            self.assertIsNone(gate.verify_all(changes, t))
            self.assertEqual(gate.verify_anchor_order(record([back]), changes, t), want, quote)

    def test_rewrapped_anchor_not_rechecked(self):
        # loom-6518.7. Whitespace or case alone doesn't change an anchor.
        before = record([item(1, source="owner", anchor=anchor("Log every\n  search."))])
        for quote in ("Log every search.", "log every SEARCH.", " Log every search. "):
            after = record([item(1, source="owner", anchor=anchor(quote))])
            self.assertEqual(gate.anchor_changes(before, after), [], quote)
        for changed in (anchor("Log each search."), anchor("Log every search.", date="2026-11-28"),
                        anchor("Log every search.", where="chat, session " + OTHER)):
            after = record([item(1, source="owner", anchor=changed)])
            self.assertEqual(gate.anchor_changes(before, after), ["loom-REQ-1"], changed)

    def test_new_item_created_retired(self):
        # A rejected proposal written straight in as retired never binds, but
        # its anchor is still checked.
        self.transcript(human("Log every search.", ts(9, 30)))
        it = item(1, "retired", source="owner",
                  history=[propose(), entry("retire", reply=None, reason="rejected")])
        for quote, want in (("Log every search.", None), ("Never said.", quote_deny("Never said."))):
            it["anchor"] = anchor(quote)
            after = record([it])
            self.assertEqual(gate.binding_changes(record(), after), [])
            keys = gate.anchor_changes(record(), after)
            self.assertEqual(keys, ["loom-REQ-1"])
            self.assertEqual(gate.verify_anchors(after, keys, self.t), want)

    def test_malformed_items(self):
        self.transcript(human("Log every search.", ts(9, 30)))
        for bad in (["not", "a", "dict"], {"quote": 5, "date": DAY}, {"quote": "Log every search."},
                    {"quote": "Log every search.", "date": 20261129}, "Log every search."):
            after = record(["junk", 7, item(1, source="owner", anchor=bad)])
            self.assertEqual(gate.binding_changes(record(), after), [])
            keys = gate.anchor_changes(record(), after)
            self.assertEqual(keys, ["loom-REQ-1"])
            self.assertEqual(gate.verify_anchors(after, keys, self.t), NO_ANCHOR, bad)
        # An activation with no history list needs the entry.
        after = record([item(1, "active", history="activate")])
        with self.assertRaises(gate.GateDeny) as cm:
            gate.binding_changes(record([item(1)]), after)
        self.assertIn("needs a new 'activate' history entry", cm.exception.line)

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

    def test_bash_line_data_heredoc_not_scanned(self):
        # loom-6518.9. A heredoc that only feeds cat or tee is data. A heredoc
        # fed to an interpreter, or aimed at the record, still denies.
        F = ".claude/requirements.yaml"
        body = "see " + F + " for the rules"
        for ok in ("cat > notes.md <<'EOF'\n" + body + "\nEOF",
                   'cat > notes.md <<"EOF"\n' + body + "\nEOF",
                   "tee notes.md <<'EOF'\n" + body + "\nEOF",
                   "cat > notes.md <<'EOF'\n" + body + "\nEOF\n"):
            self.assertIsNone(gate.bash_line(ok), ok)
        for bad in ("cat >> notes.md <<EOF\n" + body + "\nEOF",
                    "cat > a.md <<'A'\n" + body + "\nA\ncat > b.md <<'B'\nx\nB",
                    "cat > a.md <<'EOF'\n" + body + "\nEOF\necho done",
                    "python3 - <<'EOF'\n" + body + "\nEOF",
                    "bash <<'EOF'\n" + body + "\nEOF",
                    "cat <<'EOF'\n" + body + "\nEOF",
                    "cat <<'EOF' | python3 -\n" + body + "\nEOF",
                    "cat <<'EOF' | sh\n" + body + "\nEOF",
                    "cat > notes.md <<'EOF' && sh notes.md\n" + body + "\nEOF",
                    "cat > " + F + " <<'EOF'\nx\nEOF",
                    "tee " + F + " <<'EOF'\nx\nEOF",
                    "cat >> " + F + " <<EOF\nx\nEOF"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)

    def test_bash_line_data_heredoc_script_bypass(self):
        # loom-6518.9 review. A heredoc can write a script whose body edits the
        # record, and a later word runs it. Only a doc file nothing else
        # names, outside .git, stays exempt.
        F = ".claude/requirements.yaml"
        for bad in ("cat > /tmp/s.sh <<'EOF'\nsed -i s/a/b/ " + F + "\nEOF\nbash /tmp/s.sh",
                    "cat > /tmp/s.sh <<EOF\nprintf x > " + F + "\nEOF\n. /tmp/s.sh",
                    "tee /tmp/s.py <<'EOF'\nopen('" + F + "','w').write('x')\nEOF\n"
                    "python3 /tmp/s.py",
                    "cat > a <<-EOF\n\trm " + F + "\n\tEOF\nsh a",
                    "cat > .git/hooks/pre-commit <<EOF\nrm " + F + "\nEOF\n"
                    "chmod +x .git/hooks/pre-commit; git commit --allow-empty -m x",
                    "cat > s.md <<'EOF'\nrm " + F + "\nEOF\nbash s.md",
                    "cat > s.md <<'EOF'\nrm " + F + "\nEOF\nchmod +x s.md",
                    "cat > d/s.md <<'EOF'\nrm " + F + "\nEOF\ncd d && sh s.md",
                    "cat > .git/notes.md <<'EOF'\nx " + F + "\nEOF"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)
        # Round 3. A later command that runs the file without naming it.
        head = "cat > n.md <<'EOF'\nrm " + F + "\nEOF\n"
        for tail in ("bash n*.md", "sh ./*.md", "bash $(ls *.md)",
                     "for f in *; do sh $f; done", "cd d && bash *",
                     "mv n?md n.sh; bash n.sh", "cp n.m[d] n.sh; bash n.sh",
                     "BASH_ENV=x.m* bash -c :", "xargs sh < list",
                     "python3 -c 'exec(open(\"x\"+\".md\").read())'",
                     "echo `cat n.md` | sh", "echo $HOME", "ls *.md"):
            self.assertEqual(gate.bash_line(head + tail), BASH_DENY, tail)
        # Round 4. The exemption is one lone cat or tee with a quoted marker.
        for tail in ("echo done", "ls", "true", "mkdir d", "cd d", "printf x"):
            self.assertEqual(gate.bash_line(head + tail), BASH_DENY, tail)
        sub = "x $(rm " + F + ") y"
        tick = "x `rm " + F + "` y"
        for bad in ("cat > n.md <<EOF\n" + sub + "\nEOF", "cat > n.md <<EOF\n" + tick + "\nEOF",
                    'cat > n.md <<"EOF"\n' + F + "\nEOF\ncat n.md > x.sh",
                    head + "cat n.md > x.sh", head + "cat n.md > .git/hooks/pre-commit",
                    head + "cat n.md >> ~/.bashrc", head + "tee x.sh < n.md",
                    head + "cat n.md | tee x.sh", head + "echo y >> .envrc",
                    "cd .git\ncat > hooks/pre-commit.md <<'EOF'\nrm " + F + "\nEOF",
                    "cat > ~/.claude/settings.json <<'EOF'\n" + F + "\nEOF",
                    "cat > .mcp.json <<'EOF'\n" + F + "\nEOF",
                    "cat > CLAUDE.md <<'EOF'\n" + F + "\nEOF",
                    "cat > AGENTS.md <<'EOF'\n" + F + "\nEOF",
                    "cat > d/settings.local.json <<'EOF'\n" + F + "\nEOF",
                    "cat > .claude/x.md <<'EOF'\n" + F + "\nEOF",
                    "cat > ../x.md <<'EOF'\n" + F + "\nEOF",
                    "cat > $D/x.md <<'EOF'\n" + F + "\nEOF",
                    "cat > *.md <<'EOF'\n" + F + "\nEOF",
                    "cat > a.md b.md <<'EOF'\n" + F + "\nEOF",
                    "tee -a a.md <<'EOF'\n" + F + "\nEOF",
                    "cat > n.md <<'EOF' ; sh n.md\n" + F + "\nEOF"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)

    def test_bash_line_data_heredoc_extensions_and_crlf(self):
        F = ".claude/requirements.yaml"
        for ext in ("md", "txt", "csv", "log"):
            ok = "cat > notes." + ext + " <<'EOF'\nsee " + F + "\nEOF"
            self.assertIsNone(gate.bash_line(ok), ok)
        for ext in ("json", "jsonl"):
            bad = "cat > hooks." + ext + " <<'EOF'\nsee " + F + "\nEOF"
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)
        # Bash keeps the \r in a quoted marker, so X\r ends the body for bash
        # but not for the reader, and the next command runs unscanned.
        crlf = "cat > n.md <<'X'\r\nhi\r\nX\r\nrm " + F + ";\r\n"
        self.assertEqual(gate.bash_line(crlf), BASH_DENY)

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

    def test_bash_line_holder_pipe_case_for_and_heredoc_gaps(self):
        # loom-n56i. A quoted substitution reads its holder's pipe, a case arm
        # or a for variable hides a writer, and an unquoted heredoc runs a
        # substitution into its command's stdin.
        F = ".claude/requirements.yaml"
        for bad in ("ls " + F + ' | echo "$(xargs rm)"', "ls " + F + ' | echo "`xargs rm`"',
                    "ls " + F + ' | git commit -m "x $(xargs rm) y"',
                    "case a in a) true;; cat) cat " + F + ";; esac | sh",
                    "case a in cat) rm " + F + ";; esac",
                    "case a in (cat) rm " + F + ";; esac",
                    "ls " + F + " | case a in a) true;; b) xargs rm;; esac",
                    "for cat in " + F + "; do rm $cat; done",
                    "select cat in " + F + "; do rm $cat; done",
                    "xargs rm <<EOF\n$(ls " + F + ")\nEOF",
                    "xargs rm <<EOF\n`ls " + F + "`\nEOF",
                    "xargs rm <<'EOF'\n" + F + "\nEOF"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)

    def test_bash_line_quoted_assignment_reads(self):
        # loom-n56i. A quoted or backtick assignment from a reader passes. Its
        # variable can carry the path, so a call that assigns from the record
        # checks every command in it.
        F = ".claude/requirements.yaml"
        for ok in ('n="$(grep -c active ' + F + ')"', 'n="`grep -c active ' + F + '`"',
                   "n=`grep -c active " + F + "`", "n=$(grep -c active " + F + ")",
                   'n="$(grep -c active ' + F + ')"; echo "count: $n"',
                   "n=" + F + "; cat $n", 'grep -c "$(date +%Y)" ' + F):
            self.assertIsNone(gate.bash_line(ok), ok)
        for bad in ("n=$(ls " + F + "); rm $n", 'n="$(ls ' + F + ')"; rm "$n"',
                    "n=" + F + "; rm $n", "n=" + F + "\nrm $n", "n=" + F + "; echo x > $n",
                    "n=" + F + "; python3 -I plugin/intent/generate.py x.yaml --out $n",
                    "n=" + F + "; python3 -I plugin/intent/generate.py x.yaml --out=$n",
                    "n=" + F + "; echo $n | xargs rm", 'n=' + F + '; echo "$(rm $n)"',
                    "n=" + F + "; (rm $n)", "n=" + F + "; bd export -o $n",
                    "n=" + F + "; sort -o $n x", "n=" + F + "; echo $n",
                    "n=" + F + " && cat $n | sh", "export n=" + F + "; rm $n",
                    "n=" + F + "; xargs rm <<EOF\n$n\nEOF",
                    'n="$(grep -c active ' + F + ')"; rm x', "n=x$(rm " + F + ")",
                    "printf -v n '%s' \"$(ls " + F + ")\"; rm $n",
                    "ls " + F + ' | grep "$(xargs rm)"'):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)

    def test_bash_line_default_assignment_and_last_argument(self):
        # loom-n56i review L1. ${x:=F} sets x, and $_ holds the last word of
        # the command before. The folder has no record, so the $-built writer
        # rule is off and only these rules can catch them.
        F = ".claude/requirements.yaml"
        for bad in ("cat ${x:=" + F + "}; rm $x", "cat ${x=" + F + "}; rm $x",
                    'cat "${x:=' + F + '}"; echo $x | xargs rm',
                    "cat ${x:-y} ${x:=" + F + "}; bash -c \"rm $x\"",
                    "cat " + F + "; rm $_", "cat " + F + "; rm ${_}",
                    "cat " + F + " && truncate -s0 \"$_\"",
                    "ls " + F + "\nrm $_", "cat " + F + "; bash -c 'rm \"$1\"' x \"$_\""):
            self.assertEqual(gate.bash_line(bad, cwd=self.tmp.name), BASH_DENY, bad)
        for ok in ("cat ${x:-" + F + "}", "cat " + F + "; echo done", "cat $_ " + F):
            self.assertIsNone(gate.bash_line(ok, cwd=self.tmp.name), ok)

    def test_bash_line_more_readers(self):
        # loom-n56i. Readers off the first allowlist. sort -o, uniq's second
        # file, sed's w and e and sort's compress program all write
        # or run, so they stay denied. awk always does, and so does less,
        # since LESSOPEN or a lesskey file set in an earlier call runs a program.
        F = ".claude/requirements.yaml"
        for ok in ("cat " + F + " | sort", "sort " + F, "sort -u " + F, "sort -t: -k2 " + F,
                   "cat " + F + " | uniq", "uniq -c " + F, "cat " + F + " | sort | uniq -c",
                   "yq -o=json . " + F + " | jq .", "jq -r .requirements " + F,
                   "cat " + F + " | cut -d: -f1", "cut -c1-20 " + F,
                   "cat " + F + " | tr a b", "cat " + F + " | nl", "nl " + F,
                   "cat " + F + " | sed -n 1,5p", "sed -n 3p " + F, "sed -n '$p' " + F):
            self.assertIsNone(gate.bash_line(ok), ok)
        for bad in ("cat " + F + " | sort -o " + F, "sort -o " + F + " x", "sort -uo /tmp/x " + F,
                    "cat " + F + " | sort --output=/tmp/x", "sort --output /tmp/x " + F,
                    "sort --compress-program=sh " + F, "sort --compress-prog=sh " + F,
                    "cat " + F + " | uniq - /tmp/x", "uniq " + F + " /tmp/x",
                    "uniq -c x " + F, "cat " + F + " | sed -n 'w /tmp/x'",
                    "ls " + F + " | sed -n 's/.*/rm &/e'", "sed -i -n 1p " + F,
                    "sed -n -i 1p " + F, "sed -ni 1p " + F, "sed " + F,
                    "sed -n 1p --in-place " + F, "cat " + F + " | sed -n -e 1p -e 'w x'",
                    "sed -n '1p\n' " + F, "sed '-n\n' 1p " + F,
                    "cat " + F + " | awk '{print}'", "ls " + F + " | awk '{system(\"rm \" $0)}'",
                    "cat " + F + " | less -o /tmp/x", "less -O/tmp/x " + F,
                    "cat " + F + " | less", "less -R " + F, "less " + F,
                    "cat " + F + " | less --log-file=/tmp/x", "less '+!rm x' " + F,
                    "cat " + F + " | jq . > /tmp/x", "jq -r . " + F + " | sh",
                    "cat " + F + " | tr a b | sh", "cut -d: -f1 " + F + " | xargs rm"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)

    def test_bash_line_git_global_options_and_fd_copy(self):
        # loom-n56i. git --no-pager, -P, -C and a GIT_PAGER=cat or PAGER=cat
        # prefix pass. Any other prefix, git option or subcommand still denies.
        F = ".claude/requirements.yaml"
        for ok in ("git --no-pager diff " + F, "git -P log -- " + F, "git -C /tmp/r diff " + F,
                   "git -C /tmp/r --no-pager log -p -- " + F, "GIT_PAGER=cat git diff " + F,
                   "PAGER=cat git log -p -- " + F, "GIT_PAGER= git diff " + F,
                   "cat " + F + " >&2", "grep -c active " + F + " 1>&2",
                   "cat " + F + " >&2 | head"):
            self.assertIsNone(gate.bash_line(ok), ok)
        for bad in ("git -c core.pager=sh diff " + F, "git --no-pager checkout -- " + F,
                    "git -C /tmp checkout " + F, "git -C /tmp/r --no-pager restore " + F,
                    "git --no-pager diff --output=" + F, "git -P diff --outp=" + F, "git diff --ou " + F, "git log --out=x " + F, "git --exec-path=x diff " + F,
                    "git --no-pager " + F, "git -C " + F, "git -C /tmp/r -c x=y add " + F,
                    "GIT_PAGER='rm x' git diff " + F, "GIT_PAGER=sh git log " + F,
                    "PAGER=less git log " + F, "PAGER=cat rm " + F, "GIT_DIR=x git add " + F,
                    "LD_PRELOAD=x cat " + F, "GIT_PAGER=cat FOO=1 git diff " + F,
                    "cat " + F + " >&/tmp/x", "echo x >& " + F, "cat " + F + " >&2 > /tmp/x"):
            self.assertEqual(gate.bash_line(bad), BASH_DENY, bad)


class PathFormsTest(unittest.TestCase):
    """loom-6518.10. Globs, braces, case, a cd into .claude and $-built paths."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".git"))
        os.makedirs(os.path.join(self.repo, ".claude"))
        with open(os.path.join(self.repo, ".claude", "requirements.yaml"), "w") as f:
            f.write("project: demo\n")
        self.bare = os.path.join(self.tmp, "bare")
        os.makedirs(os.path.join(self.bare, ".git"))

    def test_bead_forms_denied(self):
        R = self.repo
        for bad in ("cat <<EOF > .claude/req*.yaml\nx\nEOF",
                    "cat <<EOF > .claude/{requirements,x}.yaml\nx\nEOF",
                    "cd .claude && cat <<EOF > r*.yaml\nx\nEOF",
                    "echo x > .claude/REQUIREMENTS.yaml",
                    "cd .claude && rm requirements.yaml",
                    "a=.claude/requirements; rm $a.yaml",
                    "rm .claude/*", "rm .claude/req{a..z}*", "cd .claude; rm *.yaml",
                    "cd .claude && sed -i s/a/b/ r?quirements.yaml",
                    "rm .Claude/Requirements.YAML",
                    "cp x .claude/requirements.yam[l]", "cp x .claude/{a,b,r}*",
                    "cd /tmp; cd " + R + "/.claude && rm r*", "rm " + R + "/.claude/r*",
                    "bash -c 'rm .claude/r*.yaml'", "cd .claude/../.claude && rm *",
                    "cd $D && rm r*.yaml", "cd ~/x && rm r*.yaml", "cd && rm .claude/*",
                    "truncate -s0 .claude/R*"):
            self.assertEqual(gate.bash_line(bad, cwd=R), BASH_DENY, bad)
        inside = os.path.join(R, ".claude")
        for bad in ("rm r*.yaml", "rm *", "sed -i s/a/b/ *.yaml", "echo x > R*"):
            self.assertEqual(gate.bash_line(bad, cwd=inside), BASH_DENY, bad)

    def test_steering_variables_with_the_record_denied(self):
        F = ".claude/requirements.yaml"
        for bad in ("export GIT_EXTERNAL_DIFF=x; git diff " + F, "GIT_PAGER=sh; git log " + F,
                    "export PAGER; cat " + F, "LESSOPEN='|x %s'; cat " + F,
                    "export LESSKEYIN=k; cat " + F, "GIT_CONFIG_GLOBAL=g; git diff " + F,
                    "PATH=.:$PATH; cat " + F, "declare -x PATH=.; cat " + F,
                    "git config diff.external x; git diff " + F,
                    "git -C . config core.pager sh && git log " + F,
                    "env GIT_PAGER=sh git log " + F):
            self.assertEqual(gate.bash_line(bad, cwd=self.repo), BASH_DENY, bad)
        for ok in ("GIT_PAGER=cat git diff " + F, "export PAGER=less; git status",
                   "git config user.name"):
            self.assertIsNone(gate.bash_line(ok, cwd=self.repo), ok)

    def test_ordinary_commands_pass(self):
        R = self.repo
        for ok in ("cd .claude && ls", "cat .claude/settings.json", "rm -rf build/*",
                   "rm *.pyc", "ls .claude/*", "cat .claude/req*.yaml",
                   "cd .claude && cat r*.yaml", "echo $HOME", "git status",
                   "cd lib && rm *.tmp", "cp a b", "cd .claude && ls *.md",
                   "sed -i 's/$/x/' notes.txt", "grep 'req.*' notes.txt",
                   "rm .claude/*.json", "echo hi > out.txt", "[ -f x ] && echo y",
                   "sed -n '$p' notes.txt", "awk '{print $1}' notes.txt",
                   "echo $HOME 2>&1 >/dev/null", "cd $D && make", "cat <<EOF\n$HOME\nEOF",
                   "rm x && echo $(date)", "cat $F > out.txt"):
            self.assertIsNone(gate.bash_line(ok, cwd=R), ok)

    def test_dollar_paths_deny_only_when_they_point_at_the_record(self):
        # The gate stops accidents. A $-built path counts only when its own
        # words, or a value set earlier in the call, say .claude or requirements.
        R = self.repo
        for ok in ('rm "$TMP/x"', "echo x > $OUT", 'cp a "$d/b"', "cat <<EOF >$OUT\nx\nEOF",
                   'cat <<EOF >"$(echo x)"\nx\nEOF', "rm $(echo x)", "rm `echo x`",
                   "echo x 2>$LOG", "sed -i 1d $F", "cat x | tee $OUT", "ls $a.yaml | xargs rm",
                   'rm "${a}.yaml"', "sed -e 's/$/x/' -i $F", "X=build; rm $X/out",
                   "cat .claude/settings.json; rm $TMP/x",
                   # A path deeper than .claude can't be the record.
                   'rm -rf "$WT/.claude/worktrees/a"', 'echo hi > "$D/.claude/rules/x.md"',
                   "echo x > $D/.claude/x", 'cp a "$d/.Claude/x"',
                   "export O=.claude/x; echo y > $O",
                   'rm -rf "$(git rev-parse --show-toplevel)/.claude/worktrees/a"'):
            self.assertIsNone(gate.bash_line(ok, cwd=R), ok)
        for bad in ('rm "$D/requirements.yaml"', 'X=.claude; rm "$X/requirements.yaml"',
                    'echo x > "$HOME/.claude/requirements.yaml"', "X=.claude; rm $X/r.yaml",
                    "a=.claude/requirements; rm $a.yaml", 'echo x > "$D/.claude/$F"',
                    'cp a "$d/.Claude"', "export O=.claude; echo y > $O/r",
                    "echo x > $(echo .claude)/y", 'P=.claude; Q=$P/r; rm "$Q.yaml"',
                    "X=.claude; echo y | tee ${X}/z", "X=.CLAUDE; ls $X/z | xargs rm",
                    'rm "$D/.claude${F}"'):
            self.assertEqual(gate.bash_line(bad, cwd=R), BASH_DENY, bad)
        # In a repo without a record, the $-built rule is off.
        for ok in ("X=.claude; rm $X/r.yaml", 'echo x > "$D/.claude/$F"'):
            self.assertIsNone(gate.bash_line(ok, cwd=self.bare), ok)

    def test_special_parameters_and_heredoc_code_pass(self):
        # loom-6518.10 live false denies. $? and the other special parameters
        # are never a path, and a regex's bare `$` isn't a variable.
        R = "/home/fkberthold/repos/loom"
        W = "cd " + R + "/.worktrees/w4 && "
        for ok in ("echo rc=$?", "ls; echo $?", "bash lib/tests/x.test.sh </dev/null; echo rc=$?",
                   "cd /tmp/w && bash t.sh </dev/null; echo rc=$?", "echo $HOME",
                   "bash x.sh </dev/null", 'echo "rc=$?"', "echo $# $$ $! $- $0 $1 $9 $* $@",
                   "echo ${?} ${#} ${$} ${!} ${-} ${0} ${*} ${@}",
                   W + "python3 - <<'EOF'\np='lib/tests/loom-mine-history.test.sh'\n"
                   "s=open(p).read()\nold='''if printf '%s' \"$*\" | grep -qi 'narrative arc' "
                   "\\\\\n   && [ -n \"$x\" ]; then'''\nnew=old.replace('a','b')\n"
                   "open(p,'w').write(s.replace(old,new))\nEOF",
                   W + "bash lib/tests/wing-rule-pointers.test.sh </dev/null; echo rc=$?; "
                   "sed -n 1,8p templates/design-doc/DESIGN-DOC.md.template",
                   W + "python3 - <<'EOF'\nimport re\nR=\"The project wing is the repo's base name "
                   "in lowercase, with `-` turned to `_`, unless `mempalace.yaml` says.\"\n"
                   "p='skills/x/SKILL.md'\ns=open(p).read()\n"
                   "s=re.sub(r'^The project wing.*$', R, s, flags=re.M)\nopen(p,'w').write(s)\nEOF",
                   W + "python3 - <<'EOF' 2>/dev/null || echo nopy\nEOF\n"
                   "sed -i 's|^  for var in \\$vars; do|  for var in $(printf \"%s\\\\n\" $vars "
                   "\\| sort -u); do|' lib/tests/x.test.sh",
                   W + "for t in audit-a*-flags bead-x; do bash lib/tests/${t%.test.sh}.test.sh "
                   "</dev/null >/dev/null 2>&1; echo \"$t $?\"; done",
                   "echo \"LIVE FALSE DENY: '\\$?' and python heredocs.\" >> /tmp/claude/notes.txt"):
            self.assertIsNone(gate.bash_line(ok, cwd=R), ok)
        F = ".claude/requirements.yaml"
        for bad in ("set -- " + F + "; rm \"$1\"", "set -- .claude/r*; rm $1",
                    "rm .claude/r$?*", "echo x > .claude/$#requirements.yaml",
                    "cat " + F + "; rm $_"):
            self.assertEqual(gate.bash_line(bad, cwd=self.repo), BASH_DENY, bad)

    def test_sed_edits_of_ordinary_files_pass(self):
        # loom-mqfw live false denies. A sed script's $, [ and { aren't a
        # path, and neither is a ${name[...]} subscript in an echo.
        R = self.repo
        for ok in ("sed -i 's/a/b/' script/test", "sed -i 's/x$/y/' script/test",
                   "sed -i -e 's/a/b/' -e 's/c/d/' script/test",
                   "sed -i.bak 's/a/b/' script/test", "sed -i '/^$/d' script/test",
                   "sed -i '3,$d' script/test", "sed -i -E 's/(a|b)+$/c/' script/test",
                   "sed -i 's/[0-9]*/N/g' script/test", "sed -i \"s/a/b/\" script/test",
                   "sed -i 's/{a,b}/c/' script/test", "sed -i 's/\\$HOME/~/' script/test",
                   "cd " + R + " && sed -i 's|echo \"script/test: ran \\$ran test file(s); "
                   "ALL GREEN\"|echo \"script/test: ran $ran test file(s); ALL GREEN in "
                   "${SECONDS}s\"|; s|FAILURES PRESENT (\\${#failed_files\\[@\\]} of \\$ran):\""
                   "|FAILURES PRESENT (${#failed_files[@]} of $ran) in ${SECONDS}s:\"|' "
                   "script/test && grep -n \"SECONDS\" script/test",
                   "sed -i 's|^for f in \"\\$LOOM_ROOT\"/lib/tests/\\*.test.sh; do|for f in "
                   "\"$LOOM_ROOT\"/lib/tests/*.test.sh; do\\n  [ \"$f\" = \"${BASH_SOURCE[0]}\" ] "
                   "\\&\\& continue\\n  case \"$f\" in */x.test.sh) continue ;; esac|' "
                   "lib/tests/x.test.sh",
                   "cd lib/tests && sed -i '34,35d' x.test.sh; cd ../.. ; for f in a b; do "
                   "echo \"== $f: $(bash lib/tests/$f.test.sh </dev/null 2>&1 | tail -2 | "
                   "tr '\\n' ' ') rc=${PIPESTATUS[0]}\"; done",
                   'echo "${arr[@]} ${#arr[@]} ${arr[0]}"'):
            self.assertIsNone(gate.bash_line(ok, cwd=R), ok)

    def test_sed_on_the_record_denied(self):
        R = self.repo
        F = ".claude/requirements.yaml"
        for bad in ("sed -i 's/a/b/' " + F, "sed -i.bak 's/a/b/' " + F,
                    "sed -i -e 's/a/b/' -e 's/c/d/' " + F, "sed -e 's/a/b/' -i " + F,
                    "sed --in-place 's/a/b/' " + F, "sed -i 's/x$/y/' " + F,
                    "sed -i 's/a/b/' ./" + F, "sed -i 's/a/b/' " + R + "/" + F,
                    "sed -i 's/a/b/' .CLAUDE/REQUIREMENTS.YAML",
                    "sed -i 's/a/b/' .claude/*.yaml", "sed -i 's/a/b/' .claude/r*",
                    "sed -i 's/a/b/' .claude/?equirements.yaml",
                    "sed -i 's/a/b/' .claude/[r]equirements.yaml",
                    "sed -i 's/a/b/' .claude/{requirements,x}.yaml",
                    "cd .claude && sed -i 's/a/b/' requirements.yaml",
                    "cd .claude && sed -i 's/a/b/' r*.yaml",
                    'sed -i \'s/a/b/\' "$PWD/' + F + '"',
                    "f=" + F + "; sed -i 's/a/b/' \"$f\"",
                    "sed -i 's/a/b/' $(echo " + F + ")",
                    "sed -i 's/a/b/' script/test " + F,
                    "sed 's/a/b/w " + F + "' x", "sed '1e rm .claude/r*' x",
                    "sed 's/a/b/' x > " + F, "sed 's/a/b/' x | tee " + F,
                    "sed -i 's/${a[0]}/b/' .claude/r*",
                    "rm .claude/${a[0]}*", "rm .claude/r${a[0]}*"):
            self.assertEqual(gate.bash_line(bad, cwd=R), BASH_DENY, bad)

    def test_long_cd_chain_and_deep_braces_stay_fast(self):
        # loom-6518.10 review F2 and F3. Past 64 folders the cwd is unknown,
        # and brace nesting too deep to expand counts as naming the record.
        chain = "cd a && " * 2000 + "rm r*.yaml"
        start = time.monotonic()
        self.assertEqual(gate.bash_line(chain, cwd=self.repo), BASH_DENY)
        self.assertLess(time.monotonic() - start, 2.0)
        self.assertIsNone(gate.bash_line("cd a && " * 2000 + "ls", cwd=self.repo))
        deep = "rm " + "{a," * 3000 + "b" + "}" * 3000 + "*"
        self.assertEqual(gate.bash_line(deep, cwd=self.repo), BASH_DENY)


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
    # big_transcript has the owner type this before the batch is shown.
    said = anchor("Let's review the batch.")
    after = record(
        [item(i + 1, "active", text=t, anchor=said,
              history=[propose(), entry("activate", reply=reply)])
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
                                   "    status: proposed\n    rev: 1\n    source: owner\n"
                                   "    anchor: {quote: hi, date: %s, where: chat}\n" % DAY)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_unchanged_items_not_rechecked(self):
        old = [item(1), item(2, text=TEXT2), item(3, text=TEXT3)]
        before = record(old)
        new = item(4, text="The SKILL shall log every search.", source="owner",
                   anchor=anchor("Log every search."))
        after = record(copy.deepcopy(old) + [new])
        self.assertEqual(gate.anchor_changes(before, after), ["loom-REQ-4"])
        self.write(json.dumps(before))
        with open(self.t, "a") as f:
            f.write(json.dumps(human("Log every search.", ts(9, 30))) + "\n")
        r = self.run_check("Write", file_path=self.rec, content=json.dumps(after))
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
