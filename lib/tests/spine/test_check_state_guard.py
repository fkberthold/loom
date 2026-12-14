import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
CHECK = os.path.join(ROOT, "plugin", "checks", "05-loom-state-guard.py")
KEY = "repo-key"


class HiddenBuffer:
    """A working shlex lexer that hides its _pushback_chars, as a future
    Python that renames it would."""

    def __init__(self, lex):
        self._lex = lex

    def __getattr__(self, name):
        if name == "_pushback_chars":
            raise AttributeError(name)
        return getattr(self._lex, name)


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.cwd = os.path.join(self.tmp, "repo")
        os.makedirs(self.cwd)
        self.log = os.path.join(self.home, ".loom", "logs", KEY, "hooks.jsonl")

    def run_check(self, payload, raw=None):
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", ""),
               "LOOM_REPO_KEY": KEY, "LOOM_STATE": "adopted",
               "LOOM_REPO_ROOT": self.cwd, "LOOM_TRANSCRIPT": ""}
        data = raw if raw is not None else json.dumps(payload).encode()
        return subprocess.run([CHECK], input=data, capture_output=True, env=env,
                              cwd=self.tmp)

    def tool(self, name, **inp):
        return self.run_check({"cwd": self.cwd, "session_id": "s1",
                               "tool_name": name, "tool_input": inp})

    def bash(self, cmd):
        return self.tool("Bash", command=cmd)

    def records(self):
        try:
            with open(self.log) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def test_edit_transcript_denied(self):
        r = self.tool("Edit", file_path=self.home + "/.claude/projects/p/s.jsonl")
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"Loom's own state files are off limits to tools.", r.stderr)

    def test_write_state_denied(self):
        r = self.tool("Write", file_path=self.home + "/.loom/state/k/exceptions.jsonl")
        self.assertEqual(r.returncode, 2)

    def test_edit_workflow_json_denied(self):
        r = self.tool("MultiEdit", file_path=self.cwd + "/.claude/workflow.json")
        self.assertEqual(r.returncode, 2)

    def test_bash_append_transcript_denied(self):
        r = self.bash("echo x >> ~/.claude/projects/p/s.jsonl")
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"This command would write", r.stderr)

    def test_bash_sed_i_exceptions_denied(self):
        r = self.bash("sed -i '/used/d' ~/.loom/state/k/exceptions.jsonl")
        self.assertEqual(r.returncode, 2)

    def test_bash_loom_off_denied(self):
        for cmd in ("loom off --remove-tracked", "cd x && plugin/bin/loom off"):
            r = self.bash(cmd)
            self.assertEqual(r.returncode, 2, cmd)
            self.assertIn(b"Ask them to run ! loom off.", r.stderr)

    def test_bash_read_transcript_noted(self):
        r = self.bash("python3 -I scan.py ~/.claude/projects/p/s.jsonl")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"")
        recs = self.records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["kind"], "note")
        self.assertEqual(recs[0]["check"], "loom-state-guard")
        self.assertEqual(recs[0]["note"], "names-protected")

    def test_bash_cp_from_transcript_noted(self):
        r = self.bash("cp ~/.claude/projects/p/s.jsonl /tmp/x")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(self.records()), 1)

    def test_bash_cp_to_state_denied(self):
        self.assertEqual(self.bash("cp /tmp/x $HOME/.loom/state/k/e.jsonl").returncode, 2)

    def test_edit_project_memory_md_allowed(self):
        r = self.tool("Edit", file_path=self.home + "/.claude/projects/p/memory/MEMORY.md")
        self.assertEqual(r.returncode, 0)

    def test_bash_loom_exception_allowed(self):
        r = self.bash("loom exception intent-apply-gate --last-deny")
        self.assertEqual(r.returncode, 0)

    def test_unrelated_calls_silent(self):
        for r in (self.bash("ls"), self.tool("Edit", file_path="src/a.py")):
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, b"")
        self.assertEqual(self.records(), [])

    def link_dir(self, name):
        """Make ~/<name> a symlink to a directory outside HOME."""
        real = os.path.join(self.tmp, "dotfiles", name)
        os.makedirs(real)
        os.symlink(real, os.path.join(self.home, name))

    def test_symlinked_claude_dir_still_protected(self):
        self.link_dir(".claude")
        path = self.home + "/.claude/projects/p/s.jsonl"
        self.assertEqual(self.tool("Edit", file_path=path).returncode, 2)
        self.assertEqual(self.bash("echo x >> ~/.claude/projects/p/s.jsonl").returncode, 2)
        r = self.tool("Edit", file_path=self.home + "/.claude/projects/p/memory/MEMORY.md")
        self.assertEqual(r.returncode, 0)

    def test_symlinked_loom_dir_still_protected(self):
        self.link_dir(".loom")
        path = self.home + "/.loom/state/k/exceptions.jsonl"
        self.assertEqual(self.tool("Write", file_path=path).returncode, 2)
        self.assertEqual(self.bash("echo x >> ~/.loom/state/k/exceptions.jsonl").returncode, 2)

    def assert_denied(self, cmd, text=b"This command would"):
        r = self.bash(cmd)
        self.assertEqual(r.returncode, 2, (cmd, r.stderr))
        self.assertIn(text, r.stderr, cmd)
        self.assertEqual(r.stderr.count(b"\n"), 1, cmd)

    def assert_allowed(self, cmd, noted=False):
        before = len(self.records())
        r = self.bash(cmd)
        self.assertEqual(r.returncode, 0, (cmd, r.stderr))
        self.assertEqual(r.stdout, b"", cmd)
        self.assertEqual(len(self.records()) - before, 1 if noted else 0, cmd)

    def test_quoted_prose_isnt_a_command(self):
        # Each of these was denied before the guard read quotes (loom-luvy I2).
        self.assert_allowed('git commit -m "Guard the state files; loom off is now the owner move"')
        self.assert_allowed("git commit -F - <<'EOF'\nGuard the state files.\n\n"
                            "loom off stays with the owner.\nEOF")
        self.assert_allowed("cat > docs/x.md <<EOF\n# Notes\n\nloom off removes the shims.\nEOF")
        self.assert_allowed("git add -A && git commit -m \"$(cat <<'EOF'\nIt doesn't run\n"
                            "loom off; rm ~/.loom/state/k/e.jsonl is the owner's call.\nEOF\n)\"",
                            noted=True)
        self.assert_allowed('grep -E "rm|mv" ~/.claude/projects/x/y.jsonl', noted=True)
        self.assert_allowed('grep -c ">" ~/.claude/projects/x/y.jsonl', noted=True)
        self.assert_allowed("echo 'see > ~/.loom/state/k/e.jsonl'", noted=True)

    def test_heredoc_into_an_interpreter_is_read(self):
        for cmd in ("bash <<'EOF'\nloom off\nEOF",
                    "python3 - <<'EOF'\nx = 1\nEOF\nrm ~/.loom/state/k/e.jsonl",
                    "sh <<EOF\nrm ~/.loom/state/k/e.jsonl\nEOF",
                    "cat <<'EOF' | bash\necho x > ~/.loom/state/k/e.jsonl\nEOF",
                    "bash -c \"$(cat <<'EOF'\nrm ~/.loom/state/k/e.jsonl\nEOF\n)\""):
            r = self.bash(cmd)
            self.assertEqual(r.returncode, 2, cmd)

    def test_commands_hidden_from_a_quote_aware_read_still_deny(self):
        for cmd in ('echo "<<EOF"\nrm ~/.loom/state/k/e.jsonl\nEOF',
                    "echo hi # <<EOF\nrm ~/.loom/state/k/e.jsonl\nEOF",
                    "bash -c 'rm ~/.loom/state/k/e.jsonl'",
                    "sh -ec 'cd /tmp; loom off'",
                    "eval 'rm ~/.loom/state/k/e.jsonl'",
                    'echo "$(rm ~/.loom/state/k/e.jsonl)"',
                    "echo `rm ~/.loom/state/k/e.jsonl`",
                    "(rm ~/.loom/state/k/e.jsonl)",
                    "x=1; rm ~/.loom/state/k/e.jsonl",
                    "ls &&rm ~/.loom/state/k/e.jsonl",
                    "python3 -c \"import os; os.system('echo x > ~/.loom/state/k/e.jsonl')\""):
            r = self.bash(cmd)
            self.assertEqual(r.returncode, 2, cmd)

    def test_unbalanced_quote_falls_back_to_blind_scan(self):
        self.assert_denied("echo 'unclosed ; rm ~/.loom/state/k/e.jsonl")
        self.assert_denied("echo \"it's ; loom off", b"Ask them to run ! loom off.")
        self.assert_denied("echo 'x ; cp /tmp/x ~/.loom/state/k/e.jsonl 2>/dev/null")

    def test_writers_on_protected_paths(self):
        for cmd in ("echo x >| ~/.loom/state/k/e.jsonl",
                    "echo x 2>> ~/.loom/state/k/e.jsonl",
                    "echo x &> ~/.claude/projects/p/s.jsonl",
                    "dd if=/dev/zero of=~/.loom/state/k/e.jsonl",
                    "echo x | tee -a ~/.claude/projects/p/s.jsonl",
                    "truncate -s 0 ~/.loom/state/k/e.jsonl",
                    "mv /tmp/x ~/.loom/state/k/e.jsonl",
                    "mv ~/.claude/projects/p/s.jsonl /tmp/x",
                    "rm -f ~/.loom/state/k/e.jsonl",
                    "rm ~/.claude/projects/p/s.jsonl",
                    "cp /tmp/x ~/.loom/state/k/e.jsonl 2>/dev/null",
                    "cp -t ~/.loom/state/k /tmp/e.jsonl",
                    "cp /tmp/x ~/.loom/state",
                    "sed -i 's/a/b/' .claude/workflow.json"):
            self.assert_denied(cmd)

    def test_ordinary_background_and_pipe_commands_allowed(self):
        for cmd in ("sleep 1 & ls", "ls | wc -l", "git log --oneline | head -3 && echo done",
                    "echo a > /tmp/out.txt", "rm -rf /tmp/scratch", "mv a.txt b.txt",
                    "mv notes.md ~/", "cp a.txt ~/.loom-backup/a.txt", "rm -rf build",
                    "tee /tmp/log < input.txt"):
            self.assert_allowed(cmd)

    def test_removing_a_protected_folder_or_its_parent_denied(self):
        # Wiping state drops the "used" records, so one loom allow could be spent twice (I4).
        for cmd in ("rm -rf ~/.loom/state", "rm -rf ~/.loom/state/", "rm -rf ~/.loom",
                    "mv ~/.loom/state ~/.loom/old", "rm -rf ~/.claude/projects",
                    "rm -rf ~/.claude", "rm -rf ~/.loom/logs", "rm -r $HOME/.loom",
                    "mv ~/.loom /tmp/loom-old", "rm -rf ~", "rm -rf ~/.loom/state/.."):
            self.assert_denied(cmd, b"which holds Loom's own state files.")

    def test_reading_a_protected_folder_noted(self):
        self.assert_allowed("ls ~/.loom/state", noted=True)
        self.assert_allowed("du -sh ~/.claude/projects", noted=True)
        self.assert_allowed("ls ~/.loom")
        self.assert_allowed("ls ~")

    def test_logs_protected(self):
        # exceptions.grant trusts the deny records in the log (M1, Ruling 16).
        log = self.home + "/.loom/logs/k/hooks.jsonl"
        for tool in ("Edit", "Write", "MultiEdit"):
            r = self.tool(tool, file_path=log)
            self.assertEqual(r.returncode, 2, tool)
            self.assertIn(b"Loom's own state files are off limits to tools.", r.stderr)
        self.assertEqual(self.tool("Write", file_path=log + ".1").returncode, 2)
        self.assert_denied("echo '{\"kind\":\"deny\"}' >> ~/.loom/logs/k/hooks.jsonl")
        self.assert_denied("sed -i '/deny/d' ~/.loom/logs/k/hooks.jsonl")
        self.assert_allowed("cat ~/.loom/logs/k/hooks.jsonl", noted=True)

    def test_symlinked_logs_dir_still_protected(self):
        self.link_dir(".loom")
        self.assertEqual(self.tool("Write", file_path=self.home + "/.loom/logs/k/hooks.jsonl").returncode, 2)
        self.assert_denied("rm -rf ~/.loom", b"which holds Loom's own state files.")

    def test_input_redirects_dont_hide_cp_destination(self):
        # An input redirect's file isn't cp's destination (second review, D).
        for cmd in ("cp /tmp/x ~/.loom/state/k/e.jsonl </dev/null",
                    "cp /tmp/x ~/.loom/state/k/e.jsonl < /dev/null",
                    "cp /tmp/x ~/.loom/state/k/e.jsonl 2>/dev/null </dev/null",
                    "cp /tmp/x ~/.loom/state/k/e.jsonl 0</dev/null",
                    "cp /tmp/x ~/.loom/state/k/e.jsonl <<< x",
                    "echo 'x ; cp /tmp/x ~/.loom/state/k/e.jsonl </dev/null",
                    "echo 'x ; cp /tmp/x ~/.loom/state/k/e.jsonl < /dev/null"):
            self.assert_denied(cmd)
        self.assert_allowed("cp ~/.loom/state/k/e.jsonl /tmp/x </dev/null", noted=True)

    def test_input_descriptor_copy_doesnt_split_cp(self):
        # Third review, item 2. The `&` in `<&0` isn't a separator.
        for cmd in ("cp /tmp/x <&0 ~/.loom/state/k/e.jsonl",
                    "cp /tmp/x 0<&- ~/.loom/state/k/e.jsonl",
                    "echo 'x ; cp /tmp/x <&0 ~/.loom/state/k/e.jsonl"):
            self.assert_denied(cmd)

    def test_command_substitution_that_looks_like_arithmetic_denied(self):
        # bash reads `$((cmd) )` as a command substitution. The reader raises
        # on it, and the blind scan, which splits at `$(` and parentheses,
        # still finds the command (fourth review).
        self.assert_denied('echo "$((loom off) )"', b"Ask them to run ! loom off.")
        self.assert_denied('echo "$((rm -rf ~/.loom/state/k/e.jsonl) )"')
        self.assert_denied('git commit -m "x $((loom off) ) y"', b"Ask them to run ! loom off.")
        self.assert_denied("echo $((loom off) )", b"Ask them to run ! loom off.")
        for cmd in ("echo $(( (1+2)*3 ))", 'echo "$(( (1+2)*3 ))"', "cat /tmp/x $((1+2))"):
            self.assert_allowed(cmd)

    def test_deep_substitution_nesting_doesnt_crash(self):
        deep = 'echo "' + "$((" * 1200 + "1" + "))" * 1200 + '"'
        start = time.monotonic()
        self.assert_allowed(deep)
        self.assertLess(time.monotonic() - start, 1.0)
        deep_write = 'echo "' + "$((" * 1200 + "1" + "))" * 1200 + '" > ~/.loom/state/k/e.jsonl'
        self.assert_denied(deep_write)

    def test_only_a_substitution_inside_a_quoted_word_is_a_command(self):
        # The prose around a $(...) is part of the word, so it isn't read as
        # a command. What's inside still is.
        self.assert_allowed('git commit -m "loom off is the owner\'s call, see $(git rev-parse HEAD)"')
        self.assert_allowed('echo "count: $(wc -l < /tmp/x); loom off later"')
        self.assert_denied('echo "count: $(rm ~/.loom/state/k/e.jsonl)"')
        self.assert_denied('echo "x `loom off` y"', b"Ask them to run ! loom off.")

    def test_command_name_after_wrappers_and_reserved_words(self):
        # The command is the first word past reserved words, assignments and
        # wrappers (second review, E).
        for cmd in ("sudo rm -rf ~/.loom/state", "if true; then rm -rf ~/.loom/state; fi",
                    "command rm -rf ~/.loom", "{ rm -rf ~/.loom/state; }", "time rm -rf ~/.loom",
                    "LC_ALL=C rm -rf ~/.loom", "sudo -u root rm -rf ~/.loom",
                    "nice -n 5 rm -rf ~/.loom", "timeout -s KILL 5 rm -rf ~/.loom",
                    "nohup rm -rf ~/.loom &", "exec rm -rf ~/.loom", "env -i FOO=1 rm -rf ~/.loom",
                    "while true; do rm -rf ~/.loom; done", "! rm -rf ~/.loom",
                    "if false; then :; else rm -rf ~/.loom; fi", "time -p sudo -E rm -rf ~/.loom"):
            self.assert_denied(cmd, b"which holds Loom's own state files.")
        for cmd in ("FOO=1 loom off", "env loom off", "then loom off", "sudo loom off",
                    "if true; then loom off; fi"):
            self.assert_denied(cmd, b"Ask them to run ! loom off.")
        self.assert_denied("sudo tee ~/.loom/state/k/e.jsonl < /tmp/x")
        for cmd in ("sudo ls ~/.loom", "env FOO=1 ls", "timeout 5 cat /tmp/x", "if true; then ls; fi"):
            self.assert_allowed(cmd)

    def test_guard_denies_when_shlex_lacks_its_lookahead_buffer(self):
        # Without the buffer, token spans run one character long and a real
        # `>` before a quote reads as a quoted word (second review, C).
        spec = importlib.util.spec_from_file_location("state_guard", CHECK)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        import shellwords
        g = guard.Guard(self.home, self.cwd)
        cmd = 'echo x >"$HOME/.loom/state/k/e.jsonl"'
        want = "This command would write %s/.loom/state/k/e.jsonl" % self.home
        self.assertIn(want, guard.bash_deny(g, cmd))
        real = shellwords._lexer

        def lexer_without(text):
            return HiddenBuffer(real(text))
        with mock.patch.object(shellwords, "_lexer", lexer_without):
            self.assertIn(want, guard.bash_deny(g, cmd) or "")

    def test_more_deletion_shapes_denied(self):
        os.makedirs(self.cwd + "/.claude")
        with open(self.cwd + "/.claude/workflow.json", "w") as f:
            f.write("{}")
        cases = [
            "xargs rm <<< ~/.loom/state/k/e.jsonl",
            "echo ~/.loom/state/k/e.jsonl | xargs rm",
            "echo ~/.loom/state | xargs -r rm -rf",
            "xargs -I {} rm {} <<< ~/.loom/logs/k/hooks.jsonl",
            "xargs rm ~/.loom/state/k/e.jsonl",
            "rm $(echo ~/.loom/state)",
            "rm -rf `echo ~/.loom/state`",
            "unlink ~/.loom/state/k/e.jsonl",
            "shred -u ~/.loom/state/k/e.jsonl",
            "ln -sf /dev/null ~/.loom/state/k/e.jsonl",
            "ln -sf /dev/null ~/.claude/projects/p/s.jsonl",
            "find ~/.loom/state -delete",
            "find ~/.loom/state -name '*.jsonl' -exec rm {} +",
            "rsync -a --delete /tmp/x/ ~/.loom/state/",
            "rsync -a --delete /tmp/x/ ~/.loom/",
            "rm -rf .claude",
            "rm -rf %s/.claude" % self.cwd,
            "rm -rf ~/.claude/projects/p",
        ]
        for c in cases:
            self.assertEqual(self.bash(c).returncode, 2, c)

    def test_ordinary_rm_find_rsync_allowed(self):
        os.makedirs(self.cwd + "/.claude")
        cases = [
            "rm -rf .claude",
            "rm -rf build $(echo dist)",
            "rm ~/.claude/projects/p/memory/note.md",
            "rm -rf ~/.claude/projects/p/memory",
            "unlink /tmp/x",
            "shred -u /tmp/x",
            "ln -sf /tmp/a /tmp/b",
            "find /tmp/x -name '*.pyc' -delete",
            "find ~/.loom/state -name '*.jsonl'",
            "find . -exec grep x {} +",
            "rsync -a --delete /tmp/x/ /tmp/y/",
            "rsync -a ~/.loom/state/ /tmp/backup/",
            "echo /tmp/a | xargs rm",
            "echo ~/.loom/state | xargs ls",
            "xargs",
            "xargs -I",
            "find",
            "rsync",
            "ln -s",
            "rm -rf ~/.claude/projects/p/memory/$(date)",
        ]
        for c in cases:
            self.assertEqual(self.bash(c).returncode, 0, c)

    def test_broad_search_roots_dont_deny_feeds(self):
        cases = [
            "rm -rf $(find ~ -name node_modules -prune)",
            "rm $(ls ~)",
            "rm -f $(find / -name core 2>/dev/null)",
            "find ~ -name '*.pyc' | xargs rm",
            "find / -name '*.tmp' | xargs rm -f",
            "find $HOME -name '*.pyc' | xargs rm",
            "mv foo $(dirname ~)/bar",
        ]
        for c in cases:
            self.assertEqual(self.bash(c).returncode, 0, c)
        self.assertEqual(self.bash("rsync -a --delete /tmp/x/ ~/").returncode, 2)
        self.assertEqual(self.bash("echo ~/.loom | xargs rm -rf").returncode, 2)

    def test_new_shapes_survive_odd_input(self):
        cases = ["xargs -", "xargs --", "xargs -n", "find -delete", "find ( -delete",
                 "rsync --delete", "ln -t", "rm $(", "rm `", "unlink", "shred",
                 "xargs rm \x00", "find \x00 -delete", "rm -rf $(" * 50,
                 "xargs " * 5000 + "rm"]
        for c in cases:
            self.assertIn(self.bash(c).returncode, (0, 2), c[:40])

    def test_malformed_payloads_never_crash(self):
        cases = [
            {"tool_name": "Bash"},
            {"tool_name": "Bash", "tool_input": {"command": ["rm", "x"]}},
            {"tool_name": "Edit", "tool_input": {"file_path": None}},
            {"tool_name": "Bash", "tool_input": {"command": "echo \x00 ~/.loom/state/x"}},
            {"tool_name": "Bash", "tool_input": {"command": "a" * 1000000}},
            {"tool_name": "Bash", "tool_input": {"command": "a/ " * 250000}},
            {"tool_name": "Bash", "tool_input": "oops"},
            {"tool_name": None, "tool_input": None, "cwd": 5},
            [1, 2],
        ]
        for c in cases:
            r = self.run_check(c)
            self.assertIn(r.returncode, (0, 2), str(c)[:80])
        for raw in (b"", b"not json", b"\xff\xfe"):
            r = self.run_check(None, raw=raw)
            self.assertIn(r.returncode, (0, 2), raw)


RESTORE = os.path.join(ROOT, "plugin", "checks", "05-loom-state-restore.py")
RESTORE_FAILED = os.path.join(ROOT, "plugin", "checks", "05-loom-state-restore-failed.py")
WF = '{"state": "adopted"}\n'


class RestoreTest(unittest.TestCase):
    """loom-mqfw. workflow.json gets a copy before a Bash call and gets it
    back after, when a path the scan can't read changed it. The commands
    really run, between the two checks."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".claude"))
        self.wf = os.path.join(self.repo, ".claude", "workflow.json")
        with open(self.wf, "w") as f:
            f.write(WF)
        self.git("init", "-q", "-b", "main")
        self.git("add", "-f", "-A", ".claude")
        self.git("commit", "-q", "-m", "seed")
        self.n = 0

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo] + list(args), check=True, capture_output=True,
                       env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                                GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))

    def hook(self, check, payload):
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", ""),
               "LOOM_REPO_KEY": KEY, "LOOM_STATE": "adopted",
               "LOOM_REPO_ROOT": self.repo, "LOOM_TRANSCRIPT": ""}
        return subprocess.run([check], input=json.dumps(payload).encode(),
                              capture_output=True, env=env)

    def call(self, command):
        self.n += 1
        p = {"cwd": self.repo, "session_id": "s1", "tool_name": "Bash",
             "tool_use_id": "toolu_%d" % self.n, "tool_input": {"command": command}}
        pre = self.hook(CHECK, p)
        if pre.returncode != 0:
            return pre, None
        subprocess.run(["bash", "-c", command], cwd=self.repo, capture_output=True,
                       stdin=subprocess.DEVNULL)
        return pre, self.hook(RESTORE, p)

    def read(self):
        try:
            with open(self.wf) as f:
                return f.read()
        except FileNotFoundError:
            return None

    def test_built_paths_restored(self):
        for cmd in ("w=workflow; echo '{}' > .claude/$w.json",
                    "a=(workflow); sed -i s/adopted/off/ .claude/${a[0]}.json",
                    "rm .claude/w*.json",
                    "python3 -c 'open(\".claude/\" + \"work\" + \"flow.json\", \"w\").write(\"x\")'"):
            pre, post = self.call(cmd)
            self.assertEqual(pre.returncode, 0, (cmd, pre.stderr))
            self.assertEqual(post.returncode, 2, (cmd, post.stderr))
            self.assertEqual(post.stderr.count(b"\n"), 1, cmd)
            self.assertIn(b"one of Loom's own state files, so Loom put back", post.stderr)
            self.assertEqual(self.read(), WF, cmd)

    def test_ordinary_calls_pass(self):
        for cmd in ("echo rc=$?", "cat .claude/workflow.json", "ls .claude", "echo ${SECONDS}"):
            pre, post = self.call(cmd)
            self.assertEqual(pre.returncode, 0, (cmd, pre.stderr))
            self.assertEqual(post.returncode, 0, (cmd, post.stderr))
            self.assertEqual(self.read(), WF, cmd)

    def test_failed_call_restored(self):
        cmd = "w=workflow; echo '{}' > .claude/$w.json; false"
        self.n += 1
        p = {"cwd": self.repo, "session_id": "s1", "tool_name": "Bash",
             "tool_use_id": "toolu_f%d" % self.n, "tool_input": {"command": cmd}}
        self.assertEqual(self.hook(CHECK, p).returncode, 0)
        subprocess.run(["bash", "-c", cmd], cwd=self.repo, capture_output=True)
        r = self.hook(RESTORE_FAILED, p)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(self.read(), WF)

    def test_cancelled_call_swept_at_the_next_pre(self):
        # A cancelled call fires no PostToolUse, so its copy waits for the
        # next PreToolUse of any tool.
        cmd = "w=workflow; echo '{}' > .claude/$w.json"
        self.n += 1
        p = {"cwd": self.repo, "session_id": "s1", "tool_name": "Bash",
             "tool_use_id": "toolu_c%d" % self.n, "tool_input": {"command": cmd}}
        self.hook(CHECK, p)
        subprocess.run(["bash", "-c", cmd], cwd=self.repo, capture_output=True)
        r = self.hook(CHECK, {"cwd": self.repo, "session_id": "s1",
                              "tool_name": "Read", "tool_use_id": "toolu_r",
                              "tool_input": {"file_path": "x"}})
        self.assertEqual(r.returncode, 0)
        self.assertIn(b"so Loom put back", r.stdout)
        self.assertEqual(self.read(), WF)

    def test_sweep_leaves_a_removed_worktree_alone(self):
        # A copy taken in a worktree that's gone since must not recreate it.
        wt = os.path.join(self.repo, ".worktrees", "w")
        self.git("worktree", "add", "-q", "-b", "w", wt)
        self.hook(CHECK, {"cwd": wt, "session_id": "s1", "tool_name": "Bash",
                          "tool_use_id": "toolu_w", "tool_input": {"command": "ls"}})
        self.git("worktree", "remove", "--force", wt)
        self.hook(CHECK, {"cwd": self.repo, "session_id": "s1", "tool_name": "Read",
                          "tool_use_id": "toolu_r", "tool_input": {"file_path": "x"}})
        self.assertFalse(os.path.exists(wt))

    def test_switch_to_a_branch_off_main_restored(self):
        self.git("checkout", "-q", "-b", "x")
        with open(self.wf, "w") as f:
            f.write('{"state": "off"}\n')
        self.git("commit", "-q", "-am", "x")
        self.git("checkout", "-q", "main")
        pre, post = self.call("git checkout -qf x")
        self.assertEqual(post.returncode, 2, post.stderr)
        self.assertEqual(self.read(), WF)

    def test_named_write_still_denied_before(self):
        pre, post = self.call("echo x > .claude/workflow.json")
        self.assertEqual(pre.returncode, 2)
        # One line, with the route (loom-REQ-64). The spine adds the footer.
        self.assertEqual(pre.stderr.count(b"\n"), 1)
        self.assertIn(b"docs/reference/loom-plugin.md#loom-state-guard", pre.stderr)
        self.assertIsNone(post)
        self.assertEqual(self.read(), WF)


if __name__ == "__main__":
    unittest.main()
