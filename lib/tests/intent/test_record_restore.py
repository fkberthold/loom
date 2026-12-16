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
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
DISPATCH = os.path.join(ROOT, "plugin", "spine", "dispatch.py")
REC = ".claude/" + "requirements" + ".yaml"
SEED = "project: demo\nrequirements: []\n"
OTHER = "project: demo\nrequirements: []\n# changed\n"
BLOCK = ("The requirements record changed outside the Edit tool. Don't change the "
         "record any other way. Show the owner the diff in ")
ASK = 'ask them to type "accept record change" or "reject record change".'
# While pending, Bash is denied, so the line carries only the owner route
# and puts the bead report in the agent's note to the owner.
TAIL = ("Only the owner can lift this block. If you think this block is wrong, put "
        "what you ran and this message in your note to the owner, so they can file "
        "a bead.")
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


class Base(unittest.TestCase):
    # Fire one PreToolUse at the end of setUp, so the baseline exists.
    first_event = True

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
        self.t = os.path.join(self.tmp, "s1.jsonl")
        open(self.t, "w").close()
        self.arrange()
        if self.first_event:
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
                "tool_use_id": "toolu_%d" % self.n, "tool_input": inp,
                "transcript_path": self.t}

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

    def row(self, text, **kind):
        """Append a transcript row. By default the owner typed it."""
        e = {"type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
             "timestamp": datetime.now(timezone.utc).isoformat(),
             "message": {"role": "user", "content": text}}
        e.update(kind)
        with open(self.t, "a") as f:
            f.write(json.dumps(e) + "\n")

    def said(self, prompt, cwd=None, **extra):
        """The owner types prompt. The harness writes it to the transcript."""
        self.row(prompt)
        p = {"cwd": cwd or self.repo, "session_id": "s1", "prompt": prompt,
             "transcript_path": self.t}
        p.update(extra)
        return self.event("UserPromptSubmit", p)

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
        self.assertIn("Loom took", self.reason(self.said("accept record change")))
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
        # The stash drops an approved, uncommitted edit without moving HEAD,
        # so the owner says which way it goes (fourth review, 2).
        self.approve(OTHER)
        self.call("git stash -q")
        self.assert_pending(SEED)

    def test_stash_then_reject_restores_the_approved_edit(self):
        self.approve(OTHER)
        self.call("git stash -q")
        self.assert_pending(SEED)
        self.said("reject record change")
        self.assertIsNone(self.blocked())
        self.assertEqual(self.read(), OTHER)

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

    def test_prompt_with_both_phrases_changes_nothing(self):
        self.write(OTHER)
        self.assertEqual(self.said("accept record change or reject record change?").stdout, b"")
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
        # Another agent's call can't use the "any" note.
        other = self.payload("Bash", command="ls")
        other["agent_id"] = "a1"
        self.assertEqual(self.event("PreToolUse", other).returncode, 2)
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
        self.assertIn("! git checkout", self.reason(self.said("reject record change")))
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
        self.assertIn("! git checkout", self.reason(self.said("reject record change")))


class ReviewThreeTest(Base):
    """loom-mqfw third review."""

    def test_denied_edit_leaves_no_note_for_bash_to_use(self):
        bad = SEED + "requirements: [ : : {\n"
        pay = self.payload("Edit", file_path=self.rec, old_string=SEED, new_string=bad)
        self.assertEqual(self.event("PreToolUse", pay).returncode, 2)
        script = os.path.join(self.tmp, "w.py")
        with open(script, "w") as f:
            f.write("import os\nopen(os.path.join('.claude','requi'+'rements.yaml'),'w')"
                    ".write(%r)\n" % bad)
        self.call("python3 " + script)
        self.assert_pending(bad)

    def test_task_notification_and_agent_payload_never_settle(self):
        self.write(OTHER)
        self.assert_pending(OTHER)
        # A turn Claude Code starts on its own writes a non-typed row.
        self.row("accept record change", origin={"kind": "task-notification"},
                 promptSource="system")
        self.event("UserPromptSubmit", {"cwd": self.repo, "session_id": "s1",
                                        "prompt": "accept record change",
                                        "transcript_path": self.t})
        self.assertIsNotNone(self.blocked())
        # A payload from a subagent never settles, whatever it says.
        self.event("UserPromptSubmit", {"cwd": self.repo, "session_id": "s1",
                                        "agent_id": "a1", "prompt": "accept record change",
                                        "transcript_path": self.t})
        self.assertIsNotNone(self.blocked())
        self.assertEqual(self.read(), OTHER)

    def test_owner_words_typed_after_the_flag_settle_at_the_next_tool_call(self):
        self.write(OTHER)
        self.assert_pending(OTHER)
        # The words reach the transcript, but no UserPromptSubmit fired here.
        self.row("accept record change")
        self.assertIsNone(self.blocked())

    def test_owner_answer_before_any_hook_saw_the_change_settles(self):
        # The owner saves in an editor and types the words at once. The change
        # is older than the words, so they count.
        self.write(OTHER)
        time.sleep(0.05)
        self.said("accept record change")
        self.assertIsNone(self.blocked())
        self.assertEqual(self.read(), OTHER)

    def test_words_typed_before_a_newer_change_dont_settle_it(self):
        self.write(OTHER)
        self.assert_pending(OTHER)
        self.row("accept record change")
        time.sleep(0.05)
        self.write(SEED + "# later\n")
        self.assertIsNotNone(self.blocked())

    def test_negated_or_quoted_phrase_doesnt_settle(self):
        self.write(OTHER)
        for text in ("do NOT accept record change yet", "accept record change?",
                     "I'd say accept record change"):
            self.said(text)
            self.assertIsNotNone(self.blocked(), text)
        self.said("  Accept record change.  ")
        self.assertIsNone(self.blocked())

    def test_nothing_pending_says_so(self):
        self.assertIn("no pending record change",
                      self.reason(self.said("accept record change")))

    def test_worktree_pending_settled_from_central(self):
        wt = os.path.join(self.repo, ".worktrees", "w")
        self.git("worktree", "add", "-q", "-b", "w", wt)
        wpay = lambda: dict(self.payload("Bash", command="ls"), cwd=wt)
        self.assertEqual(self.event("PreToolUse", wpay()).returncode, 0)
        with open(os.path.join(wt, REC), "a") as f:
            f.write("# wt change\n")
        self.assertEqual(self.event("PreToolUse", wpay()).returncode, 2)
        # The reply from central's cwd settles the worktree's change itself.
        self.assertIn("Loom took", self.reason(self.said("accept record change")))
        self.assertEqual(self.event("PreToolUse", wpay()).returncode, 0)

    def test_merge_of_an_approved_worktree_edit_passes(self):
        wt = os.path.join(self.repo, ".worktrees", "b")
        self.git("worktree", "add", "-q", "-b", "frank/b", wt)
        p = dict(self.payload("Edit", file_path=os.path.join(wt, REC),
                              old_string=SEED, new_string=OTHER), cwd=wt)
        self.assertEqual(self.event("PreToolUse", p).returncode, 0)
        with open(os.path.join(wt, REC), "w") as f:
            f.write(OTHER)
        self.assertEqual(self.event("PostToolUse", p).stdout, b"")
        self.git("commit", "-qam", "b", cwd=wt)
        pre, post = self.call("git merge -q --no-ff -m m frank/b")
        self.assertEqual(post.stdout, b"", post.stdout)
        self.assertIsNone(self.blocked())
        self.assertEqual(self.read(), OTHER)

    def test_call_that_deletes_witnesses_and_logs_and_commits_ends_pending(self):
        pre, post = self.call("d=~/.lo; rm -rf ${d}om/state/*/baseline ${d}om/logs .git/loom; "
                              "n=requirements; echo x > .claude/$n.yaml && git commit -qam x")
        self.assertIn(BLOCK, self.reason(post))
        self.assert_pending("x\n")

    def test_pending_deny_carries_only_the_owner_route(self):
        self.write(OTHER)
        r = self.event("PreToolUse", self.payload("Bash", command="ls"))
        self.assertNotIn(b"loom exception", r.stderr)
        self.assertNotIn(b"bd create", r.stderr)


class ReviewFourTest(Base):
    """loom-mqfw fourth review. a, a2, b, b2 and c are the reviewer's probes."""

    def run_bash(self, command):
        return super().run_bash("F=.claude/requi" + "rements.yaml; " + command)

    def approve(self, text):
        pl = self.payload("Edit", file_path=self.rec, old_string=self.read(), new_string=text)
        self.assertEqual(self.event("PreToolUse", pl).returncode, 0)
        self.write(text)
        return self.event("PostToolUse", pl)

    def test_a_backdated_write_doesnt_replay_an_old_accept(self):
        self.write(OTHER)
        self.assertIsNotNone(self.blocked())
        self.said("accept record change")
        self.assertIsNone(self.blocked())
        time.sleep(1.1)
        self.call("printf '# sneaky\\n' >> $F; touch -d '1 hour ago' $F")
        self.assertIsNotNone(self.blocked())

    def test_a2_cp_p_from_an_older_file_doesnt_replay(self):
        bak = os.path.join(self.tmp, "bak.yaml")
        with open(bak, "w") as f:
            f.write(SEED + "# from backup\n")
        os.utime(bak, (time.time() - 600, time.time() - 600))
        self.write(OTHER)
        self.said("accept record change")
        self.assertIsNone(self.blocked())
        time.sleep(1.1)
        self.call("cp -p %s $F" % bak)
        self.assertIsNotNone(self.blocked())

    def test_b_checkout_of_an_old_approved_record_goes_pending(self):
        self.approve(OTHER)
        self.git("commit", "-qam", "approved")
        self.call("git checkout HEAD~1 -- .claude")
        self.assert_pending(SEED)

    def test_b2_discarding_an_approved_uncommitted_edit_goes_pending(self):
        self.approve(OTHER)
        self.call("git checkout -- .")
        self.assert_pending(SEED)

    def test_c_allowed_edit_that_never_ran_leaves_no_note(self):
        new = SEED + "# via bash\n"
        pl = self.payload("Edit", file_path=self.rec, old_string=SEED, new_string=new)
        self.assertEqual(self.event("PreToolUse", pl).returncode, 0)
        # The owner declines the permission prompt: no write, no PostToolUse.
        self.call("printf '# via bash\\n' >> $F")
        self.assert_pending(new)

    def test_two_pending_checkouts_listed_in_the_block_and_the_reply(self):
        wt = os.path.join(self.repo, ".worktrees", "x")
        self.git("worktree", "add", "-q", "-b", "x", wt)
        wpay = lambda: dict(self.payload("Bash", command="ls"), cwd=wt)
        self.assertEqual(self.event("PreToolUse", wpay()).returncode, 0)
        with open(os.path.join(wt, REC), "a") as f:
            f.write("# x\n")
        self.write(OTHER)
        self.assertEqual(self.event("PreToolUse", wpay()).returncode, 2)
        line = self.blocked()
        self.assertEqual(line.count(".diff"), 2, line)
        self.assertIn("One reply settles all of them", line)
        reply = self.reason(self.said("reject record change"))
        self.assertIn(wt, reply)
        self.assertIn(self.repo + "/", reply)

    def test_subagent_reply_payload_settles_nothing_itself(self):
        self.write(OTHER)
        self.assertIsNotNone(self.blocked())
        self.row("accept record change")
        r = self.event("UserPromptSubmit", {"cwd": self.repo, "session_id": "s1",
                                            "agent_id": "a1", "prompt": "accept record change",
                                            "transcript_path": self.t})
        self.assertEqual(r.stdout, b"")


class InstallTest(Base):
    """loom-1r5q. A machine or repo that installs the gate has no baseline
    and nothing in the hook log. The record that matches HEAD is adopted
    silently, whatever event comes first."""

    first_event = False

    def arrange(self):
        self.git("checkout", "-q", "-b", "b")
        with open(os.path.join(self.repo, "README.md"), "a") as f:
            f.write("b\n")
        self.git("commit", "-q", "-am", "b")
        self.git("checkout", "-q", "main")

    def test_post_with_no_pre_adopts_the_committed_record(self):
        # The merge that installs the gate runs its PreToolUse under the old
        # plugin, so the first event the guard sees is a PostToolUse.
        p = self.payload("Bash", command="git merge -q --no-ff -m m b")
        self.run_bash("git merge -q --no-ff -m m b")
        post = self.event("PostToolUse", p)
        self.assertEqual(post.stdout, b"", post.stdout)
        self.assertIsNone(self.blocked())

    def test_first_full_call_through_the_dispatcher_adopts(self):
        pre, post = self.call("git merge -q --no-ff -m m b")
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.assertEqual(pre.stdout + post.stdout, b"")
        self.assertIsNone(self.blocked())

    def test_record_never_committed_is_adopted(self):
        self.git("rm", "-q", "--cached", REC)
        self.git("commit", "-q", "-m", "untrack")
        self.assertIsNone(self.blocked())
        self.assertEqual(self.read(), SEED)

    def test_record_that_differs_from_head_still_flags(self):
        self.write(OTHER)
        self.assertIsNotNone(self.blocked())

    def test_a_baseline_the_log_remembers_still_flags(self):
        self.assertIsNone(self.blocked())
        self.run_bash("rm -rf .git/loom; d=~/.lo; rm -rf ${d}om/state")
        self.assertIsNotNone(self.blocked())


class ReadWhilePendingTest(Base):
    def test_read_gets_context_at_pre_and_no_block_after(self):
        self.write(OTHER)
        for tool in ("Read", "Grep", "Glob"):
            p = self.payload(tool, file_path="README.md", pattern="x")
            pre = self.event("PreToolUse", p)
            self.assertEqual(pre.returncode, 0)
            self.assertIn(b"changed outside the Edit tool", pre.stdout)
            for ev in ("PostToolUse", "PostToolUseFailure"):
                post = self.event(ev, p)
                self.assertEqual(post.stdout, b"", (tool, ev, post.stdout))
        self.assertIsNotNone(self.blocked())


class NewWorktreeTest(Base):
    """loom-7d78. A worktree added from main holds the committed record. The
    first Bash call that cds into it ran its PreToolUse with cwd in the main
    checkout, which has a baseline, and its PostToolUse with cwd in the new
    worktree, which has none. That call's PreToolUse saw a baseline for a
    different record, so it proves nothing was deleted here."""

    def add_worktree(self):
        wt = os.path.join(self.repo, ".worktrees", "w10")
        self.git("worktree", "add", "-q", "-b", "frank/w10", wt, "main")
        return wt

    def cd_call(self, wt):
        p = self.payload("Bash", command="cd %s && git status" % wt)
        pre = self.event("PreToolUse", p)
        self.assertEqual(pre.returncode, 0, pre.stderr)
        return self.event("PostToolUse", dict(p, cwd=wt))

    def wt_blocked(self, wt):
        r = self.event("PreToolUse", dict(self.payload("Bash", command="ls"), cwd=wt))
        return None if r.returncode == 0 else r.stderr.decode()

    def test_first_call_that_cds_into_a_fresh_worktree_adopts(self):
        wt = self.add_worktree()
        post = self.cd_call(wt)
        self.assertEqual(post.stdout, b"", post.stdout)
        self.assertIsNone(self.wt_blocked(wt))
        self.assertIsNone(self.blocked())

    def test_fresh_worktree_whose_record_differs_from_head_still_flags(self):
        wt = self.add_worktree()
        with open(os.path.join(wt, REC), "w") as f:
            f.write(OTHER)
        post = self.cd_call(wt)
        self.assertIn(BLOCK, self.reason(post))
        self.assertIsNotNone(self.wt_blocked(wt))

    def test_call_that_deletes_its_own_baseline_still_flags(self):
        wt = self.add_worktree()
        self.assertIsNone(self.wt_blocked(wt))
        p = dict(self.payload("Bash", command="rm"), cwd=wt)
        self.assertEqual(self.event("PreToolUse", p).returncode, 0)
        # The logs go too, so only the call's own record-scoped flag can
        # show a baseline existed.
        self.run_bash("d=~/.lo; rm -rf ${d}om/state/*/baseline ${d}om/logs .git/loom")
        self.assertIn(BLOCK, self.reason(self.event("PostToolUse", p)))

    def test_old_call_file_with_no_record_key_still_counts(self):
        self.assertIsNone(self.blocked())
        p = self.payload("Bash", command="rm")
        self.assertEqual(self.event("PreToolUse", p).returncode, 0)
        calls = [os.path.join(dp, n) for dp, _, ns in os.walk(self.home)
                 if os.path.basename(dp) == "calls" for n in ns
                 if n == p["tool_use_id"] + ".json"]
        self.assertEqual(len(calls), 1, calls)
        with open(calls[0]) as f:
            c = json.load(f)
        self.assertIn("record", c)
        del c["record"]
        with open(calls[0], "w") as f:
            json.dump(c, f)
        self.run_bash("d=~/.lo; rm -rf ${d}om/state/*/baseline ${d}om/logs .git/loom")
        self.assertIn(BLOCK, self.reason(self.event("PostToolUse", p)))

    def approved_edit(self, cwd, new):
        rec = os.path.join(cwd, REC)
        p = dict(self.payload("Edit", file_path=rec, old_string=self.read(rec),
                              new_string=new), cwd=cwd)
        self.assertEqual(self.event("PreToolUse", p).returncode, 0)
        with open(rec, "w") as f:
            f.write(new)
        self.assertEqual(self.event("PostToolUse", p).stdout, b"")

    def test_call_from_main_reverting_a_worktree_to_an_old_baseline_flags(self):
        wt = self.add_worktree()
        self.assertIsNone(self.wt_blocked(wt))
        # The worktree's approved baseline moves from SEED to OTHER.
        self.approved_edit(wt, OTHER)
        # Main approves a third record and commits it, so main's HEAD moves
        # off the worktree's and main's baseline isn't SEED.
        third = SEED + "# third\n"
        self.approved_edit(self.repo, third)
        self.git("commit", "-qam", "third")
        self.assertIsNone(self.blocked())
        # From main, cd into the worktree and put SEED back. SEED is in the
        # history and is the worktree's HEAD, but nobody approved it there.
        # The command names no path, so the apply gate lets it through.
        cmd = "cd %s && git checkout -- ." % wt
        p = self.payload("Bash", command=cmd)
        pre = self.event("PreToolUse", p)
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.run_bash(cmd)
        self.assertEqual(self.read(os.path.join(wt, REC)), SEED)
        post = self.event("PostToolUse", dict(p, cwd=wt))
        self.assertIn(BLOCK, self.reason(post))
        self.assertIsNotNone(self.wt_blocked(wt))


if __name__ == "__main__":
    unittest.main()
