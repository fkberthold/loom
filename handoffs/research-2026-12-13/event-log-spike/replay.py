#!/usr/bin/env python3
"""Replay transcript history through the spine dispatcher into an event log.

loom-41om spike. Builds hook payloads from Claude Code transcripts (a main
session file plus its subagents/agent-*.jsonl) and feeds them, in time
order, to plugin/spine/dispatch.py's event functions in-process. The plugin
root is a scratch copy holding only 01-event-log.py, and HOME, the event-log
folder and the repo are scratch too, so nothing live is touched.

What each transcript record becomes:
  tool_use block            -> PreToolUse (tool_use_id, agent_id for subagents)
  tool_result, ok           -> PostToolUse, with tool_response = result text
  tool_result, tool error   -> PostToolUseFailure
  tool_result, interrupted  -> PostToolUseFailure with is_interrupt
  tool_result, hook deny    -> nothing (the call never ran)
  tool_result, user reject  -> nothing (docs: a denial fires no Post event)
  tool_use with no result   -> nothing (in flight when read)
  tool name not a real tool -> nothing at all (docs: fires no hook)
  main-thread user prompt   -> UserPromptSubmit
  first entry of a session  -> SessionStart
  last entry of a subagent  -> SubagentStop
Stop is left out: the transcript doesn't mark the end of a turn reliably.

The cwd of every payload is the scratch repo, since most worktrees named in
the transcripts are gone and a gone cwd turns the spine off.

usage: replay.py OUT_DIR TRANSCRIPT_DIR [SESSION_ID ...]
Writes OUT_DIR/events/<key>.jsonl and OUT_DIR/stream.json (the payloads).
"""
import glob
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
CHECK = os.path.join(REPO, "plugin", "checks", "01-event-log.py")
SPINE = os.path.join(REPO, "plugin", "spine")
# Names the transcripts hold that aren't tools. Docs: "an unknown tool name
# ... fire[s] neither PreToolUse nor PostToolUseFailure".
NOT_TOOLS = {"bash"}


def text_of(content):
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content
                        if isinstance(b, dict) and isinstance(b.get("text"), str))
    return content if isinstance(content, str) else ""


def result_kind(b):
    if not b.get("is_error"):
        return "ok"
    t = text_of(b.get("content"))
    if "hook error" in t or "blocked this" in t:
        return "hook-deny"
    if "doesn't want to proceed" in t or "rejected" in t:
        return "user-reject"
    if "interrupted" in t.lower():
        return "interrupt"
    return "tool-error"


def read(path):
    with open(path, errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                yield e


def stream(tdir, sessions):
    """Return [(ts, order, event, payload)] for the sessions in tdir."""
    out = []
    order = 0
    seen_use = set()
    for sid in sessions:
        main = os.path.join(tdir, sid + ".jsonl")
        files = [(main, None)]
        for f in sorted(glob.glob(os.path.join(tdir, sid, "subagents", "agent-*.jsonl"))):
            files.append((f, os.path.basename(f)[len("agent-"):-len(".jsonl")]))
        for path, agent in files:
            uses = {}
            first = last = None
            for e in read(path):
                ts = e.get("timestamp")
                if not isinstance(ts, str):
                    continue
                first = first or ts
                last = ts
                m = e.get("message")
                if not isinstance(m, dict):
                    continue
                base = {"session_id": sid, "transcript_path": main}
                if agent:
                    base["agent_id"] = agent
                content = m.get("content")
                if (e.get("type") == "user" and agent is None
                        and not e.get("isMeta") and isinstance(content, str)):
                    order += 1
                    out.append((ts, order, "UserPromptSubmit",
                                dict(base, prompt=content)))
                    continue
                if not isinstance(content, list):
                    continue
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        tid = b.get("id")
                        if tid in seen_use or b.get("name") in NOT_TOOLS:
                            continue
                        seen_use.add(tid)
                        p = dict(base, tool_name=b.get("name"),
                                 tool_input=b.get("input") or {}, tool_use_id=tid)
                        uses[tid] = p
                        order += 1
                        out.append((ts, order, "PreToolUse", p))
                    elif b.get("type") == "tool_result":
                        p = uses.pop(b.get("tool_use_id"), None)
                        if p is None:
                            continue
                        kind = result_kind(b)
                        order += 1
                        if kind == "ok":
                            out.append((ts, order, "PostToolUse",
                                        dict(p, tool_response=text_of(b.get("content"))[:2000])))
                        elif kind in ("tool-error", "interrupt"):
                            q = dict(p, error=text_of(b.get("content"))[:200])
                            if kind == "interrupt":
                                q["is_interrupt"] = True
                            out.append((ts, order, "PostToolUseFailure", q))
            if agent is None and first:
                out.append((first, -1, "SessionStart",
                            {"session_id": sid, "transcript_path": main,
                             "source": "startup"}))
            elif agent and last:
                order += 1
                out.append((last, order, "SubagentStop",
                            {"session_id": sid, "transcript_path": main,
                             "agent_id": agent, "agent_type": "replayed"}))
    out.sort(key=lambda r: (r[0], r[1]))
    return out


def scratch(out):
    plug = os.path.join(out, "plugin")
    os.makedirs(os.path.join(plug, "checks"), exist_ok=True)
    shutil.copy2(CHECK, os.path.join(plug, "checks", "01-event-log.py"))
    repo = os.path.join(out, "repo")
    os.makedirs(os.path.join(repo, ".git"), exist_ok=True)
    os.makedirs(os.path.join(repo, ".claude"), exist_ok=True)
    with open(os.path.join(repo, ".claude", "workflow.json"), "w") as f:
        f.write('{"state":"adopted"}')
    os.environ["HOME"] = os.path.join(out, "home")
    os.environ["CLAUDE_PLUGIN_ROOT"] = plug
    os.environ["LOOM_EVENT_LOG_DIR"] = os.path.join(out, "events")
    os.environ.pop("LOOM_EVENT_LOG", None)
    return os.path.realpath(repo)


def main(argv):
    out, tdir = argv[1], argv[2]
    sessions = argv[3:] or [os.path.basename(p)[:-len(".jsonl")]
                            for p in sorted(glob.glob(os.path.join(tdir, "*.jsonl")))]
    if os.path.exists(os.path.join(out, "events")):
        shutil.rmtree(os.path.join(out, "events"))
    repo = scratch(out)
    sys.path.insert(0, SPINE)
    import dispatch
    import state as state_mod
    st = state_mod.resolve(repo)
    events = stream(tdir, sessions)
    counts = {}
    for ts, _o, ev, p in events:
        p = dict(p, hook_event_name=ev, cwd=repo, replay_ts=ts)
        p.setdefault("tool_name", "")
        p.setdefault("tool_input", {})
        if ev == "SessionStart":
            dispatch.run_session_start(p, st)
        else:
            dispatch.run_tool_event(ev, p, st)
        counts[ev] = counts.get(ev, 0) + 1
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv)
