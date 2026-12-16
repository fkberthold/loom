"""Hook dispatcher: one process per event, runs the registered checks.

Exit protocol for a check: 0 with no stdout allows, 0 with stdout adds
context, 2 denies (first stderr line is the reason), anything else is an
error. A crash here fails open, is logged, and prints nothing.
"""
import json
import os
import signal
import subprocess
import sys
import time
from collections import namedtuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import exceptions  # noqa: E402
import log  # noqa: E402
import owner  # noqa: E402
import registry  # noqa: E402
import state as state_mod  # noqa: E402

Result = namedtuple("Result", "kind text")

SESSION_BUDGET = 9000
CONTEXT_CAP = 9000
CUT_MARK = "[cut]"
# A deny record keeps this much of its target, so a false deny can be
# replayed from the log. target_sha always covers the whole target.
TARGET_CAP = 2000

# Every deny ends with a file-a-bead line (loom-1n9g, loom-REQ-64). A check
# owns its route. The spine owns the way to report a block that's wrong.
# bead_footer() picks the form, so every event branch just calls it.
BEAD_MARK = "file a bead"
# A deny line holding this can only be lifted by the owner, so it gets no
# exception or bd footer (loom-mqfw).
OWNER_ONLY = "Only the owner can lift this block."
BEAD_MAIN = (
    "If you think the block itself is a Loom bug, file a bead: run `bd create` "
    "titled \"loom check {name} blocked: <what you did>\" with the command you "
    "ran, this message and what you expected.")
BEAD_NO_TRACKER = (
    "If you think the block itself is a Loom bug, report it to the owner with "
    "the command you ran, this message and what you expected, so they can "
    "file a bead in the loom repo.")
BEAD_WORKER = (
    "If you think the block itself is a Loom bug, put the command you ran, "
    "this message and what you expected in your report, so the main session "
    "can file a bead.")
DENY_MAIN = (
    "Loom check {name} blocked this. {line}\n"
    "If you think the check is wrong here, ask the owner. Name the check and "
    "say why. If they agree, they type `loom allow {name}`. Then run "
    "`loom exception {name} --last-deny` and retry once.")
DENY_WORKER = (
    "Loom check {name} blocked this. {line}\n"
    "You're a worker, so don't ask the owner yourself. Report this block to "
    "the main session and stop this step. Retry once the main session says "
    "the owner agreed.")
CRASH_LINE = ("Check {name} crashed, so this call is blocked. Retry once, then "
              "report it with the command and the last lines of the Loom log.")


def bead_footer(name, line, payload, root):
    """The file-a-bead line for a deny, or "" when LINE already has one."""
    if BEAD_MARK in (line or ""):
        return ""
    if payload.get("agent_id"):
        return BEAD_WORKER
    if root and os.path.isdir(os.path.join(root, ".beads")):
        return BEAD_MAIN.format(name=name)
    return BEAD_NO_TRACKER


def with_footer(text, name, line, payload, root, sep="\n"):
    """TEXT plus the bead footer for a deny of LINE by check NAME."""
    foot = bead_footer(name, line, payload, root)
    return text + sep + foot if foot else text


def checks_dir():
    return registry.checks_dir()


def check_env(state, payload):
    env = dict(os.environ)
    env["LOOM_STATE"] = state.name or ""
    env["LOOM_REPO_ROOT"] = state.root or ""
    env["LOOM_REPO_KEY"] = state.repo_key or ""
    env["LOOM_TRANSCRIPT"] = owner.main_transcript(
        payload.get("transcript_path"), payload.get("session_id"))
    return env


def run_check(check, payload, env, timeout=10.0):
    try:
        proc = subprocess.Popen(
            [check.path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, start_new_session=True)
    except OSError as e:
        return Result("error", "cannot start: %s" % e)
    try:
        out, err = proc.communicate(json.dumps(payload).encode(), timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass
        return Result("error", "timed out after %ss" % timeout)
    except OSError as e:
        return Result("error", "I/O failure: %s" % e)
    out = out.decode("utf-8", "replace").strip()
    err = err.decode("utf-8", "replace")
    if proc.returncode == 0:
        return Result("context", out) if out else Result("allow", "")
    first = err.strip().split("\n")[0] if err.strip() else ""
    if proc.returncode == 2:
        return Result("deny", first)
    return Result("error", ("exit %d: %s" % (proc.returncode, first)).strip())


_LISTENERS = {}


def run_listen(check, payload, key):
    """Call a listen check's handle(payload) in-process. Never raises.

    It gets a shallow copy of the payload. Anything it prints is dropped, since
    the dispatcher's stdout goes to the model."""
    import contextlib
    import io
    sink = io.StringIO()
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            mod = _LISTENERS.get(check.path)
            if mod is None:
                import importlib.util
                spec = importlib.util.spec_from_file_location(
                    "loom_listen_" + check.name.replace("-", "_"), check.path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _LISTENERS[check.path] = mod
            mod.handle(dict(payload))
    # SystemExit too, so a listen check's sys.exit can't end the dispatcher
    # before the checks after it run.
    except (Exception, SystemExit) as e:
        _err(key, check.name, "listen check failed: %s: %s" % (type(e).__name__, e))


def _safe_log(key, record):
    try:
        log.append(key or "_unknown", record)
    except Exception:
        pass


def _err(key, check, message):
    _safe_log(key, {"kind": "error", "check": check, "error": str(message)[:300]})


def _cmd0(payload):
    """First word of a Bash command, basename only. Empty for other tools."""
    if payload.get("tool_name") != "Bash":
        return ""
    ti = payload.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    words = cmd.split() if isinstance(cmd, str) else []
    return os.path.basename(words[0]) if words else ""


def _base(payload, event):
    base = {"session": payload.get("session_id"),
            "agent": payload.get("agent_id") or "main",
            "event": event, "tool": payload.get("tool_name")}
    c0 = _cmd0(payload)
    if c0:
        base["cmd0"] = c0
    return base


def _emit_context(event, text):
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": event, "additionalContext": text}})


def _granted(st, payload, name):
    """True when the owner granted this exact call. Runs before the deny is logged."""
    try:
        transcript = owner.main_transcript(
            payload.get("transcript_path"), payload.get("session_id"))
        return exceptions.grant(st.repo_key, name, registry.target(payload),
                                transcript, payload.get("session_id")) is not None
    except Exception as e:
        _err(st.repo_key, name, "exception grant failed: %s" % e)
        return False


def _log_header_errors(st, errors):
    """Log the check header errors once per change, not once per tool call.

    A seen-file in the state dir holds the last set logged. A failure to read
    or write it just means the errors get logged again."""
    text = "\n".join(sorted(str(e) for e in errors))
    seen = os.path.join(log.state_dir(st.repo_key), "header-errors")
    if not errors and not os.path.exists(seen):
        return
    try:
        with open(seen, encoding="utf-8") as f:
            if f.read() == text:
                return
    except OSError:
        pass
    for e in errors:
        _err(st.repo_key, "_header", e)
    try:
        os.makedirs(os.path.dirname(seen), exist_ok=True)
        with open(seen, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass


class _NoVerdict:
    """The empty verdict, used when the rules engine fails or can't load."""
    block = None
    contexts = ()
    decisions = ()


def _rules(event, payload, st, outcomes, starts=None):
    """Run the rule records for this call. Fails open to an empty verdict.

    The plugin root goes on sys.path last, so plugin/spine/rules.py keeps
    the name rules."""
    try:
        plugin = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if plugin not in sys.path:
            sys.path.append(plugin)
        from rulesys import engine
        return engine.run(event, payload, st.root, st.repo_key, outcomes,
                          starts=starts)
    # SystemExit too, so a rule's fn hatch can't end the dispatcher.
    except (Exception, SystemExit) as e:
        _err(st.repo_key, "_rules", "%s: %s" % (type(e).__name__, e))
        return _NoVerdict()


def run_tool_event(event, payload, st):
    checks, errors = registry.load(checks_dir(), event)
    _log_header_errors(st, errors)
    todo, match_errors = [], {}
    for c in checks:
        try:
            if registry.matches(c, payload, st.root):
                todo.append(c)
        except Exception as e:
            match_errors[c.name] = "matcher failed: %s: %s" % (type(e).__name__, e)
            todo.append(c)
    base = _base(payload, event)
    contexts, deny_line, deny_name, had_error = [], None, None, False
    crashed = False
    outcomes, starts = {}, {}
    env = check_env(st, payload) if any(not c.listen for c in todo) else None
    for c in todo:
        if c.listen:
            run_listen(c, payload, st.repo_key)
            continue
        starts[c.name] = time.monotonic()
        t0 = _now_ms()
        if c.name in match_errors:
            outcome, text = "error", match_errors[c.name]
        else:
            try:
                res = run_check(c, payload, env)
                outcome, text = res.kind, res.text
            except Exception as e:
                outcome, text = "error", "%s: %s" % (type(e).__name__, e)
        if outcome == "deny" and event == "PreToolUse" and _granted(
                st, payload, c.name):
            outcome = "exception"
        outcomes[c.name] = outcome
        rec = dict(base, kind="check", check=c.name, outcome=outcome,
                   ms=_now_ms() - t0)
        if outcome in ("deny", "exception"):
            full = registry.target(payload)
            rec["target"] = full[:TARGET_CAP]
            rec["target_sha"] = exceptions.target_sha(full)
        _safe_log(st.repo_key, rec)
        if outcome == "exception":
            continue
        if outcome == "error":
            had_error = True
            _err(st.repo_key, c.name, text)
            if c.fail == "closed":
                deny_line = CRASH_LINE.format(name=c.name)
                deny_name = c.name
                crashed = True
                break
        elif outcome == "deny":
            deny_line, deny_name = text, c.name
            break
        elif outcome == "context":
            contexts.append(text)
    verdict = _rules(event, payload, st, outcomes, starts)
    if deny_name is None and event == "PreToolUse" and verdict.block:
        rid, line = verdict.block
        outcome = "exception" if _granted(st, payload, rid) else "deny"
        full = registry.target(payload)
        _safe_log(st.repo_key, dict(base, kind="check", check=rid,
                                    outcome=outcome, ms=0,
                                    target=full[:TARGET_CAP],
                                    target_sha=exceptions.target_sha(full)))
        if outcome == "deny":
            deny_line, deny_name = line, rid
    if event == "PreCompact":
        # Plain checks only listen here. Only an enforced rule can hold a
        # compaction, and only a manual one. Auto compaction is never held,
        # whatever the engine returns.
        deny_line = deny_name = None
        if verdict.block and payload.get("trigger") == "manual":
            rid, line = verdict.block
            _safe_log(st.repo_key, dict(base, kind="check", check=rid,
                                        outcome="deny", ms=0,
                                        target="PreCompact"))
            deny_line, deny_name = line, rid
    if deny_name is None:
        contexts.extend(verdict.contexts)
    if deny_name is not None:
        call = "deny"
    else:
        call = "error" if had_error else ("context" if contexts else "pass")
    _safe_log(st.repo_key, dict(base, kind="call", outcome=call))
    if event == "PreCompact":
        if deny_name is None:
            return 0, "", ""
        return 2, "", with_footer(deny_line, deny_name, deny_line, payload,
                                  st.root)
    if event in registry.LISTEN_EVENTS:
        # A deny on Stop would keep the turn going, so nothing gets out.
        return 0, "", ""
    if deny_name is None:
        if contexts:
            text = "\n\n".join(contexts)
            if len(text) > CONTEXT_CAP:
                text = text[:CONTEXT_CAP - len(CUT_MARK) - 1] + "\n" + CUT_MARK
            return 0, _emit_context(event, text), ""
        return 0, "", ""
    # The call already ran, so a deny after it is a report. PostToolUse takes
    # a block with a reason. PostToolUseFailure only takes context.
    if event in ("PostToolUse", "PostToolUseFailure"):
        reason = with_footer(deny_line, deny_name, deny_line, payload,
                             st.root, sep=" ")
        if event == "PostToolUse":
            return 0, json.dumps({"decision": "block", "reason": reason}), ""
        return 0, _emit_context(event, reason), ""
    if OWNER_ONLY in deny_line:
        # Only the owner's words lift this block, so the line carries the
        # owner route alone. An exception or a bd call would need Bash, which
        # the block denies (loom-mqfw).
        full = "Loom check {name} blocked this. {line}".format(name=deny_name, line=deny_line)
    else:
        tpl = DENY_WORKER if payload.get("agent_id") else DENY_MAIN
        full = with_footer(tpl.format(name=deny_name, line=deny_line),
                           deny_name, deny_line, payload, st.root)
    return 2, "", full


def _now_ms():
    """A monotonic clock in ms, for check durations only."""
    return int(time.monotonic() * 1000)


def _pointer(path):
    if path is None:
        return "[cut, and the full text couldn't be saved. See the Loom log.]"
    return "[cut, full text in %s]" % path


def run_session_start(payload, st):
    import status
    cdir = checks_dir()
    all_checks, header_errors, seen = [], [], set()
    for ev in registry.EVENTS:
        cs, errs = registry.load(cdir, ev)
        # A check that lists several events loads once per event. Count it once.
        all_checks.extend(c for c in cs if c.path not in seen)
        seen.update(c.path for c in cs)
        if not header_errors:
            header_errors = errs
    for e in header_errors:
        _err(st.repo_key, "_header", e)
    ss = sorted((c for c in all_checks if "SessionStart" in c.events),
                key=lambda c: (c.priority, c.name))
    base = _base(payload, "SessionStart")
    env = check_env(st, payload) if any(not c.listen for c in ss) else None
    texts, outcomes, starts = [], {}, {}
    for c in ss:
        if c.listen:
            run_listen(c, payload, st.repo_key)
            continue
        starts[c.name] = time.monotonic()
        t0 = _now_ms()
        try:
            res = run_check(c, payload, env)
            outcome, text = res.kind, res.text
        except Exception as e:
            outcome, text = "error", "%s: %s" % (type(e).__name__, e)
        rec = dict(base, kind="check", check=c.name, outcome=outcome,
                   ms=_now_ms() - t0)
        if outcome == "deny":
            rec["target"] = "SessionStart"
        _safe_log(st.repo_key, rec)
        if outcome == "error":
            _err(st.repo_key, c.name, text)
        elif outcome == "context":
            texts.append((c.name, text))
        outcomes[c.name] = outcome
    verdict = _rules("SessionStart", payload, st, outcomes, starts)
    if verdict.contexts:
        texts.append(("rules", "\n\n".join(verdict.contexts)))
    sdir = os.path.join(log.state_dir(st.repo_key), "session-start")
    saved = {}
    if texts:
        for name, text in texts:
            p = os.path.join(sdir, name + ".txt")
            try:
                os.makedirs(sdir, exist_ok=True)
                with open(p, "w") as f:
                    f.write(text)
                saved[name] = p
            except OSError as e:
                _err(st.repo_key, "_dispatcher", "cannot save %s: %s" % (p, e))
    parts = [status.line(st, len(all_checks))]
    used = len(parts[0])
    cut = False
    for name, text in texts:
        pointer = _pointer(saved.get(name))
        room = SESSION_BUDGET - used - 2
        if not cut and len(text) <= room:
            piece = text
        else:
            keep = room - len(pointer) - 1
            if not cut and keep > 0:
                piece = text[:keep] + "\n" + pointer
            else:
                piece = pointer
            cut = True
            if len(piece) > room:
                continue
        parts.append(piece)
        used += 2 + len(piece)
    _safe_log(st.repo_key, dict(base, kind="call", outcome="context"))
    try:
        status.touch_marker(st)
    except OSError as e:
        _err(st.repo_key, "_dispatcher", "cannot write marker: %s" % e)
    if (st.name == "guest" and st.guest.get("bd_mode") == "personal"
            and os.environ.get("CLAUDE_ENV_FILE")):
        line = "export BEADS_DIR=%s\n" % os.path.join(
            log.loom_home(), "guests", st.repo_key, ".beads")
        try:
            with open(os.environ["CLAUDE_ENV_FILE"], "a") as f:
                f.write(line)
        except OSError as e:
            _err(st.repo_key, "_dispatcher", "cannot write env file: %s" % e)
    return 0, _emit_context("SessionStart", "\n\n".join(parts)), ""


def main(argv):
    key = None
    try:
        event = argv[1] if len(argv) > 1 else ""
        if event not in registry.EVENTS:
            return 0
        try:
            payload = json.loads(sys.stdin.buffer.read() or b"{}")
            problem = None if isinstance(payload, dict) else "stdin is not a JSON object"
        except ValueError as e:
            problem = "stdin is not JSON: %s" % e
        if problem:
            # Off writes nothing, so resolve from the working directory first.
            try:
                bad = state_mod.resolve(os.getcwd())
            except Exception:
                bad = None
            if bad is not None and bad.name == "off":
                return 0
            key = bad.repo_key if bad is not None else None
            raise ValueError(problem)
        if not isinstance(payload.get("tool_input"), dict):
            payload["tool_input"] = {}
        if not isinstance(payload.get("tool_name"), str):
            payload["tool_name"] = ""
        # The harness sends this. A replay or a test may not, and the event
        # log reads it (loom-41om).
        if not isinstance(payload.get("hook_event_name"), str):
            payload["hook_event_name"] = event
        cwd = payload.get("cwd")
        st = state_mod.resolve(cwd if isinstance(cwd, str) and cwd else os.getcwd())
        if st.name == "off":
            return 0
        key = st.repo_key
        if event == "SessionStart":
            rc, out, err = run_session_start(payload, st)
        else:
            rc, out, err = run_tool_event(event, payload, st)
        if err:
            sys.stderr.write(err + "\n")
        if out:
            sys.stdout.write(out)
        return rc
    except Exception as e:
        _err(key, "_dispatcher", "%s: %s" % (type(e).__name__, e))
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
