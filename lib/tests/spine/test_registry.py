import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin", "spine"))

import registry  # noqa: E402

FIXTURES = os.path.join(REPO, "lib", "tests", "fixtures", "spine", "checks")


def write_check(directory, filename, text, executable=True):
    path = os.path.join(directory, filename)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755 if executable else 0o644)
    return path


VALID = """#!/usr/bin/env bash
# check: {name}
# event: PreToolUse
# tools: Bash
# fail: open
# reason: test
# added: 2026-11-28
exit 0
"""


class RegistryTest(unittest.TestCase):
    def test_parse_valid_header(self):
        c = registry.parse_header(os.path.join(FIXTURES, "10-fixture-deny.sh"))
        self.assertEqual(c.name, "fixture-deny")
        self.assertEqual(c.fail, "closed")
        self.assertEqual(c.match_kind, "command")
        self.assertEqual(c.event, "PreToolUse")

    def test_missing_field_raises(self):
        with tempfile.TemporaryDirectory() as d:
            text = VALID.format(name="x").replace("# reason: test\n", "")
            p = write_check(d, "10-x.sh", text)
            with self.assertRaises(registry.HeaderError) as cm:
                registry.parse_header(p)
            self.assertIn("reason", str(cm.exception))

    def test_name_must_match_filename(self):
        with tempfile.TemporaryDirectory() as d:
            p = write_check(d, "10-x.sh", VALID.format(name="other"))
            with self.assertRaises(registry.HeaderError) as cm:
                registry.parse_header(p)
            self.assertIn("check", cm.exception.message)

    def test_sessionstart_needs_priority(self):
        with tempfile.TemporaryDirectory() as d:
            text = VALID.format(name="x").replace("PreToolUse", "SessionStart")
            text = text.replace("# tools: Bash\n", "")
            p = write_check(d, "10-x.sh", text)
            with self.assertRaises(registry.HeaderError) as cm:
                registry.parse_header(p)
            self.assertIn("priority", cm.exception.message)
            p2 = write_check(d, "11-x.sh", text.replace("name", "n").replace(
                "# check: x", "# check: x\n# priority: 5"))
            # name mismatch (11-x gives name x) is fine, priority present
            self.assertEqual(registry.parse_header(p2).priority, 5)

    def test_not_executable_raises(self):
        with tempfile.TemporaryDirectory() as d:
            p = write_check(d, "10-x.sh", VALID.format(name="x"),
                            executable=False)
            with self.assertRaises(registry.HeaderError) as cm:
                registry.parse_header(p)
            self.assertIn("executable", cm.exception.message)

    def test_load_filters_event_and_sorts(self):
        checks, errors = registry.load(FIXTURES, "PreToolUse")
        self.assertEqual(errors, [])
        self.assertEqual(
            [c.name for c in checks],
            ["fixture-deny", "fixture-deny-two", "fixture-context",
             "fixture-context-two", "fixture-crash-closed",
             "fixture-crash-open", "fixture-hang"])
        starts, _ = registry.load(FIXTURES, "SessionStart")
        self.assertEqual([c.name for c in starts],
                         ["fixture-banner", "fixture-big"])

    def test_load_collects_errors(self):
        with tempfile.TemporaryDirectory() as d:
            write_check(d, "10-x.sh", VALID.format(name="x"))
            write_check(d, "11-y.sh", "#!/usr/bin/env bash\nexit 0\n")
            checks, errors = registry.load(d, "PreToolUse")
            self.assertEqual(len(checks), 1)
            self.assertEqual(len(errors), 1)

    def test_matches_command_and_tools(self):
        c = registry.parse_header(os.path.join(FIXTURES, "10-fixture-deny.sh"))
        root = "/r"
        self.assertTrue(registry.matches(c, {
            "tool_name": "Bash",
            "tool_input": {"command": "echo loom-fixture-deny x"}}, root))
        self.assertFalse(registry.matches(c, {
            "tool_name": "Bash", "tool_input": {"command": "ls"}}, root))
        self.assertFalse(registry.matches(c, {
            "tool_name": "Edit",
            "tool_input": {"command": "echo loom-fixture-deny x"}}, root))

    def test_matches_path_relative_to_root(self):
        c = registry.parse_header(os.path.join(FIXTURES, "20-fixture-context.sh"))
        root = "/r"
        self.assertTrue(registry.matches(c, {
            "tool_name": "Edit",
            "tool_input": {"file_path": "/r/notes/a.md"}}, root))
        self.assertFalse(registry.matches(c, {
            "tool_name": "Edit",
            "tool_input": {"file_path": "/r/src/a.md"}}, root))

    def test_matches_path_in_bash_token(self):
        with tempfile.TemporaryDirectory() as d:
            text = VALID.format(name="x").replace(
                "# fail: open", "# match: path .claude/requirements.yaml\n# fail: open")
            c = registry.parse_header(write_check(d, "10-x.sh", text))
            self.assertEqual(c.match_value, ".claude/requirements.yaml")
            self.assertTrue(registry.matches(c, {
                "tool_name": "Bash",
                "tool_input": {"command":
                               "sed -i s/a/b/ '.claude/requirements.yaml'"}},
                "/r"))

    def test_path_plus_command_match(self):
        # loom-6518.10. Bash goes by the regex, every other tool by the glob.
        with tempfile.TemporaryDirectory() as d:
            text = VALID.format(name="x").replace("# tools: Bash", "# tools: Bash|Edit").replace(
                "# fail: open", "# match: path *.claude/r.yaml command (?i)\\.claude|[*$]\n"
                "# fail: open")
            c = registry.parse_header(write_check(d, "10-x.sh", text))
            self.assertEqual((c.match_kind, c.match_value, c.match_command),
                             ("path", "*.claude/r.yaml", "(?i)\\.claude|[*$]"))

            def bash(cmd):
                return registry.matches(c, {"tool_name": "Bash",
                                            "tool_input": {"command": cmd}}, "/r")
            self.assertTrue(bash("cd .CLAUDE && ls"))
            self.assertTrue(bash("rm *"))
            self.assertTrue(bash("echo > $OUT"))
            self.assertFalse(bash("git status"))
            self.assertTrue(registry.matches(c, {"tool_name": "Edit", "tool_input": {
                "file_path": "/r/.claude/r.yaml"}}, "/r"))
            self.assertFalse(registry.matches(c, {"tool_name": "Edit", "tool_input": {
                "file_path": "/r/.claude/x.yaml"}}, "/r"))
            for bad in ("path *.y command (", "path command x"):
                t2 = VALID.format(name="x").replace("# fail: open",
                                                    "# match: %s\n# fail: open" % bad)
                with self.assertRaises(registry.HeaderError, msg=bad):
                    registry.parse_header(write_check(d, "10-x.sh", t2))

    def test_bash_tokens_split_on_shell_punctuation(self):
        with tempfile.TemporaryDirectory() as d:
            text = VALID.format(name="x").replace(
                "# fail: open", "# match: path *.claude/requirements.yaml\n# fail: open")
            c = registry.parse_header(write_check(d, "10-x.sh", text))
            for cmd in ("sed -i s/proposed/active/ .claude/requirements.yaml;",
                        'git commit -m "$(rm .claude/requirements.yaml)"',
                        "(echo x > .claude/requirements.yaml)",
                        "yq -i '.a=1' .claude/requirements.yaml&&true",
                        "cat .claude/requirements.yaml|head",
                        "wc<.claude/requirements.yaml",
                        "echo x>.claude/requirements.yaml",
                        "echo `cat .claude/requirements.yaml`"):
                self.assertTrue(registry.matches(c, {
                    "tool_name": "Bash", "tool_input": {"command": cmd}}, "/r"), cmd)
            self.assertFalse(registry.matches(c, {
                "tool_name": "Bash",
                "tool_input": {"command": "cat .claude/requirements.yml;"}}, "/r"))

    def test_bash_tokens_split_on_code_punctuation(self):
        # A path glued to quotes, commas or brackets inside code still routes (I3).
        with tempfile.TemporaryDirectory() as d:
            text = VALID.format(name="x").replace(
                "# fail: open", "# match: path *.claude/requirements.yaml\n# fail: open")
            c = registry.parse_header(write_check(d, "10-x.sh", text))
            for cmd in ("python3 -c 'open(\".claude/requirements.yaml\",\"w\").write(\"\")'",
                        "python3 -c 'import pathlib; pathlib.Path(\".claude/requirements.yaml\")"
                        ".write_text(\"\")'",
                        "node -e \"require('fs').writeFileSync('.claude/requirements.yaml','')\"",
                        "ruby -e 'File.write(%[.claude/requirements.yaml], \"\")'",
                        "perl -e '{open F, \">.claude/requirements.yaml\"}'"):
                self.assertTrue(registry.matches(c, {
                    "tool_name": "Bash", "tool_input": {"command": cmd}}, "/r"), cmd)

    def test_matches_normalizes_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.realpath(d)
            os.makedirs(os.path.join(root, ".claude"))
            os.makedirs(os.path.join(root, "notes"))
            os.makedirs(os.path.join(root, "src"))
            real = os.path.join(root, ".claude", "requirements.yaml")
            open(real, "w").close()
            link = os.path.join(root, "link.yaml")
            os.symlink(real, link)
            text = VALID.format(name="x").replace(
                "# fail: open",
                "# match: path .claude/requirements.yaml\n# fail: open")
            c = registry.parse_header(write_check(d, "10-x.sh", text))
            bash = lambda cmd: {"tool_name": "Bash",
                                "tool_input": {"command": cmd}}
            self.assertTrue(registry.matches(
                c, bash("sed -i s/a/b/ ./.claude/requirements.yaml"), root))
            self.assertTrue(registry.matches(c, {
                "tool_name": "Bash", "tool_input": {"file_path":
                    root + "/src/../.claude/requirements.yaml"}}, root))
            self.assertTrue(registry.matches(c, bash("cat link.yaml"), root))
            self.assertTrue(registry.matches(c, bash("cat " + link), root))
            md = registry.parse_header(
                os.path.join(FIXTURES, "20-fixture-context.sh"))
            self.assertFalse(registry.matches(md, {
                "tool_name": "Edit",
                "tool_input": {"file_path": root + "/notes/../src/a.md"}},
                root))
            self.assertTrue(registry.matches(md, {
                "tool_name": "Edit",
                "tool_input": {"file_path": root + "/src/../notes/a.md"}},
                root))

    def test_bad_match_kind_raises(self):
        with tempfile.TemporaryDirectory() as d:
            text = VALID.format(name="x").replace(
                "# fail: open", "# match: glob *.md\n# fail: open")
            with self.assertRaises(registry.HeaderError):
                registry.parse_header(write_check(d, "10-x.sh", text))

    def header_error(self, replace, with_text, key):
        with tempfile.TemporaryDirectory() as d:
            text = VALID.format(name="x").replace(replace, with_text)
            with self.assertRaises(registry.HeaderError) as cm:
                registry.parse_header(write_check(d, "10-x.sh", text))
            self.assertIn(key, str(cm.exception))

    def test_empty_match_rejected(self):
        self.header_error("# fail: open", "# match:\n# fail: open", "match")

    def test_duplicate_key_rejected(self):
        self.header_error("# fail: open", "# fail: open\n# fail: closed", "fail")

    def test_unknown_key_rejected(self):
        self.header_error("# fail: open", "# fail: open\n# colour: red", "colour")

    def test_bad_regex_rejected(self):
        self.header_error("# tools: Bash", "# tools: Ba(sh", "tools")
        self.header_error("# fail: open", "# match: command a(b\n# fail: open",
                          "match")

    def test_tools_must_match_whole_name(self):
        c = registry.parse_header(os.path.join(FIXTURES, "10-fixture-deny.sh"))
        self.assertIsNotNone(c.tools)
        self.assertFalse(c.tools.fullmatch("BashOutput"))
        self.assertFalse(registry.matches(c, {
            "tool_name": "BashOutput", "tool_input": {"command": "x"}}, "/"))

    def test_unreadable_check_is_header_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = write_check(d, "10-x.sh", VALID.format(name="x"))
            write_check(d, "11-y.sh", VALID.format(name="y"))
            os.chmod(p, 0o111)
            try:
                checks, errors = registry.load(d, "PreToolUse")
            finally:
                os.chmod(p, 0o755)
            self.assertEqual([c.name for c in checks], ["y"])
            self.assertEqual(len(errors), 1)
            self.assertIn("can't read", errors[0].message)

    def test_read_error_without_strerror(self):
        def boom(*a, **k):
            raise OSError("odd failure")
        registry.open = boom
        self.addCleanup(delattr, registry, "open")
        with self.assertRaises(registry.HeaderError) as cm:
            registry._read_header("/x/10-x.sh")
        self.assertEqual(cm.exception.message, "can't read: odd failure")

    def test_checks_dir_is_shared(self):
        import dispatch
        import exceptions
        self.assertEqual(dispatch.checks_dir(), registry.checks_dir())
        self.assertEqual(exceptions._checks_dir(), registry.checks_dir())

    def test_target_forms(self):
        self.assertEqual(registry.target({
            "tool_name": "Bash", "tool_input": {"command": "  ls -l \n"}}),
            "ls -l")
        self.assertEqual(registry.target({
            "tool_name": "Edit", "tool_input": {"file_path": "/tmp/../tmp/a"}}),
            os.path.realpath("/tmp/a"))
        self.assertEqual(registry.target({
            "tool_name": "NotebookEdit",
            "tool_input": {"notebook_path": "/tmp/n.ipynb"}}),
            os.path.realpath("/tmp/n.ipynb"))
        self.assertEqual(registry.target({
            "tool_name": "Grep", "tool_input": {"pattern": "x"}}), "Grep")


if __name__ == "__main__":
    unittest.main()
