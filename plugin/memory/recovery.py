"""Restart a down MemPalace hub and give fix steps when that fails."""
import subprocess
import time
from typing import Optional, Tuple

from . import rulebook
from .hub import HEALTH_TIMEOUT_S, Status, status

RESTART = ["systemctl", "--user", "restart", "mempalace-hub.service"]
FAT_PREFIX = "fat mempalace-mcp proxy"
POLL_S = 0.5
HEALTH_S = HEALTH_TIMEOUT_S
RESTART_TIMEOUT_S = 3.0  # killing systemctl doesn't cancel the systemd job


def _fat_only(st) -> bool:
    return st.state == "down" and st.detail.startswith(FAT_PREFIX)


def recover(home: Optional[str] = None, run=subprocess.run, sleep=time.sleep,
            wait_s: float = 6.0, proc: str = "/proc", clock=time.monotonic
            ) -> Tuple[Status, bool]:
    """Restart a down hub. wait_s is the total wall-time budget for the call."""
    start = clock()
    st = status(home=home, proc=proc)
    if st.state != "down" or _fat_only(st):
        return st, False
    try:
        run(RESTART, capture_output=True, text=True, timeout=RESTART_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        pass
    while clock() - start + POLL_S + HEALTH_S <= wait_s:
        sleep(POLL_S)
        st = status(home=home, proc=proc)
        if st.state == "ok" or _fat_only(st):
            break
    return st, True


def instructions(st) -> str:
    if st.state != "down":
        return ""
    if _fat_only(st):
        lines = [rulebook.text("memory-down-session", "head", detail=st.detail)]
    else:
        lines = [rulebook.text("memory-down-session", detail=st.detail)]
    for p in st.fat:
        lines.append(rulebook.text("memory-proxy-session", pid=p.pid,
                                   mb=round(p.rss_kb / 1024), cwd=p.cwd))
    return "\n".join(lines)


def down_line(st) -> str:
    if st.state != "down":
        return ""
    if _fat_only(st) and st.fat:
        return rulebook.text("memory-down-proxy", detail=st.detail,
                             cwd=st.fat[0].cwd)
    return rulebook.text("memory-down-block", detail=st.detail)
