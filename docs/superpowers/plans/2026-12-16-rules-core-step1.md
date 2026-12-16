# Rules Core, Step 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the rules core (records, conditions as data, a fact layer over the event log, watch mode, generated text and its gates), rebuild the memory area's 10 records on it, add the first `oblige` rule at PreCompact, and give the event log active-day retention.

**Architecture:** Records are JSON under `plugin/rules/<area>.json`. The code lives in a new package `plugin/rulesys/`, because `plugin/rules/` already holds the prose sections that `plugin/spine/rules.py:21` assembles, and the module name `rules` belongs to `plugin/spine/rules.py`. The spine dispatcher calls `rulesys.engine.run()` after its check loop. Every record in this step is `mode: watch`, so the old checks keep deciding and the engine only writes a watch log beside the event log.

**Tech Stack:** Python 3 stdlib only. bash test runners under `lib/tests/`, wired into `script/test`.

**Spec:** `docs/superpowers/specs/2026-12-15-rules-system-design.md`. This plan covers its migration step 1 only. Steps 2 to 5 (remaining enforced checks, prose-only `guide` records, the handoff state view, the record guard) each get their own plan.

## Global Constraints

- Nothing under `plugin/` imports from `hooks/`, `lib/` or `scripts/`. `plugin/` is stdlib-only Python.
- Every block carries the record's route, its pointer and the `with_footer()` file-a-bead guidance from `plugin/spine/dispatch.py` (loom-REQ-64@1: "When a LOOM WORKFLOW check blocks an action, the LOOM WORKFLOW shall tell the agent how to do what it was trying to do or where to read the rules, and how to file a bead if it believes the block is wrong.").
- No prompt text in any log. That covers the event log, the watch log and the oblige state file. PreCompact's `custom_instructions` is typed by the owner and counts as prompt text.
- The event log, the watch log and every file they make are mode 0600, in a folder made with mode 0700.
- Tests start in a temp dir with a temp `HOME` and `LOOM_EVENT_LOG_DIR`, and never touch live `~/.loom` or `.git/loom`. Python runners source `lib/tests/live-state-guard.sh` and compare `live_witness_snapshot` before and after, as `lib/tests/spine-unit.test.sh` does.
- Prose in docs, records and messages: no em dashes, no semicolons, contractions, sentences of 25 words or fewer.
- The rules engine fails open. Any exception or overrun is logged through the spine's `_err()` and changes nothing about the call.
- Commit messages carry no `Co-Authored-By` or `Claude-Session` trailer.

## Review Focus

1. **PreCompact `custom_instructions`.** A manual `/compact foo` sends `foo`. Expect it in no log line. Pinned in Task 6.
2. **A hung probe or a crashed engine.** Expect the tool call to go through on time with the old checks' answer. Pinned in Tasks 4 and 5.
3. **Claims hidden in a command.** `cd /x/.worktrees/w && bd update loom-1 --claim` and `(bd update loom-1 --claim)` must both read as claims. The spike lost 52 of 178 closes to the first shape. Pinned in Task 3.
4. **Retention when bd fails or times out.** Expect nothing pruned, since open work can't be known. Pinned in Task 9.
5. **A multi-id close with mixed reasons.** `bd close a b --reason "Memory: nothing to save, x" --reason "done"` declines neither id, per check 32's positional rule. Pinned in Task 3.

---

## File map

| Path | Responsibility |
|---|---|
| `plugin/rulesys/__init__.py` | Empty package marker. |
| `plugin/rulesys/ruleset.py` | Load, validate and render records. |
| `plugin/rulesys/cond.py` | Condition grammar: validate a tree and print it in plain words. |
| `plugin/rulesys/facts.py` | Read the event log, derive facts, answer `now`, `exists`, `since`, `before`, `holds`. Side source: transcript declines. |
| `plugin/rulesys/probes.py` | Named live-state probes with time limits and a watch-safe flag. |
| `plugin/rulesys/engine.py` | Match records to a hook call, evaluate them, write watch lines, return enforce verdicts, track oblige refusals. |
| `plugin/rulesys/watch.py` | Watch log writer and the promotion stats. |
| `plugin/rulesys/generate.py` | Render one reference page per area. `--check` gates freshness. |
| `plugin/rulesys/retention.py` | Prune the event and watch logs to 30 active days, keeping open work. |
| `plugin/rules/memory.json` | The 10 memory records. |
| `plugin/rules/compaction.json` | The `handoff-before-compact` record. |
| `plugin/rules/fns.py` | The `fn` escape hatch's functions. Empty in this step. |
| `plugin/memory/rulebook.py` | `text(rule_id, key, **kw)` for the memory code. |
| `plugin/checks/03-event-retention.py` | SessionStart check that runs retention. |
| `lib/tests/rules/test_*.py` | Unit tests. |
| `lib/tests/rules-unit.test.sh` | Runner, temp dir plus live-state guard. |
| `lib/tests/rules-generated.test.sh` | Freshness, schema and REQ-70 gate. |
| `docs/reference/memory-rules.md`, `docs/reference/compaction-rules.md` | Generated pages. |

The step-A prototype on `frank/loom-o7zd` (`plugin/rules/ruleset.py`, `generate.py`, `plugin/memory/rulebook.py`, `lib/tests/memory/test_rulebook.py`, the `scan.py` change) is a source to read and copy from, not to merge. Read it with `git show frank/loom-o7zd:<path>`.

---

### Task 1: Record schema, loader and validator

Implements loom-REQ-65@1: "The LOOM WORKFLOW shall generate every statement of a rule from that rule's single record." Supports loom-REQ-64@1 (quoted in Global Constraints) by requiring a route and pointer on every block and nudge.

**Files:**
- Create: `plugin/rulesys/__init__.py`, `plugin/rulesys/ruleset.py`, `lib/tests/rules/test_ruleset.py`, `lib/tests/rules-unit.test.sh`

**Interfaces:**
- Produces:
  - `RULES_DIR: str`, from `LOOM_RULES_DIR` or `<plugin>/rules`.
  - `DUTIES = ("forbid", "oblige", "perform", "guide")`, `LEVELS = ("block", "nudge", "context")`, `MODES = ("watch", "enforce")`, `AT = ("tool", "stop", "subagent-stop", "compact", "session-start")`.
  - `class RuleError(ValueError)`
  - `load_area(path: str) -> dict[str, dict]`, id-ordered. Raises `RuleError` listing every problem.
  - `load_all(rules_dir: str = RULES_DIR) -> dict[str, dict]`, all `*.json` in the folder. Each record gains `"_area"`. A duplicate id across areas raises.
  - `problems(records: list, requirements: set[str] | None = None) -> list[str]`
  - `known_requirements(path: str) -> set[str]`, bare ids like `loom-REQ-47` read from `.claude/rules/requirements.md` lines matching `^- (loom-REQ-\d+)@\d+`.
  - `enforces(rec: dict) -> bool`, true for `forbid`, `oblige`, `perform`.
  - `render(rec, key="main", **kw) -> str`, `shown(rec, key="main") -> str`, `shown_route(rec) -> str`, as in the prototype.

**Record shape.** An area file is `{"area": "<name>", "title": "<page title>", "rules": [...]}`. A record has:

| Field | Required | Check |
|---|---|---|
| `id` | yes | `^[a-z0-9]+(-[a-z0-9]+)*$`, unique across all areas |
| `statement` | yes | one sentence ending in `.`, 25 words or fewer |
| `duty` | yes | in `DUTIES` |
| `boundary` | yes | non-empty list of `{"at": AT, "tool": regex or null, "match": "command <regex>" or "path <glob>" or null}`. `tool` and `match` only when `at` is `tool`. An optional `replaces` names the old check for that boundary. |
| `condition` | not for `guide` | a tree `cond.problems()` accepts (Task 2 wires this in) |
| `level` | yes | in `LEVELS` |
| `mode` | yes | in `MODES` |
| `route` | yes, string | non-blank for `block` and `nudge` |
| `pointer` | yes, string | non-blank for `block` and `nudge` |
| `why` | yes | non-blank |
| `portable` | yes | bool |
| `requirements` | yes | list of ids in `known_requirements()` when that set is given |
| `messages` | yes | key to non-empty template. A `block` or `nudge` message names `{route}` or `{pointer}` unless the key is in `fragments`. |
| `fragments` | no | list of message keys |
| `replaces` | no | the old check's name, such as `memory-close` |
| `action` | `perform` only | `plugin/<path>.py:<function>`. The function must exist, found by an `ast` parse of the file. Never import it, because a check file runs `main()` on import. |
| `bead` | no | a bead id, used by the REQ-70 gate in Task 8 |

Step-1 limits, each with its own error text: `mode: enforce` is refused for `duty: perform` ("perform enforcement lands in step 2") and for `at` in `stop` or `subagent-stop` ("stop enforcement lands in step 2").

Prose gate: `statement`, `why`, `route` and every message hold no em dash (U+2014) and no semicolon outside backticks.

- [ ] **Step 1: Write the runner.** `lib/tests/rules-unit.test.sh` copies `lib/tests/spine-unit.test.sh`: live-state guard, `cd "$(mktemp -d)"`, then `python3 -I -m unittest discover -s "$LOOM_ROOT/lib/tests/rules" -t "$LOOM_ROOT/lib/tests/rules" -p "${1:-test_*.py}" -v`. It exports a temp `HOME` and `LOOM_EVENT_LOG_DIR` before the run. `script/test` picks it up by its glob.

- [ ] **Step 2: Write the failing tests** in `lib/tests/rules/test_ruleset.py`. Each test builds one valid record from a `good()` helper, breaks one field, and asserts the exact problem appears.

```python
def test_good_record_has_no_problems(self):
    self.assertEqual(ruleset.problems([good()], {"loom-REQ-48"}), [])

def test_block_needs_route_and_pointer(self):
    r = good(level="block", route="")
    self.assertIn("r1: a block rule needs a route", ruleset.problems([r]))

def test_block_message_names_route_or_pointer(self):
    r = good(level="block", messages={"main": "No."})
    self.assertIn("r1: block message main gives neither {route} nor {pointer}",
                  ruleset.problems([r]))

def test_semicolon_and_em_dash_refused(self):
    self.assertTrue(any("semicolon" in p for p in ruleset.problems([good(why="a; b.")])))
    self.assertTrue(any("em dash" in p for p in ruleset.problems([good(statement="A \u2014 b.")])))

def test_semicolon_inside_backticks_allowed(self):
    self.assertEqual(ruleset.problems([good(route="Run `a; b`.")]), [])

def test_statement_over_25_words_refused(self): ...
def test_unknown_requirement_refused(self): ...
def test_enforce_perform_refused_in_step_1(self): ...
def test_enforce_at_stop_refused_in_step_1(self): ...
def test_duplicate_id_across_areas_raises(self): ...   # two files in a temp LOOM_RULES_DIR
def test_known_requirements_reads_rules_md(self):
    reqs = ruleset.known_requirements(os.path.join(REPO, ".claude/rules/requirements.md"))
    self.assertIn("loom-REQ-64", reqs)
    self.assertIn("loom-REQ-70", reqs)
```

- [ ] **Step 3: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_ruleset.py`. Expected: `ModuleNotFoundError: No module named 'rulesys'`.

- [ ] **Step 4: Implement `plugin/rulesys/ruleset.py`.** Start from the prototype's `ruleset.py`. Swap `trigger` for `boundary` and add the new fields and limits above. Never read `.claude/requirements.yaml`.

- [ ] **Step 5: Run and see them pass.** Same command. Expected: `OK`.

- [ ] **Step 6: Commit.** `git add plugin/rulesys lib/tests/rules lib/tests/rules-unit.test.sh && git commit -m "Add the rule record schema and validator"`

---

### Task 2: Condition grammar and plain-words printer

Supports loom-REQ-65@1 (quoted in Task 1). A condition says when the rule **fires**. For `forbid` that means block, for `oblige` hold, for `perform` act.

**Files:**
- Create: `plugin/rulesys/cond.py`, `lib/tests/rules/test_cond.py`
- Modify: `plugin/rulesys/ruleset.py` (call `cond.problems` for `condition`)

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `FACTS: dict[str, int]`, fact name to arity: `session_started 0`, `claimed 1`, `closed 1`, `declined_close 1`, `saved_memory 0`, `declined_text 0`, `skill_called 1`, `edited 1`, `compacted 0`.
  - `problems(tree, probes: dict[str, int], fn_root: str) -> list[str]`, where `probes` maps probe name to arity and `fn_root` is the plugin root used to resolve `fn` paths.
  - `explain(tree) -> str`, one plain-English sentence.
  - `probes_used(tree) -> list[str]`, `fns_used(tree) -> list[str]`, for the generated docs.

**Grammar (JSON tree):**

```
COND    := {"all": [COND...]} | {"any": [COND...]} | {"not": COND}
         | {"now": PATTERN}                # a fact of the current hook call, binds variables
         | {"exists": PATTERN}             # some earlier event in the session
         | {"since": [PATTERN, PATTERN]}   # first happened after the latest second, or the session start if none
         | {"before": [PATTERN, PATTERN]}  # first happened before the earliest second
         | {"holds": PATTERN}              # initiated and not yet terminated (Task 3 table)
         | {"probe": NAME, "args": [ARG...]}
         | {"fn": "plugin/rules/fns.py:NAME"}
PATTERN := {"fact": NAME, "args": [ARG...]}   # args may be omitted for arity 0
ARG     := "B" (variable, starts uppercase) | "_" | "literal" | {"glob": "handoffs/*.md"}
```

`explain` renders, for example, the memory-close rule as: "fires when the call closes B, the close doesn't decline B, and no memory save and no typed decline happened since B was claimed, and the hub is up".

- [ ] **Step 1: Write the failing tests.**

```python
def test_unknown_fact_refused(self):
    self.assertIn("unknown fact: closd", cond.problems({"now": {"fact": "closd", "args": ["B"]}}, {}, ROOT))

def test_arity_checked(self):
    self.assertIn("fact claimed takes 1 argument, got 0",
                  cond.problems({"now": {"fact": "claimed"}}, {}, ROOT))

def test_fn_must_exist(self):        # temp plugin root with plugin/rules/fns.py holding def ok(...)
    self.assertEqual(cond.problems({"fn": "plugin/rules/fns.py:ok"}, {}, tmp_root), [])
    self.assertIn("fn plugin/rules/fns.py:nope doesn't exist", cond.problems({"fn": "plugin/rules/fns.py:nope"}, {}, tmp_root))

def test_fn_outside_rules_fns_refused(self): ...
def test_unknown_probe_refused(self): ...
def test_variable_in_since_must_be_bound_by_now(self):
    tree = {"since": [{"fact": "saved_memory"}, {"fact": "claimed", "args": ["B"]}]}
    self.assertIn("variable B is never bound by a now pattern", cond.problems(tree, {}, ROOT))

def test_explain_memory_close(self):
    self.assertEqual(cond.explain(MEMORY_CLOSE_TREE), EXPECTED_SENTENCE)

def test_explain_has_no_semicolon_or_em_dash(self): ...
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_cond.py`. Expected: `No module named 'rulesys.cond'`.

- [ ] **Step 3: Implement `plugin/rulesys/cond.py`.** `fn` resolves by path under `fn_root` and loads with `importlib.util.spec_from_file_location`. It never imports by package name.

- [ ] **Step 4: Run and see them pass.** Run `bash lib/tests/rules-unit.test.sh`, the whole runner, so Task 1 stays green.

- [ ] **Step 5: Commit.** `git commit -m "Add conditions as data with a plain-words printer"`

---

### Task 3: Fact layer over the event log

The facts come from `plugin/checks/01-event-log.py` lines, event-calculus style. Parsing reuses check 32's rules (`closed_ids`) and `plugin/spine/shellwords.py`, so the spike's 3 parsing shortcuts don't come back.

**Files:**
- Create: `plugin/rulesys/facts.py`, `lib/tests/rules/test_facts.py`
- Modify: `plugin/memory/save.py` (add a public `decline_times`)

**Interfaces:**
- Consumes: `cond.FACTS` (Task 2). `memory.save.is_decline(text) -> bool` and `memory.save.WRITE_TOOLS`. `shellwords.commands(shellwords.marked_tokens(cmd))`.
- Produces:
  - `event_log_base(cwd: str) -> str | None`. It loads `plugin/checks/01-event-log.py` by path, as `dispatch.run_listen` does, and returns `os.path.join(log_dir(), sha1(common_dir(cwd))[:16])`.
  - `read_events(base: str, session_id: str) -> list[dict]`. It reads `base + ".jsonl.1"` then `base + ".jsonl"`. Lines are filtered by session with a substring test before `json.loads`. Unparsable lines are skipped. Output is in `seq` order.
  - `bash_facts(command: str) -> list[tuple[str, tuple]]`, the facts one Bash command states: `claimed`, `closed`, `declined_close`.
  - `class FactBase(events, payload, root, transcript=None, deadline=None)` with
    - `now(pattern, b: dict) -> list[dict]`, bindings from the current payload.
    - `occurrences(pattern, b: dict) -> list[tuple[str, int, dict]]`, as `(time, seq, bindings)` for past events. The current call is left out by `tool_use_id`.
    - `holds(pattern, b: dict) -> bool`
  - In `plugin/memory/save.py`: `decline_times(transcript_path: str, deadline: float | None = None) -> list[str]`, the ISO times of assistant entries that decline, built from the existing `_entries` and `_declines`.

**Fact derivations:**

| Fact | From | Rule |
|---|---|---|
| `session_started` | SessionStart | current event only |
| `claimed(B)` | PreToolUse Bash, `agent_id` null | `bd update … B … --claim` in any simple command, after stripping `VAR=x` prefixes |
| `closed(B)` | PreToolUse Bash | ids per check 32's `closed_ids` |
| `declined_close(B)` | same close | every `--reason`/`-r`/`--reason=` value is a decline |
| `saved_memory` | PreToolUse of a tool equal to or ending in `__` plus a `WRITE_TOOLS` name, any agent | counts unless a later PostToolUse with the same `tool_use_id` has `failed` or a PostToolUseFailure follows. A missing Post counts as saved. |
| `declined_text` | side source, transcript | one fact per `decline_times()` entry, read only when a condition names it, memoised per `FactBase` |
| `skill_called(S)` | PreToolUse Skill | `S` is `tool_input.skill` |
| `edited(P)` | PreToolUse Edit, Write, MultiEdit, NotebookEdit | `P` is the target made relative to `root`. A `{"glob"}` arg matches with `fnmatch`. |
| `compacted` | PreCompact | Task 6 makes the log record it |

Event-calculus terminations for `holds`: `claimed(B)` ends at `closed(B)`. `edited(P)` ends at `compacted`. Other facts never end. Order is `(time, seq)`, so transcript facts, which carry only a time, sort among log events.

- [ ] **Step 1: Write the failing tests.** Each builds a log in a temp `LOOM_EVENT_LOG_DIR` through `01-event-log.py`'s own `append()`, so the format can't drift.

```python
def test_claim_behind_cd_prefix(self):
    self.assertIn(("claimed", ("loom-1",)), facts.bash_facts("cd /x/.worktrees/w && bd update loom-1 --claim"))

def test_claim_in_subshell(self):
    self.assertIn(("claimed", ("loom-1",)), facts.bash_facts("(bd update loom-1 --claim)"))

def test_mixed_reasons_decline_neither(self):
    f = facts.bash_facts('bd close a-1 b-2 --reason "Memory: nothing to save, x" --reason "done"')
    self.assertNotIn(("declined_close", ("a-1",)), f)
    self.assertNotIn(("declined_close", ("b-2",)), f)

def test_worker_claim_is_not_a_claim(self): ...           # agent_id set
def test_failed_save_does_not_count(self): ...            # Post with failed: true
def test_pending_save_counts(self): ...                   # Pre with no Post
def test_since_falls_back_to_session_start(self): ...
def test_since_uses_latest_claim(self): ...               # claim, save, claim again: since is False
def test_holds_claimed_ends_at_close(self): ...
def test_current_call_left_out(self): ...                 # the payload's tool_use_id is in the log already
def test_other_sessions_ignored(self): ...
def test_declined_text_read_only_when_asked(self): ...    # transcript path unreadable, no condition names it, no error
def test_decline_times_from_transcript(self): ...         # in lib/tests/memory/test_save.py style fixture
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_facts.py`.

- [ ] **Step 3: Implement `facts.py` and `save.decline_times`.** Copy check 32's `closed_ids` logic into `bash_facts`, since a digit-prefixed check file can't be imported by name. Add a comment pointing at `plugin/checks/32-memory-close.py:closed_ids`.

- [ ] **Step 4: Run and see them pass.** Run `bash lib/tests/rules-unit.test.sh && bash lib/tests/memory-unit.test.sh`.

- [ ] **Step 5: Commit.** `git commit -m "Derive rule facts from the event log"`

---

### Task 4: Evaluator, probes and the fn escape hatch

**Files:**
- Create: `plugin/rulesys/probes.py`, `plugin/rules/fns.py`, `plugin/rulesys/engine.py` (evaluation half), `lib/tests/rules/test_eval.py`

**Interfaces:**
- Consumes: `cond` (Task 2), `FactBase` (Task 3), `memory.hub.status(proc=...)`, `memory.gate.proc_dir()`, `memory.gate.RECALL_MIN_S`.
- Produces:
  - `probes.Probe(fn, arity: int, limit_s: float, watch_safe: bool, words: str)`, a namedtuple.
  - `probes.PROBES: dict[str, Probe]` holding `hub_up`, `hub_down`, `hub_not_set_up`, `proxy_fallback`, `proxy_fallback_only` (watch-safe, limit 1.0 s, sharing one cached `hub.status`), `recall_budget_short` (watch-safe), and `hub_restarted`, `recall_found(B)`, `bug_bead(B)` (not watch-safe).
  - `probes.call(name: str, args: list, ctx, cache: dict, watch: bool) -> bool | None`. It returns `None` for unknown when the probe isn't watch-safe in watch mode, overruns its limit (run in a daemon thread with `join(limit_s)`) or raises. Each probe runs at most once per hook call, keyed by name and args in `cache`.
  - `engine.Ctx(event: str, payload: dict, root: str, repo_key: str, start: float)`, a dataclass.
  - `engine.Decision(rule: str, mode: str, fired: bool | None, bindings: list[dict], why: str)`
  - `engine.evaluate(rec: dict, ctx: Ctx, fb: FactBase, cache: dict) -> Decision`

Three-valued logic: `all` is False if any part is False, else None if any is None. `any` is the mirror of that. `not None` is None. A rule fires when some binding from its `now` patterns makes the tree True. It reads unknown when none is True and some are None. `fn` loads `plugin/rules/fns.py` by path and calls `fn(fb, bindings, ctx) -> bool | None`. `plugin/rules/fns.py` holds a docstring stating that contract and no functions yet.

- [ ] **Step 1: Write the failing tests.**

```python
def test_memory_close_fires_without_save(self):
    d = engine.evaluate(CLOSE_REC, ctx_for("bd close loom-1"), fb_with(["bd update loom-1 --claim"]), {})
    self.assertIs(d.fired, True)
    self.assertEqual(d.bindings, [{"B": "loom-1"}])

def test_memory_close_passes_after_save(self): ...
def test_unknown_propagates(self):           # probe not watch-safe in watch mode
    self.assertIsNone(engine.evaluate(rec_with_probe("recall_found"), ctx, fb, {}).fired)

def test_hung_probe_is_unknown_within_limit(self):
    t0 = time.monotonic()
    self.assertIsNone(probes.call("slow", [], ctx, {}, watch=True))   # test registers a sleeping probe with limit 0.2
    self.assertLess(time.monotonic() - t0, 0.5)

def test_probe_called_once_per_hook_call(self): ...
def test_fn_hatch_called_with_bindings(self): ...   # temp plugin root with plugin/rules/fns.py
def test_raising_fn_reads_unknown(self): ...
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_eval.py`.

- [ ] **Step 3: Implement.** Probes never call `recovery.recover()` or any other function that changes state. The hub probes read `hub.status(proc=gate.proc_dir())` once and share it through `cache`.

- [ ] **Step 4: Run and see them pass.** Run `bash lib/tests/rules-unit.test.sh`.

- [ ] **Step 5: Commit.** `git commit -m "Evaluate rule conditions with probes and the fn hatch"`

---

### Task 5: Watch mode and the dispatcher hook

Implements loom-REQ-68@1: "When a rule moves into the rules system, the LOOM WORKFLOW shall log what the rule would decide without blocking, until its decisions match the check it replaces." Builds the forbid path for loom-REQ-66@1: "When an action reaches a hook boundary that a rule forbids, the LOOM WORKFLOW shall block the action." Every block follows loom-REQ-64@1 (quoted in Global Constraints).

**Files:**
- Create: `plugin/rulesys/watch.py`, `lib/tests/rules/test_watch.py`, `lib/tests/rules/test_dispatch_rules.py`
- Modify: `plugin/rulesys/engine.py` (add `run`), `plugin/spine/dispatch.py` (`run_tool_event`, `run_session_start`), `plugin/spine/exceptions.py:168` (`_known`)

**Interfaces:**
- Consumes: `evaluate`, `Ctx`, `Decision` (Task 4). `ruleset.load_all`, `ruleset.render` (Task 1). `facts.event_log_base`, `facts.read_events` (Task 3).
- Produces:
  - `watch.path(base: str) -> str`, which is `base + ".watch.jsonl"`.
  - `watch.write(base: str, line: dict) -> None`, an O_APPEND write with mode 0600.
  - `watch.stats(base: str) -> dict[str, dict]`, rule id to `{"firings": int, "disagreements": int, "unknown": int}`.
  - `python3 -I plugin/rulesys/watch.py stats <repo-cwd>` prints one line per rule.
  - `engine.Verdict(block: tuple[str, str] | None, contexts: list[str], decisions: list[Decision])`, where `block` is `(rule_id, line)`.
  - `engine.BOUNDARY = {"PreToolUse": "tool", "PreCompact": "compact", "SessionStart": "session-start", "Stop": "stop", "SubagentStop": "subagent-stop"}`
  - `engine.run(event: str, payload: dict, root: str, repo_key: str, outcomes: dict[str, str], budget_s: float = 2.0) -> Verdict`

**Watch lines.** One `kind: "rule"` line per evaluated record: `time`, `session_id`, `rule`, `mode`, `at`, `fired` (true, false or null), `bindings`, `why` (the `cond.explain` text), `replaces`, `old` (the replaced check's outcome, or `"not-run"`). Then one `kind: "compare"` line per old check that at least one `forbid` record replaces: `check`, `old` (`deny` or `pass`), `new` (`deny` when any replacing forbid record fired, `pass` when all were False, else `unknown`), `rules_fired`, `agree` (bool, or null when `new` is unknown). Lines carry no command text and no payload fields besides `session_id`.

A comparison is per check, not per rule, because one check can carry several rules. Check 32 holds both `memory-down-block` and `memory-close-save`. `stats()` counts a rule's firing as a disagreement when its compare line has `agree: false`.

**Dispatcher wiring.** In `run_tool_event`, collect `outcomes[c.name] = outcome` in the loop. After the loop and before the `LISTEN_EVENTS` return, call `_rules(event, payload, st, outcomes)`. That calls `engine.run` inside `try`, sends exceptions to `_err(st.repo_key, "_rules", ...)` and returns an empty `Verdict` on failure. The plugin root goes on `sys.path` with `append`, so `plugin/spine/rules.py` keeps the name `rules`. When no check denied and `verdict.block` is set on PreToolUse, check `_granted(st, payload, rule_id)` as for a check, then deny through the existing `DENY_MAIN`/`DENY_WORKER` path with `deny_name = rule_id`. The block line is `ruleset.render(rec, **bindings)`, so it carries `{route}` or `{pointer}`, and `with_footer()` adds the bead line. In `run_session_start`, call `_rules("SessionStart", ...)` after the check loop and add `verdict.contexts` to `texts`. `exceptions._known` also accepts any id in `ruleset.load_all()`, so `loom exception <rule-id>` works.

- [ ] **Step 1: Write the failing tests.**

```python
# test_watch.py
def test_watch_rule_never_blocks(self):
    v = engine.run("PreToolUse", close_payload("loom-1"), REPO, "k", {"memory-close": "deny"})
    self.assertIsNone(v.block)

def test_watch_line_side_by_side(self):
    line = rule_lines()[0]
    self.assertEqual((line["rule"], line["fired"], line["old"]), ("memory-close-save", True, "deny"))
    self.assertEqual(compare_lines()[0]["agree"], True)

def test_watch_log_mode_0600(self): ...
def test_watch_line_has_no_command_text(self):
    self.assertNotIn("bd close", open(watch.path(base)).read())

def test_stats_counts_disagreement(self): ...
def test_over_budget_returns_empty_verdict(self): ...

# test_dispatch_rules.py, through dispatch.main() with a fixture LOOM_RULES_DIR
def test_enforce_forbid_denies_with_route_pointer_footer(self):
    rc, err = run_dispatch("PreToolUse", close_payload("loom-1"))
    self.assertEqual(rc, 2)
    self.assertIn("Loom check fixture-close blocked this.", err)
    self.assertIn("ROUTE-TEXT", err)
    self.assertIn("file a bead", err)

def test_engine_crash_fails_open(self):       # fixture rules dir with a broken JSON
    rc, err = run_dispatch("PreToolUse", close_payload("loom-1"))
    self.assertEqual((rc, err), (0, ""))
    self.assertIn("_rules", hooks_log_errors())

def test_rule_exception_grant_lets_call_through(self): ...
def test_exceptions_known_accepts_rule_id(self): ...
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh`.

- [ ] **Step 3: Implement** `watch.py`, `engine.run`, the dispatcher changes and `_known`.

- [ ] **Step 4: Run the tests and the spine suite.** `bash lib/tests/rules-unit.test.sh && bash lib/tests/spine-unit.test.sh && bash lib/tests/spine-dispatch.test.sh && bash lib/tests/deny-guidance.test.sh && bash lib/tests/spine-latency.test.sh`. Expected: all pass, latency median within its existing bound.

- [ ] **Step 5: Commit.** `git commit -m "Run rule records in watch mode beside the old checks"`

---

### Task 6: PreCompact, the oblige path and the handoff rule

Implements loom-REQ-67@1: "When a SESSION reaches a hook boundary with a required action still undone, the LOOM WORKFLOW shall hold the boundary until the action is done." The block follows loom-REQ-64@1 (quoted in Global Constraints). The rule ships in `mode: watch` under loom-REQ-68@1 (quoted in Task 5). It has no old check, so it leaves watch only on Frank's yes after he reviews its watch log.

**Ruling after planning (spec, "Calls made while planning step 1"):** never block auto compaction. The input's `trigger` field tells manual from auto. On `manual` the rule may block. On `auto` it performs instead, writing the generated state view to stdout for the summary, and logs the missed duty. Add a test that an `auto` PreCompact with the duty unmet exits 0. The Stop-side firing near the context limit is a step-2 follow-up, not this task.

**Files:**
- Create: `plugin/rules/compaction.json`, `lib/tests/rules/test_compact.py`
- Modify: `plugin/spine/registry.py:9-14` (`EVENTS`, `LISTEN_EVENTS`), `plugin/hooks/hooks.json`, `plugin/checks/01-event-log.py` (header `event:` line, `target()`), `plugin/rulesys/engine.py` (oblige refusals), `plugin/spine/dispatch.py`, `lib/tests/spine-manifest.test.sh:26`, `lib/tests/spine/test_event_log.py:26` (`ALL`)

**Interfaces:**
- Consumes: `engine.run`, `Verdict` (Task 5).
- Produces:
  - `registry.EVENTS` gains `"PreCompact"`. `registry.LISTEN_EVENTS = ("Stop", "SubagentStop", "PreCompact")`, so plain checks only listen there.
  - `engine.GIVE_UP = 2`
  - `engine.refusals_path(repo_key: str) -> str`, which is `os.path.join(log.state_dir(repo_key), "oblige.json")`, mode 0600.
  - An `oblige` record in enforce mode that fires refuses the boundary while its consecutive refusal count for `(session_id, rule)` is under `GIVE_UP`. The third try passes and writes a watch line with `"gave_up": true`. The count resets when the rule doesn't fire.
  - `hooks.json` gains `"PreCompact": [{"matcher": "manual|auto", "hooks": [{"type": "command", "command": "python3 -I \"${CLAUDE_PLUGIN_ROOT}/spine/dispatch.py\" PreCompact", "timeout": 60}]}]`.
  - `01-event-log.target()` returns `payload["trigger"]` for PreCompact and never reads `custom_instructions`.

**Dispatcher.** In `run_tool_event`, handle PreCompact's verdict before the `LISTEN_EVENTS` return. When `verdict.block` is set, return `2, "", with_footer(line, rule_id, line, payload, st.root)`. Otherwise return `0, "", ""`. Plain-check denies and contexts on PreCompact stay dropped.

**The record** (`plugin/rules/compaction.json`, area `compaction`, title "Compaction rules"):

| Field | Value |
|---|---|
| `id` | `handoff-before-compact` |
| `statement` | "A session writes a handoff note before it compacts." |
| `duty` / `level` / `mode` | `oblige` / `block` / `watch` |
| `boundary` | `[{"at": "compact", "tool": null, "match": null}]` |
| `condition` | `{"not": {"since": [{"fact": "edited", "args": [{"glob": "handoffs/*.md"}]}, {"fact": "compacted"}]}}` |
| `route` | "Write what's merged, pushed, claimed and in flight to a handoffs/ note, then compact again." |
| `pointer` | "docs/reference/compaction-rules.md" |
| `why` | "On 2026-12-14 a session compacted with a stale handoff note and lost track of its state." |
| `portable` | `false`, since the `handoffs/` folder is loom's own layout |
| `requirements` | `["loom-REQ-67"]` |
| `messages.main` | "Write a handoff note before compacting. {route} Rules: {pointer}." |

- [ ] **Step 1: Write the failing tests.**

```python
def test_precompact_registered(self):
    self.assertIn("PreCompact", registry.EVENTS)

def test_custom_instructions_never_logged(self):
    dispatch_main("PreCompact", {"trigger": "manual", "custom_instructions": "SECRET-WORDS", ...})
    for f in all_files_under(tmp_home, events_dir):
        self.assertNotIn("SECRET-WORDS", open(f).read())

def test_handoff_rule_in_watch_never_blocks(self): ...       # rc 0, watch line fired True
def test_handoff_written_since_session_start_passes(self): ...
def test_handoff_before_last_compaction_does_not_count(self): ...

def test_enforce_oblige_refuses_twice_then_gives_up(self):   # fixture record copy with mode enforce
    rcs = [run_compact() for _ in range(3)]
    self.assertEqual(rcs, [2, 2, 0])
    self.assertTrue(last_watch_line()["gave_up"])

def test_refusal_count_resets_when_rule_passes(self): ...
def test_oblige_block_has_route_and_footer(self): ...
def test_plain_check_deny_on_precompact_is_dropped(self): ...
```

Then update `lib/tests/spine-manifest.test.sh:26` to expect `PreCompact` in the sorted list, and `ALL` in `lib/tests/spine/test_event_log.py:26`.

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_compact.py && bash lib/tests/spine-manifest.test.sh`.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run and see them pass.** `bash lib/tests/rules-unit.test.sh && bash lib/tests/spine-unit.test.sh && bash lib/tests/spine-manifest.test.sh && bash lib/tests/spine-check-headers.test.sh`.

- [ ] **Step 5: Commit.** `git commit -m "Register PreCompact and watch the handoff-before-compact rule"`

---

### Task 7: The memory area's 10 records, with messages from the records

Implements loom-REQ-65@1 (quoted in Task 1) for the memory area. All 10 records ship in `mode: watch` under loom-REQ-68@1 (quoted in Task 5). Checks 25, 30, 31 and 32 keep every decision. Only their wording moves to the records.

**Files:**
- Create: `plugin/rules/memory.json`, `plugin/memory/rulebook.py`, `lib/tests/rules/test_memory_records.py`
- Modify: `plugin/memory/gate.py`, `plugin/memory/recall.py`, `plugin/memory/recovery.py`, `plugin/checks/30-memory-claim.py`, `plugin/checks/32-memory-close.py`, `lib/tests/fixtures/deny-guidance/scan.py`

**Interfaces:**
- Consumes: `ruleset.load_area`, `ruleset.render` (Task 1). The probe names in Task 4 and the fact names in Task 2.
- Produces: `rulebook.text(rule_id: str, key: str = "main", **kw) -> str`. `rulebook.RECORDS: dict[str, dict]`. It's a plain `from rulesys import ruleset`, since the plugin root is already on the checks' path.

**The records.** Copy `id`, `statement`, `level`, `route`, `pointer`, `requirements` and `messages` word for word from `git show frank/loom-o7zd:plugin/rules/memory.json`, keeping `fragments` on `memory-down-session`. Drop `trigger` and the `condition.text`/`predicate` pair. Set `mode: watch` and `portable: true`, and write a `why` per record. The new fields:

| id | duty | boundary (`at`, tool, match) | replaces | condition, as `cond.explain` reads it |
|---|---|---|---|---|
| `memory-recall` | perform | session-start, tool Bash `command \bbd\s+update\b[^\n]*--claim`, tool Skill | none | hub_up, and the call is a session start, a claim of B or `skill_called("superpowers:brainstorming")`, and recall_found(B) |
| `memory-recall-skipped` | perform | same three | none | hub_up and recall_budget_short |
| `memory-not-set-up` | perform | session-start | none | hub_not_set_up |
| `memory-restarted` | perform | the three above plus tool Bash `command \bbd\s+close\b` | none | hub_restarted |
| `memory-down-block` | forbid | claim, Skill, close | memory-claim, memory-brainstorm, memory-close (one boundary entry each, `replaces` takes the check of the matching boundary) | the call is a claim of B, a brainstorm or a close of B, and hub_down, and not proxy_fallback_only |
| `memory-down-proxy` | forbid | claim, Skill, close | as above | same call shapes, hub_down and proxy_fallback_only |
| `memory-down-session` | perform | session-start | none | hub_down |
| `memory-proxy-session` | perform | session-start | none | proxy_fallback |
| `memory-bug-researcher` | perform | claim | none | now claimed(B) and bug_bead(B) |
| `memory-close-save` | forbid | close | memory-close | now closed(B), not now declined_close(B), hub_up, not since(saved_memory, claimed(B)), not since(declined_text, claimed(B)) |

For the three-check rows, put `replaces` on each boundary entry (`{"at": "tool", ..., "replaces": "memory-claim"}`). `engine.run` reads `replaces` from the boundary that matched, then from the record.

Each `perform` record's `action` names the function that does the work today: `plugin/memory/recall.py:recall`, `plugin/memory/gate.py:open_hub`, `plugin/memory/recovery.py:instructions` and `plugin/checks/30-memory-claim.py:bug_line`. Task 1's validator resolves the `.py` path from the plugin root.

**The message move.** Port the prototype's diffs (`git diff main...frank/loom-o7zd -- plugin/checks plugin/memory lib/tests/fixtures`). Every literal message in `gate.py` (`SKIPPED`, `NOT_SET_UP`, the restart line), `recall.py` (`HEADER`), `recovery.py` (`instructions`, `down_line`), check 30 (`BUG_LINE`) and check 32 (`DENY`) becomes a `rulebook.text()` call. The `scan.py` change teaches the deny-guidance scanner to read those calls.

- [ ] **Step 1: Write the failing tests.** Port the prototype's `lib/tests/memory/test_rulebook.py` to `lib/tests/rules/test_memory_records.py`, with these changes. Requirement ids are checked against `known_requirements(".claude/rules/requirements.md")`, never the YAML file. The trigger-versus-header test reads `boundary`. Then add:

```python
def test_ten_records_all_watch(self):
    recs = ruleset.load_area(MEMORY_JSON)
    self.assertEqual(len(recs), 10)
    self.assertEqual({r["mode"] for r in recs.values()}, {"watch"})

def test_messages_byte_identical_to_main(self):
    # each rendered message equals the literal it replaced on main, e.g.
    self.assertEqual(rulebook.text("memory-close-save", id="loom-1"),
        'Save what bead loom-1 taught before closing it, with mempalace_add_drawer or '
        'mempalace_kg_add. If nothing is worth keeping, close it with --reason '
        '"Memory: nothing to save, <why>". Rules: .claude/rules/loom-process.md, What to save.')

def test_watch_agrees_with_check_32_on_replayed_closes(self):
    # fixture log: claim, save, close -> old pass, rule fired False
    # fixture log: claim, close       -> old deny, rule fired True
    # fixture log: claim, close with decline reason -> both pass
    ...
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_memory_records.py`.

- [ ] **Step 3: Implement** the records, `rulebook.py` and the message move.

- [ ] **Step 4: Run and see them pass.** `bash lib/tests/rules-unit.test.sh && bash lib/tests/memory-unit.test.sh && bash lib/tests/deny-guidance.test.sh && bash lib/tests/spine-dispatch.test.sh`.

- [ ] **Step 5: Commit.** `git commit -m "Rebuild the memory rules as records in watch mode"`

---

### Task 8: Generated reference pages, freshness gate and the REQ-70 gate

Implements loom-REQ-65@1 (quoted in Task 1) for the docs view, and loom-REQ-70@1: "If a rule neither enforces an action nor generates needed text, then the LOOM WORKFLOW shall keep an open bead against the rule until the rule is removed or made to act."

**Files:**
- Create: `plugin/rulesys/generate.py`, `docs/reference/memory-rules.md`, `docs/reference/compaction-rules.md`, `lib/tests/rules/test_generate.py`, `lib/tests/rules/test_gates.py`, `lib/tests/rules-generated.test.sh`
- Modify: `docs/reference/memory.md` (point at the generated page, as the prototype's commit `53e3094` did)

**Interfaces:**
- Consumes: `ruleset.load_all`, `ruleset.shown`, `ruleset.shown_route` (Task 1). `cond.explain`, `cond.probes_used`, `cond.fns_used` (Task 2). `probes.PROBES[name].words` (Task 4).
- Produces:
  - `generate.render(area: str, rules_dir: str = RULES_DIR) -> str`
  - `generate.doc_path(area: str) -> str`, which is `docs/reference/<area>-rules.md`.
  - CLI `python3 -I plugin/rulesys/generate.py [--write|--check] [AREA...]`. No area means all of them. `--check` exits 1 naming each stale page.
  - `generate.text_consumers(plugin_root: str) -> set[str]`, the rule ids named as the first literal argument of a `rulebook.text(...)` call in any `.py` under `plugin/`, found with `ast`.
  - `generate.req70_problems(records: dict, consumers: set[str], issues_jsonl: str) -> list[str]`

**Page shape.** Start from the prototype's `generate.py`. Per rule: statement, `why`, duty, level, mode, boundaries, the condition in plain words from `cond.explain`, route, pointer, requirements and each message as `shown()`. A closing "Probes and escape hatches" section lists every probe the area uses with its `words` and every `fn` use. The page's first line is the "Generated by" comment.

**REQ-70 rule.** A record passes when `ruleset.enforces(rec)` is true or its id is in `text_consumers()`. Otherwise it needs `bead`. The bead's line in `.beads/issues.jsonl` must exist with `status` other than `closed`. The test reads that file and never runs `bd`.

- [ ] **Step 1: Write the failing tests.**

```python
# test_generate.py
def test_page_lists_condition_in_words(self):
    self.assertIn(cond.explain(rec["condition"]), generate.render("memory"))

def test_page_lists_probes_used(self): ...
def test_check_exits_1_when_stale(self): ...        # temp copy of docs dir via a doc_root parameter
def test_generated_prose_has_no_em_dash_or_semicolon(self): ...

# test_gates.py
def test_guide_record_without_bead_fails(self):
    self.assertEqual(generate.req70_problems({"g": guide_rec()}, set(), issues),
                     ["g: does nothing and names no open bead (loom-REQ-70)"])

def test_guide_record_with_open_bead_passes(self): ...
def test_guide_record_with_closed_bead_fails(self): ...
def test_unknown_bead_fails(self): ...
def test_text_consumer_needs_no_bead(self): ...
def test_live_records_pass_req70(self):
    recs = ruleset.load_all()
    self.assertEqual(generate.req70_problems(recs, generate.text_consumers(PLUGIN), ISSUES), [])
```

`lib/tests/rules-generated.test.sh` runs `python3 -I plugin/rulesys/generate.py --check` and `python3 -I -c` over `ruleset.load_all()` with `known_requirements`. It fails on any problem and prints the fix command.

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_generate.py && bash lib/tests/rules-generated.test.sh`.

- [ ] **Step 3: Implement.** Then run `python3 -I plugin/rulesys/generate.py --write` to make both pages.

- [ ] **Step 4: Run and see them pass.** `bash lib/tests/rules-unit.test.sh && bash lib/tests/rules-generated.test.sh && bash lib/tests/docs-mkdocs-strict.test.sh`.

- [ ] **Step 5: Commit.** `git commit -m "Generate the rules reference pages and gate them"`

---

### Task 9: Event-log retention by active days

Implements loom-REQ-69@1: "While work is set aside, the LOOM WORKFLOW shall keep that work's recorded history, however long it is set aside."

**Files:**
- Create: `plugin/rulesys/retention.py`, `plugin/checks/03-event-retention.py`, `lib/tests/rules/test_retention.py`
- Modify: `plugin/checks/01-event-log.py:202-208` (`append`: rotate only when `.jsonl.1` is absent), `lib/tests/spine/test_event_log.py` (its rotation test)

**Interfaces:**
- Consumes: `facts.event_log_base` (Task 3), `watch.path` (Task 5).
- Produces:
  - `retention.KEEP_DAYS = 30`
  - `retention.active_days(lines: list[dict]) -> list[str]`, the distinct UTC dates (`time[:10]`), newest first.
  - `retention.prune(base: str, open_ids: set[str], keep_days: int = KEEP_DAYS, lock_wait_s: float = 2.0) -> PruneResult(kept: int, dropped: int, skipped: bool)`

**Keep rule.** Read `base.jsonl.1` then `base.jsonl`. Keep a line when any of these hold:

- its date is among the newest `keep_days` active days
- it's unparsable
- its session also holds a line whose `target` names an id in `open_ids` as a whole word

Write the kept lines to a temp file, mode 0600, in the same folder. Then `os.replace` it onto `base.jsonl` and remove `.jsonl.1`, all under the `base.seq` flock that `01-event-log.append` takes. If the lock isn't had within `lock_wait_s`, return `skipped=True` and change nothing. Run the same rule over `watch.path(base)`, where a line names a bead through `bindings`.

**Rotation.** `01-event-log.append` today runs `os.replace(path, path + ".1")` at `plugin/checks/01-event-log.py:206`, which overwrites the previous `.1` and drops its events whatever they're about. After this task it rotates only when `.1` doesn't exist. Otherwise it keeps appending until retention folds `.1` back in.

**The check.** `03-event-retention.py` declares `event: SessionStart`, `fail: open`, `priority: 95` and `reason`/`added` headers. It runs `bd list --status open,in_progress,blocked,deferred --json --limit 0` in `LOOM_REPO_ROOT` with a 3 s timeout. Any bd failure, timeout or non-list output skips pruning. It prints nothing and exits 0 on every path.

- [ ] **Step 1: Write the failing tests.**

```python
def test_counts_active_days_not_calendar_days(self):
    lines = days(["2026-01-01"] * 3 + ["2026-07-01"])   # six idle months
    self.assertEqual(retention.active_days(lines), ["2026-07-01", "2026-01-01"])

def test_keeps_last_30_active_days_after_long_idle(self):
    # 31 active days in January, then nothing for six months
    r = retention.prune(base, open_ids=set())
    self.assertEqual(dates_left(), jan_days[1:])

def test_never_prunes_open_work(self):
    # day 1 session claims loom-7 (open), then 40 newer active days
    retention.prune(base, open_ids={"loom-7"})
    self.assertTrue(any("loom-7" in (l.get("target") or "") for l in read_log()))

def test_keeps_whole_session_of_open_work(self): ...
def test_closed_work_goes_after_30_active_days(self): ...
def test_skips_when_lock_held(self): ...
def test_output_mode_0600(self): ...
def test_watch_log_pruned_by_bindings(self): ...
def test_check_skips_when_bd_fails(self):           # PATH with a fake bd that exits 1
    run_check()
    self.assertEqual(read_log(), before)

def test_rotation_never_overwrites_dot_1(self): ...  # in test_event_log.py
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_retention.py && bash lib/tests/spine-unit.test.sh`.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate once.** `script/test`. Expected: the closing summary lists no failed files. Run one suite at a time per repo.

- [ ] **Step 5: Commit.** `git commit -m "Keep the event log for 30 active days and all open work"`

---

## Out of this plan

These come in later plans, per the spec's migration order:

- Step 2: the other enforced checks as records, and promoting records to `enforce`. Promotion needs 20 firings with zero disagreements, or Frank's yes. Stop and SubagentStop `oblige` enforcement, `perform` enforcement through `action`, and seeding facts older than the log from one `bd` call.
- Step 3: prose-only `guide` records and generated sections in the rules files.
- Step 4: the handoff state view and the compaction duties.
- Step 5: the record guard.
- Events about an active exploration, which retention can't link to its exploration yet.
