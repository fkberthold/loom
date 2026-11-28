"""Hook dispatcher stub. Task 4 builds the real loop."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import state  # noqa: E402


def main(argv):
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        cwd = payload.get("cwd") if isinstance(payload, dict) else None
        state.resolve(cwd or os.getcwd())
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
