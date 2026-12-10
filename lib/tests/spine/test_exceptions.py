import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "..", "..", "..", "plugin", "spine")
sys.path.insert(0, SPINE)

import exceptions as exc  # noqa: E402
import log  # noqa: E402

KEY = "k1"
TARGET = "echo loom-fixture-deny"


def human(text, ts):
    return {"type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
            "timestamp": ts, "message": {"role": "user", "content": text}}


class ExceptionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._home = os.environ.get("HOME")
        os.environ["HOME"] = self.tmp.name
        self.addCleanup(self._restore)
        self.tr = os.path.join(self.tmp.name, "t.jsonl")
        self.deny_ts = None

    def _restore(self):
        if self._home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._home

    def deny(self, target=TARGET, session="s1", check="c1"):
        log.append(KEY, {"kind": "check", "check": check, "outcome": "deny",
                         "session": session, "target": target[:200],
                         "target_sha": exc.target_sha(target)})
        self.deny_ts = list(log.read(KEY))[-1]["ts"]

    def transcript(self, *entries):
        with open(self.tr, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")

    def owner_after(self, text="loom allow c1"):
        self.transcript(human("hello", "2000-01-01T00:00:00.000Z"),
                        human(text, "2999-01-01T00:00:00.000Z"))

    def grant(self, target=TARGET, session="s1", check="c1"):
        return exc.grant(KEY, check, target, self.tr, session)

    def test_grant_once(self):
        self.deny()
        r = exc.add(KEY, "c1", TARGET, "s1")
        self.owner_after()
        got = self.grant()
        self.assertEqual(got["id"], r["id"])
        self.assertIsNone(self.grant())

    def test_no_grant_without_owner_words(self):
        self.deny()
        exc.add(KEY, "c1", TARGET, "s1")
        self.owner_after("please go ahead")
        self.assertIsNone(self.grant())

    def test_no_grant_when_owner_spoke_before_deny(self):
        exc.add(KEY, "c1", TARGET, "s1")
        self.transcript(human("hi", "2000-01-01T00:00:00.000Z"),
                        human("loom allow c1", "2000-01-02T00:00:00.000Z"))
        time.sleep(0.01)
        self.deny()
        self.assertIsNone(self.grant())

    def test_no_grant_for_another_sessions_deny(self):
        self.deny(session="s2")
        exc.add(KEY, "c1", TARGET, "s2")
        self.owner_after()
        self.assertIsNone(self.grant(session="s1"))
        self.assertIsNotNone(self.grant(session="s2"))

    def test_no_grant_without_previous_deny(self):
        exc.add(KEY, "c1", TARGET, "s1")
        self.owner_after()
        self.assertIsNone(self.grant())

    def test_exact_target_only(self):
        self.deny()
        exc.add(KEY, "c1", TARGET, "s1")
        self.owner_after()
        self.deny(target=TARGET + " --other")
        self.assertIsNone(self.grant(target=TARGET + " --other"))

    def test_long_target_compares_cut_prefix(self):
        long_t = "echo loom-fixture-deny " + "x" * 300
        self.deny(target=long_t)
        exc.add_from_last_deny(KEY, "c1")
        self.owner_after()
        self.assertIsNotNone(self.grant(target=long_t))

    def test_verify_format_error(self):
        self.deny()
        exc.add(KEY, "c1", TARGET, "s1")
        self.transcript({"type": "user", "message": {"content": "loom allow c1"}})
        self.assertIsNone(self.grant())
        errs = [r for r in log.read(KEY) if r.get("kind") == "error"]
        self.assertEqual(errs[0]["error"],
                         "verify-format: transcript has no origin/promptSource fields")

    def test_add_from_last_deny(self):
        self.deny(session="sA")
        r = exc.add_from_last_deny(KEY, "c1")
        self.assertEqual((r["target"], r["session"], r["check"]), (TARGET, "sA", "c1"))
        self.assertEqual(len(r["id"]), 12)

    def test_add_from_last_deny_raises_without_deny(self):
        with self.assertRaises(exc.NoDeny):
            exc.add_from_last_deny(KEY, "c1")

    def test_last_deny_takes_only_the_given_session(self):
        self.deny(target="echo mine", session="sA")
        self.deny(target="echo theirs", session="sB")
        r = exc.add_from_last_deny(KEY, "c1", session="sA")
        self.assertEqual((r["target"], r["session"]), ("echo mine", "sA"))

    def test_last_deny_raises_when_session_has_no_deny(self):
        self.deny(session="sB")
        with self.assertRaises(exc.NoDeny):
            exc.add_from_last_deny(KEY, "c1", session="sA")

    def _cli(self, *args, session="sA"):
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        old = os.environ.get("CLAUDE_CODE_SESSION_ID")
        os.environ["CLAUDE_CODE_SESSION_ID"] = session
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = exc.main(["exceptions.py", "add", "--repo-key", KEY,
                                 "--check", "edit-write-pwd-guard"] + list(args))
        finally:
            if old is None:
                os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            else:
                os.environ["CLAUDE_CODE_SESSION_ID"] = old
        return code, out.getvalue(), err.getvalue()

    def _requests(self):
        return [r for r in log.read(KEY, path=exc._path(KEY))
                if r.get("kind") == "request"]

    def test_cli_last_deny_ignores_other_session(self):
        self.deny(target="echo theirs", session="sB", check="edit-write-pwd-guard")
        code, out, err = self._cli("--last-deny", session="sA")
        self.assertEqual(code, 1)
        self.assertNotIn("Recorded", out)
        self.assertEqual(self._requests(), [])

    def test_cli_relative_target_resolves_to_realpath(self):
        real = os.path.realpath(os.path.join(os.getcwd(), "rel-target.txt"))
        self.deny(target=real, session="sA", check="edit-write-pwd-guard")
        code, out, err = self._cli("--target", "rel-target.txt")
        self.assertEqual(code, 0)
        self.assertIn("Recorded", out)
        reqs = self._requests()
        self.assertEqual(reqs[0]["target_sha"], exc.target_sha(real))

    def test_cli_target_without_matching_deny_warns(self):
        self.deny(target="/some/other/file", session="sA", check="edit-write-pwd-guard")
        code, out, err = self._cli("--target", "rel-target.txt")
        self.assertNotEqual(code, 0)
        self.assertNotIn("Recorded", out)
        self.assertIn("No block", err)
        self.assertEqual(self._requests(), [])

    def test_cli_command_target_matches_as_typed(self):
        self.deny(target="git push", session="sA", check="edit-write-pwd-guard")
        code, out, err = self._cli("--target", "git push")
        self.assertEqual(code, 0)
        self.assertIn("Recorded", out)

    def test_concurrent_grant(self):
        self.deny()
        exc.add(KEY, "c1", TARGET, "s1")
        self.owner_after()
        go = os.path.join(self.tmp.name, "go")
        code = (
            "import sys,os,time\n"
            "sys.path.insert(0, %r)\n"
            "import exceptions as e\n"
            "while not os.path.exists(%r): time.sleep(0.001)\n"
            "r = e.grant(%r, 'c1', %r, %r, 's1')\n"
            "print('WIN' if r else 'NONE')\n" % (SPINE, go, KEY, TARGET, self.tr))
        procs = [subprocess.Popen([sys.executable, "-I", "-c", code],
                                  stdout=subprocess.PIPE, text=True,
                                  env=dict(os.environ)) for _ in range(2)]
        time.sleep(0.5)
        open(go, "w").close()
        outs = sorted(p.communicate()[0].strip() for p in procs)
        self.assertEqual(outs, ["NONE", "WIN"])

    def say(self, *phrases):
        """Write a transcript whose phrases are (text, ts) pairs."""
        self.transcript(human("hi", "2000-01-01T00:00:00.000Z"),
                        *[human(t, ts) for t, ts in phrases])

    def test_one_phrase_one_grant(self):
        self.deny()
        time.sleep(0.01)
        p1 = log.now()
        time.sleep(0.01)
        self.say(("loom allow c1", p1))
        exc.add(KEY, "c1", TARGET, "s1")
        self.assertIsNotNone(self.grant())
        time.sleep(0.01)
        exc.add(KEY, "c1", TARGET, "s1")
        self.assertIsNone(self.grant())
        time.sleep(0.01)
        p2 = log.now()
        self.say(("loom allow c1", p1), ("loom allow c1", p2))
        exc.add(KEY, "c1", TARGET, "s1")
        self.assertIsNotNone(self.grant())

    def test_two_targets_one_phrase(self):
        self.deny(target="echo a")
        self.deny(target="echo b")
        time.sleep(0.01)
        self.say(("loom allow c1", log.now()))
        exc.add(KEY, "c1", "echo a", "s1")
        exc.add(KEY, "c1", "echo b", "s1")
        self.assertIsNotNone(self.grant(target="echo a"))
        self.assertIsNone(self.grant(target="echo b"))

    def test_older_used_ts_does_not_move_after_back(self):
        self.deny()
        time.sleep(0.01)
        self.say(("loom allow c1", log.now()))
        old = exc.add(KEY, "c1", TARGET, "s1")
        self.assertIsNotNone(self.grant())
        with open(os.path.join(log.state_dir(KEY), "exceptions.jsonl"), "a") as f:
            f.write(json.dumps({"kind": "used", "id": old["id"], "check": "c1",
                                "session": "s1", "ts": "2000-01-01T00:00:00.000Z"}) + "\n")
        time.sleep(0.01)
        exc.add(KEY, "c1", TARGET, "s1")
        self.assertIsNone(self.grant())

    def test_target_flag_requests_also_consume_phrase(self):
        self.deny()
        time.sleep(0.01)
        self.say(("loom allow c1", log.now()))
        exc.add(KEY, "c1", TARGET)
        self.assertIsNotNone(self.grant())
        time.sleep(0.01)
        exc.add(KEY, "c1", TARGET)
        self.assertIsNone(self.grant())

    def test_cross_session_one_phrase_one_grant(self):
        self.deny(session="s1")
        self.deny(session="s2")
        time.sleep(0.01)
        self.say(("loom allow c1", log.now()))
        wins = 0
        for _ in range(5):
            exc.add_from_last_deny(KEY, "c1")
            if self.grant(session="s1"):
                wins += 1
            time.sleep(0.01)
        self.assertEqual(wins, 1)

    def test_unparseable_deny_ts_no_grant(self):
        exc.add(KEY, "c1", TARGET, "s1")
        self.say(("loom allow c1", "2001-01-01T00:00:00.000Z"))
        os.makedirs(os.path.dirname(log.log_path(KEY)), exist_ok=True)
        with open(log.log_path(KEY), "w") as f:
            f.write(json.dumps({"kind": "check", "check": "c1", "outcome": "deny",
                                "session": "s1", "target": TARGET,
                                "target_sha": exc.target_sha(TARGET),
                                "ts": "garbage"}) + "\n")
        self.assertIsNone(self.grant())

    def test_surrogate_targets_hash_apart(self):
        self.assertNotEqual(exc.target_sha("rm ?"), exc.target_sha("rm \ud800"))

    def test_padded_prefix_not_granted(self):
        pad = "echo " + "x" * 195
        self.deny(target=pad + " harmless")
        exc.add_from_last_deny(KEY, "c1")
        self.owner_after()
        self.deny(target=pad + " ; rm -rf ~")
        self.assertIsNone(self.grant(target=pad + " ; rm -rf ~"))

    def test_held_lock_gives_up(self):
        self.deny()
        exc.add(KEY, "c1", TARGET, "s1")
        self.owner_after()
        os.makedirs(log.state_dir(KEY), exist_ok=True)
        code = ("import fcntl,os,sys,time\n"
                "fd=os.open(%r, os.O_RDWR|os.O_CREAT)\n"
                "fcntl.flock(fd, fcntl.LOCK_EX)\n"
                "print('held', flush=True)\n"
                "time.sleep(10)\n" % os.path.join(log.state_dir(KEY), "exceptions.lock"))
        p = subprocess.Popen([sys.executable, "-I", "-c", code],
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        p.stdout.readline()
        t0 = time.monotonic()
        self.assertIsNone(self.grant())
        self.assertLess(time.monotonic() - t0, 3)
        errs = [r for r in log.read(KEY) if r.get("kind") == "error"]
        self.assertEqual(len(errs), 1)


if __name__ == "__main__":
    unittest.main()
