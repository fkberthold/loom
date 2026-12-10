import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, HERE)

import fakehub  # noqa: E402

CHECKS = os.path.join(ROOT, "plugin", "checks")
CLAIM = os.path.join(CHECKS, "30-memory-claim.py")
BRAINSTORM = os.path.join(CHECKS, "31-memory-brainstorm.py")
CLOSE = os.path.join(CHECKS, "32-memory-close.py")
SKIPPED = ("Recall was skipped to stay inside the check's time limit. "
           "Run /recall <topic> to pull it in.")
BUG_LINE = ("Bead %s is a bug. Before you design the fix, dispatch the "
            "bug-family-researcher agent to find prior art for its family.")
T0 = "2026-12-03T06:00:00.000Z"
T1 = "2026-12-03T06:01:00.000Z"
T2 = "2026-12-03T06:05:00.000Z"


def deny_line(bead_id):
    return ("Save what bead %s taught before closing it: decisions and why, "
            "what went wrong and what fixed it, standing preferences, where "
            "things live. Use mempalace_add_drawer or mempalace_kg_add (load "
            "them with ToolSearch select:mcp__mempalace__mempalace_add_drawer,"
            "mcp__mempalace__mempalace_kg_add). If nothing is worth keeping, "
            "close it with --reason \"Memory: nothing to save, <why>\"."
            % bead_id)


def entry(i, text="some text"):
    return {"drawer_id": f"drawer_{i}", "text": text, "wing": "loom",
            "room": "decisions", "filed_at": "2026-12-03T06:54:08.466175+00:00"}


def asst(ts, blocks):
    return {"type": "assistant", "timestamp": ts, "isSidechain": False,
            "message": {"content": blocks}}


def bash(cmd):
    return {"type": "tool_use", "name": "Bash", "input": {"command": cmd}}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.join(self._tmp.name, "home")
        self.bin = os.path.join(self._tmp.name, "bin")
        self.repo = os.path.join(self._tmp.name, "repo")
        self.proc = os.path.join(self._tmp.name, "proc")
        for d in (self.home, self.bin, self.repo, self.proc):
            os.makedirs(d)
        for tool in ("cat", "sleep", "cp", "mkdir"):
            real = shutil.which(tool)
            if real:
                os.symlink(real, os.path.join(self.bin, tool))
        self.fake = fakehub.FakeHub()
        self.addCleanup(self._stop)
        self.systemctl_log = os.path.join(self._tmp.name, "systemctl.log")

    def _stop(self):
        try:
            self.fake.stop()
        except Exception:
            pass

    def script(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def fake_bd(self, data):
        p = os.path.join(self._tmp.name, "show.json")
        with open(p, "w") as f:
            json.dump(data, f)
        self.script("bd", f"echo \"$@\" >> '{self._tmp.name}/bd.log'\n"
                          f"cat '{p}'\n")

    def fake_systemctl(self, starts_hub=None):
        body = f"echo \"$@\" >> '{self.systemctl_log}'\n"
        if starts_hub is not None:
            stage = os.path.join(self._tmp.name, "stage")
            os.makedirs(stage)
            fakehub.write_home(stage, port=starts_hub)
            body += (f"mkdir -p '{self.home}/.mempalace'\n"
                     f"cp -r '{stage}/.mempalace/server' "
                     f"'{self.home}/.mempalace/'\n")
        self.script("systemctl", body)

    def add_fat(self, pid=4242, rss=230000, cwd="/some/where"):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "comm"), "w") as f:
            f.write("mempalace-mcp\n")
        with open(os.path.join(d, "status"), "w") as f:
            f.write(f"VmRSS:\t {rss} kB\n")
        os.symlink(cwd, os.path.join(d, "cwd"))

    def popen_check(self, path, payload, transcript=None, budget=None):
        # LOOM_MEMORY_PROC points the checks at a fake /proc, so a fat proxy
        # on the real machine can't turn these tests red.
        env = {"HOME": self.home, "PATH": self.bin, "LOOM_REPO_ROOT": self.repo,
               "LOOM_MEMORY_PROC": self.proc}
        if transcript:
            env["LOOM_TRANSCRIPT"] = transcript
        if budget is not None:
            env["LOOM_MEMORY_BUDGET_S"] = str(budget)
        p = subprocess.Popen([sys.executable, "-I", path],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, env=env)
        p.stdin.write(json.dumps(payload))
        p.stdin.close()
        return p

    def run_check(self, path, payload, transcript=None, budget=None):
        env = {"HOME": self.home, "PATH": self.bin, "LOOM_REPO_ROOT": self.repo,
               "LOOM_MEMORY_PROC": self.proc}
        if transcript:
            env["LOOM_TRANSCRIPT"] = transcript
        if budget is not None:
            env["LOOM_MEMORY_BUDGET_S"] = str(budget)
        return subprocess.run([sys.executable, "-I", path],
                              input=json.dumps(payload), capture_output=True,
                              text=True, env=env, timeout=30)

    def transcript(self, entries, name="sess.jsonl"):
        path = os.path.join(self._tmp.name, "tr", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
        return path

    def hub_up(self):
        fakehub.write_home(self.home, port=self.fake.port)

    def hub_down(self):
        fakehub.write_home(self.home, unit=True)
        self.fake_systemctl()


def cmd(c):
    return {"tool_name": "Bash", "tool_input": {"command": c}}


class ClaimTest(Base):
    def test_claim_adds_recall(self):
        self.hub_up()
        self.fake.set_results([entry(1, "alpha")])
        self.fake_bd([{"id": "loom-a", "title": "Fix the thing",
                       "description": "details"}])
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("Memory for bead loom-a,", r.stdout)
        self.assertIn("alpha", r.stdout)
        with open(os.path.join(self._tmp.name, "bd.log")) as f:
            self.assertIn("show loom-a --json", f.read())

    def test_claim_flags_first(self):
        self.hub_up()
        self.fake.set_results([entry(1, "alpha")])
        self.fake_bd({"id": "loom-a", "title": "t", "description": "d"})
        r = self.run_check(CLAIM, cmd("bd update --claim loom-a"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("Memory for bead loom-a,", r.stdout)

    def test_claim_bd_missing_uses_id(self):
        self.hub_up()
        self.fake.set_results([entry(1, "alpha")])
        r = self.run_check(CLAIM, cmd("cd x && bd update loom-b --claim"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("Memory for bead loom-b,", r.stdout)
        queries = [b["params"]["arguments"].get("query")
                   for _p, _h, b in self.fake.requests
                   if b and (b.get("params") or {}).get("name") == "mempalace_search"]
        self.assertEqual(queries, ["loom-b"])

    def test_claim_denied_when_down(self):
        self.hub_down()
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("MemPalace is down"))

    def test_claim_recovers_and_says_so(self):
        fakehub.write_home(self.home, unit=True)
        self.fake_systemctl(starts_hub=self.fake.port)
        self.fake.set_results([entry(1, "alpha")])
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("MemPalace was down (", r.stdout)
        self.assertIn("Loom restarted mempalace-hub.service and it's back.",
                      r.stdout)
        self.assertIn("Memory for bead loom-a,", r.stdout)

    def test_claim_hub_dies_before_search(self):
        self.hub_up()
        self.fake.reply = {"jsonrpc": "2.0", "id": 1, "error": {"code": -1}}
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("MemPalace is down (the search failed)"))

    def test_claim_hub_dies_before_search_and_hangs(self):
        self.hub_up()
        self.fake.hang = True
        t = time.time()
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("MemPalace is down (the search failed)"))
        self.assertLess(time.time() - t, 5.5)

    def test_claim_fat_proxy_in_fake_proc_blocks(self):
        self.hub_up()
        self.add_fat()
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("fat mempalace-mcp proxy", r.stderr)

    def test_claim_hub_back_before_restart_prints_no_restart_line(self):
        self.hub_up()
        self.fake.health_failures = 1
        self.fake.set_results([entry(1, "alpha")])
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("Loom restarted", r.stdout)
        self.assertNotIn("MemPalace was down", r.stdout)
        self.assertIn("Memory for bead loom-a,", r.stdout)
        self.assertFalse(os.path.exists(self.systemctl_log))

    def test_claim_search_error_after_restart_skips_recall(self):
        fakehub.write_home(self.home, unit=True)
        self.fake_systemctl(starts_hub=self.fake.port)
        self.fake.reply = {"jsonrpc": "2.0", "id": 1, "error": {"code": -1}}
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stderr, "")
        self.assertIn("Loom restarted mempalace-hub.service and it's back.",
                      r.stdout)
        self.assertTrue(r.stdout.rstrip().endswith(SKIPPED))

    def test_claim_silent_when_not_set_up(self):
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_claim_skipped_for_time(self):
        self.hub_up()
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"), budget=3.0)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), SKIPPED)

    def test_claim_bug_reminds_to_dispatch_researcher(self):
        self.hub_up()
        self.fake.set_results([entry(1, "alpha")])
        self.fake_bd([{"id": "loom-a", "title": "t", "description": "d",
                       "issue_type": "bug"}])
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("Memory for bead loom-a,", r.stdout)
        self.assertIn(BUG_LINE % "loom-a", r.stdout)

    def test_claim_non_bug_has_no_researcher_line(self):
        self.hub_up()
        self.fake.set_results([entry(1, "alpha")])
        self.fake_bd([{"id": "loom-a", "title": "t", "description": "d",
                       "issue_type": "task"}])
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("bug-family-researcher", r.stdout)

    def test_claim_bug_reminds_when_memory_not_set_up(self):
        self.fake_bd([{"id": "loom-a", "title": "t", "description": "d",
                       "issue_type": "bug"}])
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout.strip(), BUG_LINE % "loom-a")

    def test_claim_bug_no_line_when_memory_down(self):
        self.hub_down()
        self.fake_bd([{"id": "loom-a", "title": "t", "description": "d",
                       "issue_type": "bug"}])
        r = self.run_check(CLAIM, cmd("bd update loom-a --claim"))
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("bug-family-researcher", r.stdout)

    def test_claim_ignores_other_commands(self):
        self.hub_up()
        r = self.run_check(CLAIM, cmd("echo 'bd update loom-a --claim'"))
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(self.fake.requests, [])


class BrainstormTest(Base):
    def skill(self, name, args="a topic"):
        ti = {"skill": name}
        if args is not None:
            ti["args"] = args
        return {"tool_name": "Skill", "tool_input": ti}

    def test_brainstorm_only_for_brainstorming(self):
        self.hub_up()
        r = self.run_check(BRAINSTORM, self.skill("superpowers:writing-plans"))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(self.fake.requests, [])

    def test_brainstorm_adds_recall(self):
        self.hub_up()
        self.fake.set_results([entry(1, "alpha")])
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming",
                                                  "memory in loom"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("Memory for this brainstorm,", r.stdout)

    def owner_line(self, text, ts=T1):
        return {"type": "user", "timestamp": ts, "origin": {"kind": "human"},
                "promptSource": "typed", "message": {"content": text}}

    def queries(self):
        return [b["params"]["arguments"].get("query")
                for _p, _h, b in self.fake.requests
                if b and (b.get("params") or {}).get("name") == "mempalace_search"]

    def test_brainstorm_empty_args_without_transcript_skips_recall(self):
        self.hub_up()
        for args in ("", "   ", None):
            r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming", args))
            self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(self.queries(), [])

    def test_brainstorm_empty_args_uses_latest_owner_message(self):
        self.hub_up()
        self.fake.set_results([entry(1, "alpha")])
        t = self.transcript([self.owner_line("first idea", T0),
                             self.owner_line("memory in loom please", T1)])
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming", ""),
                           transcript=t)
        self.assertEqual(r.returncode, 0)
        self.assertIn("Memory for this brainstorm,", r.stdout)
        self.assertEqual(self.queries(), ["memory in loom please"])

    def test_brainstorm_empty_args_no_owner_row_skips_recall(self):
        self.hub_up()
        t = self.transcript([asst(T0, [{"type": "text", "text": "hi"}])])
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming", None),
                           transcript=t)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(self.queries(), [])

    def test_brainstorm_empty_args_denied_when_down(self):
        self.hub_down()
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming", None))
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("MemPalace is down"))

    def test_brainstorm_skipped_for_time(self):
        self.hub_up()
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming",
                                                  "memory in loom"), budget=3.0)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), SKIPPED)
        self.assertEqual(self.queries(), [])

    def test_brainstorm_empty_args_skipped_for_time_before_reading_transcript(self):
        self.hub_up()
        # The transcript holds no owner line, so reading it first would yield
        # no query and print nothing. The skip line proves the clock came first.
        t = self.transcript([asst(T0, [{"type": "text", "text": "hi"}])])
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming", ""),
                           transcript=t, budget=3.0)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), SKIPPED)
        self.assertEqual(self.queries(), [])

    def test_brainstorm_empty_args_drops_pasted_spans(self):
        self.hub_up()
        self.fake.set_results([entry(1, "alpha")])
        msg = ('fix the hub <pasted_content id="1">TRACEBACK noise</pasted_content '
               'id="1"> before friday')
        t = self.transcript([self.owner_line(msg)])
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming", ""),
                           transcript=t)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.queries(), ["fix the hub before friday"])

    def test_brainstorm_empty_args_all_pasted_skips_recall(self):
        self.hub_up()
        msg = '<pasted_content id="1">only a log</pasted_content id="1">'
        t = self.transcript([self.owner_line(msg)])
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming", ""),
                           transcript=t)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(self.queries(), [])

    def test_brainstorm_search_error_after_restart_skips_recall(self):
        fakehub.write_home(self.home, unit=True)
        self.fake_systemctl(starts_hub=self.fake.port)
        self.fake.reply = {"jsonrpc": "2.0", "id": 1, "error": {"code": -1}}
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming",
                                                  "memory in loom"))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stderr, "")
        self.assertTrue(r.stdout.rstrip().endswith(SKIPPED))

    def test_brainstorm_search_error_without_restart_denies(self):
        self.hub_up()
        self.fake.reply = {"jsonrpc": "2.0", "id": 1, "error": {"code": -1}}
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming",
                                                  "memory in loom"))
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("MemPalace is down (the search failed)"))

    def test_brainstorm_hub_back_before_restart_prints_no_restart_line(self):
        self.hub_up()
        self.fake.health_failures = 1
        self.fake.set_results([entry(1, "alpha")])
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming",
                                                  "memory in loom"))
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("Loom restarted", r.stdout)
        self.assertIn("Memory for this brainstorm,", r.stdout)

    def test_brainstorm_denied_when_down(self):
        self.hub_down()
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming"))
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("MemPalace is down"))

    def test_brainstorm_not_set_up_is_silent(self):
        r = self.run_check(BRAINSTORM, self.skill("superpowers:brainstorming"))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


class CloseTest(Base):
    def claimed(self, *ids, extra=()):
        es = [asst(T0, [{"type": "text", "text": "hi"}])]
        for i in ids:
            es.append(asst(T1, [bash(f"bd update {i} --claim")]))
        es.extend(extra)
        return es

    def save(self, ts=T2):
        return asst(ts, [{"type": "tool_use",
                          "name": "mcp__mempalace__mempalace_add_drawer",
                          "input": {}}])

    def decline(self):
        return asst(T2, [{"type": "text", "text":
                          "Memory: nothing to save, it was a typo fix."}])

    def test_close_passes_after_save(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a", extra=[self.save()]))
        r = self.run_check(CLOSE, cmd("bd close loom-a"), transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_close_passes_after_decline(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a", extra=[self.decline()]))
        r = self.run_check(CLOSE, cmd("bd close loom-a"), transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_close_denied_without_either(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(CLOSE, cmd("bd close loom-a"), transcript=t)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.strip(), deny_line("loom-a"))

    def test_close_denied_when_down(self):
        self.hub_down()
        t = self.transcript(self.claimed("loom-a", extra=[self.save()]))
        r = self.run_check(CLOSE, cmd("bd close loom-a"), transcript=t)
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("MemPalace is down"))

    def test_close_not_set_up_is_silent(self):
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(CLOSE, cmd("bd close loom-a"), transcript=t)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_close_multi_id_second_lacks_save(self):
        self.hub_up()
        # loom-a claimed, saved. loom-b claimed after the save, so it has none.
        es = [asst(T0, [bash("bd update loom-a --claim")]),
              self.save("2026-12-03T06:02:00.000Z"),
              asst("2026-12-03T06:03:00.000Z", [bash("bd update loom-b --claim")])]
        t = self.transcript(es)
        r = self.run_check(CLOSE, cmd("bd close loom-a loom-b"), transcript=t)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.strip(), deny_line("loom-b"))

    def test_close_reason_value_is_not_an_id(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a", extra=[self.save()]))
        r = self.run_check(
            CLOSE, cmd('bd close loom-a --reason "follow-up"'), transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        r = self.run_check(
            CLOSE, cmd("bd close loom-a -r follow-up"), transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_close_sees_a_decline_written_half_a_second_later(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))

        def late():
            time.sleep(0.5)
            with open(t, "a") as f:
                f.write(json.dumps(self.decline()) + "\n")
        th = threading.Thread(target=late)
        p = self.popen_check(CLOSE, cmd("bd close loom-a"), transcript=t)
        th.start()
        out, err = p.communicate(timeout=30)
        th.join()
        self.assertEqual((p.returncode, err), (0, ""))

    def test_close_sees_a_save_written_half_a_second_later(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))

        def late():
            time.sleep(0.5)
            with open(t, "a") as f:
                f.write(json.dumps(self.save()) + "\n")
        th = threading.Thread(target=late)
        p = self.popen_check(CLOSE, cmd("bd close loom-a"), transcript=t)
        th.start()
        out, err = p.communicate(timeout=30)
        th.join()
        self.assertEqual((p.returncode, err), (0, ""))

    def test_close_lets_go_quietly_when_the_budget_runs_out(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(CLOSE, cmd("bd close loom-a"), transcript=t,
                           budget=0.3)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_close_hub_back_before_restart_prints_no_restart_line(self):
        self.hub_up()
        self.fake.health_failures = 1
        t = self.transcript(self.claimed("loom-a", extra=[self.save()]))
        r = self.run_check(CLOSE, cmd("bd close loom-a"), transcript=t)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_close_without_transcript_passes(self):
        self.hub_up()
        r = self.run_check(CLOSE, cmd("bd close loom-a"))
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_close_ignores_other_commands(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(CLOSE, cmd("echo bd close loom-a"), transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_reason_decline_passes(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        for c in ('bd close loom-a --reason "Memory: nothing to save, typo fix"',
                  'bd close loom-a -r "Memory: nothing to save, x"',
                  'bd close loom-a --reason="Memory: nothing to save, x"',
                  'bd close loom-a --reason " Memory: nothing to save, x"'):
            r = self.run_check(CLOSE, cmd(c), transcript=t)
            self.assertEqual((r.returncode, r.stderr), (0, ""), c)

    def test_reason_decline_passes_every_id(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a", "loom-b"))
        r = self.run_check(
            CLOSE, cmd('bd close loom-a loom-b --reason "Memory: nothing to save, x"'),
            transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_other_reason_still_denies_with_new_sentence(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(
            CLOSE, cmd('bd close loom-a --reason "Merged, tests green"'),
            transcript=t)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.strip(), deny_line("loom-a"))
        self.assertTrue(r.stderr.strip().endswith(
            'close it with --reason "Memory: nothing to save, <why>".'))

    def test_echoed_close_with_decline_is_not_a_close(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(
            CLOSE, cmd('echo \'bd close loom-a --reason "Memory: nothing to save"\''),
            transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_bare_second_close_of_the_same_id_is_not_covered(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        c = ('bd close loom-a --reason "Memory: nothing to save, x" '
             '&& bd close loom-a')
        r = self.run_check(CLOSE, cmd(c), transcript=t)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.strip(), deny_line("loom-a"))

    def test_every_close_of_the_same_id_with_a_decline_passes(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        c = ('bd close loom-a --reason "Memory: nothing to save, x" '
             '&& bd close loom-a -r "Memory: nothing to save, y"')
        r = self.run_check(CLOSE, cmd(c), transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_echoed_decline_before_the_close_still_denies(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(
            CLOSE, cmd('echo "Memory: nothing to save" && bd close loom-a'),
            transcript=t)
        self.assertEqual(r.returncode, 2)

    def test_decline_in_notes_still_denies(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(
            CLOSE, cmd('bd close loom-a --notes "Memory: nothing to save, x"'),
            transcript=t)
        self.assertEqual(r.returncode, 2)

    def test_decline_mid_reason_still_denies(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(
            CLOSE, cmd('bd close loom-a --reason "Done. Memory: nothing to save, x"'),
            transcript=t)
        self.assertEqual(r.returncode, 2)

    def test_several_reasons_need_every_one_to_decline(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a", "loom-b"))
        c = ('bd close loom-a loom-b -r "done" '
             '-r "Memory: nothing to save, x"')
        r = self.run_check(CLOSE, cmd(c), transcript=t)
        self.assertEqual(r.returncode, 2)
        c = ('bd close loom-a loom-b -r "Memory: nothing to save, x" '
             '-r "Memory: nothing to save, y"')
        r = self.run_check(CLOSE, cmd(c), transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_decline_text_without_a_word_boundary_still_denies(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(
            CLOSE, cmd('bd close loom-a --reason "Memory: nothing to saved"'),
            transcript=t)
        self.assertEqual(r.returncode, 2)

    def test_reason_file_and_session_values_are_not_ids(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a", extra=[self.save()]))
        for c in ("bd close loom-a --reason-file loom-notes",
                  "bd close loom-a --session loom-other",
                  "bd close --session loom-other loom-a"):
            r = self.run_check(CLOSE, cmd(c), transcript=t)
            self.assertEqual((r.returncode, r.stderr), (0, ""), c)

    def test_failed_save_does_not_pass_the_close(self):
        self.hub_up()
        failed = [asst(T2, [{"type": "tool_use", "id": "t1",
                             "name": "mcp__mempalace__mempalace_add_drawer",
                             "input": {}}]),
                  {"type": "user", "timestamp": T2, "message": {"content": [
                      {"type": "tool_result", "tool_use_id": "t1",
                       "is_error": True, "content": "boom"}]}}]
        t = self.transcript(self.claimed("loom-a", extra=failed))
        r = self.run_check(CLOSE, cmd("bd close loom-a"), transcript=t)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.strip(), deny_line("loom-a"))

    def test_close_docstring_fits_79_columns(self):
        with open(CLOSE) as f:
            for n, line in enumerate(f, 1):
                self.assertLessEqual(len(line.rstrip("\n")), 79, f"line {n}")

    def test_reason_decline_does_not_wait_for_the_retry(self):
        self.hub_up()
        t = self.transcript(self.claimed("loom-a"))
        start = time.monotonic()
        r = self.run_check(
            CLOSE, cmd('bd close loom-a --reason "Memory: nothing to save, x"'),
            transcript=t)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertLess(time.monotonic() - start, 1.5)

    def test_reason_decline_still_blocked_when_down(self):
        self.hub_down()
        t = self.transcript(self.claimed("loom-a"))
        r = self.run_check(
            CLOSE, cmd('bd close loom-a --reason "Memory: nothing to save, x"'),
            transcript=t)
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("MemPalace is down"))


if __name__ == "__main__":
    unittest.main()
