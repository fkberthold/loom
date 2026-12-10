"""Tests for plugin/checks/70-pytest-tempdir-prune.py (loom-ltnw).

The check replaces hooks/pytest-tempdir-prune.sh. At session start it
deletes <repo>/tmp/pytest-of-* folders older than 24 hours, prints nothing
and never blocks."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
CHECK = os.path.join(ROOT, "plugin", "checks", "70-pytest-tempdir-prune.py")
DAY = 24 * 3600


class PruneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "tmp"))

    def make(self, name, age_s, inside="tmp"):
        d = os.path.join(self.repo, inside, name)
        os.makedirs(os.path.join(d, "pytest-0"), exist_ok=True)
        with open(os.path.join(d, "pytest-0", "f"), "w") as f:
            f.write("x")
        t = time.time() - age_s
        os.utime(d, (t, t))
        return d

    def run_check(self, env_root=True, cwd=None, raw=None, **extra):
        env = {"HOME": self.tmp, "PATH": os.environ.get("PATH", ""),
               "LOOM_STATE": "adopted"}
        env.update(extra)
        if env_root:
            env["LOOM_REPO_ROOT"] = self.repo
        payload = {"session_id": "s", "hook_event_name": "SessionStart",
                   "cwd": cwd or self.repo}
        data = raw if raw is not None else json.dumps(payload).encode()
        return subprocess.run([CHECK], input=data, capture_output=True,
                              env=env, timeout=30)

    def test_header_is_sessionstart_fail_open(self):
        with open(CHECK) as f:
            head = f.read(2000)
        self.assertIn("# event: SessionStart", head)
        self.assertIn("# fail: open", head)
        self.assertIn("# priority:", head)

    def test_prunes_old_keeps_fresh_and_others(self):
        old = self.make("pytest-of-alice", 2 * DAY)
        fresh = self.make("pytest-of-bob", 3600)
        other = self.make("keep-me", 5 * DAY)
        r = self.run_check()
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(fresh))
        self.assertTrue(os.path.exists(other))

    def test_opt_out_takes_literal_one_only(self):
        d = self.make("pytest-of-frank", 2 * DAY)
        self.run_check(LOOM_PYTEST_TEMPDIR_PRUNE_SKIP="1")
        self.assertTrue(os.path.exists(d))
        self.run_check(LOOM_PYTEST_TEMPDIR_PRUNE_SKIP="yes")
        self.assertFalse(os.path.exists(d))

    def test_just_over_24h_is_pruned(self):
        d = self.make("pytest-of-carol", DAY + 600)
        self.run_check()
        self.assertFalse(os.path.exists(d))

    def test_only_top_level_of_tmp(self):
        nested = self.make("pytest-of-dave", 3 * DAY, inside="tmp/sub")
        self.run_check()
        self.assertTrue(os.path.exists(nested))

    def test_falls_back_to_payload_cwd(self):
        d = self.make("pytest-of-erin", 2 * DAY)
        r = self.run_check(env_root=False, cwd=self.repo)
        self.assertEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(d))

    def test_symlink_is_not_followed(self):
        target = os.path.join(self.tmp, "precious")
        os.makedirs(target)
        with open(os.path.join(target, "keep"), "w") as f:
            f.write("x")
        link = os.path.join(self.repo, "tmp", "pytest-of-mallory")
        os.symlink(target, link)
        t = time.time() - 3 * DAY
        os.utime(link, (t, t), follow_symlinks=False)
        self.run_check()
        self.assertTrue(os.path.exists(os.path.join(target, "keep")))

    def test_no_tmp_and_bad_input_fail_open(self):
        shutil.rmtree(os.path.join(self.repo, "tmp"))
        r = self.run_check()
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        for raw in (b"", b"nope", b"[]"):
            r = self.run_check(raw=raw)
            self.assertEqual((r.returncode, r.stdout), (0, b""))


if __name__ == "__main__":
    unittest.main()
