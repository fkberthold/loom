"""Reach the MemPalace hub over HTTP and tell up from down."""
import http.client
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Optional

FAT_KB = 60000
HEALTH_TIMEOUT_S = 2.0  # recovery's poll budget reads this too
UNIT = os.path.join(".config", "systemd", "user", "mempalace-hub.service")


# One opener for every hub call. The default opener sends loopback traffic
# through http_proxy, which would make a healthy hub look down.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class HubError(Exception):
    pass


@dataclass
class Proxy:
    pid: int
    rss_kb: int
    cwd: str


@dataclass
class Status:
    state: str
    detail: str
    base_url: Optional[str] = None
    token: Optional[str] = None
    fat: list = field(default_factory=list)


def fat_proxies(proc: str = "/proc") -> list:
    out = []
    try:
        names = os.listdir(proc)
    except OSError:
        return out
    for name in names:
        if not name.isdigit():
            continue
        d = os.path.join(proc, name)
        try:
            with open(os.path.join(d, "comm"), "rb") as f:
                if f.read().strip() != b"mempalace-mcp":
                    continue
            rss = 0
            with open(os.path.join(d, "status")) as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss = int(line.split()[1])
                        break
            if rss <= FAT_KB:
                continue
            cwd = os.readlink(os.path.join(d, "cwd"))
        except (OSError, ValueError, IndexError):
            continue
        out.append(Proxy(int(name), rss, cwd))
    return out


def _find_serverinfo(home: str, palace: str):
    """Return (info, folder) for the serverinfo matching palace, or None."""
    base = os.path.join(home, ".mempalace", "server")
    try:
        keys = sorted(os.listdir(base))
    except OSError:
        return None
    for key in keys:
        d = os.path.join(base, key)
        try:
            with open(os.path.join(d, "serverinfo.json")) as f:
                info = json.load(f)
        except (OSError, ValueError):
            continue
        theirs = info.get("palace_path") if isinstance(info, dict) else None
        if (isinstance(theirs, str)
                and os.path.realpath(theirs) == os.path.realpath(palace)):
            return info, d
    return None


def status(home: Optional[str] = None, proc: str = "/proc") -> Status:
    home = home or os.path.expanduser("~")
    unit = os.path.exists(os.path.join(home, UNIT))
    palace = None
    try:
        with open(os.path.join(home, ".mempalace", "config.json")) as f:
            palace = json.load(f).get("palace_path")
    except (OSError, ValueError, AttributeError):
        pass
    found = _find_serverinfo(home, palace) if palace else None
    if not found:
        if unit:
            return Status("down", "no matching serverinfo.json")
        return Status("not_set_up", "no hub unit and no matching serverinfo.json")
    info, folder = found
    port = info.get("port")
    if not isinstance(port, int) or isinstance(port, bool):
        return Status("down", "serverinfo.json has no valid port")
    host = info.get("host", "127.0.0.1")
    if not isinstance(host, str) or host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    if ":" in host:
        host = f"[{host}]"
    base = f"{info.get('scheme', 'http')}://{host}:{port}"
    token = None
    try:
        with open(os.path.join(folder, "token")) as f:
            token = f.read().strip() or None
    except (OSError, ValueError):
        pass
    fat = fat_proxies(proc)
    try:
        with OPENER.open(base + "/healthz", timeout=HEALTH_TIMEOUT_S) as r:
            if r.status != 200:
                raise OSError(f"status {r.status}")
    except (OSError, ValueError, http.client.HTTPException) as e:
        return Status("down", f"health check failed ({type(e).__name__})",
                      base, token, fat)
    if fat:
        pids = ", ".join(str(p.pid) for p in fat)
        return Status("down", f"fat mempalace-mcp proxy running (pid {pids})",
                      base, token, fat)
    return Status("ok", "hub healthy", base, token, fat)


def call_tool(st: Status, name: str, arguments: dict, timeout: float = 3.0) -> dict:
    if not st.base_url:
        raise HubError("no hub address")
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": arguments}}).encode()
    headers = {"Content-Type": "application/json", "X-MemPalace-Exact": "1"}
    if st.token:
        headers["Authorization"] = f"Bearer {st.token}"
    req = urllib.request.Request(st.base_url + "/mcp", data=body,
                                 headers=headers, method="POST")
    try:
        with OPENER.open(req, timeout=timeout) as r:
            if r.status != 200:
                raise HubError(f"hub returned status {r.status}")
            payload = json.loads(r.read())
    except HubError:
        raise
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise HubError(f"hub call failed ({type(e).__name__})") from e
    try:
        if "error" in payload:
            raise HubError("hub returned a JSON-RPC error")
        return json.loads(payload["result"]["content"][0]["text"])
    except HubError:
        raise
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise HubError("hub reply had an unexpected shape") from e


def search(st: Status, query: str, limit: int = 10, wing: Optional[str] = None,
           timeout: float = 3.0, since: Optional[str] = None,
           before: Optional[str] = None) -> list:
    args = {"query": query[:250], "limit": limit}
    if wing:
        args["wing"] = wing
    if since:
        args["since"] = since
    if before:
        args["before"] = before
    res = call_tool(st, "mempalace_search", args, timeout=timeout)
    try:
        results = res["results"]
    except (KeyError, TypeError) as e:
        raise HubError("search reply had no results") from e
    if not isinstance(results, list):
        raise HubError("search results were not a list")
    return results
