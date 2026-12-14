import json
import os
import stat
import sys
import tempfile
import time
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "plugin", "spine"))

import dispatch  # noqa: E402
import log  # noqa: E402
import registry  # noqa: E402


class Cmd0Test(unittest.TestCase):
    def test_cmd0(self):
        b = lambda cmd, tool="Bash": dispatch._base(
            {"tool_name": tool, "tool_input": {"command": cmd}}, "PreToolUse")
        self.assertEqual(b("/usr/local/bin/loom exception x")["cmd0"], "loom")
        self.assertEqual(b("  git status")["cmd0"], "git")
        self.assertNotIn("cmd0", b("loom x", tool="Edit"))
        self.assertNotIn("cmd0", b(""))


class RunCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def check(self, body, fail="open"):
        path = os.path.join(self.tmp.name, "10-t.sh")
        with open(path, "w") as f:
            f.write("#!/usr/bin/env bash\n# check: t\n# event: PreToolUse\n"
                    "# tools: Bash\n# fail: %s\n# reason: r\n# added: 2026-11-28\n%s\n"
                    % (fail, body))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return registry.parse_header(path)

    def test_run_check_timeout(self):
        c = self.check("sleep 60")
        t = time.time()
        r = dispatch.run_check(c, {}, dict(os.environ), timeout=0.5)
        self.assertEqual(r.kind, "error")
        self.assertLess(time.time() - t, 2)

    def test_run_check_protocol(self):
        run = lambda body: dispatch.run_check(self.check(body), {}, dict(os.environ))
        r = run("exit 0")
        self.assertEqual((r.kind, r.text), ("allow", ""))
        r = run("echo hello")
        self.assertEqual((r.kind, r.text), ("context", "hello"))
        r = run("echo first >&2; echo second >&2; exit 2")
        self.assertEqual((r.kind, r.text), ("deny", "first"))
        self.assertEqual(run("exit 7").kind, "error")
        self.assertEqual(run("echo oops >&2; exit 1").kind, "error")

    def test_stdin_gets_payload(self):
        r = dispatch.run_check(self.check("cat"), {"a": 1}, dict(os.environ))
        self.assertEqual(r.kind, "context")
        self.assertIn('"a": 1', r.text)


class MatcherErrorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.saved = {k: os.environ.get(k) for k in ("HOME", "CLAUDE_PLUGIN_ROOT")}
        os.environ["HOME"] = self.tmp.name
        os.environ["CLAUDE_PLUGIN_ROOT"] = self.tmp.name
        self.addCleanup(self.restore)
        os.makedirs(os.path.join(self.tmp.name, "checks"))

    def restore(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def add(self, fail):
        path = os.path.join(self.tmp.name, "checks", "10-m.sh")
        with open(path, "w") as f:
            f.write("#!/usr/bin/env bash\n# check: m\n# event: PreToolUse\n"
                    "# tools: Edit\n# match: path *.md\n# fail: %s\n"
                    "# reason: r\n# added: 2026-11-29\nexit 0\n" % fail)
        os.chmod(path, 0o755)

    def run_event(self):
        st = types.SimpleNamespace(name="adopted", root=self.tmp.name,
                                   repo_key="k", guest={})
        payload = {"tool_name": "Edit", "session_id": "s",
                   "tool_input": {"file_path": "a\x00b"}}
        return dispatch.run_tool_event("PreToolUse", payload, st)

    def test_matcher_error_is_a_crash(self):
        self.add("closed")
        rc, out, err = self.run_event()
        self.assertEqual(rc, 2)
        self.assertIn("Check m crashed, so this call is blocked.", err)
        self.add("open")
        rc, out, err = self.run_event()
        self.assertEqual((rc, out, err), (0, "", ""))
        errors = [r for r in log.read("k") if r.get("kind") == "error"]
        self.assertTrue(errors)
        self.assertEqual(errors[-1]["check"], "m")


class HeaderErrorLogTest(MatcherErrorTest):
    def test_unreadable_check_logged_once_on_tool_events(self):
        self.add("open")
        path = os.path.join(self.tmp.name, "checks", "10-m.sh")
        os.chmod(path, 0o111)
        self.addCleanup(os.chmod, path, 0o755)
        st = types.SimpleNamespace(name="adopted", root=self.tmp.name,
                                   repo_key="k", guest={})
        payload = {"tool_name": "Bash", "session_id": "s",
                   "tool_input": {"command": "ls"}}
        for _ in range(3):
            dispatch.run_tool_event("PreToolUse", payload, st)
        errs = [r for r in log.read("k")
                if r.get("kind") == "error" and r.get("check") == "_header"]
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("can't read", errs[0]["error"])


class OutputCutTest(MatcherErrorTest):
    def test_pointer_when_save_failed(self):
        path = os.path.join(self.tmp.name, "checks", "50-big.sh")
        with open(path, "w") as f:
            f.write("#!/usr/bin/env bash\n# check: big\n# event: SessionStart\n"
                    "# priority: 50\n# fail: open\n# reason: r\n"
                    "# added: 2026-12-09\nhead -c 20000 /dev/zero | tr '\\0' x\n")
        os.chmod(path, 0o755)
        state_dir = log.state_dir("k")
        os.makedirs(state_dir)
        # A file where the session-start folder goes makes every save fail.
        open(os.path.join(state_dir, "session-start"), "w").close()
        st = types.SimpleNamespace(name="adopted", root=self.tmp.name,
                                   main_root=self.tmp.name, repo_key="k",
                                   guest={})
        rc, out, err = dispatch.run_session_start({"session_id": "s"}, st)
        self.assertEqual(rc, 0)
        self.assertNotIn("full text in", out)
        self.assertIn("couldn't be saved", out)

    def test_tool_context_cut_is_marked(self):
        path = os.path.join(self.tmp.name, "checks", "20-wide.sh")
        with open(path, "w") as f:
            f.write("#!/usr/bin/env bash\n# check: wide\n# event: PreToolUse\n"
                    "# tools: Bash\n# fail: open\n# reason: r\n"
                    "# added: 2026-12-09\nhead -c 20000 /dev/zero | tr '\\0' x\n")
        os.chmod(path, 0o755)
        st = types.SimpleNamespace(name="adopted", root=self.tmp.name,
                                   repo_key="k", guest={})
        rc, out, err = dispatch.run_tool_event("PreToolUse", {
            "tool_name": "Bash", "session_id": "s",
            "tool_input": {"command": "ls"}}, st)
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(ctx), dispatch.CONTEXT_CAP)
        self.assertTrue(ctx.endswith("[cut]"), msg=ctx[-40:])


class DenyTargetTest(MatcherErrorTest):
    def test_deny_record_keeps_a_replayable_target(self):
        # loom-mqfw. A false deny can only be replayed from the log when the
        # target holds the whole command, up to a cap, plus the full sha.
        path = os.path.join(self.tmp.name, "checks", "10-no.sh")
        with open(path, "w") as f:
            f.write("#!/usr/bin/env bash\n# check: no\n# event: PreToolUse\n"
                    "# tools: Bash\n# fail: open\n# reason: r\n"
                    "# added: 2026-12-09\necho no >&2; exit 2\n")
        os.chmod(path, 0o755)
        st = types.SimpleNamespace(name="adopted", root=self.tmp.name,
                                   repo_key="k", guest={})
        mid = "echo " + "x" * 1500
        big = "echo " + "y" * 5000
        for cmd in (mid, big):
            dispatch.run_tool_event("PreToolUse", {
                "tool_name": "Bash", "session_id": "s",
                "tool_input": {"command": cmd}}, st)
        recs = [r for r in log.read("k")
                if r.get("kind") == "check" and r.get("outcome") == "deny"]
        self.assertEqual(recs[0]["target"], mid)
        self.assertEqual(len(recs[1]["target"]), dispatch.TARGET_CAP)
        self.assertEqual(dispatch.TARGET_CAP, 2000)
        self.assertEqual(recs[1]["target_sha"], dispatch.exceptions.target_sha(big))


if __name__ == "__main__":
    unittest.main()
