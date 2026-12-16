"""Probe facts: named live-state checks a condition can ask (loom-myg3).

A probe answers a question the event log can't, such as whether the MemPalace
hub is up. Each one runs at most once per hook call, in a daemon thread with
its own time limit. A probe that overruns, raises or isn't safe to run in
watch mode reads as unknown (None).

Probes only look. They never call recovery.recover(), gate.open_hub() or
anything else that changes state.

Standard library only.
"""
import collections
import json
import os
import sys
import threading

_PLUGIN = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..")
if _PLUGIN not in sys.path:
    sys.path.insert(0, _PLUGIN)

# FN is called as fn(ctx, cache, *args) and returns True, False or None.
# WORDS is the phrase cond.explain uses to say the probe passes.
Probe = collections.namedtuple("Probe", "fn arity limit_s watch_safe words")

HUB_LIMIT_S = 1.0
_HUB_KEY = "_hub_status"


def _hub_status(cache):
    """hub.status() read once per hook call and shared by every hub probe.

    The read runs in its own thread, so a second probe waits on the same
    read and never starts another. Every probe waits only until one shared
    deadline, so a hung read costs one HUB_LIMIT_S per hook call, not one
    per probe."""
    import time
    from memory import gate, hub
    slot = cache.get(_HUB_KEY)
    if slot is None:
        box = {}

        def read():
            box["st"] = hub.status(proc=gate.proc_dir())
        t = threading.Thread(target=read, daemon=True)
        slot = cache[_HUB_KEY] = (t, box, time.monotonic() + HUB_LIMIT_S)
        t.start()
    t, box, deadline = slot
    t.join(max(0.0, deadline - time.monotonic()))
    if "st" not in box:
        raise RuntimeError("hub status read failed")
    return box["st"]


def _state_is(state):
    def probe(ctx, cache):
        return _hub_status(cache).state == state
    return probe


def _proxy_fallback(ctx, cache):
    st = _hub_status(cache)
    return st.state == "down" and bool(st.fat)


def _proxy_fallback_only(ctx, cache):
    from memory import recovery
    return recovery._fat_only(_hub_status(cache))


# The checks whose time budget recall_budget_short reads.
RECALL_CHECKS = ("memory-session", "memory-claim", "memory-brainstorm")


def _recall_budget_short(ctx, cache):
    """True when the old memory check had too little time left to recall.

    The budget is the check's own, so it's timed from that check's start.
    The engine runs after the checks, so this reads at or after the moment
    the check decided. With no memory check started, it times from the
    engine's start."""
    from memory import gate
    starts = [s for n, s in (getattr(ctx, "check_starts", None) or {}).items()
              if n in RECALL_CHECKS]
    start = min(starts) if starts else ctx.start
    return gate.time_left(start + gate.budget()) < gate.RECALL_MIN_S


def _step_two(ctx, cache, *args):
    """These probes need work done (a restart, a recall, a bd call). Step 2
    wires that work through the record's perform action. Until then they
    read as unknown even outside watch mode."""
    return None


PROBES = {
    "hub_up": Probe(_state_is("ok"), 0, HUB_LIMIT_S, True, "the hub is up"),
    "hub_down": Probe(_state_is("down"), 0, HUB_LIMIT_S, True,
                      "the hub is down"),
    "hub_not_set_up": Probe(_state_is("not_set_up"), 0, HUB_LIMIT_S, True,
                            "memory isn't set up on this machine"),
    "proxy_fallback": Probe(_proxy_fallback, 0, HUB_LIMIT_S, True,
                            "a memory proxy fell back to local mode"),
    "proxy_fallback_only": Probe(
        _proxy_fallback_only, 0, HUB_LIMIT_S, True,
        "a fallen-back memory proxy is the only thing down"),
    "recall_budget_short": Probe(_recall_budget_short, 0, 1.0, True,
                                 "too little time is left to recall"),
    "hub_restarted": Probe(_step_two, 0, 6.0, False,
                           "Loom restarted the hub and it came back"),
    "recall_found": Probe(_step_two, 1, 4.0, False,
                          "recall finds memory for the task"),
    "bug_bead": Probe(_step_two, 1, 2.0, False, "the bead is a bug"),
}


def arities():
    """Probe name to arity, for the record check (F2)."""
    return {name: p.arity for name, p in PROBES.items()}


def words():
    """Probe name to the phrase that says it passes, for cond.explain (F2)."""
    return {name: p.words for name, p in PROBES.items()}


def _key(name, args):
    return ("probe", name, json.dumps(args, sort_keys=True, default=str))


def call(name, args, ctx, cache, watch):
    """Run probe NAME once per hook call. Returns True, False or None.

    None means unknown: the probe isn't known, isn't watch-safe in watch
    mode, overran its limit, raised or returned something not a bool."""
    p = PROBES.get(name)
    if p is None or (watch and not p.watch_safe):
        return None
    key = _key(name, args)
    if key in cache:
        return cache[key]
    box = {}

    def run():
        try:
            box["r"] = p.fn(ctx, cache, *args)
        except Exception:  # a probe fails open as unknown
            pass
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(p.limit_s)
    r = box.get("r") if not t.is_alive() else None
    out = r if isinstance(r, bool) else None
    cache[key] = out
    return out
