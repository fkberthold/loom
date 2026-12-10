"""Unit tests for plugin/spine/rules.py (loom-4xuv)."""
import os
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "plugin", "spine"))

import rules  # noqa: E402

SECTIONS = os.path.join(REPO, "plugin", "rules", "sections")
PLUGIN = os.path.join(REPO, "plugin")


def _tmp_sections(files):
    root = tempfile.mkdtemp()
    sec = os.path.join(root, "rules", "sections")
    os.makedirs(sec)
    for name, body in files.items():
        with open(os.path.join(sec, name), "w") as f:
            f.write(body)
    return root, sec


class RulesTest(unittest.TestCase):
    def test_assemble_deterministic_and_headed(self):
        a = rules.assemble(SECTIONS)
        self.assertEqual(a, rules.assemble(SECTIONS))
        self.assertTrue(a.startswith("# Loom process rules\n\n> Loom writes this file."))
        self.assertIn("Tell the user to run `loom status`. On a machine without Loom, "
                      "point them at https://github.com/fkberthold/loom/blob/main/docs/"
                      "reference/loom-plugin.md#adopted-repos-travel.\n\n<!-- piece: planning -->", a)
        self.assertLess(a.index("piece: planning"), a.index("piece: beads"))
        self.assertTrue(a.endswith("\n") and not a.endswith("\n\n"))

    def test_assemble_separates_with_one_blank_line(self):
        _, sec = _tmp_sections({"10-a.md": "<!-- piece: a -->\nA\n\n\n", "20-b.md": "<!-- piece: b -->\nB"})
        a = rules.assemble(sec)
        self.assertIn("A\n\n<!-- piece: b -->\nB\n", a)
        self.assertTrue(a.endswith("B\n"))

    def test_shipped_sections_have_no_missing_names(self):
        self.assertEqual(rules.missing_names(rules.assemble(SECTIONS), PLUGIN), [])

    def test_shipped_sections_first_line_is_piece_marker(self):
        for n in sorted(os.listdir(SECTIONS)):
            with open(os.path.join(SECTIONS, n)) as f:
                self.assertRegex(f.readline(), r"^<!-- piece: [a-z-]+ -->$")

    def test_missing_names_catches_unreturned(self):
        text = "Run /explore then `scripts/loom-fanout-detect`.\n"
        self.assertEqual(rules.missing_names(text, PLUGIN),
                         ["explore", "loom-fanout-detect"])

    def test_superpowers_refs_allowed(self):
        text = "Use `superpowers:brainstorming` and `beadpowers:create-beads`.\n"
        self.assertEqual(rules.missing_names(text, PLUGIN), [])

    def test_builtins_allowed(self):
        self.assertEqual(rules.missing_names("Run /compact or /clear.\n", PLUGIN), [])

    def test_carried_names_pass(self):
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "commands"))
        os.makedirs(os.path.join(root, "skills", "foo"))
        os.makedirs(os.path.join(root, "bin"))
        open(os.path.join(root, "commands", "go.md"), "w").close()
        open(os.path.join(root, "bin", "tool"), "w").close()
        text = "/go and loom:foo and skills/foo and commands/go and bin/tool\n"
        self.assertEqual(rules.missing_names(text, root), [])

    def test_loom_prefixed_and_dirs(self):
        text = "loom:nope skills/gone commands/lost bin/absent\n"
        self.assertEqual(rules.missing_names(text, PLUGIN),
                         ["absent", "gone", "lost", "nope"])

    def test_paths_are_not_slash_commands(self):
        for t in (".claude/rules", "docs/superpowers/", "src/thing/operations.ext",
                  "~/.loom/guests", "see `.claude/rules/x.md` and /home/me/x"):
            self.assertEqual(rules.referenced_names(t), set(), t)

    def test_slash_command_forms(self):
        self.assertEqual(rules.referenced_names("/a, `/b` and\n/c"), {"a", "b", "c"})

    def test_plugin_root_without_value_is_usage(self):
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = rules.main(["rules.py", "assemble", "--plugin-root"])
        self.assertEqual(rc, 2)
        self.assertIn("usage", err.getvalue())


if __name__ == "__main__":
    unittest.main()
