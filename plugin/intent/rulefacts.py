"""Side-fact providers for the intent rules.

Stdlib only. The rules engine calls each provider as
fn(payload, root, state, memo) and reads the list of string tuples it
returns. A provider may raise, which reads as unknown.

This module loads delta, record and candidates by file path. It never puts
plugin/intent on sys.path, since it runs inside the dispatcher and that
folder's `generate` and `check` would shadow other names.

Each provider tests its payload gate before it loads the record, so a call
for another skill or tool never spawns yq.
"""
import importlib.util
import os

WRITING_PLANS = "superpowers:writing-plans"
ASK_CAP = 2

_HERE = os.path.dirname(os.path.realpath(__file__))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        "loom_intent_" + name, os.path.join(_HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


delta = _load("delta")
record = _load("record")
candidates = _load("candidates")


def load_record(root: str, memo: dict) -> tuple:
    """("absent", None), ("error", line) or ("ok", rec). Memoised."""
    if "record" in memo:
        return memo["record"]
    result = ("absent", None)
    path = os.path.join(root, ".claude", "requirements.yaml") if root else ""
    if path and os.path.isfile(path):
        try:
            rec = record.load_path(path)
        except record.RecordError as e:
            result = ("error", delta.error_line(e))
        else:
            if isinstance(rec, dict):
                result = ("ok", rec)
    memo["record"] = result
    return result


def _writing_plans(payload) -> bool:
    if not isinstance(payload, dict):
        return False
    ti = payload.get("tool_input")
    return isinstance(ti, dict) and ti.get("skill") == WRITING_PLANS


def delta_unanswered(payload, root, state, memo) -> list:
    if not _writing_plans(payload):
        return []
    kind, rec = load_record(root, memo)
    if kind != "ok":
        return []
    spec = delta.spec_for(payload["tool_input"].get("args"), root)
    if spec is None:
        return []
    with open(spec, encoding="utf-8", errors="replace") as f:
        text = f.read()
    ids = delta.delta_ids(text, str(rec.get("project") or ""))
    missing = delta.unanswered(rec, ids)
    if not missing:
        return []
    return [(os.path.relpath(spec, root), delta.summary(missing))]


def record_unreadable(payload, root, state, memo) -> list:
    if not _writing_plans(payload):
        return []
    kind, line = load_record(root, memo)
    return [(line,)] if kind == "error" else []


def options_over_cap(payload, root, state, memo) -> list:
    if not isinstance(payload, dict) or payload.get("tool_name") != "AskUserQuestion":
        return []
    ti = payload.get("tool_input")
    questions = ti.get("questions") if isinstance(ti, dict) else None
    if not isinstance(questions, list):
        return []
    counts = [len(q["options"]) for q in questions
              if isinstance(q, dict) and isinstance(q.get("options"), list)]
    most = max(counts) if counts else 0
    if most <= ASK_CAP:
        return []
    return [(str(most), str(ASK_CAP))]


def _session_ok(payload, root, state):
    return (isinstance(payload, dict)
            and payload.get("hook_event_name") == "SessionStart"
            and state == "adopted" and bool(root))


def capture_session(payload, root, state, memo) -> list:
    if not _session_ok(payload, root, state):
        return []
    sid = payload.get("session_id")
    if not isinstance(sid, str) or not sid:
        return []
    kind, _ = load_record(root, memo)
    return [(sid,)] if kind == "ok" else []


def candidates_waiting(payload, root, state, memo) -> list:
    if not _session_ok(payload, root, state):
        return []
    kind, rec = load_record(root, memo)
    if kind != "ok":
        return []
    ids, terms = candidates.waiting(rec)
    names = candidates.names_shown(ids, terms)
    return [(names,)] if names else []
