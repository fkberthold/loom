"""Write a broken copy of plugin/hooks/hooks.json for settings-parity's teeth tests.

Usage: mutate-plugin-hooks.py <in> <out> <break>
Breaks: no-post, nonexistent, no-root, narrow-matcher, prompt-type."""
import json
import sys

src, dst, brk = sys.argv[1:4]
d = json.load(open(src))
h = d["hooks"]


def ss_hook():
    return h["SessionStart"][0]["hooks"][0]


if brk == "no-post":
    del h["PostToolUse"]
elif brk == "nonexistent":
    ss_hook()["command"] = "python3 -I /nonexistent/spine/dispatch.py SessionStart"
elif brk == "no-root":
    ss_hook()["command"] = ss_hook()["command"].replace("${CLAUDE_PLUGIN_ROOT}/", "")
elif brk == "narrow-matcher":
    h["SessionStart"][0]["matcher"] = "startup"
elif brk == "prompt-type":
    ss_hook()["type"] = "prompt"
else:
    raise SystemExit("unknown break: " + brk)
json.dump(d, open(dst, "w"))
