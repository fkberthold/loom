import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "plugin"))

from memory import gate, hub  # noqa: E402
import fakehub  # noqa: E402

CHECKS = os.path.join(ROOT, "plugin", "checks")


class GateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = self._tmp.name
        self.proc = os.path.join(self.home, "emptyproc")
        os.makedirs(self.proc)
        self.fake = fakehub.FakeHub()
        self.addCleanup(self.fake.stop)
        env = {"HOME": self.home, "LOOM_MEMORY_PROC": self.proc}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.said = []

    def test_not_set_up_is_not_blocked(self):
        st, restarted, blocked = gate.open_hub(say=self.said.append)
        self.assertEqual((st.state, restarted, blocked), ("not_set_up", False, False))

    def test_ok_hub_says_nothing(self):
        fakehub.write_home(self.home, port=self.fake.port)
        st, restarted, blocked = gate.open_hub(say=self.said.append)
        self.assertEqual((st.state, restarted, blocked, self.said),
                         ("ok", False, False, []))

    def test_down_hub_that_stays_down_is_blocked(self):
        fakehub.write_home(self.home, unit=True)
        fake_down = hub.Status("down", "no matching serverinfo.json")
        with mock.patch("memory.recovery.recover", return_value=(fake_down, True)):
            st, restarted, blocked = gate.open_hub(say=self.said.append)
        self.assertEqual((st.state, restarted, blocked), ("down", True, True))
        self.assertEqual(self.said, [])

    def test_recovered_hub_says_so(self):
        fakehub.write_home(self.home, unit=True)
        ok = hub.Status("ok", "hub healthy")
        with mock.patch("memory.recovery.recover", return_value=(ok, True)):
            st, restarted, blocked = gate.open_hub(say=self.said.append)
        self.assertEqual((st.state, restarted, blocked), ("ok", True, False))
        self.assertEqual(self.said, [
            "MemPalace was down (no matching serverinfo.json). Loom restarted "
            "mempalace-hub.service and it's back."])

    def test_budget_reads_the_test_override(self):
        with mock.patch.dict(os.environ, {"LOOM_MEMORY_BUDGET_S": "3.5"}):
            self.assertEqual(gate.budget(), 3.5)
        with mock.patch.dict(os.environ, {"LOOM_MEMORY_BUDGET_S": "x"}):
            self.assertEqual(gate.budget(), gate.CHECK_BUDGET_S)


class NoCopiesTest(unittest.TestCase):
    def test_the_four_checks_share_one_recover_block(self):
        for name in ("25-memory-session.py", "30-memory-claim.py",
                     "31-memory-brainstorm.py", "32-memory-close.py"):
            with open(os.path.join(CHECKS, name)) as f:
                src = f.read()
            self.assertIn("gate.open_hub(", src, name)
            for copied in ("recovery.recover(", "hub.status(",
                           "def budget(", "def proc_dir(", "CHECK_BUDGET_S ="):
                self.assertNotIn(copied, src, f"{name} still has {copied}")


if __name__ == "__main__":
    unittest.main()
