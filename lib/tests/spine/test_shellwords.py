"""Unit tests for plugin/spine/shellwords.py (loom-luvy final review, I2)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "plugin", "spine"))

import shellwords as sw  # noqa: E402


class HeredocTest(unittest.TestCase):
    def test_body_and_line(self):
        rest, docs = sw.heredocs("cat > x.md <<'EOF'\nline 1\nit's here\nEOF\necho done")
        self.assertEqual(docs, [("line 1\nit's here", "cat > x.md <<'EOF'\n")])
        self.assertEqual(rest, "cat > x.md <<'EOF'\necho done")

    def test_marker_in_command_substitution_inside_double_quotes(self):
        cmd = "git commit -m \"$(cat <<'EOF'\nIt doesn't.\nEOF\n)\""
        rest, docs = sw.heredocs(cmd)
        self.assertEqual([b for b, _ in docs], ["It doesn't."])
        self.assertEqual(rest, "git commit -m \"$(cat <<'EOF'\n)\"")

    def test_marker_inside_quotes_or_comment_isnt_one(self):
        for cmd in ('echo "<<EOF"\nrm x\nEOF', "echo '<<EOF'\nrm x\nEOF",
                    "echo hi # <<EOF\nrm x\nEOF", "echo $((x<<y))\nrm x\ny"):
            rest, docs = sw.heredocs(cmd)
            self.assertEqual((rest, docs), (cmd, []), cmd)

    def test_dash_strips_tabs_and_unterminated_runs_to_end(self):
        rest, docs = sw.heredocs("cat <<-EOF\n\tbody\n\tEOF\nls")
        self.assertEqual(docs[0][0], "\tbody")
        self.assertEqual(rest, "cat <<-EOF\nls")
        rest, docs = sw.heredocs("cat <<EOF\nno end")
        self.assertEqual(docs[0][0], "no end")

    def test_two_markers_on_one_line(self):
        rest, docs = sw.heredocs("cat <<A <<'B'\na\nA\nb\nB\nls")
        self.assertEqual([b for b, _ in docs], ["a", "b"])
        self.assertEqual(rest, "cat <<A <<'B'\nls")

    def test_line_continuation_joins_the_line(self):
        rest, docs = sw.heredocs("cat <<'EOF' \\\n| bash\nrm x\nEOF")
        self.assertEqual(docs, [("rm x", "cat <<'EOF' \\\n| bash\n")])

    def test_here_string_and_odd_input(self):
        self.assertEqual(sw.heredocs("cat <<<EOF\nrm x"), ("cat <<<EOF\nrm x", []))
        for cmd in ("", "\\", "'", '"$(', "((((", "<<", "<<\n", "`", "#"):
            sw.heredocs(cmd)


class TokenTest(unittest.TestCase):
    def test_marked_tokens_tell_quoted_operators_apart(self):
        self.assertEqual(sw.marked_tokens('grep -c ">" f'),
                         [("grep", False), ("-c", False), (">", False), ("f", False)])
        self.assertEqual(sw.marked_tokens("a>b"), [("a", False), (">", True), ("b", False)])
        self.assertEqual(sw.marked_tokens("x \\; y"), [("x", False), (";", False), ("y", False)])
        self.assertEqual([t for t, _ in sw.marked_tokens("a 'b c'|d")], sw.tokens("a 'b c'|d"))
        with self.assertRaises(ValueError):
            sw.marked_tokens("echo 'open")

    def test_commands(self):
        def cmds(text):
            return sw.commands(sw.marked_tokens(text))
        self.assertEqual(cmds("cp a b 2>/dev/null"), [(["cp", "a", "b"], ["/dev/null"])])
        self.assertEqual(cmds("echo x >| f; ls"), [(["echo", "x"], ["f"]), (["ls"], [])])
        self.assertEqual(cmds("a &> f && b | c & d"),
                         [(["a"], ["f"]), (["b"], []), (["c"], []), (["d"], [])])
        self.assertEqual(cmds("tee >(rm f)"), [(["tee"], []), (["rm", "f"], []), ([], [])])
        self.assertEqual(cmds("x 2>&1"), [(["x"], ["1"])])

    def test_segments_unchanged_for_the_gate(self):
        toks = sw.tokens('cat f 2>&1 >/dev/null | grep ">" ; x')
        self.assertEqual(sw.segments(toks),
                         [(["cat", "f"], False), (["grep"], True), (["x"], False)])


if __name__ == "__main__":
    unittest.main()
