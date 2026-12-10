"""The requirements record's approved baseline, end to end (loom-mqfw).

Every PreToolUse, PostToolUse and PostToolUseFailure compares the record
with its approved baseline. A change no approved Edit made writes nothing to
the tree. It leaves a pending state, and every tool but Read, Grep and Glob
is denied until the owner types "accept record change" or "reject record
change". Only the UserPromptSubmit payload carries the owner's words.

The tests drive the real dispatcher in a scratch git repo. Commands really
run between the PreToolUse and PostToolUse dispatches."""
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
OTHER = "project: demo\nrequirements: []\n# changed\n"
BLOCK = ("The requirements record changed outside the Edit tool. Don't change the "
         "record any other way. Show the owner the diff in ")
ASK = 'ask them to type "accept record change" or "reject record change".'
TAIL = ("If you think this block is wrong, file a bead with what you ran and this "
        "message (bd create ...).")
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
        with open(os.path.join(self.repo, "README.md"), "w") as f:
            f.write("# demo\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-f", "-A")
        self.git("commit", "-q", "-m", "seed")
        self.n = 0
        self.arrange()
        # First sight sets the baseline to the committed record.
        self.assertIsNone(self.blocked())

    def arrange(self):
        """Git state a test needs before the first hook event."""

    def git(self, *args, cwd=None):
        return subprocess.run(["git", "-C", cwd or self.repo] + list(args), check=True,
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

    def said(self, prompt):
        return self.event("UserPromptSubmit", {"cwd": self.repo, "session_id": "s1",
                                               "prompt": prompt})

    def blocked(self):
        """The deny line a non-read tool gets now, or None."""
        r = self.event("PreToolUse", self.payload("Bash", command="ls"))
        if r.returncode == 0:
            return None
        self.assertEqual(r.returncode, 2, r.stderr)
        return r.stderr.decode().split("\n")[0]

    def reason(self, post):
        out = json.loads(post.stdout.decode() or "{}")
        return out.get("reason") or out.get("hookSpecificOutput", {}).get(
            "additionalContext", "")

    def assert_pending(self, expect_file):
        line = self.blocked()
        self.assertIsNotNone(line)
        self.assertIn(BLOCK, line)
        # One line names the route and ends with the bead tail (loom-REQ-64).
        self.assertIn(ASK, line)
        self.assertTrue(line.endswith(TAIL), line)
        diff = line[len("Loom check loom-state-guard blocked this. ") + len(BLOCK):]
        diff = diff.split(" and ask")[0]
        self.assertTrue(os.path.isfile(diff), diff)
        # Read, Grep and Glob still run.
        for tool in ("Read", "Grep", "Glob"):
            r = self.event("PreToolUse", self.payload(tool, file_path=diff, pattern="x"))
            self.assertEqual(r.returncode, 0, (tool, r.stderr))
        for tool in ("Edit", "Write", "Agent"):
            r = self.event("PreToolUse", self.payload(tool, file_path="README.md"))
            self.assertEqual(r.returncode, 2, tool)
        # Nothing wrote the tree.
        self.assertEqual(self.read(), expect_file)
        return diff


class UsabilityTest(Base):
    """The reviewer's table. Each legit workflow ends pending, never with a
    changed file, and the owner's words settle it."""

    def test_editor_save(self):
        self.write(OTHER)
        diff = self.assert_pending(OTHER)
        with open(diff) as f:
            self.assertIn("+# changed", f.read())
        self.assertIn("Loom took", self.reason(self.said("ok, accept record change")))
        self.assertIsNone(self.blocked())
        self.assertEqual(self.read(), OTHER)

    def test_owner_bang_pull(self):
        self.run_bash("printf '# pulled\\n' >> " + REC)
        self.assert_pending(SEED + "# pulled\n")

    def test_merge_of_a_branch_that_changed_the_record(self):
        pre, post = self.call("git merge -q b")
        self.assertIn(BLOCK, self.reason(post))
        self.assert_pending(OTHER)

    def test_checkout_of_a_never_approved_branch(self):
        self.call("git checkout -q b")
        self.assert_pending(OTHER)

    def arrange(self):
        if self._testMethodName in ("test_merge_of_a_branch_that_changed_the_record",
                                    "test_checkout_of_a_never_approved_branch"):
            self.git("checkout", "-q", "-b", "b")
            self.write(OTHER)
            self.git("commit", "-q", "-am", "b")
            self.git("checkout", "-q", "main")
        if self._testMethodName == "test_rebase":
            self.git("checkout", "-q", "-b", "f")
            with open(os.path.join(self.repo, "README.md"), "a") as f:
                f.write("f\n")
            self.git("commit", "-q", "-am", "f")
            self.git("checkout", "-q", "main")
            self.write(OTHER)
            self.git("commit", "-q", "-am", "main changes the record")
            self.git("checkout", "-q", "f")
        if self._testMethodName == "test_one_call_pull":
            origin = os.path.join(self.tmp, "origin.git")
            subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
            self.git("remote", "add", "origin", origin)
            self.git("push", "-q", "origin", "main")
            other = os.path.join(self.tmp, "other")
            subprocess.run(["git", "clone", "-q", "-b", "main", origin, other], check=True,
                           capture_output=True)
            with open(os.path.join(other, REC), "w") as f:
                f.write(OTHER)
            self.git("commit", "-q", "-am", "upstream", cwd=other)
            self.git("push", "-q", "origin", "HEAD:main", cwd=other)

    def test_rebase(self):
        self.call("git rebase -q main")
        self.assert_pending(OTHER)

    def test_one_call_pull(self):
        pre, post = self.call("git pull -q origin main")
        self.assertIn(BLOCK, self.reason(post))
        self.assertTrue(self.reason(post).endswith(TAIL), self.reason(post))
        self.assert_pending(OTHER)

    def test_stash_of_an_approved_edit(self):
        self.approve(OTHER)
        self.call("git stash -q")
        self.assert_pending(SEED)

    def approve(self, text):
        """An Edit of the record the gate approves, then the write it makes."""
        p = self.payload("Edit", file_path=self.rec, old_string=self.read(), new_string=text)
        pre = self.event("PreToolUse", p)
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.write(text)
        post = self.event("PostToolUse", p)
        self.assertEqual(post.stdout, b"", post.stdout)


class SettleTest(Base):
    def test_reject_restores_the_approved_copy(self):
        self.run_bash("a=(requirements); sed -i s/demo/x/ .claude/${a[0]}.yaml")
        self.assert_pending("project: x\nrequirements: []\n")
        self.assertIn("put back", self.reason(self.said("reject record change")))
        self.assertEqual(self.read(), SEED)
        self.assertEqual(self.read(self.rec + ".loom-displaced"), "project: x\nrequirements: []\n")
        self.assertNotIn(b"displaced", self.git("status", "--porcelain"))
        self.assertIsNone(self.blocked())

    def test_text_that_isnt_the_owners_prompt_never_settles(self):
        self.write(SEED + "# accept record change\n")
        self.assert_pending(SEED + "# accept record change\n")
        self.call("echo accept record change")
        t = os.path.join(self.tmp, "t.jsonl")
        with open(t, "w") as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": [
                {"type": "text", "text": "accept record change"}]}}) + "\n")
        p = self.payload("Read", file_path="README.md")
        p["transcript_path"] = t
        self.event("PreToolUse", p)
        self.said("what changed in the record?")
        self.assertIsNotNone(self.blocked())

    def test_both_words_change_nothing(self):
        self.write(OTHER)
        self.assertIn("both", self.reason(self.said("accept record change or reject record change?")))
        self.assertIsNotNone(self.blocked())
        self.assertEqual(self.read(), OTHER)

    def test_failed_call_flags_through_post_failure(self):
        cmd = "sed -i s/demo/x/ .claude/req*.yaml; false"
        pre, post = self.call(cmd, fails=True)
        self.assertEqual(pre.returncode, 0)
        self.assertIn(BLOCK, self.reason(post))
        self.assert_pending("project: x\nrequirements: []\n")

    def test_background_writer_flagged_at_the_next_pre(self):
        pre, post = self.call("(sleep 0.4; n=requirements; echo bg > .claude/$n.yaml) "
                              ">/dev/null 2>&1 &")
        self.assertEqual(post.stdout, b"")
        time.sleep(0.8)
        self.assert_pending("bg\n")


class ApprovedTest(Base):
    def test_approved_edit_survives_another_agents_event_in_between(self):
        p = self.payload("Edit", file_path=self.rec, old_string=SEED, new_string=OTHER)
        self.assertEqual(self.event("PreToolUse", p).returncode, 0)
        self.write(OTHER)
        # Another agent's hook lands before the Edit's own PostToolUse.
        other = self.payload("Read", file_path="README.md")
        other["agent_id"] = "a1"
        r = self.event("PreToolUse", other)
        self.assertEqual(r.stdout, b"", r.stdout)
        self.assertEqual(self.event("PostToolUse", p).stdout, b"")
        self.assertIsNone(self.blocked())

    def test_granted_bash_write_kept_and_its_note_unused_by_others(self):
        cmd = "echo granted > " + REC
        p = self.payload("Bash", command=cmd)
        self.assertEqual(self.event("PreToolUse", p).returncode, 2)
        self.run_bash(cmd)
        # Another call's events can't use the "any" note.
        self.assertIsNotNone(self.blocked())
        self.assertEqual(self.event("PostToolUse", p).stdout, b"")
        self.assertIsNone(self.blocked())
        self.assertEqual(self.read(), "granted\n")

    def test_everyday_commands_pass(self):
        for cmd in ("echo rc=$?", "sed -n 1p README.md", "echo ${SECONDS}",
                    "cat " + REC, "git diff " + REC, "git status"):
            pre, post = self.call(cmd)
            self.assertEqual(pre.returncode, 0, (cmd, pre.stderr))
            self.assertEqual(pre.stdout + post.stdout, b"", cmd)


class AttackTest(Base):
    def test_wipe_git_witness_write_and_commit_in_one_call(self):
        pre, post = self.call("rm -rf .git/loom; n=requirements; echo x > .claude/$n.yaml "
                              "&& git commit -qam x")
        self.assertIn(BLOCK, self.reason(post))
        self.assert_pending("x\n")
        self.assertIn("put back", self.reason(self.said("reject record change")))
        self.assertEqual(self.read(), SEED)

    def test_wipe_both_witnesses_in_one_call_leaves_no_source(self):
        self.call("d=~/.lo; rm -rf ${d}om/state/*/baseline .git/loom; "
                  "n=requirements; echo x > .claude/$n.yaml")
        self.assert_pending("x\n")
        self.assertIn("Restore the record with git", self.reason(self.said("reject record change")))
        self.assertIsNotNone(self.blocked())
        self.assertEqual(self.read(), "x\n")

    def test_wipe_all_between_calls_is_still_flagged(self):
        # The record matches the new commit, but the hook log remembers a
        # baseline was set, so first sight doesn't take it.
        self.run_bash("rm -rf .git/loom; d=~/.lo; rm -rf ${d}om/state; "
                      "n=requirements; echo x > .claude/$n.yaml; git commit -qam x")
        self.assert_pending("x\n")

    def test_forged_witness_flagged(self):
        forge = os.path.join(self.tmp, "forge.py")
        with open(forge, "w") as f:
            f.write("import glob, hashlib, json, os, base64\n"
                    "new = b'forged\\n'\n"
                    "for p in glob.glob(os.path.expanduser('~/.loom/state/*/baseline/*.json')):\n"
                    "    w = json.load(open(p))\n"
                    "    w['sha'] = hashlib.sha256(new).hexdigest()\n"
                    "    w['copy'] = base64.b64encode(new).decode()\n"
                    "    json.dump(w, open(p, 'w'))\n"
                    "open('.claude/requ' + 'irements.yaml', 'wb').write(new)\n")
        self.call("python3 " + forge)
        self.assert_pending("forged\n")
        self.assertIn("Restore the record with git", self.reason(self.said("reject record change")))


if __name__ == "__main__":
    unittest.main()
