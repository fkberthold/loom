#!/usr/bin/env bash
# Checks the Loom plugin manifests and hooks.json (loom-4xuv).
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export LOOM_ROOT
python3 -I - <<'PY'
import json, os, sys
root = os.environ["LOOM_ROOT"]
def load(p):
    with open(os.path.join(root, p)) as f:
        return json.load(f)
fails = []
def check(cond, msg):
    if not cond:
        fails.append(msg)
try:
    pj = load("plugin/.claude-plugin/plugin.json")
    check(pj.get("name") == "loom", "plugin.json name")
    check(pj.get("defaultEnabled") is False, "plugin.json defaultEnabled")
    check("version" not in pj, "plugin.json carries no version, so updates travel")
    mk = load(".claude-plugin/marketplace.json")
    check(mk.get("name") == "loom", "marketplace name")
    pl = mk.get("plugins", [])
    check(len(pl) == 1 and pl[0].get("name") == "loom" and pl[0].get("source") == "./plugin", "marketplace plugin entry")
    hooks = load("plugin/hooks/hooks.json")["hooks"]
    check(sorted(hooks) == ["PostToolUse", "PostToolUseFailure", "PreCompact", "PreToolUse", "SessionStart", "Stop", "SubagentStop", "UserPromptSubmit"], "hook events")
    want = {"PreToolUse": "*", "PostToolUse": "*", "SessionStart": "startup|resume|clear|compact"}
    for ev, matcher in want.items():
        # The bd primer slots (loom-sd0d) sit in their own groups, and
        # lib/tests/prime-slice.test.sh pins them. This loop pins the spine.
        groups = [g for g in hooks.get(ev, []) if any(
            "spine/dispatch.py" in h.get("command", "") for h in g.get("hooks", []))]
        check(len(groups) == 1 and groups[0].get("matcher") == matcher, ev + " matcher")
        cmds = groups[0].get("hooks", []) if groups else []
        check(len(cmds) == 1, ev + " one command")
        if cmds:
            c = cmds[0]
            check(c.get("type") == "command", ev + " type")
            check(c.get("command") == 'python3 -I "${CLAUDE_PLUGIN_ROOT}/spine/dispatch.py" ' + ev, ev + " command")
            check(c.get("timeout") == 60, ev + " timeout")
except Exception as e:
    fails.append("exception: %r" % (e,))
# Each piece returns to the plugin as its own change with a stated reason
# (plugin spine design). Skills allowed so far: conventions (loom-cu1y).
check(not os.path.exists(os.path.join(root, "plugin", "agents")), "plugin/agents must not exist")
skills_dir = os.path.join(root, "plugin", "skills")
if os.path.exists(skills_dir):
    allowed = {"conventions"}
    extra = sorted(set(os.listdir(skills_dir)) - allowed)
    check(not extra, "plugin/skills holds only %s, found extra %s" % (sorted(allowed), extra))
for f in fails:
    print("FAIL:", f)
print("FAIL" if fails else "PASS")
sys.exit(1 if fails else 0)
PY
exit $?
