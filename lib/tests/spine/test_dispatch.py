import os
import stat
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "plugin", "spine"))

import dispatch  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
