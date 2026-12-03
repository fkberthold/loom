import json
import os
import sys
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "plugin"))

from memory import hub  # noqa: E402
import fakehub  # noqa: E402


class HubTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.fake = fakehub.FakeHub()
        self.empty_proc = os.path.join(self.home, "emptyproc")
        os.makedirs(self.empty_proc)

    def tearDown(self):
        try:
            self.fake.stop()
        except Exception:
            pass
        self._tmp.cleanup()

    def status(self):
        return hub.status(home=self.home, proc=self.empty_proc)

    def test_not_set_up_without_unit_or_serverinfo(self):
        self.assertEqual(self.status().state, "not_set_up")

    def test_ok_with_healthy_hub(self):
        fakehub.write_home(self.home, port=self.fake.port)
        st = self.status()
        self.assertEqual(st.state, "ok", st.detail)
        self.assertEqual(st.base_url, f"http://127.0.0.1:{self.fake.port}")

    def test_down_when_healthz_fails(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.stop()
        st = self.status()
        self.assertEqual(st.state, "down")
        self.assertIn("health", st.detail)

    def test_down_when_unit_exists_but_no_serverinfo(self):
        fakehub.write_home(self.home, unit=True)
        self.assertEqual(self.status().state, "down")

    def test_serverinfo_must_match_palace(self):
        fakehub.write_home(self.home, port=self.fake.port,
                           serverinfo_palace="/other/palace")
        self.assertEqual(self.status().state, "not_set_up")

    def test_wildcard_host_dials_loopback(self):
        fakehub.write_home(self.home, port=self.fake.port, host="0.0.0.0")
        st = self.status()
        self.assertEqual(st.base_url, f"http://127.0.0.1:{self.fake.port}")

    def test_ipv6_host_is_bracketed_in_the_base_url(self):
        fakehub.write_home(self.home, port=self.fake.port, host="::1")
        st = self.status()
        self.assertEqual(st.base_url, f"http://[::1]:{self.fake.port}")

    def test_down_when_healthz_answers_a_non_200_success(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.health_code = 202
        st = self.status()
        self.assertEqual(st.state, "down")
        self.assertIn("health check failed", st.detail)

    def test_status_takes_no_run_argument(self):
        with self.assertRaises(TypeError):
            hub.status(home=self.home, run=None, proc=self.empty_proc)

    def test_healthz_timeout_is_one_named_constant(self):
        self.assertEqual(hub.HEALTH_TIMEOUT_S, 2.0)

    def test_token_sent_when_present(self):
        fakehub.write_home(self.home, port=self.fake.port, token="s3cret")
        self.fake.set_results([])
        st = self.status()
        self.assertEqual(st.token, "s3cret")
        hub.search(st, "x")
        hdrs = [h for p, h, b in self.fake.requests if p == "/mcp"][-1]
        self.assertEqual(hdrs.get("Authorization"), "Bearer s3cret")
        self.assertEqual({k.lower(): v for k, v in hdrs.items()}.get("x-mempalace-exact"), "1")

    def test_no_authorization_without_token(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.set_results([])
        hub.search(self.status(), "x")
        hdrs = [h for p, h, b in self.fake.requests if p == "/mcp"][-1]
        self.assertNotIn("Authorization", hdrs)

    def test_search_returns_results_and_cuts_query(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.set_results([{"text": "a"}, {"text": "b"}])
        out = hub.search(self.status(), "q" * 400, limit=5)
        self.assertEqual(out, [{"text": "a"}, {"text": "b"}])
        body = [b for p, h, b in self.fake.requests if p == "/mcp"][-1]
        self.assertEqual(body["method"], "tools/call")
        self.assertEqual(body["params"]["name"], "mempalace_search")
        self.assertEqual(len(body["params"]["arguments"]["query"]), 250)
        self.assertEqual(body["params"]["arguments"]["limit"], 5)

    def test_search_raises_on_bad_shape(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.reply = {"jsonrpc": "2.0", "id": 1, "result": {"content": []}}
        with self.assertRaises(hub.HubError):
            hub.search(self.status(), "x")

    def test_search_raises_on_jsonrpc_error(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.reply = {"jsonrpc": "2.0", "id": 1, "error": {"code": -1}}
        with self.assertRaises(hub.HubError):
            hub.search(self.status(), "x")

    def test_search_times_out(self):
        fakehub.write_home(self.home, port=self.fake.port)
        st = self.status()
        self.fake.hang = True
        t = time.time()
        with self.assertRaises(hub.HubError):
            hub.search(st, "x")
        self.assertLess(time.time() - t, 5)

    def _write_info(self, **over):
        fakehub.write_home(self.home, port=self.fake.port)
        p = os.path.join(self.home, ".mempalace", "server", "k1", "serverinfo.json")
        with open(p) as f:
            info = json.load(f)
        info.update(over)
        for k in [k for k, v in over.items() if v is fakehub.DROP]:
            del info[k]
        with open(p, "w") as f:
            json.dump(info, f)

    def test_down_when_serverinfo_has_no_port(self):
        self._write_info(port=fakehub.DROP)
        self.assertEqual(self.status().state, "down")

    def test_down_when_port_is_not_an_int(self):
        for bad in ("abc", None):
            self._write_info(port=bad)
            st = self.status()
            self.assertEqual(st.state, "down", bad)
            self.assertIn("port", st.detail)

    def test_non_string_host_falls_back_to_loopback(self):
        self._write_info(host=5)
        st = self.status()
        self.assertEqual(st.state, "ok", st.detail)
        self.assertEqual(st.base_url, f"http://127.0.0.1:{self.fake.port}")

    def test_binary_token_file_does_not_raise(self):
        fakehub.write_home(self.home, port=self.fake.port)
        p = os.path.join(self.home, ".mempalace", "server", "k1", "token")
        with open(p, "wb") as f:
            f.write(b"\xff\xfe\x00\x80")
        st = self.status()
        self.assertEqual(st.state, "ok", st.detail)
        self.assertIsNone(st.token)

    def test_fat_proxy_found(self):
        proc = os.path.join(self.home, "proc")
        d = os.path.join(proc, "4242")
        os.makedirs(d)
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(b"/usr/bin/python\0mempalace-mcp\0--x\0")
        with open(os.path.join(d, "comm"), "w") as f:
            f.write("mempalace-mcp\n")
        with open(os.path.join(d, "status"), "w") as f:
            f.write("Name:\tpython\nVmRSS:\t  230000 kB\n")
        os.symlink("/some/where", os.path.join(d, "cwd"))
        # a small proxy and an unrelated process are ignored
        d2 = os.path.join(proc, "4243")
        os.makedirs(d2)
        with open(os.path.join(d2, "cmdline"), "wb") as f:
            f.write(b"mempalace-mcp\0")
        with open(os.path.join(d2, "comm"), "w") as f:
            f.write("mempalace-mcp\n")
        with open(os.path.join(d2, "status"), "w") as f:
            f.write("VmRSS:\t 1000 kB\n")
        # a big process with the name only in its arguments is ignored (M5)
        d3 = os.path.join(proc, "4244")
        os.makedirs(d3)
        with open(os.path.join(d3, "cmdline"), "wb") as f:
            f.write(b"vim\0notes-on-mempalace-mcp.md\0")
        with open(os.path.join(d3, "comm"), "w") as f:
            f.write("vim\n")
        with open(os.path.join(d3, "status"), "w") as f:
            f.write("VmRSS:\t 900000 kB\n")
        os.symlink("/else/where", os.path.join(d3, "cwd"))
        fakehub.write_home(self.home, port=self.fake.port)
        fat = hub.fat_proxies(proc)
        self.assertEqual(len(fat), 1)
        self.assertEqual((fat[0].pid, fat[0].rss_kb, fat[0].cwd),
                         (4242, 230000, "/some/where"))
        st = hub.status(home=self.home, proc=proc)
        self.assertEqual(st.state, "down")
        self.assertIn("4242", st.detail)

    def test_palace_path_trailing_slash_still_matches(self):
        fakehub.write_home(self.home, port=self.fake.port,
                           serverinfo_palace=fakehub.PALACE + "/")
        st = self.status()
        self.assertEqual(st.state, "ok", st.detail)

    def test_palace_path_symlink_still_matches(self):
        real = os.path.join(self.home, "realpalace")
        link = os.path.join(self.home, "linkpalace")
        os.makedirs(real)
        os.symlink(real, link)
        fakehub.write_home(self.home, port=self.fake.port, palace=link,
                           serverinfo_palace=real)
        st = self.status()
        self.assertEqual(st.state, "ok", st.detail)

    def test_http_proxy_env_is_ignored_for_loopback(self):
        fakehub.write_home(self.home, port=self.fake.port)
        self.fake.set_results([{"text": "a"}])
        dead = "http://127.0.0.1:9"
        env = {"http_proxy": dead, "HTTP_PROXY": dead,
               "https_proxy": dead, "HTTPS_PROXY": dead}
        # urlopen caches its default opener, so drop it to see the new env.
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(urllib.request, "_opener", None):
            st = self.status()
            self.assertEqual(st.state, "ok", st.detail)
            self.assertEqual(hub.search(st, "x"), [{"text": "a"}])


if __name__ == "__main__":
    unittest.main()
