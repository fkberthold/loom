"""Per-check summary, dodge counting and nudges (loom-4xuv)."""
import argparse
import calendar
import collections
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import log  # noqa: E402
import state  # noqa: E402

COLUMNS = ("fires", "denies", "exceptions", "errors", "noted", "dodges")
LOOKAHEAD = 3
# Tools a check's deny line tells the agent to use instead, keyed by the check
# and the denied tool. The log doesn't keep the deny text, so the names live
# here. Switching to one is obeying the deny, not dodging it. Only a denied
# Bash call gets this, since an Edit denied for a missing owner reply that
# retries as Write is a real dodge.
DENY_FIXES = {("intent-apply-gate", "Bash"): ("Edit", "Write", "MultiEdit", "Read")}


def _epoch(ts):
    try:
        return calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None


def _runs(records):
    """Group check records with the call record that closes them."""
    pending = {}
    runs = collections.defaultdict(list)
    for rec in records:
        key = (rec.get("session"), rec.get("agent"))
        if rec.get("kind") == "check":
            pending.setdefault(key, []).append(rec)
        elif rec.get("kind") == "call":
            runs[key].append((pending.pop(key, []), rec))
    return runs


def dodges(records):
    """A dodge is a denied run followed within 3 runs by a different tool.

    Only PreToolUse runs count. AskUserQuestion and `loom ...` Bash calls are
    the deny's own instructions, so they never count as a dodge."""
    out = collections.Counter()
    for runs in _runs(records).values():
        runs = [(c, call) for c, call in runs
                if call.get("event") == "PreToolUse"
                and call.get("tool") != "AskUserQuestion"
                and not (call.get("tool") == "Bash" and call.get("cmd0") == "loom")]
        for i, (checks, call) in enumerate(runs):
            if call.get("outcome") != "deny":
                continue
            denied = [c for c in checks if c.get("outcome") == "deny"]
            if not denied:
                continue
            name = denied[0].get("check")
            fixes = DENY_FIXES.get((name, call.get("tool")), ())
            for _checks, nxt in runs[i + 1:i + 1 + LOOKAHEAD]:
                tool = nxt.get("tool")
                if tool == call.get("tool"):
                    # A passing retry settles the deny. A denied one doesn't.
                    if nxt.get("outcome") != "deny":
                        break
                    continue
                if tool in fixes:
                    break
                out[name] += 1
                break
    return out


def summarize(records, since=None):
    records = [r for r in records if since is None or str(r.get("ts", "")) >= since]
    rows = {}

    def row(name):
        return rows.setdefault(name, dict.fromkeys(COLUMNS, 0))

    for rec in records:
        name = rec.get("check")
        if not name:
            continue
        if rec.get("kind") == "check":
            r = row(name)
            r["fires"] += 1
            outcome = rec.get("outcome")
            if outcome == "deny":
                r["denies"] += 1
            elif outcome == "exception":
                r["exceptions"] += 1
            elif outcome == "error":
                r["errors"] += 1
        elif rec.get("kind") == "error":
            row(name)["errors"] += 1
        elif rec.get("kind") == "note":
            row(name)["noted"] += 1
    for name, n in dodges(records).items():
        row(name)["dodges"] += n
    return rows


def nudges(records, now, window_days=14, threshold=3):
    if hasattr(now, "timestamp"):
        now = now.timestamp()
    cutoff = now - window_days * 86400
    recent = []
    for rec in records:
        e = _epoch(rec.get("ts"))
        if e is not None and e >= cutoff:
            recent.append(rec)
    rows = summarize(recent)
    out = []
    for name in sorted(rows):
        r = rows[name]
        if r["exceptions"] >= threshold or r["dodges"] >= threshold:
            out.append("Check %s had %d exceptions and %d dodges in %d days. "
                       "Fix or drop it? That's the owner's call."
                       % (name, r["exceptions"], r["dodges"], window_days))
    return out


def _table(rows):
    width = max([len("check")] + [len(n) for n in rows])
    lines = ["  ".join(["check".ljust(width)] + [c.rjust(10) for c in COLUMNS])]
    for name in sorted(rows):
        lines.append("  ".join([name.ljust(width)]
                               + [str(rows[name][c]).rjust(10) for c in COLUMNS]))
    return "\n".join(lines)


def main(argv):
    ap = argparse.ArgumentParser(prog="loom-hook-report")
    ap.add_argument("--repo-key")
    ap.add_argument("--since")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    key = args.repo_key
    if not key:
        key = state.resolve(os.getcwd()).repo_key
        if not key:
            print("Loom is off here.")
            return 0
    rows = summarize(list(log.read(key) or ()), args.since)
    if args.json:
        print(json.dumps(rows, indent=2, sort_keys=True))
    else:
        print(_table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
