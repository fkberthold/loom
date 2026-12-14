"""The event-log spike check (loom-41om).

RED: INVARIANT: the event-log check never blocks, never prints, and adds
under 10 ms median per event."""
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
PLUGIN = os.path.join(REPO, "plugin")
CHECK = os.path.join(PLUGIN, "checks", "01-event-log.py")
DISPATCH = os.path.join(PLUGIN, "spine", "dispatch.py")
sys.path.insert(0, os.path.join(PLUGIN, "spine"))

import registry  # noqa: E402

ALL = ("PreToolUse", "PostToolUse", "PostToolUseFailure", "UserPromptSubmit",
       "SessionStart", "Stop", "SubagentStop")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".git"))
        os.makedirs(os.path.join(self.repo, ".claude"))
        with open(os.path.join(self.repo, ".claude", "workflow.json"), "w") as f:
            f.write('{"state":"adopted"}')
        self.logs = os.path.join(self.tmp, "events")
        self.env = dict(os.environ, HOME=os.path.join(self.tmp, "home"),
                        LOOM_EVENT_LOG_DIR=self.logs)
        self.env.pop("LOOM_EVENT_LOG", None)
        self.env.pop("LOOM_EVENT_LOG_MAX_BYTES", None)

    def payload(self, event, **kw):
        p = {"hook_event_name": event, "session_id": "s1", "cwd": self.repo,
             "tool_name": "Bash", "tool_use_id": "toolu_1",
             "tool_input": {"command": "echo " + "x" * 200}}
        p.update(kw)
        return p

    def run_check(self, stdin, env=None):
        if not isinstance(stdin, bytes):
            stdin = json.dumps(stdin).encode()
        return subprocess.run([CHECK], input=stdin, capture_output=True,
                              env=env or self.env, timeout=20)

    def lines(self, suffix=".jsonl"):
        out = []
        if not os.path.isdir(self.logs):
            return out
        for name in sorted(os.listdir(self.logs)):
            if name.endswith(suffix):
                with open(os.path.join(self.logs, name)) as f:
                    out.extend(json.loads(line) for line in f)
        return out


class HeaderTest(Base):
    def test_registered_for_every_event(self):
        c = registry.parse_header(CHECK)
        self.assertEqual(set(c.events), set(ALL))
        self.assertEqual(c.fail, "open")
        for ev in ALL:
            names = [x.name for x in registry.load(os.path.dirname(CHECK), ev)[0]]
            self.assertIn("event-log", names, ev)

    def test_sorts_first(self):
        names = sorted(n for n in os.listdir(os.path.dirname(CHECK))
                       if not n.startswith("."))
        self.assertEqual(names[0], "01-event-log.py")


class NeverBlocksTest(Base):
    def test_every_event_exits_zero_silently_and_logs(self):
        for ev in ALL:
            r = self.run_check(self.payload(ev, prompt="hi", source="startup"))
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""), ev)
        got = self.lines()
        self.assertEqual([g["event"] for g in got], list(ALL))

    def test_bad_input_exits_zero_silently(self):
        for stdin in (b"not json", b"[1,2]", b"", b"\xff\xfe"):
            r = self.run_check(stdin)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))

    def test_unwritable_dir_exits_zero_silently(self):
        blocker = os.path.join(self.tmp, "file")
        open(blocker, "w").close()
        env = dict(self.env, LOOM_EVENT_LOG_DIR=os.path.join(blocker, "sub"))
        r = self.run_check(self.payload("PreToolUse"), env)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))

    def test_outside_a_repo_writes_nothing(self):
        r = self.run_check(self.payload("PreToolUse", cwd=self.tmp))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.lines(), [])

    def test_dispatcher_logs_every_event_in_process(self):
        plug = os.path.join(self.tmp, "plugin")
        os.makedirs(os.path.join(plug, "checks"))
        shutil.copy2(CHECK, os.path.join(plug, "checks", "01-event-log.py"))
        env = dict(self.env, CLAUDE_PLUGIN_ROOT=plug)
        for ev in ALL:
            p = self.payload(ev)
            del p["hook_event_name"]  # the dispatcher fills it from argv
            r = subprocess.run(["python3", "-I", DISPATCH, ev],
                               input=json.dumps(p).encode(),
                               capture_output=True, env=env, timeout=20)
            self.assertEqual(r.returncode, 0, ev)
            self.assertEqual(r.stderr, b"", ev)
            if ev != "SessionStart":  # SessionStart prints the status line
                self.assertEqual(r.stdout, b"", ev)
        self.assertEqual([g["event"] for g in self.lines()], list(ALL))

    def test_listen_check_that_raises_is_contained(self):
        plug = os.path.join(self.tmp, "plugin")
        os.makedirs(os.path.join(plug, "checks"))
        path = os.path.join(plug, "checks", "01-boom.py")
        with open(path, "w") as f:
            f.write("# check: boom\n# event: PreToolUse\n# tools: .*\n"
                    "# fail: open\n# reason: r\n# added: 2026-12-13\n"
                    "# listen: yes\nimport sys\n"
                    "def handle(p):\n    print('leak')\n    raise RuntimeError('x')\n")
        os.chmod(path, 0o755)
        env = dict(self.env, CLAUDE_PLUGIN_ROOT=plug)
        r = subprocess.run(["python3", "-I", DISPATCH, "PreToolUse"],
                           input=json.dumps(self.payload("PreToolUse")).encode(),
                           capture_output=True, env=env, timeout=20)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))

    def test_listen_header_rules(self):
        d = os.path.join(self.tmp, "c")
        os.makedirs(d)
        head = ("# check: x\n# event: PreToolUse\n# tools: .*\n# fail: %s\n"
                "# reason: r\n# added: 2026-12-13\n# listen: %s\n")
        for name, fail, listen in (("01-x.py", "closed", "yes"),
                                   ("01-x.sh", "open", "yes"),
                                   ("01-x.py", "open", "no")):
            p = os.path.join(d, name)
            with open(p, "w") as f:
                f.write(head % (fail, listen))
            os.chmod(p, 0o755)
            with self.assertRaises(registry.HeaderError):
                registry.parse_header(p)
            os.remove(p)

    def test_dispatcher_never_lets_stop_block(self):
        # A deny on Stop would keep the turn going. The spine drops it.
        plug = os.path.join(self.tmp, "plugin")
        os.makedirs(os.path.join(plug, "checks"))
        path = os.path.join(plug, "checks", "10-deny.sh")
        with open(path, "w") as f:
            f.write("#!/usr/bin/env bash\n# check: deny\n# event: Stop SubagentStop\n"
                    "# fail: closed\n# reason: r\n# added: 2026-12-13\n"
                    "echo no >&2\nexit 2\n")
        os.chmod(path, 0o755)
        env = dict(self.env, CLAUDE_PLUGIN_ROOT=plug)
        for ev in ("Stop", "SubagentStop"):
            r = subprocess.run(["python3", "-I", DISPATCH, ev],
                               input=json.dumps(self.payload(ev)).encode(),
                               capture_output=True, env=env, timeout=20)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""), ev)


class LineTest(Base):
    def test_fields(self):
        self.run_check(self.payload("PreToolUse", agent_id="a1", agent_type="w"))
        self.run_check(self.payload("PostToolUse", tool_name="Edit",
                                    tool_input={"file_path": "/x/y.py"},
                                    tool_response={"success": False}))
        self.run_check(self.payload("PostToolUseFailure", is_interrupt=True))
        a, b, c = self.lines()
        for k in ("seq", "time", "session_id", "agent_id", "tool_use_id",
                  "event", "tool", "target", "cwd"):
            self.assertIn(k, a)
        self.assertEqual(a["target"], ("echo " + "x" * 200)[:80])
        self.assertEqual((a["agent_id"], a["agent_type"]), ("a1", "w"))
        self.assertEqual(b["target"], "/x/y.py")
        self.assertTrue(b["failed"])
        self.assertTrue(c["interrupt"])
        self.assertEqual([x["seq"] for x in (a, b, c)], [1, 2, 3])

    def test_worktrees_share_one_log(self):
        wt = os.path.join(self.tmp, "wt")
        gd = os.path.join(self.repo, ".git", "worktrees", "wt")
        os.makedirs(gd)
        os.makedirs(wt)
        with open(os.path.join(gd, "commondir"), "w") as f:
            f.write("../..\n")
        with open(os.path.join(wt, ".git"), "w") as f:
            f.write("gitdir: %s\n" % gd)
        self.run_check(self.payload("PreToolUse"))
        self.run_check(self.payload("PreToolUse", cwd=wt))
        self.assertEqual(len([n for n in os.listdir(self.logs)
                              if n.endswith(".jsonl")]), 1)
        self.assertEqual([x["seq"] for x in self.lines()], [1, 2])

    def test_off_switch(self):
        r = self.run_check(self.payload("PreToolUse"),
                           dict(self.env, LOOM_EVENT_LOG="0"))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        self.assertFalse(os.path.exists(self.logs))

    def test_rotation_keeps_seq(self):
        env = dict(self.env, LOOM_EVENT_LOG_MAX_BYTES="600")
        for _ in range(6):
            self.run_check(self.payload("PreToolUse"), env)
        cur = self.lines(".jsonl")
        old = self.lines(".jsonl.1")
        self.assertTrue(old)
        seqs = [x["seq"] for x in old + cur]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(seqs[-1], 6)
        name = [n for n in os.listdir(self.logs) if n.endswith(".jsonl")][0]
        self.assertLessEqual(os.path.getsize(os.path.join(self.logs, name)), 600)


class ConcurrencyTest(Base):
    def test_twenty_writers_strictly_increasing(self):
        procs = []
        for i in range(20):
            p = subprocess.Popen([CHECK], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 env=self.env)
            procs.append((i, p))
        for i, p in procs:
            out, err = p.communicate(json.dumps(self.payload(
                "PreToolUse", tool_use_id="t%d" % i)).encode(), timeout=30)
            self.assertEqual((p.returncode, out, err), (0, b"", b""))
        got = self.lines()
        self.assertEqual(len(got), 20)
        seqs = [x["seq"] for x in got]
        self.assertEqual(seqs, list(range(1, 21)))
        self.assertEqual(len({x["tool_use_id"] for x in got}), 20)


class LatencyTest(Base):
    def _median(self, plugin_root, payload, n=40):
        env = dict(self.env, CLAUDE_PLUGIN_ROOT=plugin_root)
        data = json.dumps(payload).encode()
        times = []
        for _ in range(n):
            t = time.perf_counter()
            r = subprocess.run(["python3", "-I", DISPATCH, "PreToolUse"],
                               input=data, capture_output=True, env=env)
            times.append((time.perf_counter() - t) * 1000)
            self.assertEqual(r.returncode, 0)
        return statistics.median(times)

    def test_added_median_under_10ms(self):
        empty = os.path.join(self.tmp, "empty")
        only = os.path.join(self.tmp, "only")
        os.makedirs(os.path.join(empty, "checks"))
        os.makedirs(os.path.join(only, "checks"))
        shutil.copy2(CHECK, os.path.join(only, "checks", "01-event-log.py"))
        p = self.payload("PreToolUse")
        # Interleave the two so machine load hits both alike.
        base, with_log = [], []
        for _ in range(3):
            base.append(self._median(empty, p, 15))
            with_log.append(self._median(only, p, 15))
        added = statistics.median(with_log) - statistics.median(base)
        sys.stderr.write("\nevent-log added median: %.1f ms (base %.1f ms)\n"
                         % (added, statistics.median(base)))
        self.assertLess(added, 10.0)
        # The runs with the check did log, so the cost measured is real.
        self.assertEqual(len(self.lines()), 45)


if __name__ == "__main__":
    unittest.main()
