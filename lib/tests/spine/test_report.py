import datetime
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "plugin", "spine"))

import report  # noqa: E402

NOW = datetime.datetime(2026, 11, 28, tzinfo=datetime.timezone.utc)


def run(tool, outcome="pass", check=None, agent="main", ts="2026-11-27T00:00:00.000Z",
        session="s1", co=None, cmd0=None):
    """One tool call: a PreToolUse run, plus a PostToolUse run unless denied."""
    base = {"session": session, "agent": agent, "tool": tool, "ts": ts}
    if cmd0:
        base["cmd0"] = cmd0
    pre = dict(base, event="PreToolUse")
    recs = []
    if check:
        recs.append(dict(pre, kind="check", check=check,
                         outcome=co or outcome))
    recs.append(dict(pre, kind="call", outcome=outcome))
    if outcome != "deny":
        recs.append(dict(base, event="PostToolUse", kind="call", outcome="pass"))
    return recs


def flat(*runs):
    return [r for x in runs for r in x]


class ReportTest(unittest.TestCase):
    def test_dodge_counted(self):
        recs = flat(run("Edit", "deny", "c"), run("Bash"), run("Edit"), run("Edit"))
        self.assertEqual(report.dodges(recs)["c"], 1)

    def test_deny_own_instructions_not_a_dodge(self):
        recs = flat(run("Edit", "deny", "c"), run("AskUserQuestion"),
                    run("Bash", cmd0="loom"), run("Edit"))
        self.assertEqual(report.dodges(recs)["c"], 0)

    def test_passing_same_tool_retry_ends_lookahead(self):
        # loom-6518.9. A retry with the same tool that passes settles the deny.
        recs = flat(run("Edit", "deny", "c"), run("Edit"), run("Bash"))
        self.assertEqual(report.dodges(recs)["c"], 0)

    def test_same_tool_retry_denied_again_keeps_looking(self):
        recs = flat(run("Edit", "deny", "c"), run("Edit", "deny"), run("Bash"))
        self.assertEqual(report.dodges(recs)["c"], 1)

    def test_switch_to_tool_the_deny_names_not_a_dodge(self):
        for tool in ("Edit", "Write", "MultiEdit", "Read"):
            recs = flat(run("Bash", "deny", "intent-apply-gate"), run(tool))
            self.assertEqual(report.dodges(recs)["intent-apply-gate"], 0, tool)

    def test_switch_to_unnamed_tool_still_a_dodge(self):
        recs = flat(run("Bash", "deny", "intent-apply-gate"), run("Grep"))
        self.assertEqual(report.dodges(recs)["intent-apply-gate"], 1)

    def test_edit_denied_then_write_is_a_dodge(self):
        recs = flat(run("Edit", "deny", "intent-apply-gate"), run("Write"))
        self.assertEqual(report.dodges(recs)["intent-apply-gate"], 1)

    def test_named_tools_belong_to_their_check(self):
        recs = flat(run("Bash", "deny", "c"), run("Edit"))
        self.assertEqual(report.dodges(recs)["c"], 1)

    def test_post_runs_do_not_shrink_window(self):
        recs = flat(run("Edit", "deny", "c"), run("Edit", "deny"),
                    run("Edit", "deny"), run("Bash"))
        self.assertEqual(report.dodges(recs)["c"], 1)

    def test_no_dodge_after_window(self):
        recs = flat(run("Edit", "deny", "c"), run("Edit", "deny"),
                    run("Edit", "deny"), run("Edit", "deny"), run("Bash"))
        self.assertEqual(report.dodges(recs)["c"], 0)

    def test_dodge_scoped_to_agent(self):
        recs = flat(run("Edit", "deny", "c"), run("Bash", agent="a1"),
                    run("Bash", session="s2"))
        self.assertEqual(report.dodges(recs)["c"], 0)

    def test_summarize_counts(self):
        recs = flat(run("Edit", "deny", "c"), run("Bash"),
                    run("Edit", "pass", "c", co="allow"), run("Edit", "pass", "c", co="exception"),
                    [{"kind": "error", "check": "c", "error": "x", "ts": "2026-11-27T00:00:00.000Z"}],
                    run("Bash", "error", "d", co="error"))
        rows = report.summarize(recs)
        self.assertEqual(rows["c"], {"fires": 3, "denies": 1, "exceptions": 1,
                                     "errors": 1, "noted": 0, "dodges": 1})
        self.assertEqual(rows["d"]["errors"], 1)

    def test_report_counts_noted(self):
        note = {"kind": "note", "check": "loom-state-guard", "note": "names-protected",
                "ts": "2026-11-27T00:00:00.000Z"}
        rows = report.summarize([note, note])
        self.assertEqual(rows["loom-state-guard"]["noted"], 2)
        self.assertEqual(rows["loom-state-guard"]["fires"], 0)

    def test_summarize_since(self):
        recs = flat(run("Edit", "deny", "c", ts="2026-01-01T00:00:00.000Z"))
        self.assertEqual(report.summarize(recs, "2026-06-01"), {})

    def test_nudge_threshold(self):
        def exc(n, ts):
            return flat(*[run("Edit", "pass", "c", co="exception", ts=ts)
                          for _ in range(n)])
        recent = "2026-11-20T00:00:00.000Z"
        old = "2026-11-01T00:00:00.000Z"
        self.assertEqual(len(report.nudges(exc(3, recent), NOW)), 1)
        self.assertIn("Check c had 3 exceptions and 0 dodges in 14 days. "
                      "Fix or drop it? That's the owner's call.",
                      report.nudges(exc(3, recent), NOW)[0])
        self.assertEqual(report.nudges(exc(2, recent), NOW), [])
        self.assertEqual(report.nudges(exc(3, old), NOW), [])


if __name__ == "__main__":
    unittest.main()
