import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "plugin", "spine"))

import owner  # noqa: E402


def write_transcript(path, entries):
    with open(path, "w") as f:
        for e in entries:
            f.write(json.dumps(e) + "\n")


def human(text, ts="2026-11-27T10:10:00.000Z", **extra):
    e = {"type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
         "timestamp": ts, "isSidechain": False,
         "message": {"role": "user", "content": text}}
    e.update(extra)
    return e


class OwnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = os.path.join(self.tmp.name, "t.jsonl")

    def test_typed_prompt_counts(self):
        write_transcript(self.p, [human("Yes, run it")])
        self.assertTrue(owner.owner_said(self.p, "yes, run it", None))

    def test_tool_result_does_not_count(self):
        write_transcript(self.p, [{
            "type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
            "timestamp": "2026-11-27T10:10:00.000Z",
            "toolUseResult": {"x": 1},
            "message": {"content": [{"type": "tool_result", "tool_use_id": "a",
                                     "content": "yes, run it"}]}}])
        self.assertFalse(owner.owner_said(self.p, "yes, run it", None))
        write_transcript(self.p, [{
            "type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
            "timestamp": "2026-11-27T10:10:00.000Z",
            "message": {"content": [{"type": "tool_result", "tool_use_id": "a",
                                     "content": "yes, run it"}]}}])
        self.assertFalse(owner.owner_said(self.p, "yes, run it", None))

    def test_meta_reminders_notifications_do_not_count(self):
        q = "approved"
        cases = [
            human(q, isMeta=True),
            {"type": "user", "timestamp": "2026-11-27T10:10:00Z",
             "message": {"content": "<system-reminder>approved</system-reminder>"}},
            {"type": "user", "origin": {"kind": "task-notification"},
             "promptSource": "system", "timestamp": "2026-11-27T10:10:00Z",
             "message": {"content": "<task-notification>approved"}},
            human(q, isSidechain=True),
        ]
        for c in cases:
            write_transcript(self.p, [c])
            self.assertFalse(owner.owner_said(self.p, q, None), c)

    def test_compact_summary_does_not_count(self):
        write_transcript(self.p, [human("approved", isCompactSummary=True)])
        self.assertFalse(owner.owner_said(self.p, "approved", None))

    def test_after_bound(self):
        write_transcript(self.p, [human("go", ts="2026-11-27T10:00:00.000Z")])
        self.assertFalse(owner.owner_said(self.p, "go", "2026-11-27T10:05:00Z"))
        write_transcript(self.p, [human("go", ts="2026-11-27T10:10:00.000Z")])
        self.assertTrue(owner.owner_said(self.p, "go", "2026-11-27T10:05:00Z"))

    def test_after_with_bad_timestamp(self):
        write_transcript(self.p, [human("go", ts="garbage")])
        self.assertFalse(owner.owner_said(self.p, "go", "2026-11-27T10:05:00Z"))
        self.assertTrue(owner.owner_said(self.p, "go", None))

    def test_unparseable_after_never_matches(self):
        write_transcript(self.p, [human("go")])
        for after in ("garbage", "", "2026-13-40T99:00:00Z"):
            self.assertFalse(owner.owner_said(self.p, "go", after), after)

    def test_after_is_strict(self):
        write_transcript(self.p, [human("go", ts="2026-11-27T10:10:00.000Z")])
        self.assertFalse(owner.owner_said(self.p, "go", "2026-11-27T10:10:00Z"))
        self.assertTrue(owner.owner_said(self.p, "go", "2026-11-27T10:09:59.999Z"))

    def test_after_with_numeric_offset(self):
        write_transcript(self.p, [human("go", ts="2026-11-27T10:10:00.000Z")])
        # 11:05+01:00 is 10:05Z, before the entry.
        self.assertTrue(owner.owner_said(self.p, "go", "2026-11-27T11:05:00+01:00"))
        # 11:15+01:00 is 10:15Z, after the entry.
        self.assertFalse(owner.owner_said(self.p, "go", "2026-11-27T11:15:00+01:00"))

    def test_tool_use_result_alone_does_not_count(self):
        write_transcript(self.p, [human("yes, run it", toolUseResult={"x": 1})])
        self.assertFalse(owner.owner_said(self.p, "yes, run it", None))

    def test_on_date_with_after(self):
        ts = "2026-11-27T12:00:00.000Z"
        write_transcript(self.p, [human("go", ts=ts)])
        day = owner._local_date(owner.parse_ts(ts))
        self.assertTrue(owner.owner_said(
            self.p, "go", "2026-11-27T11:00:00Z", on_date=day))
        self.assertFalse(owner.owner_said(
            self.p, "go", "2026-11-27T13:00:00Z", on_date=day))
        self.assertFalse(owner.owner_said(
            self.p, "go", "2026-11-27T11:00:00Z", on_date="1999-01-01"))

    def test_pasted_content_counts(self):
        write_transcript(self.p, [human(
            'x <pasted_content id="1">ship   it\nnow</pasted_content>')])
        self.assertTrue(owner.owner_said(self.p, "ship it now", None))

    def test_text_blocks_join(self):
        write_transcript(self.p, [human([
            {"type": "text", "text": "hello"},
            {"type": "tool_result", "content": "secret"},
            {"type": "text", "text": "world"}])])
        self.assertTrue(owner.owner_said(self.p, "hello world", None))
        self.assertFalse(owner.owner_said(self.p, "secret", None))

    def test_main_transcript_from_worker_path(self):
        self.assertEqual(
            owner.main_transcript("/h/p/abc/subagents/agent-1.jsonl", "abc"),
            "/h/p/abc.jsonl")

    def test_main_transcript_main_path_unchanged(self):
        self.assertEqual(owner.main_transcript("/h/p/abc.jsonl", "abc"),
                         "/h/p/abc.jsonl")
        self.assertEqual(owner.main_transcript("/h/p/abc/subagents/a.jsonl", "zzz"),
                         "/h/p/abc/subagents/a.jsonl")

    def test_format_drift(self):
        write_transcript(self.p, [{
            "type": "user", "timestamp": "2026-11-27T10:10:00Z",
            "message": {"content": "approved"}}])
        self.assertFalse(owner.format_ok(self.p))
        e = human("approved")
        del e["promptSource"]
        write_transcript(self.p, [e])
        self.assertFalse(owner.format_ok(self.p))
        self.assertFalse(owner.owner_said(self.p, "approved", None))
        write_transcript(self.p, [human("approved")])
        self.assertTrue(owner.format_ok(self.p))

    def test_non_string_and_empty_quote(self):
        write_transcript(self.p, [human("approved 1")])
        for q in (1, ["approved"], True, None, "", "   \n"):
            self.assertFalse(owner.owner_said(self.p, q, None), q)

    def test_word_boundaries(self):
        cases = [
            ("o", "No, don't run the force push", False),
            ("loom allow fixture-deny", "loom allow fixture-deny-two", False),
            ("loom allow fixture-deny", "ok, loom allow fixture-deny please", True),
            ("loom allow fixture-deny", "Loom   allow\nfixture-deny.", True),
        ]
        for q, text, want in cases:
            write_transcript(self.p, [human(text)])
            self.assertEqual(owner.owner_said(self.p, q, None), want, (q, text))

    def test_prompt_source(self):
        write_transcript(self.p, [human("go", promptSource="suggestion_accepted")])
        self.assertFalse(owner.owner_said(self.p, "go", None))
        e = human("go")
        del e["promptSource"]
        write_transcript(self.p, [e])
        self.assertFalse(owner.owner_said(self.p, "go", None))
        write_transcript(self.p, [human("go", promptSource="queued")])
        self.assertTrue(owner.owner_said(self.p, "go", None))

    def test_missing_file_and_bad_lines(self):
        missing = os.path.join(self.tmp.name, "nope.jsonl")
        self.assertFalse(owner.format_ok(missing))
        self.assertEqual(list(owner.owner_entries(missing)), [])
        with open(self.p, "w") as f:
            f.write("not json\n")
            f.write(json.dumps(human("ok")) + "\n")
        self.assertTrue(owner.owner_said(self.p, "ok", None))


def assistant(text, ts, block_type="text", **extra):
    block = {"type": block_type}
    if block_type == "text":
        block["text"] = text
    else:
        block["input"] = {"command": text}
    e = {"type": "assistant", "timestamp": ts, "isSidechain": False,
         "message": {"role": "assistant", "content": [block]}}
    e.update(extra)
    return e


class LatestShowingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = os.path.join(self.tmp.name, "t.jsonl")

    def test_latest_showing_newest_wins(self):
        write_transcript(self.p, [
            assistant("see loom-REQ-1", "2026-11-27T10:00:00Z"),
            assistant("see loom-REQ-1 again", "2026-11-27T11:00:00Z"),
        ])
        self.assertEqual(owner.latest_showing(self.p, "loom-REQ-1"),
                         "2026-11-27T11:00:00Z")

    def test_latest_showing_skips_sidechain_and_tool_use(self):
        write_transcript(self.p, [
            assistant("loom-REQ-1", "2026-11-27T10:00:00Z", isSidechain=True),
            assistant("loom-REQ-1", "2026-11-27T11:00:00Z", block_type="tool_use"),
        ])
        self.assertIsNone(owner.latest_showing(self.p, "loom-REQ-1"))

    def test_latest_showing_folds_whitespace(self):
        write_transcript(self.p, [
            assistant("Given a USER   When X", "2026-11-27T10:00:00Z")])
        self.assertEqual(owner.latest_showing(self.p, "Given a USER\nWhen X"),
                         "2026-11-27T10:00:00Z")

    def test_latest_showing_curly_quotes_differ(self):
        write_transcript(self.p, [
            assistant("say \u201chi\u201d", "2026-11-27T10:00:00Z")])
        self.assertIsNone(owner.latest_showing(self.p, 'say "hi"'))

    def test_latest_showing_id_boundary(self):
        write_transcript(self.p, [
            assistant("loom-REQ-2@31", "2026-11-27T10:00:00Z")])
        self.assertIsNone(owner.latest_showing(self.p, "loom-REQ-2@3"))

    def test_owner_said_on_date_local(self):
        old = os.environ.get("TZ")
        os.environ["TZ"] = "America/Chicago"
        time.tzset()

        def restore():
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()
        self.addCleanup(restore)
        write_transcript(self.p, [human("approved", ts="2026-11-30T05:30:00Z")])
        self.assertTrue(owner.owner_said(self.p, "approved", None, on_date="2026-11-29"))
        self.assertFalse(owner.owner_said(self.p, "approved", None, on_date="2026-11-30"))

    def test_owner_said_skips_compact_summary(self):
        write_transcript(self.p, [human("approved", isCompactSummary=True)])
        self.assertFalse(owner.owner_said(self.p, "approved", None))


class AnchorHelpersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = os.path.join(self.tmp.name, "t.jsonl")

    def test_strip_pasted_removes_matched_span(self):
        out = owner.strip_pasted('a <pasted_content id="7">secret</pasted_content id="7"> b')
        self.assertNotIn("secret", out)
        self.assertIn("a", out)
        self.assertIn("b", out)

    def test_strip_pasted_leaves_unmatched_ids(self):
        text = 'a <pasted_content id="7">secret</pasted_content id="8"> b'
        self.assertEqual(owner.strip_pasted(text), text)

    def test_owner_said_typed_only_skips_paste(self):
        write_transcript(self.p, [human(
            'x <pasted_content id="3">ship it</pasted_content id="3"> y')])
        self.assertTrue(owner.owner_said(self.p, "ship it", None))
        self.assertFalse(owner.owner_said(self.p, "ship it", None, typed_only=True))
        t = owner.Transcript(self.p)
        self.assertTrue(t.owner_said("ship it", None))
        self.assertFalse(t.owner_said("ship it", None, typed_only=True))

    def test_strip_pasted_blocks_cross_paste_match(self):
        # The typed words on either side of a paste don't join up, but a
        # quote ending right at the paste still matches.
        write_transcript(self.p, [
            human('Log every <pasted_content id="4">x</pasted_content id="4"> search.'),
            human('Ship it<pasted_content id="5">x</pasted_content id="5"> now.')])
        for t in (owner.Transcript(self.p), None):
            def said(quote):
                if t is None:
                    return owner.owner_said(self.p, quote, None, typed_only=True)
                return t.owner_said(quote, None, typed_only=True)
            self.assertFalse(said("Log every search."))
            self.assertTrue(said("Log every"))
            self.assertTrue(said("search."))
            self.assertTrue(said("Ship it"))
            self.assertTrue(said("now."))
            self.assertFalse(said("it now."))
            # A quote holding the NUL itself never matches a paste.
            self.assertFalse(said("\x00"))
            self.assertFalse(said("Log every \x00 search."))

    def test_owner_said_before_bound(self):
        write_transcript(self.p, [human("go", ts="2026-11-27T10:00:00Z")])
        self.assertTrue(owner.owner_said(self.p, "go", None, before="2026-11-27T11:00:00Z"))
        self.assertFalse(owner.owner_said(self.p, "go", None, before="2026-11-27T09:00:00Z"))
        self.assertFalse(owner.owner_said(self.p, "go", None, before="2026-11-27T10:00:00Z"))
        t = owner.Transcript(self.p)
        self.assertTrue(t.owner_said("go", None, before="2026-11-27T11:00:00Z"))
        self.assertFalse(t.owner_said("go", None, before="2026-11-27T09:00:00Z"))

    def test_owner_said_when_earliest(self):
        write_transcript(self.p, [
            human("go now", ts="2026-11-27T12:00:00Z"),
            human("go", ts="2026-11-27T10:00:00Z"),
        ])
        t = owner.Transcript(self.p)
        self.assertEqual(t.owner_said_when("go"), "2026-11-27T10:00:00Z")
        self.assertIsNone(t.owner_said_when("stop"))

    def test_owner_said_when_typed_only_on_date_and_undated(self):
        # loom-6518.7. A pasted match, another day's match and an undated row
        # each drop out.
        early, late = "2026-11-27T10:00:00Z", "2026-11-28T12:00:00Z"
        write_transcript(self.p, [
            human("go", ts=None),
            human('see <pasted_content id="1">go</pasted_content id="1">', ts=early),
            human("go", ts=late),
        ])
        t = owner.Transcript(self.p)
        self.assertEqual(t.owner_said_when("go"), early)
        self.assertEqual(t.owner_said_when("go", typed_only=True), late)
        late_day = owner._local_date(owner.parse_ts(late))
        early_day = owner._local_date(owner.parse_ts(early))
        self.assertEqual(t.owner_said_when("go", on_date=late_day), late)
        self.assertEqual(t.owner_said_when("go", on_date=early_day), early)
        self.assertIsNone(t.owner_said_when("go", on_date=early_day, typed_only=True))
        self.assertIsNone(t.owner_said_when("go", on_date="2026-01-01"))

    def test_strip_pasted_two_spans(self):
        text = ('a <pasted_content id="1">one</pasted_content id="1"> b '
                '<pasted_content id="2">two</pasted_content id="2"> c')
        out = owner.strip_pasted(text)
        self.assertEqual(out, "a \x00 b \x00 c")
        # Two spans with the same id each close at their own end tag.
        same = ('<pasted_content id="1">x</pasted_content id="1"> kept '
                '<pasted_content id="1">y</pasted_content id="1">')
        self.assertEqual(owner.strip_pasted(same), "\x00 kept \x00")
        write_transcript(self.p, [human(text)])
        t = owner.Transcript(self.p)
        self.assertTrue(t.owner_said("b", None, typed_only=True))
        self.assertFalse(t.owner_said("two", None, typed_only=True))
        self.assertFalse(t.owner_said("b c", None, typed_only=True))

    def test_session_path_same_folder(self):
        self.assertEqual(owner.session_path("/p/proj/abc.jsonl", "def"),
                         "/p/proj/def.jsonl")

    def test_transcript_keeps_path(self):
        write_transcript(self.p, [human("go")])
        self.assertEqual(owner.Transcript(self.p).path, self.p)


class TranscriptTest(unittest.TestCase):
    """The one-pass reader answers as the per-call helpers do (I1)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = os.path.join(self.tmp.name, "t.jsonl")

    def test_matches_the_per_call_helpers(self):
        write_transcript(self.p, [
            assistant("Proposal: loom-REQ-1@1", "2026-11-27T10:00:00Z"),
            assistant("loom-REQ-1@1", "2026-11-27T12:00:00Z", isSidechain=True),
            assistant("loom-REQ-1@1", "2026-11-27T12:00:00Z", block_type="tool_use"),
            assistant("loom-REQ-1@1 again", "garbage"),
            human("meta yes", ts="2026-11-27T10:05:00Z", isMeta=True),
            human("summary yes", ts="2026-11-27T10:05:00Z", isCompactSummary=True),
            human("worker yes", ts="2026-11-27T10:05:00Z", isSidechain=True),
            human("suggested yes", ts="2026-11-27T10:05:00Z", promptSource="suggestion_accepted"),
            {"type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
             "timestamp": "2026-11-27T10:05:00Z", "toolUseResult": {"x": 1},
             "message": {"content": "tool yes"}},
            human("Accept   it.", ts="2026-11-27T10:05:00Z"),
            human("queued yes", ts="2026-11-27T10:06:00Z", promptSource="queued"),
            human("undated yes", ts="garbage"),
            "not json",
        ])
        t = owner.Transcript(self.p)
        self.assertEqual(t.format_ok, owner.format_ok(self.p))
        self.assertTrue(t.format_ok)
        for needle in ("loom-REQ-1@1", "loom-REQ-1", "Proposal:", "nothing", "", None):
            self.assertEqual(t.latest_showing(needle), owner.latest_showing(self.p, needle), needle)
        self.assertEqual(t.latest_showing("loom-REQ-1@1"), "2026-11-27T10:00:00Z")
        quotes = ("accept it.", "meta yes", "summary yes", "worker yes", "suggested yes",
                  "tool yes", "queued yes", "undated yes", "Accept", "accept it", 1, "")
        for q in quotes:
            for after in (None, "2026-11-27T10:00:00Z", "2026-11-27T10:05:30Z", "bad"):
                for day in (None, owner._local_date(owner.parse_ts("2026-11-27T10:05:00Z")),
                            "1999-01-01"):
                    self.assertEqual(t.owner_said(q, after, on_date=day),
                                     owner.owner_said(self.p, q, after, on_date=day),
                                     (q, after, day))
        self.assertTrue(t.owner_said("accept it.", "2026-11-27T10:00:00Z"))
        self.assertTrue(t.owner_said("queued yes", "2026-11-27T10:05:30Z"))
        self.assertFalse(t.owner_said("meta yes", None))

    def test_missing_file_and_format_drift(self):
        self.assertFalse(owner.Transcript(os.path.join(self.tmp.name, "nope")).format_ok)
        self.assertFalse(owner.Transcript("").format_ok)
        e = human("approved")
        del e["promptSource"]
        write_transcript(self.p, [e])
        t = owner.Transcript(self.p)
        self.assertFalse(t.format_ok)
        self.assertFalse(t.owner_said("approved", None))


if __name__ == "__main__":
    unittest.main()
