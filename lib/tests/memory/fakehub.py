"""A fake MemPalace hub for tests: http.server on 127.0.0.1 in a thread."""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PALACE = "/fake/palace"
DROP = object()  # marker: delete this key from a serverinfo


class FakeHub:
    def __init__(self):
        self.reply = None  # dict returned as the JSON-RPC body
        self.tool_replies = {}  # tool name -> dict, wins over reply
        self.hang = False
        self.search_delay = 0  # seconds a search sleeps before it answers
        self.health_failures = 0  # next N /healthz calls answer 500
        self.health_code = 200  # the status /healthz answers when it's healthy
        self.requests = []  # (path, headers dict, body dict or None)
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                hub.requests.append((self.path, dict(self.headers), None))
                if self.path == "/healthz":
                    if hub.health_failures > 0:
                        hub.health_failures -= 1
                        self._send(500, {})
                    else:
                        self._send(hub.health_code, {"ok": True})
                else:
                    self._send(404, {})

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                hub.requests.append((self.path, dict(self.headers), body))
                if hub.hang:
                    time.sleep(4)
                    return
                if self.path == "/mcp":
                    name = ((body.get("params") or {}).get("name")
                            if isinstance(body, dict) else None)
                    if name == "mempalace_search":
                        time.sleep(hub.search_delay)
                    if name in hub.tool_replies:
                        self._send(200, tool_reply(hub.tool_replies[name]))
                    else:
                        self._send(200, hub.reply if hub.reply is not None else {})
                else:
                    self._send(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def set_results(self, results):
        self.reply = tool_reply({"results": results})

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def tool_reply(obj):
    return {"jsonrpc": "2.0", "id": 1,
            "result": {"content": [{"type": "text", "text": json.dumps(obj)}]}}


def write_home(home, port=None, host="127.0.0.1", palace=PALACE,
               serverinfo_palace=None, token=None, key="k1", unit=False):
    """Lay out config, serverinfo and token under a temp home."""
    cfg = os.path.join(home, ".mempalace")
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "config.json"), "w") as f:
        json.dump({"palace_path": palace}, f)
    if port is not None:
        d = os.path.join(cfg, "server", key)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "serverinfo.json"), "w") as f:
            json.dump({"pid": 1, "host": host, "port": port, "scheme": "http",
                       "read_only": False, "capabilities": [],
                       "palace_path": serverinfo_palace or palace}, f)
        if token is not None:
            with open(os.path.join(d, "token"), "w") as f:
                f.write(token + "\n")
    if unit:
        u = os.path.join(home, ".config", "systemd", "user")
        os.makedirs(u, exist_ok=True)
        with open(os.path.join(u, "mempalace-hub.service"), "w") as f:
            f.write("[Service]\n")
