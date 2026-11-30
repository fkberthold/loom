"""Unit tests for plugin/spine/shellwords.py (loom-luvy final review, I2)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "plugin", "spine"))

import shellwords as sw  # noqa: E402


class HiddenBuffer:
    """A working shlex lexer that hides its _pushback_chars, as a future
    Python that renames it would."""

    def __init__(self, lex):
        self._lex = lex

    def __getattr__(self, name):
        if name == "_pushback_chars":
            raise AttributeError(name)
        return getattr(self._lex, name)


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

    def test_chains_link_pipes_and_substitutions(self):
        def chains(text):
            return sw.chains(sw.marked_tokens(text))
        self.assertEqual(chains("cat f 2>&1 >/dev/null | grep '>' ; x"),
                         [[(["cat", "f"], False), (["grep", ">"], False)], [(["x"], False)]])
        self.assertEqual(chains("rm $(echo f) && ls"),
                         [[(["rm"], False), (["echo", "f"], False), ([], False)], [(["ls"], False)]])
        self.assertEqual(chains("a || b & c\nd"),
                         [[(["a"], False)], [(["b"], False)], [(["c"], False)], [(["d"], False)]])
        self.assertEqual(chains("(a; b) | c"),
                         [[([], False), (["a"], False), (["b"], False), ([], False), (["c"], False)]])
        self.assertEqual(chains("a `b; c` d; e"),
                         [[(["a"], False), (["b"], False), (["c"], False), (["d"], False)],
                          [(["e"], False)]])
        self.assertEqual(chains("cat f > x | head"), [[(["cat", "f", "x"], True), (["head"], False)]])
        self.assertEqual(chains("cat f >| x"), [[(["cat", "f", "x"], True)]])
        self.assertEqual(chains("a |& b"), [[(["a"], False), (["b"], False)]])

    def test_input_redirects_drop_out_of_commands(self):
        for cmd in ("cp a b </dev/null", "cp a b < /dev/null", "cp a b 0</dev/null",
                    "cp a b 2>/dev/null </dev/null"):
            words, _ = sw.commands(sw.marked_tokens(cmd))[0]
            self.assertEqual(words, ["cp", "a", "b"], cmd)
        self.assertEqual(sw.commands(sw.marked_tokens("cat <<EOF"))[0][0], ["cat"])
        self.assertEqual(sw.commands(sw.marked_tokens("rm $(x)"))[0][0], ["rm"])

    def test_marked_tokens_refuse_without_the_lookahead_buffer(self):
        real = sw._lexer

        def lexer_without(text):
            return HiddenBuffer(real(text))
        with mock.patch.object(sw, "_lexer", lexer_without):
            with self.assertRaises(ValueError):
                sw.marked_tokens("echo x >\"$HOME/f\"")


if __name__ == "__main__":
    unittest.main()
