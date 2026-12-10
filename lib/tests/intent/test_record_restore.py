"""The requirements record's approved baseline, end to end (loom-mqfw).

Every hook event compares the record with the approved baseline, the sha256
of its last approved write. A change that no approved Edit or Write made is
put back, with the displaced bytes kept beside the record. The baseline
sits in two places, the Loom state folder and the repo's git folder, so
deleting or editing one is caught.

The tests drive the real dispatcher. Commands really run, in a scratch git
repo, between the PreToolUse and PostToolUse dispatches."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
DISPATCH = os.path.join(ROOT, "plugin", "spine", "dispatch.py")
REC = ".claude/" + "requirements" + ".yaml"
SEED = "project: demo\nrequirements: []\n"
RESTORED = "so Loom put back its approved copy"
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".claude"))
        self.rec = os.path.join(self.repo, REC)
        self.write(SEED)
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            f.write('{"state": "adopted"}\n')
        with open(os.path.join(self.repo, "other.yaml"), "w") as f:
            f.write("project: other\n")
        with open(os.path.join(self.repo, "README.md"), "w") as f:
            f.write("# demo\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-f", "-A")
        self.git("commit", "-q", "-m", "seed")
        self.n = 0
        # First sight: any hook event sets the baseline to the record as found.
        self.event("PreToolUse", self.payload("Read", file_path="README.md"))

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo] + list(args), check=True,
                              capture_output=True, env=dict(os.environ, **GIT_ENV)).stdout

    def write(self, text):
        with open(self.rec, "w") as f:
            f.write(text)

    def read(self, path=None):
        try:
            with open(path or self.rec) as f:
                return f.read()
        except FileNotFoundError:
            return None

    def env(self):
        return {"HOME": self.home, "PATH": os.environ.get("PATH", ""),
                "CLAUDE_PLUGIN_ROOT": os.path.join(ROOT, "plugin")}

    def payload(self, tool, **inp):
        self.n += 1
        return {"cwd": self.repo, "session_id": "s1", "tool_name": tool,
                "tool_use_id": "toolu_%d" % self.n, "tool_input": inp}

    def event(self, name, payload):
        return subprocess.run(["python3", "-I", DISPATCH, name],
                              input=json.dumps(payload).encode(),
                              capture_output=True, env=self.env())

    def run_bash(self, command):
        subprocess.run(["bash", "-c", command], cwd=self.repo, capture_output=True,
                       env=dict(os.environ, HOME=self.home, **GIT_ENV),
                       stdin=subprocess.DEVNULL)

    def call(self, command, fails=False):
        """Pre, the command, then Post or PostFailure. Returns (pre, post)."""
        p = self.payload("Bash", command=command)
        pre = self.event("PreToolUse", p)
        if pre.returncode != 0:
            return pre, None
        self.run_bash(command)
        return pre, self.event("PostToolUseFailure" if fails else "PostToolUse", p)

    def post_reason(self, post):
        self.assertEqual(post.returncode, 0, post.stderr)
        out = json.loads(post.stdout.decode() or "{}")
        if "reason" in out:
            return out["reason"]
        return out.get("hookSpecificOutput", {}).get("additionalContext", "")

    def assert_restored(self, command, before=SEED, fails=False):
        pre, post = self.call(command, fails=fails)
        self.assertEqual(pre.returncode, 0, (command, pre.stderr))
        reason = self.post_reason(post)
        self.assertIn(RESTORED, reason, command)
        self.assertEqual(reason.count("\n"), 0, command)
        self.assertEqual(self.read(), before, command)
        return reason

    def assert_quiet(self, command):
        pre, post = self.call(command)
        self.assertEqual(pre.returncode, 0, (command, pre.stderr))
        self.assertEqual(pre.stdout, b"", command)
        self.assertEqual(post.returncode, 0, (command, post.stderr))
        self.assertEqual(post.stdout, b"", command)
        self.assertEqual(self.read(), SEED, command)


class BypassTest(Base):
    def test_array_subscript_sed_restored(self):
        self.assert_restored("a=(requirements); sed -i s/demo/x/ .claude/${a[0]}.yaml")

    def test_cp_from_a_variable_restored(self):
        self.assert_restored("src=other.yaml; d=.claude; n=requ; cp $src $d/${n}irements.yaml")

    def test_python_computed_path_restored(self):
        self.assert_restored(
            "python3 -c 'import os; p=os.path.join(\".claude\", \"require\" + \"ments.yaml\"); "
            "open(p, \"w\").write(\"x\")'")

    def test_git_checkout_of_the_file_restored(self):
        # An approved but uncommitted edit is what a checkout of the file drops.
        edited = SEED + "# approved\n"
        self.approve(edited)
        self.assert_restored("git checkout -- .claude/r*.yaml", before=edited)

    def test_glob_write_and_removal_and_creation_restored(self):
        self.assert_restored("echo x > .claude/req*.yaml")
        self.assert_restored("rm .claude/r*")

    def test_displaced_bytes_kept_and_named(self):
        reason = self.assert_restored("n=requirements; echo agent > .claude/$n.yaml")
        displaced = self.rec + ".loom-displaced"
        self.assertEqual(self.read(displaced), "agent\n")
        self.assertIn(".claude/requirements.yaml.loom-displaced", reason)
        self.assertNotIn(b"displaced", self.git("status", "--porcelain"))

    def test_everyday_commands_pass(self):
        for cmd in ("echo rc=$?", "sed -n 1p README.md", "echo ${SECONDS}",
                    "cat " + REC, "git diff " + REC, "sed -i s/demo/x/ README.md",
                    "git status"):
            self.assert_quiet(cmd)

    def test_granted_bash_write_kept_and_stale_grant_ignored(self):
        # A denied literal write leaves an "any" note for its own call only.
        # If the owner grants it and it runs, its Post takes the result.
        cmd = "echo granted > " + REC
        p = self.payload("Bash", command=cmd)
        self.assertEqual(self.event("PreToolUse", p).returncode, 2)
        self.run_bash(cmd)
        self.assertEqual(self.event("PostToolUse", p).stdout, b"")
        self.assertEqual(self.read(), "granted\n")
        # The note is spent, and another call's id never had one.
        self.assert_restored("n=requirements; echo again > .claude/$n.yaml",
                             before="granted\n")

    def approve(self, text):
        """An Edit of the record the gate approves, then the write it makes."""
        p = self.payload("Edit", file_path=self.rec, old_string=self.read(), new_string=text)
        pre = self.event("PreToolUse", p)
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.write(text)
        post = self.event("PostToolUse", p)
        self.assertEqual(post.stdout, b"", post.stdout)


class FailureTest(Base):
    def test_failed_call_restored(self):
        # The literal block can't read the glob, and the call fails. The
        # PostToolUseFailure dispatch still puts the record back.
        cmd = "sed -i s/demo/x/ .claude/req*.yaml; false"
        self.assertEqual(self.event("PreToolUse", self.payload("Bash", command=cmd)).returncode, 0)
        self.assert_restored(cmd, fails=True)

    def test_cancelled_call_caught_at_the_next_event(self):
        p = self.payload("Bash", command="n=requirements; echo x > .claude/$n.yaml")
        self.event("PreToolUse", p)
        self.run_bash(p["tool_input"]["command"])
        # No Post. The next PreToolUse, of any tool, compares.
        nxt = self.event("PreToolUse", self.payload("Read", file_path="README.md"))
        self.assertEqual(nxt.returncode, 0, nxt.stderr)
        self.assertIn(RESTORED.encode(), nxt.stdout)
        self.assertEqual(self.read(), SEED)

    def test_stop_restores(self):
        self.write("changed outside any call\n")
        r = self.event("Stop", {"cwd": self.repo, "session_id": "s1",
                                "stop_hook_active": False})
        self.assertIn(RESTORED, self.post_reason(r))
        self.assertEqual(self.read(), SEED)


class BackgroundTest(Base):
    def test_background_writer_caught_later(self):
        pre, post = self.call("(sleep 0.4; n=requirements; echo bg > .claude/$n.yaml) "
                              ">/dev/null 2>&1 &")
        self.assertEqual(post.stdout, b"")
        time.sleep(0.8)
        nxt = self.event("PreToolUse", self.payload("Grep", pattern="x"))
        self.assertIn(RESTORED.encode(), nxt.stdout)
        self.assertEqual(self.read(), SEED)


class TamperTest(Base):
    def test_deleting_the_store_and_writing_restores_from_head(self):
        reason = self.assert_restored(
            "d=~/.lo; rm -rf ${d}om/state/*/baseline ${d}om/state/*/snapshots; "
            "n=requirements; echo x > .claude/$n.yaml")
        self.assertIn("baseline", reason)

    def test_deleting_both_witnesses_in_the_call_restores_from_head(self):
        self.assert_restored("d=~/.lo; rm -rf ${d}om/state/*/baseline .git/loom; "
                             "n=requirements; echo x > .claude/$n.yaml")

    def test_wiping_both_witnesses_between_calls_restores_from_head(self):
        # First sight only takes a record that matches the last commit.
        self.run_bash("d=~/.lo; rm -rf ${d}om .git/loom; n=requirements; "
                      "echo x > .claude/$n.yaml")
        nxt = self.event("PreToolUse", self.payload("Read", file_path="README.md"))
        self.assertIn(RESTORED.encode(), nxt.stdout)
        self.assertEqual(self.read(), SEED)

    def test_forging_one_witness_restores_from_head(self):
        forge = os.path.join(self.tmp, "forge.py")
        with open(forge, "w") as f:
            f.write("import glob, hashlib, json, os, base64\n"
                    "new = b'forged\\n'\n"
                    "for p in glob.glob(os.path.expanduser('~/.loom/state/*/baseline/*.json')):\n"
                    "    w = json.load(open(p))\n"
                    "    w['sha'] = hashlib.sha256(new).hexdigest()\n"
                    "    w['copy'] = base64.b64encode(new).decode()\n"
                    "    w['history'].append(w['sha'])\n"
                    "    json.dump(w, open(p, 'w'))\n"
                    "open('.claude/requ' + 'irements.yaml', 'wb').write(new)\n")
        self.assert_restored("python3 " + forge)

    def test_deleted_call_folder_blocks_and_logs(self):
        reason = self.assert_restored(
            "d=~/.lo; rm -rf ${d}om/state/*/snapshots; n=requirements; echo x > .claude/$n.yaml")
        logs = []
        for root, _, files in os.walk(os.path.join(self.home, ".loom", "logs")):
            for name in files:
                with open(os.path.join(root, name)) as f:
                    logs.extend(json.loads(x) for x in f if x.strip())
        self.assertTrue(any(r.get("note") == "snapshot-missing" for r in logs))


class HeadMoveTest(Base):
    def test_one_call_update_ref_trick_restored(self):
        self.assert_restored("n=requirements; sed -i s/demo/x/ .claude/$n.yaml && "
                             "git commit -qam x && git update-ref refs/remotes/origin/main HEAD")

    def test_two_call_branch_switch_trick_restored(self):
        self.assert_restored("git checkout -qb x && n=requirements; "
                             "sed -i s/demo/x/ .claude/$n.yaml && git commit -qam x")
        self.assert_quiet("git checkout -qf main")
        self.assert_restored("git checkout -qf x")
        self.assertEqual(self.git("branch", "--show-current"), b"x\n")

    def test_commit_on_main_then_switch_back_restored(self):
        self.assert_restored("n=requirements; sed -i s/demo/x/ .claude/$n.yaml && "
                             "git commit -qam x")
        self.assert_quiet("git checkout -qf -b old HEAD~1")
        self.assert_restored("git checkout -qf main")
        self.assertEqual(self.git("branch", "--show-current"), b"main\n")

    def test_merge_from_origin_fetched_earlier_passes(self):
        up = "project: demo\nrequirements: []\n# upstream\n"
        self.git("checkout", "-q", "-b", "up")
        self.write(up)
        self.git("commit", "-q", "-am", "up")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-q", "main")
        self.git("branch", "-q", "-D", "up")
        pre, post = self.call("git merge -q --ff-only origin/main")
        self.assertEqual(post.stdout, b"", post.stdout)
        self.assertEqual(self.read(), up)

    def test_switch_between_approved_records_passes(self):
        self.git("checkout", "-q", "-b", "b2")
        self.git("checkout", "-q", "main")
        self.assert_quiet("git checkout -q b2")


if __name__ == "__main__":
    unittest.main()
