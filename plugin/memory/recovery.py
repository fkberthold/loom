"""Restart a down MemPalace hub and give fix steps when that fails."""
import subprocess
import time
from typing import Optional, Tuple

from .hub import HEALTH_TIMEOUT_S, Status, status

RESTART = ["systemctl", "--user", "restart", "mempalace-hub.service"]
RESTART_TEXT = "systemctl --user restart mempalace-hub.service"
RUNBOOK = "memory-server/docs/upstream-hub.md"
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
    lines = [f"MemPalace is down: {st.detail}."]
    if not _fat_only(st):
        lines += [
            "1. systemctl --user status mempalace-hub.service",
            "2. journalctl --user -u mempalace-hub.service -n 100 --no-pager",
            f"3. {RESTART_TEXT}",
            f"4. The hub runbook is {RUNBOOK} in the loom repo. "
            "Section 2 lists the four config traps, and section 3 the full checks.",
        ]
    for p in st.fat:
        lines.append(
            f"A MemPalace proxy fell back to local mode (pid {p.pid}, "
            f"{round(p.rss_kb / 1024)} MB, session in {p.cwd}). "
            "Restart that Claude Code session.")
    return "\n".join(lines)


def down_line(st) -> str:
    if st.state != "down":
        return ""
    head = (f"MemPalace is down ({st.detail}), and that blocks tasks until "
            "it's fixed.")
    if _fat_only(st) and st.fat:
        return (f"{head} Restart the Claude Code session in {st.fat[0].cwd}. "
                "Rules: .claude/rules/loom-process.md, When memory is down.")
    return (f"{head} Try {RESTART_TEXT}, and if it stays down see "
            f"{RUNBOOK} in the loom repo.")
