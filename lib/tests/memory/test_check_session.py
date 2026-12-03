import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, HERE)

import fakehub  # noqa: E402

CHECK = os.path.join(ROOT, "plugin", "checks", "25-memory-session.py")
NOT_SET_UP = ("Memory isn't set up on this machine (no MemPalace hub), so tasks "
              "run without it. To set it up, follow memory-server/docs/"
              "upstream-hub.md section 1 in the loom repo.")
SKIPPED = ("Recall was skipped to stay inside the check's time limit. "
           "Run /recall <topic> to pull it in.")


def entry(i, text="some text"):
    return {"drawer_id": f"drawer_{i}", "text": text, "wing": "loom",
            "room": "decisions", "filed_at": "2026-12-03T06:54:08.466175+00:00"}


def bead(i, updated):
    b = {"id": f"loom-{i}", "title": f"Bead {i}", "description": "d"}
    if updated is not None:
        b["updated_at"] = updated
    return b


class CheckSessionTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self._tmp.name, "home")
        self.bin = os.path.join(self._tmp.name, "bin")
        self.repo = os.path.join(self._tmp.name, "repo")
        self.proc = os.path.join(self._tmp.name, "proc")
        for d in (self.home, self.bin, self.repo, self.proc):
            os.makedirs(d)
        # PATH holds only the fake bin dir, so a real bd or systemctl never
        # runs. The tools the fake scripts use are linked in.
        for tool in ("cat", "sleep", "cp", "mkdir"):
            real = shutil.which(tool)
            if real:
                os.symlink(real, os.path.join(self.bin, tool))
        self.fake = fakehub.FakeHub()
        self.systemctl_log = os.path.join(self._tmp.name, "systemctl.log")

    def tearDown(self):
        try:
            self.fake.stop()
        except Exception:
            pass
        self._tmp.cleanup()

    def script(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def fake_bd(self, beads, delay=0):
        data = os.path.join(self._tmp.name, "beads.json")
        with open(data, "w") as f:
            json.dump(beads, f)
        self.script("bd", f"sleep {delay}\ncat '{data}'\n")

    def fake_systemctl(self, starts_hub=None):
        body = f"echo \"$@\" >> '{self.systemctl_log}'\n"
        if starts_hub is not None:
            stage = os.path.join(self._tmp.name, "stage")
            os.makedirs(stage)
            fakehub.write_home(stage, port=starts_hub)
            body += (f"mkdir -p '{self.home}/.mempalace'\n"
                     f"cp -r '{stage}/.mempalace/server' "
                     f"'{self.home}/.mempalace/'\n")
        self.script("systemctl", body)

    def run_check(self, budget=None):
        # LOOM_MEMORY_PROC points the check at a fake /proc, so a fat proxy
        # on the real machine can't turn these tests red.
        env = {"HOME": self.home, "PATH": self.bin,
               "LOOM_REPO_ROOT": self.repo, "LOOM_MEMORY_PROC": self.proc}
        if budget is not None:
            env["LOOM_MEMORY_BUDGET_S"] = str(budget)
        return subprocess.run([sys.executable, "-I", CHECK], input="{}",
                              capture_output=True, text=True, env=env,
                              timeout=30)

    def test_not_set_up_line(self):
        r = self.run_check()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), NOT_SET_UP)

    def test_ok_with_no_beads_prints_nothing(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake_bd([])
        r = self.run_check()
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_recovers_and_says_so(self):
        fakehub.write_home(self.home, unit=True)
        self.fake_systemctl(starts_hub=self.fake.port)
        self.fake_bd([])
        r = self.run_check()
        self.assertEqual(r.returncode, 0)
        self.assertIn("MemPalace was down (", r.stdout)
        self.assertIn("Loom restarted mempalace-hub.service and it's back.",
                      r.stdout)
        with open(self.systemctl_log) as f:
            self.assertIn("--user restart mempalace-hub.service", f.read())

    def test_hub_back_before_restart_prints_no_restart_line(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.health_failures = 1
        self.fake_bd([])
        r = self.run_check()
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse(os.path.exists(self.systemctl_log))

    def test_fat_proxy_in_fake_proc_prints_restart_session(self):
        fakehub.write_home(self.home, port=self.fake.port)
        d = os.path.join(self.proc, "4242")
        os.makedirs(d)
        with open(os.path.join(d, "comm"), "w") as f:
            f.write("mempalace-mcp\n")
        with open(os.path.join(d, "status"), "w") as f:
            f.write("VmRSS:\t 230000 kB\n")
        os.symlink("/some/where", os.path.join(d, "cwd"))
        r = self.run_check()
        self.assertIn("A MemPalace proxy fell back to local mode (pid 4242",
                      r.stdout)

    def test_down_prints_instructions(self):
        fakehub.write_home(self.home, unit=True)
        self.fake_systemctl()
        self.fake_bd([bead(1, "2026-12-03T10:00:00Z")])
        r = self.run_check()
        self.assertEqual(r.returncode, 0)
        self.assertIn("MemPalace is down:", r.stdout)
        self.assertIn("systemctl --user status mempalace-hub.service", r.stdout)
        self.assertNotIn("Memory for", r.stdout)

    def test_inflight_recall_two_newest(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.set_results([entry(1, "alpha")])
        self.fake_bd([bead(1, "2026-12-01T10:00:00Z"),
                      bead(2, "2026-12-03T10:00:00Z"),
                      bead(3, "2026-12-02T10:00:00Z"),
                      bead(4, None)])
        r = self.run_check()
        self.assertEqual(r.returncode, 0)
        self.assertIn("Memory for bead loom-2,", r.stdout)
        self.assertIn("Memory for bead loom-3,", r.stdout)
        self.assertNotIn("loom-1", r.stdout)
        self.assertNotIn("loom-4", r.stdout)
        self.assertLessEqual(len(r.stdout), 2600)

    def test_bd_missing_skips_quietly(self):
        fakehub.write_home(self.home, port=self.fake.port)
        r = self.run_check()
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_bd_garbage_skips_quietly(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.script("bd", "echo not json\n")
        r = self.run_check()
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_hub_error_for_a_bead_prints_nothing(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.reply = {"jsonrpc": "2.0", "id": 1, "error": {"code": -1}}
        self.fake_bd([bead(1, "2026-12-03T10:00:00Z")])
        r = self.run_check()
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_recall_skipped_when_bd_is_out_of_time(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake_bd([bead(1, "2026-12-03T10:00:00Z")])
        # LOOM_MEMORY_BUDGET_S is a test-only override of CHECK_BUDGET_S.
        r = self.run_check(budget=3.5)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), SKIPPED)

    def test_recall_skipped_when_budget_spent_after_the_first_bead(self):
        # A slow search spends the budget, so the second bead is skipped.
        # Only the search is slow here, so a slow bd on a loaded box can't
        # tip the result. The old version leaned on bd taking 1.3 s of a
        # 1.5 s window.
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.set_results([entry(1, "alpha")])
        self.fake.search_delay = 2.5
        self.fake_bd([bead(1, "2026-12-03T10:00:00Z"),
                      bead(2, "2026-12-03T09:00:00Z")])
        r = self.run_check(budget=5.6)
        self.assertEqual(r.returncode, 0)
        self.assertIn("Memory for bead loom-1,", r.stdout)
        self.assertTrue(r.stdout.strip().endswith(SKIPPED))

    def test_bead_without_an_id_is_not_labelled_none(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.set_results([entry(1, "alpha")])
        b = bead(1, "2026-12-03T10:00:00Z")
        b["id"] = None
        self.fake_bd([b])
        r = self.run_check()
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("None", r.stdout)
        self.assertIn("Memory for a bead in flight,", r.stdout)

    def test_a_broken_memory_module_fails_open(self):
        plugin = os.path.join(self._tmp.name, "plugin")
        shutil.copytree(os.path.join(ROOT, "plugin", "memory"),
                        os.path.join(plugin, "memory"))
        os.makedirs(os.path.join(plugin, "checks"))
        check = os.path.join(plugin, "checks", "25-memory-session.py")
        shutil.copy(CHECK, check)
        with open(os.path.join(plugin, "memory", "hub.py"), "w") as f:
            f.write("def broken(:\n")
        env = {"HOME": self.home, "PATH": self.bin,
               "LOOM_REPO_ROOT": self.repo, "LOOM_MEMORY_PROC": self.proc}
        r = subprocess.run([sys.executable, "-I", check], input="{}",
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
