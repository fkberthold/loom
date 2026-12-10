import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "plugin"))

from memory import gate, hub, recovery  # noqa: E402
import fakehub  # noqa: E402

RESTART = ["systemctl", "--user", "restart", "mempalace-hub.service"]


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.fake = fakehub.FakeHub()
        self.proc = os.path.join(self.home, "emptyproc")
        os.makedirs(self.proc)
        self.calls = []
        self.sleeps = []
        self.now = 0.0

    def tearDown(self):
        try:
            self.fake.stop()
        except Exception:
            pass
        self._tmp.cleanup()

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s

    def clock(self):
        return self.now

    def run_ok(self, cmd, **kw):
        self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def run_starts_hub(self, cmd, **kw):
        self.calls.append(cmd)
        fakehub.write_home(self.home, port=self.fake.port, unit=True)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def recover(self, run, wait_s=6.0):
        return recovery.recover(home=self.home, run=run, sleep=self.sleep,
                                wait_s=wait_s, proc=self.proc,
                                clock=self.clock)

    def add_fat(self, pid=4242, rss=230000, cwd="/some/where"):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(b"python\0mempalace-mcp\0")
        with open(os.path.join(d, "comm"), "w") as f:
            f.write("mempalace-mcp\n")
        with open(os.path.join(d, "status"), "w") as f:
            f.write(f"VmRSS:\t {rss} kB\n")
        os.symlink(cwd, os.path.join(d, "cwd"))

    def test_recover_restarts_and_comes_back(self):
        fakehub.write_home(self.home, unit=True)
        st, restarted = self.recover(self.run_starts_hub)
        self.assertEqual(st.state, "ok", st.detail)
        self.assertTrue(restarted)
        self.assertEqual(self.calls, [RESTART])

    def test_recover_gives_up_after_wait(self):
        fakehub.write_home(self.home, unit=True)
        st, restarted = self.recover(self.run_ok, wait_s=5.0)
        self.assertEqual(st.state, "down")
        self.assertTrue(restarted)
        self.assertEqual(self.sleeps, [0.5] * 6)

    def test_recover_skips_ok_and_not_set_up(self):
        st, restarted = self.recover(self.run_ok)
        self.assertEqual((st.state, restarted), ("not_set_up", False))
        fakehub.write_home(self.home, port=self.fake.port)
        st, restarted = self.recover(self.run_ok)
        self.assertEqual((st.state, restarted), ("ok", False))
        self.assertEqual(self.calls, [])

    def test_recover_skips_fat_only(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.add_fat()
        st, restarted = self.recover(self.run_ok)
        self.assertEqual(st.state, "down")
        self.assertFalse(restarted)
        self.assertEqual(self.calls, [])

    def test_recover_stops_polling_once_only_a_fat_proxy_is_left(self):
        fakehub.write_home(self.home, unit=True)
        self.add_fat()
        st, restarted = self.recover(self.run_starts_hub)
        self.assertTrue(restarted)
        self.assertEqual(st.state, "down")
        self.assertTrue(st.detail.startswith("fat mempalace-mcp proxy"))
        self.assertEqual(len(self.sleeps), 1)

    def test_recover_survives_a_failing_restart_command(self):
        fakehub.write_home(self.home, unit=True)

        def boom(cmd, **kw):
            self.calls.append(cmd)
            raise FileNotFoundError("systemctl")

        st, restarted = self.recover(boom, wait_s=3.5)
        self.assertEqual(st.state, "down")
        self.assertTrue(restarted)
        self.assertEqual(self.calls, [RESTART])
        self.assertEqual(self.sleeps, [0.5] * 3)

        def timeout(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 1)

        st, restarted = self.recover(timeout, wait_s=3.5)
        self.assertTrue(restarted)

    def test_recover_worst_case_within_budget(self):
        down = hub.Status("down", "health check failed (TimeoutError)")

        def slow_status(**kw):
            self.now += recovery.HEALTH_S
            return down

        def slow_run(cmd, **kw):
            self.calls.append(cmd)
            self.now += 3.0
            return subprocess.CompletedProcess(cmd, 0, "", "")

        for wait_s in (6.0, 10.0):
            self.now = 0.0
            with mock.patch.object(recovery, "status", slow_status):
                st, restarted = recovery.recover(
                    home=self.home, run=slow_run, sleep=self.sleep,
                    wait_s=wait_s, proc=self.proc, clock=self.clock)
            self.assertEqual((st.state, restarted), ("down", True))
            self.assertLessEqual(self.now, wait_s + 0.5)

    def test_health_wait_is_the_hub_timeout(self):
        self.assertIs(recovery.HEALTH_S, hub.HEALTH_TIMEOUT_S)

    def test_default_wait_fits_inside_the_spine_kill(self):
        import inspect
        wait_s = inspect.signature(recovery.recover).parameters["wait_s"].default
        # The first status call and the restart both run inside the wait.
        self.assertLessEqual(
            hub.HEALTH_TIMEOUT_S + recovery.RESTART_TIMEOUT_S, wait_s)
        # The checks stop at 9 s and the spine kills at 10 s.
        spine_kill_s = 10.0
        # open_hub runs one status call, then recover with wait_s.
        self.assertLessEqual(hub.HEALTH_TIMEOUT_S + wait_s, gate.CHECK_BUDGET_S)
        self.assertLess(gate.CHECK_BUDGET_S, spine_kill_s)

    def test_recover_is_annotated(self):
        self.assertIn("return", recovery.recover.__annotations__)

    def test_restart_timeout_is_short(self):
        self.assertLessEqual(recovery.RESTART_TIMEOUT_S, 3.0)

    def test_instructions_lines(self):
        st = hub.Status("down", "health check failed (URLError)")
        self.assertEqual(recovery.instructions(st).split("\n"), [
            "MemPalace is down: health check failed (URLError).",
            "1. systemctl --user status mempalace-hub.service",
            "2. journalctl --user -u mempalace-hub.service -n 100 --no-pager",
            "3. systemctl --user restart mempalace-hub.service",
            "4. The hub runbook is memory-server/docs/upstream-hub.md in the "
            "loom repo. Section 2 lists the four config traps, and section 3 "
            "the full checks.",
        ])
        fat = hub.Status("down", "fat mempalace-mcp proxy running (pid 4242)",
                         fat=[hub.Proxy(4242, 230000, "/some/where")])
        self.assertEqual(recovery.instructions(fat).split("\n"), [
            "MemPalace is down: fat mempalace-mcp proxy running (pid 4242).",
            "A MemPalace proxy fell back to local mode (pid 4242, 225 MB, "
            "session in /some/where). Restart that Claude Code session.",
        ])

    def test_instructions_mixed_hub_down_plus_fat_proxy(self):
        st = hub.Status("down", "health check failed (URLError)",
                        fat=[hub.Proxy(7, 102400, "/a"), hub.Proxy(8, 61440, "/b")])
        lines = recovery.instructions(st).split("\n")
        self.assertEqual(len(lines), 7)
        self.assertTrue(lines[1].startswith("1. "))
        self.assertTrue(lines[4].startswith("4. "))
        self.assertIn("pid 7, 100 MB, session in /a", lines[5])
        self.assertIn("pid 8, 60 MB, session in /b", lines[6])

    def test_non_down_gives_empty_strings(self):
        for state in ("ok", "not_set_up"):
            st = hub.Status(state, "x")
            self.assertEqual(recovery.instructions(st), "")
            self.assertEqual(recovery.down_line(st), "")

    def test_down_line_is_one_line(self):
        st = hub.Status("down", "health check failed (URLError)")
        line = recovery.down_line(st)
        self.assertNotIn("\n", line)
        self.assertEqual(
            line,
            "MemPalace is down (health check failed (URLError)), and that "
            "blocks tasks until it's fixed. Try systemctl --user restart "
            "mempalace-hub.service, and if it stays down see "
            "memory-server/docs/upstream-hub.md in the loom repo.")
        fat = hub.Status("down", "fat mempalace-mcp proxy running (pid 4242)",
                         fat=[hub.Proxy(4242, 230000, "/some/where")])
        line = recovery.down_line(fat)
        self.assertNotIn("\n", line)
        self.assertTrue(line.endswith(
            "Restart the Claude Code session in /some/where. Rules: "
            ".claude/rules/loom-process.md, When memory is down."), line)
        self.assertIn("fat mempalace-mcp proxy", line)
        mixed = hub.Status("down", "health check failed (URLError)",
                           fat=[hub.Proxy(4242, 230000, "/some/where")])
        self.assertIn("Try systemctl --user restart", recovery.down_line(mixed))


if __name__ == "__main__":
    unittest.main()
