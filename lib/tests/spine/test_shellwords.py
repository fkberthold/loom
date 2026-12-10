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
        # bash drops a backslash-newline, so the rest reads as one line.
        rest, docs = sw.heredocs("cat <<'EOF' \\\n| bash\nrm x\nEOF")
        self.assertEqual(docs, [("rm x", "cat <<'EOF' | bash\n")])
        self.assertEqual(sw.heredocs("echo x; \\\nrm y")[0], "echo x; rm y")
        self.assertEqual(sw.heredocs("echo a\\\\\nrm y")[0], "echo a\\\\\nrm y")
        self.assertEqual(sw.heredocs("echo 'a\\\nb'")[0], "echo 'a\\\nb'")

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
                         [[(["rm"], False), (["echo", "f"], False)], [(["ls"], False)]])
        self.assertEqual(chains("a || b & c\nd"),
                         [[(["a"], False)], [(["b"], False)], [(["c"], False)], [(["d"], False)]])
        self.assertEqual(chains("(a; b) | c"),
                         [[([], False), (["a"], False), (["b"], False), (["c"], False)]])
        self.assertEqual(chains("a `b; c` d; e"),
                         [[(["a", "d"], False), (["b"], False), (["c"], False)], [(["e"], False)]])
        self.assertEqual(chains("cat f > x | head"), [[(["cat", "f", "x"], True), (["head"], False)]])
        self.assertEqual(chains("cat f >| x"), [[(["cat", "f", "x"], True)]])
        self.assertEqual(chains("a |& b"), [[(["a"], False), (["b"], False)]])
        self.assertEqual(chains("cat <(rm f)"), [[(["cat"], False), (["rm", "f"], False)]])

    def test_a_pipe_carries_on_past_a_newline(self):
        # Third review, item 1.
        def chains(text):
            return sw.chains(sw.marked_tokens(text))
        for cmd in ("cat f |\nsh", "cat f |&\nsh", "cat f |\n\nsh", "cat f | \n  sh",
                    "cat f \\\n| sh"):
            self.assertEqual(sw.chains(sw.marked_tokens(sw.heredocs(cmd)[0])),
                             [[(["cat", "f"], False), (["sh"], False)]], cmd)
        self.assertEqual(chains("cat f\nsh"), [[(["cat", "f"], False)], [(["sh"], False)]])
        self.assertEqual([c for c in chains("cat f || \nsh") if c != [([], False)]],
                         [[(["cat", "f"], False)], [(["sh"], False)]])

    def test_input_descriptor_copies_drop_out(self):
        # Third review, item 2. The `&` in `<&` doesn't split the command.
        def chains(text):
            return sw.chains(sw.marked_tokens(text))
        self.assertEqual(chains("echo x <&0 | sh"), [[(["echo", "x"], False), (["sh"], False)]])
        self.assertEqual(chains("ls f <&- | xargs rm"),
                         [[(["ls", "f"], False), (["xargs", "rm"], False)]])
        self.assertEqual(chains("echo x 0<&3 | sh"), [[(["echo", "x"], False), (["sh"], False)]])
        self.assertEqual(sw.commands(sw.marked_tokens("cp a <&0 b"))[0][0], ["cp", "a", "b"])

    def test_groups_split_alone_and_join_when_piped(self):
        # Third review, item 3.
        def chains(text):
            return sw.chains(sw.marked_tokens(text))
        self.assertEqual(chains("(cd /tmp && cat f)"), [[(["cd", "/tmp"], False)], [(["cat", "f"], False)]])
        self.assertEqual(chains("(cat f && cd /tmp) | sh"),
                         [[([], False), (["cat", "f"], False), (["cd", "/tmp"], False), (["sh"], False)]])
        self.assertEqual(chains("sh | (cd /tmp; cat f)"),
                         [[(["sh"], False), ([], False), (["cd", "/tmp"], False), (["cat", "f"], False)]])
        self.assertEqual(chains("{ cat f; } | sh"),
                         [[([], False), (["cat", "f"], False), ([], False), (["sh"], False)]])
        self.assertEqual(chains("if grep -q x f; then echo y; fi")[:2],
                         [[(["grep", "-q", "x", "f"], False)], [(["echo", "y"], False)]])
        self.assertEqual(chains("while read l; do echo $l; done | sh")[0][-1], (["sh"], False))
        self.assertEqual(len(chains("while read l; do echo $l; done | sh")), 1)
        self.assertEqual(chains("(cat f) > x"), [[(["x"], True), (["cat", "f"], False)]])

    def test_assignments_and_arithmetic(self):
        def chains(text):
            return sw.chains(sw.marked_tokens(text))
        # The NAME= stays, so a reader can tell the command sets a variable (loom-n56i).
        self.assertEqual(chains("n=$(grep -c x f)"),
                         [[(["n="], False), (["grep", "-c", "x", "f"], False)]])
        # A for, select or case block stays one chain, opener first.
        self.assertEqual(chains("for c in f; do rm $c; done"),
                         [[(["for"], False), (["c", "in", "f"], False), (["rm", "$c"], False),
                           ([], False)]])
        self.assertEqual(chains("case a in c) rm f;; esac"),
                         [[(["case"], False), (["a", "in", "c", "rm", "f"], False), ([], False)]])
        self.assertEqual(chains("echo a$(b)"), [[(["echo", "a"], False), (["b"], False)]])
        self.assertEqual(chains("cat f $((1+2))"), [[(["cat", "f"], False), ([], False)]])
        self.assertEqual(chains("cat f $(( $(rm g) + 1 ))"),
                         [[(["cat", "f"], False), ([], False), (["rm", "g"], False)]])

    def test_substitutions(self):
        self.assertEqual(sw.substitutions("count: $(grep -c x f) items"), ["grep -c x f"])
        self.assertEqual(sw.substitutions('a $(echo ")") b `x` $((1+$(y)))'), ['echo ")"', "x", "y"])
        self.assertEqual(sw.substitutions("$(a $(b) c)"), ["a $(b) c"])
        self.assertEqual(sw.substitutions("$(unclosed"), ["unclosed"])
        self.assertEqual(sw.substitutions("no subs \\$(x)"), [])

    def test_only_a_clean_double_paren_closes_arithmetic(self):
        # bash reads `$((cmd) ...)` as a command substitution that opens with
        # a subshell. The reader refuses to guess and raises (fourth review).
        def chains(text):
            return sw.chains(sw.marked_tokens(text))
        for cmd in ("echo $((ls f) | xargs rm)", "x=$((ls f) | xargs rm)",
                    "echo $((cat f)|sh)", "echo $((loom off) )", "echo $((1+2"):
            with self.assertRaises(ValueError, msg=cmd):
                chains(cmd)
        self.assertEqual(chains("cat f $((1+2))"), [[(["cat", "f"], False), ([], False)]])
        self.assertEqual(chains("echo $(( (1+2)*3 ))"), [[(["echo"], False), ([], False)]])
        self.assertEqual(chains("echo $(echo $((1+2)))"),
                         [[(["echo"], False), (["echo"], False), ([], False)]])
        for word in ("$((ls f) | xargs rm)", "$((loom off) )", "x $((loom off) ) y", "$((1+2"):
            with self.assertRaises(ValueError, msg=word):
                sw.substitutions(word)
        self.assertEqual(sw.substitutions("$(( (1+2)*3 ))"), [])
        self.assertEqual(sw.substitutions("n $((1+$(echo 2))) m"), ["echo 2"])

    def test_substitution_nesting_is_capped(self):
        deep = "$((" * 1200 + "1" + "))" * 1200
        with self.assertRaises(ValueError):
            sw.substitutions(deep)
        shallow = "$((" * 40 + "1" + "))" * 40
        self.assertEqual(sw.substitutions(shallow), [])

    def test_deep_nesting_raises(self):
        with self.assertRaises(ValueError):
            sw.chains(sw.marked_tokens("(" * 200 + "x" + ")" * 200))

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
