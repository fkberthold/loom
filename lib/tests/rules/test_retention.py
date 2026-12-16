"""Event-log retention by active days (loom-myg3, Task 9).

Implements loom-REQ-69@1: while work is set aside, its recorded history stays.
"""
import datetime
import fcntl
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
PLUGIN = os.path.join(REPO, "plugin")
sys.path.insert(0, PLUGIN)

from rulesys import facts, retention, watch  # noqa: E402

CHECK = os.path.join(PLUGIN, "checks", "03-event-retention.py")


def day(n, start="2026-01-01"):
    d = datetime.date.fromisoformat(start) + datetime.timedelta(days=n)
    return d.isoformat()


def ev(date, sid="s-old", target=None, seq=0):
    return {"event": "PreToolUse", "time": date + "T10:00:00.000000Z",
            "session_id": sid, "tool": "Bash", "target": target, "seq": seq}


def days(dates):
    return [ev(d, seq=i) for i, d in enumerate(dates)]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.root, ".git"))
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.events = os.path.join(self.tmp.name, "events")
        patcher = mock.patch.dict(os.environ, {
            "LOOM_EVENT_LOG_DIR": self.events, "HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.base = facts.event_log_base(self.root)
        os.makedirs(os.path.dirname(self.base), exist_ok=True)

    def write(self, lines, suffix=".jsonl"):
        with open(self.base + suffix, "w") as f:
            for x in lines:
                f.write((x if isinstance(x, str) else json.dumps(x)) + "\n")

    def raw(self, suffix=".jsonl"):
        try:
            with open(self.base + suffix) as f:
                return f.read()
        except FileNotFoundError:
            return None

    def read_log(self, suffix=".jsonl"):
        out = []
        for raw in (self.raw(suffix) or "").splitlines():
            try:
                out.append(json.loads(raw))
            except ValueError:
                out.append(raw)
        return out

    def dates_left(self):
        return sorted({x["time"][:10] for x in self.read_log()
                       if isinstance(x, dict)})


class ActiveDaysTest(Base):
    def test_counts_active_days_not_calendar_days(self):
        lines = days(["2026-01-01"] * 3 + ["2026-07-01"])   # six idle months
        self.assertEqual(retention.active_days(lines),
                         ["2026-07-01", "2026-01-01"])

    def test_skips_lines_with_no_usable_time(self):
        lines = days(["2026-01-02"]) + [{"time": None}, {"x": 1}, "junk",
                                        {"time": "not-a-date"}]
        self.assertEqual(retention.active_days(lines), ["2026-01-02"])

    def test_keep_days_is_30(self):
        self.assertEqual(retention.KEEP_DAYS, 30)


class PruneTest(Base):
    def test_keeps_last_30_active_days_after_long_idle(self):
        # 31 active days in January, then nothing for six months.
        jan_days = [day(n) for n in range(31)]
        self.write(days(jan_days))
        r = retention.prune(self.base, open_ids=set())
        self.assertEqual(self.dates_left(), jan_days[1:])
        self.assertEqual((r.kept, r.dropped, r.skipped), (30, 1, False))

    def test_never_prunes_open_work(self):
        # A day 1 session claims loom-7, still open, then 40 newer active days.
        self.write([ev(day(0), "s-claim", "bd update loom-7 --claim")]
                   + [ev(day(n), "s-%d" % n) for n in range(1, 41)])
        retention.prune(self.base, open_ids={"loom-7"})
        self.assertTrue(any("loom-7" in (x.get("target") or "")
                            for x in self.read_log()))

    def test_keeps_whole_session_of_open_work(self):
        self.write([ev(day(0), "s-claim", "git status"),
                    ev(day(0), "s-claim", "bd update loom-7 --claim"),
                    ev(day(1), "s-claim", "pytest"),
                    ev(day(0), "s-other", "ls")]
                   + [ev(day(n), "s-%d" % n) for n in range(2, 42)])
        retention.prune(self.base, open_ids={"loom-7"})
        left = self.read_log()
        claim = [x["target"] for x in left if x["session_id"] == "s-claim"]
        self.assertEqual(claim, ["git status", "bd update loom-7 --claim",
                                 "pytest"])
        self.assertFalse([x for x in left if x["session_id"] == "s-other"])

    def test_closed_work_goes_after_30_active_days(self):
        self.write([ev(day(0), "s-claim", "bd close loom-7")]
                   + [ev(day(n), "s-%d" % n) for n in range(1, 41)])
        retention.prune(self.base, open_ids={"loom-8"})
        self.assertFalse([x for x in self.read_log()
                          if x["session_id"] == "s-claim"])
        self.assertEqual(self.dates_left(), [day(n) for n in range(11, 41)])

    def test_open_id_matches_as_a_whole_word(self):
        self.write([ev(day(0), "s-70", "bd update loom-70 --claim"),
                    ev(day(0), "s-x", "bd show xloom-7")]
                   + [ev(day(n), "s-%d" % n) for n in range(1, 41)])
        retention.prune(self.base, open_ids={"loom-7"})
        self.assertNotIn(day(0), self.dates_left())

    def test_unparsable_lines_stay(self):
        self.write(["{not json", ev(day(0))]
                   + [ev(day(n), "s-%d" % n) for n in range(1, 41)])
        retention.prune(self.base, open_ids=set())
        self.assertIn("{not json", self.read_log())
        self.assertNotIn(day(0), self.dates_left())

    def test_prunes_an_archive_in_place(self):
        self.write([ev(day(n), "s-%d" % n, seq=n) for n in range(0, 20)],
                   ".jsonl.1")
        self.write([ev(day(n), "s-%d" % n, seq=n) for n in range(20, 40)])
        retention.prune(self.base, open_ids=set())
        self.assertEqual([x["seq"] for x in self.read_log(".jsonl.1")],
                         list(range(10, 20)))
        self.assertEqual([x["seq"] for x in self.read_log()],
                         list(range(20, 40)))

    def test_an_emptied_archive_is_removed(self):
        self.write([ev(day(0), "s-0")], ".jsonl.1")
        self.write([ev(day(n), "s-%d" % n) for n in range(1, 41)])
        retention.prune(self.base, open_ids=set())
        self.assertIsNone(self.raw(".jsonl.1"))

    def test_keeps_open_work_held_in_dot_1(self):
        self.write([ev(day(0), "s-claim", "bd update loom-7 --claim")],
                   ".jsonl.1")
        self.write([ev(day(n), "s-%d" % n) for n in range(1, 41)])
        retention.prune(self.base, open_ids={"loom-7"})
        self.assertEqual(len(self.read_log(".jsonl.1")), 1)

    def test_skips_when_lock_held(self):
        self.write(days([day(n) for n in range(40)]))
        before = self.raw()
        fd = os.open(self.base + ".seq", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            r = retention.prune(self.base, open_ids=set(), lock_wait_s=0.1)
        finally:
            os.close(fd)
        self.assertTrue(r.skipped)
        self.assertEqual(self.raw(), before)
        self.assertEqual(sorted(os.listdir(self.events)),
                         sorted([os.path.basename(self.base) + ".jsonl",
                                 os.path.basename(self.base) + ".seq"]))

    def test_output_mode_0600(self):
        self.write(days([day(n) for n in range(40)]))
        os.chmod(self.base + ".jsonl", 0o644)
        retention.prune(self.base, open_ids=set())
        mode = stat.S_IMODE(os.stat(self.base + ".jsonl").st_mode)
        self.assertEqual(mode, 0o600)

    def test_nothing_to_do_leaves_the_file_alone(self):
        self.write(days([day(n) for n in range(5)]))
        ino = os.stat(self.base + ".jsonl").st_ino
        r = retention.prune(self.base, open_ids=set())
        self.assertEqual((r.kept, r.dropped), (5, 0))
        self.assertEqual(os.stat(self.base + ".jsonl").st_ino, ino)

    def test_missing_log_is_fine(self):
        r = retention.prune(self.base, open_ids=set())
        self.assertEqual((r.kept, r.dropped, r.skipped), (0, 0, False))

    def test_line_appended_while_reading_survives(self):
        # A hook appends between the unlocked read and the locked swap.
        self.write([ev(day(n), "s-%d" % n, seq=n) for n in range(40)])
        late = ev(day(40), "s-late", seq=99)
        real = retention._lock

        def lock_after_append(fd, wait):
            with open(self.base + ".jsonl", "a") as f:
                f.write(json.dumps(late) + "\n")
            return real(fd, wait)
        with mock.patch.object(retention, "_lock", lock_after_append):
            r = retention.prune(self.base, open_ids=set())
        self.assertFalse(r.skipped)
        self.assertEqual(self.read_log()[-1], late)

    def test_rotation_while_reading_skips(self):
        self.write([ev(day(n), "s-%d" % n, seq=n) for n in range(40)])
        before = self.raw()
        real = retention._lock

        def lock_after_rotate(fd, wait):
            os.replace(self.base + ".jsonl", self.base + ".jsonl.1")
            return real(fd, wait)
        with mock.patch.object(retention, "_lock", lock_after_rotate):
            r = retention.prune(self.base, open_ids=set())
        self.assertTrue(r.skipped)
        self.assertEqual(self.raw(".jsonl.1"), before)
        self.assertFalse([n for n in os.listdir(self.events) if ".tmp" in n])


    def archive(self, n, lines):
        self.write(lines, ".jsonl.%d" % n)

    def test_one_archive_per_run_oldest_first(self):
        # Three old archives. Each run indexes at most one, then prunes at
        # most one, so a run stays bounded however much piled up.
        for n in (1, 2, 3):
            self.archive(n, [ev(day(n), "s-a%d" % n)])
        self.write([ev(day(n), "s-%d" % n) for n in range(10, 50)])
        whys = [retention.prune(self.base, set()).why for _ in range(3)]
        self.assertEqual(whys, ["indexing", "indexing", ""])
        self.assertIsNone(self.raw(".jsonl.1"))
        self.assertIsNotNone(self.raw(".jsonl.2"))
        self.assertIsNotNone(self.raw(".jsonl.3"))
        retention.prune(self.base, set())
        self.assertIsNone(self.raw(".jsonl.2"))
        self.assertIsNotNone(self.raw(".jsonl.3"))
        retention.prune(self.base, set())
        self.assertIsNone(self.raw(".jsonl.3"))

    def test_session_split_across_archives_keeps_both_halves(self):
        # The session's early line is in .1 and its claim of open work in .2.
        self.archive(1, [ev(day(0), "s-claim", "git status")])
        self.archive(2, [ev(day(1), "s-claim", "bd update loom-7 --claim")])
        self.write([ev(day(n), "s-%d" % n) for n in range(10, 50)])
        for _ in range(4):
            retention.prune(self.base, {"loom-7"})
        self.assertEqual(len(self.read_log(".jsonl.1")), 1)
        self.assertEqual(len(self.read_log(".jsonl.2")), 1)

    def test_live_session_keeps_its_archived_lines(self):
        self.archive(1, [ev(day(0), "s-claim", "git status")])
        self.write([ev(day(1), "s-claim", "bd update loom-7.2 --claim")]
                   + [ev(day(n), "s-%d" % n) for n in range(10, 50)])
        for _ in range(2):
            retention.prune(self.base, {"loom-7"})
        self.assertEqual(len(self.read_log(".jsonl.1")), 1)

    def test_a_stale_index_is_rebuilt(self):
        self.archive(1, [ev(day(0), "s-0")])
        self.write([ev(day(n), "s-%d" % n) for n in range(10, 50)])
        with open(self.base + ".index.json", "w") as f:
            json.dump({"files": {os.path.basename(self.base) + ".jsonl.1": {
                "key": [0, 0, 0, 0], "days": [], "groups": {}}}}, f)
        retention.prune(self.base, set())
        self.assertIsNone(self.raw(".jsonl.1"))


    def test_old_temp_files_are_swept(self):
        old = self.base + ".jsonl.123.tmp"
        new = self.base + ".jsonl.456.tmp"
        other = os.path.join(self.events, "otherkey.jsonl.789.tmp")
        for p in (old, new, other):
            with open(p, "w") as f:
                f.write("x\n")
        two_days = time.time() - 2 * 86400
        os.utime(old, (two_days, two_days))
        os.utime(other, (two_days, two_days))
        retention.prune(self.base, set())
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))
        self.assertTrue(os.path.exists(other))


class WatchTest(Base):
    def wline(self, date, sid, bindings):
        return {"kind": "rule", "time": date + "T10:00:00.000000Z",
                "session_id": sid, "rule": "memory-close-save",
                "fired": False, "bindings": bindings}

    def test_watch_log_pruned_by_bindings(self):
        lines = ([self.wline(day(0), "s-open", [{"B": "loom-7"}]),
                  self.wline(day(0), "s-shut", [{"B": "loom-9"}])]
                 + [self.wline(day(n), "s-%d" % n, []) for n in range(1, 41)])
        with open(watch.path(self.base), "w") as f:
            for x in lines:
                f.write(json.dumps(x) + "\n")
        retention.prune(self.base, open_ids={"loom-7"})
        left = watch.read(self.base)
        sids = [x["session_id"] for x in left]
        self.assertIn("s-open", sids)
        self.assertNotIn("s-shut", sids)
        self.assertNotIn("s-1", sids)
        self.assertIn("s-40", sids)
        mode = stat.S_IMODE(os.stat(watch.path(self.base)).st_mode)
        self.assertEqual(mode, 0o600)

    def test_event_log_session_keeps_its_watch_lines(self):
        self.write([ev(day(0), "s-open", "bd update loom-7 --claim")]
                   + [ev(day(n), "s-%d" % n) for n in range(1, 41)])
        with open(watch.path(self.base), "w") as f:
            for x in ([self.wline(day(0), "s-open", [])]
                      + [self.wline(day(n), "s-%d" % n, [])
                         for n in range(1, 41)]):
                f.write(json.dumps(x) + "\n")
        retention.prune(self.base, open_ids={"loom-7"})
        self.assertIn("s-open", [x["session_id"] for x in watch.read(self.base)])


class CheckTest(Base):
    """The SessionStart check, run as a file with a fake bd on PATH."""

    def fake_bd(self, body):
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir, exist_ok=True)
        p = os.path.join(bindir, "bd")
        with open(p, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(p, 0o755)
        return bindir

    def run_check(self, bd_body, check=CHECK):
        env = {"HOME": self.home, "LOOM_EVENT_LOG_DIR": self.events,
               "LOOM_REPO_ROOT": self.root, "LOOM_REPO_KEY": "rk",
               "PATH": self.fake_bd(bd_body) + os.pathsep
               + os.environ.get("PATH", "")}
        payload = {"hook_event_name": "SessionStart", "session_id": "s-now",
                   "cwd": self.root, "source": "startup"}
        return subprocess.run([sys.executable, "-I", check],
                              input=json.dumps(payload).encode(),
                              capture_output=True, env=env, cwd=self.tmp.name,
                              timeout=30)

    def notes(self):
        p = os.path.join(self.home, ".loom", "logs", "rk", "hooks.jsonl")
        try:
            with open(p) as f:
                return [json.loads(x) for x in f]
        except FileNotFoundError:
            return []

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".beads"))

    def seed(self):
        self.write([ev(day(0), "s-claim", "bd update loom-7 --claim"),
                    ev(day(0), "s-shut", "bd close loom-9")]
                   + [ev(day(n), "s-%d" % n) for n in range(1, 41)])

    def test_check_skips_when_bd_fails(self):
        self.seed()
        before = self.read_log()
        r = self.run_check("exit 1")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        self.assertEqual(self.read_log(), before)
        self.assertTrue(any(n.get("check") == "event-retention"
                            and "bd" in n.get("note", "")
                            for n in self.notes()), self.notes())

    def test_check_skips_when_bd_output_isnt_a_list(self):
        self.seed()
        before = self.read_log()
        r = self.run_check("echo '{\"id\": \"loom-7\"}'")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        self.assertEqual(self.read_log(), before)

    def test_check_skips_when_bd_is_missing(self):
        self.seed()
        before = self.read_log()
        env_path = os.path.join(self.tmp.name, "empty")
        os.makedirs(env_path)
        env = {"HOME": self.home, "LOOM_EVENT_LOG_DIR": self.events,
               "LOOM_REPO_ROOT": self.root, "LOOM_REPO_KEY": "rk",
               "PATH": env_path}
        r = subprocess.run([sys.executable, "-I", CHECK], input=b"{}",
                           capture_output=True, env=env, cwd=self.tmp.name,
                           timeout=30)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        self.assertEqual(self.read_log(), before)

    def test_check_prunes_with_open_ids_from_bd(self):
        self.seed()
        args = os.path.join(self.tmp.name, "bd-args")
        r = self.run_check("echo \"$@\" > %s\n"
                           "echo '[{\"id\": \"loom-7\", \"status\": \"open\"}]'"
                           % args)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        sids = {x["session_id"] for x in self.read_log()}
        self.assertIn("s-claim", sids)
        self.assertNotIn("s-shut", sids)
        with open(args) as f:
            self.assertEqual(f.read().split(),
                             ["list", "--all", "--include-gates", "--json",
                              "--limit", "0"])

    def test_check_keeps_every_status_but_closed(self):
        # bd 1.3 has pinned and hooked, and a project can add its own.
        self.write([ev(day(0), "s-pin", "bd show loom-7"),
                    ev(day(0), "s-own", "bd show loom-8"),
                    ev(day(0), "s-shut", "bd show loom-9")]
                   + [ev(day(n), "s-%d" % n) for n in range(1, 41)])
        r = self.run_check(
            "echo '[{\"id\": \"loom-7\", \"status\": \"pinned\"},"
            " {\"id\": \"loom-8\", \"status\": \"in-review\"},"
            " {\"id\": \"loom-9\", \"status\": \"closed\"}]'")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        sids = {x["session_id"] for x in self.read_log()}
        self.assertIn("s-pin", sids)
        self.assertIn("s-own", sids)
        self.assertNotIn("s-shut", sids)

    def test_no_bd_workspace_prunes_by_active_days(self):
        shutil.rmtree(os.path.join(self.root, ".beads"))
        self.seed()
        r = self.run_check("exit 1")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        self.assertEqual(self.dates_left(), [day(n) for n in range(11, 41)])

    def test_broken_bd_rotates_past_the_cap_with_no_loss(self):
        # bd is set up but broken for good. Nothing is pruned, and the log
        # still rotates to numbered archives under its cap.
        logger = os.path.join(PLUGIN, "checks", "01-event-log.py")
        env = {"HOME": self.home, "LOOM_EVENT_LOG_DIR": self.events,
               "LOOM_EVENT_LOG_MAX_BYTES": "1000",
               "PATH": os.environ.get("PATH", "")}
        for i in range(30):
            p = {"hook_event_name": "PreToolUse", "session_id": "s-%d" % i,
                 "cwd": self.root, "tool_name": "Bash",
                 "tool_input": {"command": "echo " + "x" * 100}}
            subprocess.run([sys.executable, "-I", logger],
                           input=json.dumps(p).encode(), env=env, timeout=30)
            if i % 5 == 0:
                self.run_check("exit 1")
        files = facts.log_files(self.base)
        self.assertGreater(len(files), 3)
        seqs = []
        for p in files:
            self.assertLessEqual(os.path.getsize(p), 1000, p)
            with open(p) as f:
                seqs.extend(json.loads(x)["seq"] for x in f)
        self.assertEqual(seqs, list(range(1, 31)))

    def test_check_works_from_a_plugin_only_copy(self):
        # Claude Code installs only plugin/, with no repo around it.
        cache = os.path.join(self.tmp.name, "cache", "loom-plugin")
        shutil.copytree(PLUGIN, cache,
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.seed()
        r = self.run_check("echo '[{\"id\": \"loom-7\"}]'",
                           check=os.path.join(cache, "checks",
                                              "03-event-retention.py"))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        sids = {x["session_id"] for x in self.read_log()}
        self.assertIn("s-claim", sids)
        self.assertNotIn("s-shut", sids)

    def test_check_never_touches_oblige_counts(self):
        state = os.path.join(self.home, ".loom", "state", "rk")
        os.makedirs(state)
        p = os.path.join(state, "oblige.json")
        with open(p, "w") as f:
            json.dump({"s-old": {"handoff-before-compact": 1}}, f)
        self.seed()
        self.run_check("echo '[]'")
        with open(p) as f:
            self.assertEqual(json.load(f),
                             {"s-old": {"handoff-before-compact": 1}})


class GuestTest(Base):
    """A personal-mode guest keeps its bd database under ~/.loom/guests."""

    fake_bd = CheckTest.fake_bd
    run_check = CheckTest.run_check
    seed = CheckTest.seed

    def setUp(self):
        super().setUp()
        sys.path.insert(0, os.path.join(PLUGIN, "spine"))
        import state
        self.guest_dir = os.path.join(
            self.home, ".loom", "guests",
            state.repo_key(os.path.realpath(self.root)), ".beads")

    def guest(self, mode):
        os.makedirs(os.path.join(self.root, ".claude"), exist_ok=True)
        with open(os.path.join(self.root, ".claude", "workflow.json"), "w") as f:
            json.dump({"guest": {"active": True, "bd_mode": mode}}, f)

    def test_personal_guest_bd_sees_its_database(self):
        self.guest("personal")
        os.makedirs(self.guest_dir)
        self.seed()
        seen = os.path.join(self.tmp.name, "beads-dir")
        r = self.run_check("echo \"$BEADS_DIR\" > %s\n"
                           "echo '[{\"id\": \"loom-7\", \"status\": \"open\"}]'"
                           % seen)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        with open(seen) as f:
            self.assertEqual(f.read().strip(), self.guest_dir)
        sids = {x["session_id"] for x in self.read_log()}
        self.assertIn("s-claim", sids)
        self.assertNotIn("s-shut", sids)

    def test_personal_guest_with_broken_bd_prunes_nothing(self):
        self.guest("personal")
        self.seed()
        before = self.read_log()
        r = self.run_check("exit 1")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        self.assertEqual(self.read_log(), before)

    def test_guest_with_an_unknown_mode_counts_as_bd(self):
        self.guest("")
        self.seed()
        before = self.read_log()
        self.run_check("exit 1")
        self.assertEqual(self.read_log(), before)

    def test_guest_with_bd_mode_none_prunes_by_days(self):
        self.guest("none")
        self.seed()
        self.run_check("exit 1")
        self.assertEqual(self.dates_left(), [day(n) for n in range(11, 41)])

    def test_inherited_beads_dir_counts_as_bd(self):
        self.seed()
        before = self.read_log()
        with mock.patch.dict(os.environ, {"BEADS_DIR": self.guest_dir}):
            env = dict(os.environ)
        bindir = self.fake_bd("exit 1")
        env.update({"LOOM_REPO_ROOT": self.root, "LOOM_REPO_KEY": "rk",
                    "PATH": bindir + os.pathsep + os.environ.get("PATH", "")})
        subprocess.run([sys.executable, "-I", CHECK], input=b"{}",
                       capture_output=True, env=env, cwd=self.tmp.name,
                       timeout=30)
        self.assertEqual(self.read_log(), before)


if __name__ == "__main__":
    unittest.main()
