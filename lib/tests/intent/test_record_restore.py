"""The apply gate's before and after check on Bash (loom-mqfw).

The PreToolUse gate denies a Bash call that names the record and writes it.
Any other call gets a copy of the record saved first. The PostToolUse check
compares the record with that copy, and when the call changed it, puts the
copy back and blocks with one line. The commands here really run, between
the two checks, in a scratch git repo."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
PRE = os.path.join(ROOT, "plugin", "checks", "10-intent-apply-gate.py")
POST = os.path.join(ROOT, "plugin", "checks", "10-intent-record-restore.py")
REC = ".claude/" + "requirements" + ".yaml"
SEED = "project: demo\nrequirements: []\n"
RESTORED = ("This call changed .claude/requirements.yaml outside Edit or Write, so "
            "Loom put back the copy it saved before the call. Change the record with "
            "Edit or Write so the apply gate can check the owner's replies.")
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


class RestoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".claude"))
        self.rec = os.path.join(self.repo, REC)
        self.write(SEED)
        with open(os.path.join(self.repo, "other.yaml"), "w") as f:
            f.write("project: other\n")
        with open(os.path.join(self.repo, "README.md"), "w") as f:
            f.write("# demo\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "seed")
        self.n = 0

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo] + list(args), check=True,
                       capture_output=True, env=dict(os.environ, **GIT_ENV))

    def write(self, text):
        with open(self.rec, "w") as f:
            f.write(text)

    def read(self):
        try:
            with open(self.rec) as f:
                return f.read()
        except FileNotFoundError:
            return None

    def env(self):
        return {"HOME": self.home, "PATH": os.environ.get("PATH", ""),
                "LOOM_STATE": "adopted", "LOOM_REPO_ROOT": self.repo,
                "LOOM_REPO_KEY": "k", "LOOM_TRANSCRIPT": ""}

    def payload(self, command, agent=None):
        p = {"cwd": self.repo, "session_id": "s1", "tool_name": "Bash",
             "tool_use_id": "toolu_%d" % self.n, "tool_input": {"command": command}}
        if agent:
            p["agent_id"] = agent
        return p

    def hook(self, check, payload):
        return subprocess.run([check], input=json.dumps(payload).encode(),
                              capture_output=True, env=self.env())

    def call(self, command, agent=None):
        """Run the pre check, the command and the post check. Returns (pre, post)."""
        self.n += 1
        p = self.payload(command, agent)
        pre = self.hook(PRE, p)
        if pre.returncode != 0:
            return pre, None
        subprocess.run(["bash", "-c", command], cwd=self.repo, capture_output=True,
                       env=dict(os.environ, **GIT_ENV), stdin=subprocess.DEVNULL)
        return pre, self.hook(POST, p)

    def assert_restored(self, command, before=SEED):
        pre, post = self.call(command)
        self.assertEqual(pre.returncode, 0, (command, pre.stderr))
        self.assertEqual(post.returncode, 2, (command, post.stderr))
        self.assertEqual(post.stderr.decode(), RESTORED + "\n", command)
        self.assertEqual(self.read(), before, command)

    def assert_quiet(self, command):
        pre, post = self.call(command)
        self.assertEqual(pre.returncode, 0, (command, pre.stderr))
        self.assertEqual(post.returncode, 0, (command, post.stderr))
        self.assertEqual(post.stderr, b"", command)
        self.assertEqual(self.read(), SEED, command)

    # ------------------------------------------------------------ bypasses

    def test_array_subscript_sed_restored(self):
        self.assert_restored("a=(requirements); sed -i s/demo/x/ .claude/${a[0]}.yaml")

    def test_cp_from_a_variable_restored(self):
        self.assert_restored("src=other.yaml; d=.claude; n=requ; cp $src $d/${n}irements.yaml")

    def test_python_computed_path_restored(self):
        self.assert_restored(
            "python3 -c 'import os; p=os.path.join(\".claude\", \"require\" + \"ments.yaml\"); "
            "open(p, \"w\").write(\"x\")'")

    def test_git_checkout_of_the_file_restored(self):
        # The owner's uncommitted Edit is what a checkout of the file throws away.
        edited = SEED + "# owner's edit\n"
        self.write(edited)
        self.assert_restored("git checkout -- .claude/r*.yaml", before=edited)

    def test_removal_restored(self):
        self.assert_restored("rm .claude/r*")

    def test_glob_write_restored(self):
        self.assert_restored("echo x > .claude/req*.yaml")

    def test_worker_change_restored(self):
        pre, post = self.call("cd .claude && sed -i s/demo/x/ r*", agent="a1")
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.assertEqual(post.returncode, 2)
        self.assertEqual(self.read(), SEED)

    # ------------------------------------------------------- allowed calls

    def test_everyday_commands_pass(self):
        for cmd in ("echo rc=$?", "sed -n 1p README.md", "echo ${SECONDS}",
                    "cat " + REC, "git diff " + REC, "grep -c demo " + REC,
                    "sed -i s/demo/x/ README.md", "ls .claude", "git status"):
            self.assert_quiet(cmd)

    def test_branch_switch_that_brings_a_committed_record_passes(self):
        # A checkout that moves HEAD and leaves the record as that commit has
        # it isn't a write to the record. The commit's record was checked
        # when it was committed.
        self.git("checkout", "-q", "-b", "b2")
        self.write("project: demo\nrequirements: []\n# b2\n")
        self.git("commit", "-q", "-am", "b2")
        self.git("checkout", "-q", "main")
        pre, post = self.call("git checkout -q b2")
        self.assertEqual(post.returncode, 0, post.stderr)
        self.assertEqual(self.read(), "project: demo\nrequirements: []\n# b2\n")

    def test_write_and_commit_in_one_call_restored(self):
        # HEAD moves and the record matches it, but no commit that existed
        # before the call held that record, so the call wrote it.
        self.assert_restored("n=requirements; sed -i s/demo/x/ .claude/$n.yaml"
                             " && git commit -qam x")

    def test_pull_style_change_from_a_remote_ref_passes(self):
        # A record that a remote-tracking ref holds after the call came from
        # the remote, as in a pull, so a HEAD move onto it passes.
        self.git("checkout", "-q", "-b", "up")
        self.write("project: demo\nrequirements: []\n# upstream\n")
        self.git("commit", "-q", "-am", "up")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-q", "main")
        self.git("branch", "-q", "-D", "up")
        pre, post = self.call("git merge -q --ff-only origin/main")
        self.assertEqual(post.returncode, 0, post.stderr)
        self.assertEqual(self.read(), "project: demo\nrequirements: []\n# upstream\n")

    def test_commit_passes(self):
        edited = SEED + "# owner's edit\n"
        self.write(edited)
        pre, post = self.call("git add -A && git commit -q -m x")
        self.assertEqual(post.returncode, 0, post.stderr)
        self.assertEqual(self.read(), edited)

    def test_no_snapshot_no_block(self):
        # The post check alone, with no saved copy, has nothing to compare.
        self.write("changed\n")
        r = self.hook(POST, self.payload("true"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read(), "changed\n")

    def test_snapshot_is_used_once(self):
        self.assert_restored("rm .claude/r*")
        # A second post for the same call finds no copy left.
        self.write("changed\n")
        r = self.hook(POST, self.payload("rm .claude/r*"))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_creating_the_record_through_bash_restored(self):
        # With no record before the call, putting it back means removing it.
        os.remove(self.rec)
        self.assert_restored("n=requirements; echo x > .claude/$n.yaml", before=None)

    # ---------------------------------------------------- the cheap block

    def test_literal_write_denied_before_it_runs(self):
        for cmd in ("sed -i s/demo/x/ " + REC, "echo x >> " + REC, "rm " + REC,
                    "cp other.yaml " + REC, "git checkout -- " + REC):
            pre, post = self.call(cmd)
            self.assertEqual(pre.returncode, 2, cmd)
            self.assertIsNone(post, cmd)
            self.assertEqual(self.read(), SEED, cmd)


if __name__ == "__main__":
    unittest.main()
