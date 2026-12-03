"""What the four memory checks share: the time budget, the hub and recovery."""
import os
import time
from typing import Tuple

from . import hub, recovery

# The spine kills a check at 10 s, so a check stops itself at 9 s.
# LOOM_MEMORY_BUDGET_S overrides it. It exists only for tests.
CHECK_BUDGET_S = 9.0
RECALL_MIN_S = 3.25
SKIPPED = ("Recall was skipped to stay inside the check's time limit. "
           "Run /recall <topic> to pull it in.")
NOT_SET_UP = ("Memory isn't set up on this machine (no MemPalace hub), so "
              "tasks run without it. To set it up, follow "
              "memory-server/docs/upstream-hub.md section 1 in the loom repo.")


def budget() -> float:
    try:
        return float(os.environ["LOOM_MEMORY_BUDGET_S"])
    except (KeyError, ValueError):
        return CHECK_BUDGET_S


def proc_dir() -> str:
    # LOOM_MEMORY_PROC points status() and recover() at a fake /proc.
    # It exists only for tests, like LOOM_MEMORY_BUDGET_S.
    return os.environ.get("LOOM_MEMORY_PROC") or "/proc"


def time_left(end: float) -> float:
    return end - time.monotonic()


def open_hub(say=print) -> Tuple[hub.Status, bool, bool]:
    """Check the hub, and restart it when it's down.

    Returns (status, restarted, blocked). blocked is True when the hub was down
    and is still not ok after recovery. When Loom restarted a hub that came
    back, say() gets the one line that tells the owner so."""
    st = hub.status(proc=proc_dir())
    if st.state != "down":
        return st, False, False
    was = st.detail
    st, restarted = recovery.recover(proc=proc_dir())
    if st.state != "ok":
        return st, restarted, True
    if restarted:
        say(f"MemPalace was down ({was}). Loom restarted "
            "mempalace-hub.service and it's back.")
    return st, restarted, False
