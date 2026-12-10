"""Convention-drift notes in plugin/checks/60-constitution-health.py (loom-ltnw).

They replace hooks/loom-drift-nudge.sh. The check copies itself into a fake
Loom root, so the root it derives from its own path holds the templates
these tests control. The expected manifest hash comes from the real
scripts/loom-convention-manifest, which keeps the Python hash in step with
the bash one."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
CHECK_NAME = "60-constitution-health.py"
MANIFEST = os.path.join(ROOT, "scripts", "loom-convention-manifest")
OWNED = "templates/rules/loom-conventions.md"
OWNED_DST = ".claude/rules/loom-conventions.md"


class DriftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.loom = os.path.join(self.tmp, "loom")
        os.makedirs(os.path.join(self.loom, "plugin", "checks"))
        shutil.copytree(os.path.join(ROOT, "plugin", "guards"),
                        os.path.join(self.loom, "plugin", "guards"))
        self.check = os.path.join(self.loom, "plugin", "checks", CHECK_NAME)
        shutil.copy2(os.path.join(ROOT, "plugin", "checks", CHECK_NAME), self.check)
        self.write(self.loom, OWNED, "# owned conventions\n")
        self.write(self.loom, "templates/design-doc/DESIGN.md", "design\n")
        self.write(self.loom, "templates/b dir/z.md", "zed\n")
        self.write(self.loom, "scripts/loom-owned-templates",
                   'OWNED_TEMPLATES=(\n  "%s=%s"\n)\n' % (OWNED, OWNED_DST))
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.proj, ".claude"))

    def write(self, base, rel, text):
        p = os.path.join(base, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def current_hash(self):
        r = subprocess.run(["bash", MANIFEST, "--root", self.loom],
                           capture_output=True, text=True, check=True)
        return r.stdout.strip()

    def managed(self):
        self.write(self.proj, ".claude/workflow.json", "{}\n")

    def stamp(self, **fields):
        self.write(self.proj, ".claude/.loom-sync",
                   "".join("%s=%s\n" % kv for kv in fields.items()))

    def seed_owned(self, text=None):
        if text is None:
            with open(os.path.join(self.loom, OWNED)) as f:
                text = f.read()
        self.write(self.proj, OWNED_DST, text)

    def run_check(self, source="startup", session=None, **extra):
        env = {"HOME": self.tmp, "PATH": os.environ.get("PATH", ""),
               "LOOM_STATE": "adopted", "LOOM_REPO_ROOT": self.proj,
               "LOOM_REPO_KEY": "key"}
        env.update(extra)
        self.runs = getattr(self, "runs", 0) + 1
        payload = {"cwd": self.proj, "source": source,
                   "session_id": session or "s%d" % self.runs}
        r = subprocess.run([self.check], capture_output=True, env=env,
                           input=json.dumps(payload).encode(),
                           timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.decode()

    def test_unmanaged_project_is_silent(self):
        self.assertEqual(self.run_check(), "")

    def test_managed_without_stamp_says_never_synced(self):
        self.managed()
        out = self.run_check()
        self.assertIn("never synced", out)
        self.assertIn("/audit-project --apply-drift", out)

    def test_checked_but_never_synced(self):
        self.stamp(last_checked="abc", last_checked_date="2026-12-01")
        out = self.run_check()
        self.assertIn("never synced", out)
        self.assertIn("2026-12-01", out)

    def test_current_stamp_and_owned_file_is_silent(self):
        self.managed()
        self.seed_owned()
        self.stamp(last_synced=self.current_hash(), last_synced_date="2026-12-09")
        self.assertEqual(self.run_check(), "")

    def test_stale_stamp_nudges_with_both_hashes(self):
        self.seed_owned()
        cur = self.current_hash()
        self.stamp(last_synced="0" * 64, last_synced_date="2026-11-01")
        out = self.run_check()
        self.assertIn("behind", out)
        self.assertIn("0" * 12, out)
        self.assertIn(cur[:12], out)
        self.assertIn("2026-11-01", out)

    def test_legacy_hash_field_counts_as_synced(self):
        self.seed_owned()
        self.stamp(hash=self.current_hash(), date="2026-10-01")
        self.assertEqual(self.run_check(), "")

    def test_last_checked_never_silences_a_stale_sync(self):
        self.seed_owned()
        cur = self.current_hash()
        self.stamp(last_synced="1" * 64, last_checked=cur)
        self.assertIn("behind", self.run_check())

    def test_current_stamp_but_owned_file_absent(self):
        self.stamp(last_synced=self.current_hash())
        out = self.run_check()
        self.assertIn(OWNED_DST, out)
        self.assertIn("absent", out)

    def test_current_stamp_but_owned_file_differs(self):
        self.seed_owned("# a local patch\n")
        self.stamp(last_synced=self.current_hash())
        out = self.run_check()
        self.assertIn(OWNED_DST, out)
        self.assertIn("differs", out)

    def test_no_templates_tree_skips_the_compare(self):
        shutil.rmtree(os.path.join(self.loom, "templates"))
        self.stamp(last_synced="2" * 64)
        self.assertEqual(self.run_check(), "")

    def test_opt_out_takes_literal_one_only(self):
        self.managed()
        self.assertEqual(self.run_check(LOOM_DRIFT_NUDGE_SKIP="1"), "")
        for v in ("yes", "true", "0", ""):
            self.assertIn("never synced", self.run_check(LOOM_DRIFT_NUDGE_SKIP=v))

    def test_once_per_session(self):
        self.managed()
        self.assertIn("never synced", self.run_check(session="a"))
        self.assertEqual(self.run_check(source="resume", session="a"), "")
        self.assertIn("never synced", self.run_check(session="b"))
        marker_dir = os.path.join(self.tmp, ".loom", "state", "key")
        self.assertTrue(os.path.isdir(marker_dir))

    def test_resume_shows_it_for_a_new_session(self):
        self.managed()
        self.assertIn("never synced", self.run_check(source="resume"))

    def test_clear_and_compact_stay_quiet(self):
        self.managed()
        for source in ("clear", "compact"):
            self.assertEqual(self.run_check(source=source), "", source)

    def test_quiet_sources_do_not_use_up_the_session(self):
        self.managed()
        self.assertEqual(self.run_check(source="compact", session="c"), "")
        self.assertIn("never synced", self.run_check(source="resume", session="c"))

    def test_drift_note_does_not_need_a_constitution(self):
        self.assertFalse(os.path.exists(
            os.path.join(self.proj, ".claude", "project-constitution.md")))
        self.managed()
        self.assertIn("never synced", self.run_check())


if __name__ == "__main__":
    unittest.main()
