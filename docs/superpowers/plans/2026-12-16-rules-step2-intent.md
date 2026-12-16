# Rules Step 2, Intent Area Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the intent area's three non-guard checks (15, 16 and 20) into watch-mode rule records, add the requirement presentation-format rule as a watch-mode `forbid` record, and generate the intent reference page.

**Architecture:** Five records replace the decision logic of checks 15, 16 and 20, and a sixth carries the new format rule. Their conditions need values the step-1 vocabulary can't carry into a message, such as a spec path or a list of ids. So this plan adds **side facts**: facts known only for the current call, read from the payload or the requirements record by stdlib providers in `plugin/intent/rulefacts.py`. Every record ships `mode: watch`. The old checks keep deciding, and their text now renders from the records byte for byte.

**Tech Stack:** Python 3 stdlib only. bash runners under `lib/tests/`, wired into `script/test`. `yq` v4 reads the requirements record, as `plugin/intent/record.py` already does.

**Spec:** `docs/superpowers/specs/2026-12-15-rules-system-design.md`, migration step 2 for the intent area only, plus the presentation-format rule from migration step 4's paragraph (spec lines 151 to 160). Read it with the step-1 plan, `docs/superpowers/plans/2026-12-16-rules-core-step1.md`, whose interfaces this plan reuses.

## Global Constraints

- Claude Code installs only `plugin/`. Test every runtime path from a plugin-only copy, as `InstalledLayoutTest` in `lib/tests/rules/test_memory_records.py:776` does.
- Nothing under `plugin/` imports from `hooks/`, `lib/` or `scripts/`. `plugin/` is stdlib-only Python.
- Tests never touch live `~/.loom` or `.git/loom`. A runner sources `lib/tests/live-state-guard.sh`, then exports a temp `HOME`, because `ruleset.load_area` writes its cache under `$HOME/.loom/cache/rules` (`plugin/rulesys/ruleset.py:285`).
- Never read or name the requirements record path (`.claude/` plus `requirements.yaml`) in any Bash command. A guard locks the session. Python test fixtures may build a temp record. Read REQ texts from `.claude/rules/requirements.md`.
- Every record ships `mode: watch` (loom-REQ-68@1: "When a rule moves into the rules system, the LOOM WORKFLOW shall log what the rule would decide without blocking, until its decisions match the check it replaces.").
- Every block carries the record's route or pointer and the `with_footer()` bead line (loom-REQ-64@1: "When a LOOM WORKFLOW check blocks an action, the LOOM WORKFLOW shall tell the agent how to do what it was trying to do or where to read the rules, and how to file a bead if it believes the block is wrong.").
- Each check's output stays byte-identical to main. Main is `0fdd6bb` or later.
- A side fact's bindings carry ids, paths, counts and fixed phrases only. Never file content, question text or prompt text. Watch lines log bindings (`plugin/rulesys/engine.py:428-433`).
- The out-of-scope checks stay untouched: `05-loom-state-guard`, `05-loom-state-restore*`, `05-record-owner-reply`, `10-intent-apply-gate`, and `plugin/intent/gate.py`.
- Prose in docs, records and messages: no em dashes, no semicolons, contractions, sentences of 25 words or fewer.
- Run one suite per repo at a time. Commit messages carry no `Co-Authored-By` or `Claude-Session` trailer.

## Which checks carry rules

- **15-intent-delta-first** carries two rules. One refuses `superpowers:writing-plans` while delta ids are unanswered. The other refuses it while the record can't be read (fail closed, `plugin/checks/15-intent-delta-first.py:37-43`). Two `forbid` records, both replacing `intent-delta-first`, compared per check as step 1 does for check 32.
- **16-askuserquestion-option-cap** carries one rule, the two-option cap. One `forbid` record. It belongs to the ask contract more than to intent. It lands here because the brief scopes it to this area.
- **20-intent-candidates** carries two rules, the session-id line and the waiting-candidates line. Two `perform` records at session start, `level: context`, with `replaces: "intent-candidates"` so watch lines show the old outcome beside them.

## The format rule's enforcement surface

**Chosen: PreToolUse on Write, Edit and MultiEdit under `docs/superpowers/specs/*.md`, firing only when the call changes the `## Requirements delta` section.**

The format exists so Frank can decide each item from what it says. The delta section is what he reads before the yes/no (`plugin/rules/sections/15-intent-capture.md`, The Requirements delta). So the rule has to fire before he reads it. The 15-intent-delta-first gate fires at `superpowers:writing-plans`, after the yes/no is taken, which is too late to protect the decision. Firing only on a changed delta keeps legacy specs editable. The 2026-12-15 spec's own delta doesn't use the settled item format, and it must not block unrelated edits.

## Review Focus

1. **A legacy spec edited outside its delta.** The 2026-12-15 spec fails the new format. An edit to another section must not fire. Pinned in Task 4.
2. **A hung or missing `yq`.** A hung one must leave the call on time with the old check's answer, the side fact reading unknown. A missing one makes check 15 deny, and `delta-needs-readable-record` must fire too, so they agree. Pinned in Tasks 2 and 3.
3. **Content in a payload.** A Write's body and an AskUserQuestion's question text must reach no watch line. Pinned in Tasks 3 and 4.
4. **A guest repo with a record.** Check 20 stays silent there (`plugin/checks/20-intent-candidates.py:29`), so both session-start records must read False. Pinned in Task 3.
5. **A broken `plugin/rules/intent.json` in an install.** Check 16 must fail open, check 20 must stay silent, and check 15 must still pass every other skill before it imports anything. Pinned in Task 3.

---

## File map

| Path | Responsibility |
|---|---|
| `plugin/intent/rulefacts.py` | Side-fact providers for the intent records. Loads its siblings by path. |
| `plugin/intent/rulebook.py` | `text(rule_id, key, **kw)` over `plugin/rules/intent.json`. |
| `plugin/intent/delta.py` | Gains `MAX_IDS`, `summary`, `error_line`, `section`. |
| `plugin/intent/candidates.py` | Gains `names_shown`. `message` renders through the rulebook. |
| `plugin/rules/intent.json` | The six intent records. |
| `plugin/rulesys/cond.py` | Side facts in `FACTS`, `PHRASES`, `NOW_ONLY`. |
| `plugin/rulesys/facts.py` | `SIDE_FACTS`, `side_provider`, `FactBase.side`, `FactBase.unknown`. |
| `plugin/rulesys/engine.py` | `state` through `Ctx`, `run` and the fact base. Unknown side facts. |
| `plugin/rulesys/generate.py` | A side-fact list on each page. |
| `plugin/spine/dispatch.py` | `_rules` passes `state=st.name`. |
| `plugin/checks/15-…`, `16-…`, `20-…` | Text from the records. Decisions unchanged. |
| `lib/tests/rules/emitscan.py` | The emit scan, moved out of `test_memory_records.py` and parametrized. |
| `lib/tests/rules/test_side_facts.py`, `test_intent_records.py`, `test_delta_format.py` | Unit tests. |
| `lib/tests/intent/test_rulefacts.py` | Provider tests. |
| `docs/reference/intent-rules.md` | Generated page. |

---

### Task 1: Shared intent helpers and side-fact providers

Supports loom-REQ-60@1: "When a brainstorm's design doc is approved, the LOOM WORKFLOW shall bring its Requirements delta to the owner for the yes/no before any plan is written."

**Files:**
- Create: `plugin/intent/rulefacts.py`, `lib/tests/intent/test_rulefacts.py`
- Modify: `plugin/intent/delta.py`, `plugin/intent/candidates.py`, `plugin/checks/15-intent-delta-first.py:25,38-42,56-63`

**Interfaces:**
- Consumes: `delta.spec_for`, `delta.delta_ids`, `delta.unanswered`, `candidates.waiting`, `record.load_path`, `record.RecordError`.
- Produces:
  - `delta.MAX_IDS = 10`, moved from the check.
  - `delta.summary(missing: list, cap: int = MAX_IDS) -> str`, the check's `shown` text: the first `cap` ids joined by `, `, plus ` and <k> more` when cut.
  - `delta.error_line(e: Exception) -> str`, which is `(str(e).splitlines() or ["unknown error"])[0][:150]`.
  - `delta.section(spec_text: str) -> str`, the public name for `_section`.
  - `candidates.names_shown(ids: list, terms: list, cap: int = 10) -> str`, the joined names `message` shows, or `""` when none wait.
  - `rulefacts.WRITING_PLANS = "superpowers:writing-plans"`, `rulefacts.ASK_CAP = 2`.
  - `rulefacts.load_record(root: str, memo: dict) -> tuple[str, object]`, one of `("absent", None)`, `("error", line)` or `("ok", rec)`. A missing file, a missing root or a non-mapping is `absent`. Memoised under `memo["record"]`.
  - Each provider is `fn(payload: dict, root: str, state: str | None, memo: dict) -> list[tuple[str, ...]]`. Every value is a `str`. A provider may raise, which reads as unknown (Task 2).
    - `delta_unanswered` gives `[(spec_rel, summary)]` under exactly check 15's conditions.
    - `record_unreadable` gives `[(error_line,)]` for a writing-plans call whose record exists and fails to load.
    - `options_over_cap` gives `[(str(most), str(ASK_CAP))]` under exactly check 16's conditions.
    - `capture_session` gives `[(session_id,)]` under check 20's conditions: SessionStart, `state == "adopted"`, root set, record `ok`, a non-empty string `session_id`.
    - `candidates_waiting` gives `[(names_shown,)]` under the same conditions when `names_shown` isn't empty. It doesn't need a session id.

`rulefacts.py` loads `delta`, `record` and `candidates` with `importlib.util.spec_from_file_location` under names like `loom_intent_delta`. It never puts `plugin/intent` on `sys.path`, since it runs inside the dispatcher, where that folder's `generate` and `check` would shadow other names.

- [ ] **Step 1: Write the failing tests** in `lib/tests/intent/test_rulefacts.py`. Each builds a temp root with a fixture record and spec, as `lib/tests/intent/test_delta_first.py:94` does.

```python
def test_delta_unanswered_matches_check_15_text(self):
    root = self.repo(rec(("demo-REQ-47", "proposed")))
    self.assertEqual(rulefacts.delta_unanswered(skill_payload(), root, "adopted", {}),
                     [("docs/superpowers/specs/2026-12-03-x-design.md", "demo-REQ-47, demo-REQ-48")])

def test_delta_unanswered_quiet_for_other_skill(self): ...     # []
def test_delta_unanswered_quiet_without_record(self): ...      # []
def test_record_unreadable_gives_the_check_line(self):          # bad YAML
    self.assertEqual(rulefacts.record_unreadable(skill_payload(), root, None, {})[0][0][:30],
                     "can't read the record: ")
def test_record_loaded_once_per_memo(self): ...                 # mock record.load_path, two providers, one call
def test_options_over_cap(self):
    self.assertEqual(rulefacts.options_over_cap(ask([3, 2]), "", None, {}), [("3", "2")])
def test_two_questions_of_two_pass(self): ...                   # []
def test_ask_cap_equals_check_16_cap(self): ...                 # ast-read CAP from plugin/checks/16-…py
def test_capture_session_needs_adopted(self): ...               # state "guest" gives []
def test_candidates_waiting_lists_names(self):
    self.assertEqual(rulefacts.candidates_waiting(start("s1"), root, "adopted", {}),
                     [("demo-REQ-2 and the term FOO",)])
def test_summary_caps_at_ten(self):
    self.assertEqual(delta.summary(["a%d" % i for i in range(12)]),
                     ", ".join("a%d" % i for i in range(10)) + " and 2 more")
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/intent-unit.test.sh`. Expected: `No such file` for `rulefacts.py`.

- [ ] **Step 3: Implement** the helpers and providers. Check 15 now calls `delta.summary`, `delta.error_line` and `delta.MAX_IDS`. `candidates.message` calls `names_shown`. Neither check's output changes.

- [ ] **Step 4: Run and see them pass.** `bash lib/tests/intent-unit.test.sh`. Expected: `OK`, with `test_delta_first.py` and `test_candidates.py` unchanged and green.

- [ ] **Step 5: Commit.** `git add plugin/intent lib/tests/intent plugin/checks/15-intent-delta-first.py && git commit -m "Add side-fact providers for the intent checks"`

---

### Task 2: Side facts in the grammar, the fact layer and the engine

Supports loom-REQ-65@1: "The LOOM WORKFLOW shall generate every statement of a rule from that rule's single record." A side fact binds the values a message names, so the record can render the whole message itself.

The spec's side sources (spec line 107) are read only when a rule asks, and cached. Probes and the `fn` hatch return a bare bool (`plugin/rulesys/probes.py:23`, `plugin/rulesys/engine.py:293-301`), so neither can fill `{Spec}` or `{Missing}`. A side fact can, through the `now` binding the engine already renders from (`engine.py:445`).

**Files:**
- Create: `lib/tests/rules/test_side_facts.py`
- Modify: `plugin/rulesys/cond.py`, `plugin/rulesys/facts.py`, `plugin/rulesys/engine.py`, `plugin/spine/dispatch.py:235-250`, `lib/tests/rules/test_dispatch_rules.py`

**Interfaces:**
- Consumes: the Task 1 providers.
- Produces:
  - `cond.FACTS` gains `delta_unanswered 2`, `record_unreadable 1`, `options_over_cap 2`, `capture_session 1`, `candidates_waiting 1`.
  - `cond.PHRASES` gains, in order call, negated, noun, past:
    - `delta_unanswered`: "the design's Requirements delta has items the record hasn't answered", "every item in the design's Requirements delta is answered", "unanswered delta", "the delta was unanswered"
    - `record_unreadable`: "the requirements record can't be read", "the requirements record reads", "unreadable record", "the record was unreadable"
    - `options_over_cap`: "a question carries more authored options than the cap", "no question carries more authored options than the cap", "over-cap question", "a question went over the cap"
    - `capture_session`: "the session starts in an Adopted repo with a readable record", "the session isn't capturing intent", "capture session start", "capture started"
    - `candidates_waiting`: "the record holds candidates waiting for the owner's yes or no", "no candidates are waiting", "waiting candidates", "candidates were waiting"
  - `cond.NOW_ONLY: frozenset[str]`, those five names. `cond.problems` refuses one outside `now` with `"fact <name> is known only for the current call, so it goes under now"`.
  - `cond.side_facts_used(tree) -> list[str]`, in order, without repeats.
  - `facts.SIDE_FACTS: dict[str, str]`, name to `"plugin/intent/rulefacts.py:<name>"`. Its keys equal `cond.NOW_ONLY`.
  - `facts.SIDE_LIMIT_S = 1.5`
  - `facts.side_provider(name: str) -> callable`, loading `rulefacts.py` by path under `ruleset.PLUGIN` via `cond.plugin_file`, once per process.
  - `facts.FactBase(events, payload, root, transcript=None, deadline=None, state=None)`.
  - `FactBase.side(name: str) -> list[tuple] | None`. It runs the provider in a daemon thread joined for `SIDE_LIMIT_S`. An overrun, a raise or a non-list reads `None`. One call per name per `FactBase`, sharing one `memo` dict across providers.
  - `FactBase.unknown(name: str) -> bool`, true when `side(name)` gave `None`.
  - `FactBase.now` matches a side fact's rows from `side()`. `occurrences` gives `[]` and `holds` gives `False` for one.
  - `engine.Ctx` gains `state: str = ""`. `engine.run(event, payload, root, repo_key, outcomes, budget_s=2.0, starts=None, state=None)` passes it to the fact base.
  - `_Eval.fact` for `now` returns `None` when `fb.unknown(pattern["fact"])`.
  - `dispatch._rules` passes `state=st.name`.

- [ ] **Step 1: Write the failing tests.**

```python
# test_side_facts.py
def test_now_only_fact_refused_under_since(self):
    tree = {"since": [{"fact": "record_unreadable", "args": ["E"]}, {"fact": "compacted"}]}
    self.assertIn("fact record_unreadable is known only for the current call, so it goes under now",
                  cond.problems(tree, {}, PLUGIN))

def test_side_fact_binds_values(self):
    fake = lambda payload, root, state, memo: [("3", "2")]
    with mock.patch.object(facts, "side_provider", return_value=fake):
        fb = facts.FactBase([], ASK, "/r")
        self.assertEqual(fb.now({"fact": "options_over_cap", "args": ["Most", "Cap"]}, {}),
                         [{"Most": "3", "Cap": "2"}])

def test_provider_called_once_per_fact_base(self): ...
def test_raising_provider_reads_unknown(self):           # evaluate(...).fired is None
def test_hung_provider_is_unknown_within_limit(self):    # sleeps 5 s, evaluate returns in under 2 s
def test_state_reaches_the_provider(self): ...           # FactBase(state="adopted")
def test_side_facts_table_matches_now_only(self):
    self.assertEqual(set(facts.SIDE_FACTS), set(cond.NOW_ONLY))
def test_every_side_provider_exists(self): ...           # ast parse of rulefacts.py
def test_side_fact_resolves_from_a_plugin_only_copy(self):
    # copy plugin/ alone, run python3 -I -c from the copy, call FactBase.now on an AskUserQuestion
    # payload with three options, expect [{'Most': '3', 'Cap': '2'}] and facts.__file__ under the copy

# test_dispatch_rules.py
def test_engine_gets_repo_state(self):    # spy like test_engine_gets_each_check_start
    self.assertEqual(seen["state"], "adopted")
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_side_facts.py`.

- [ ] **Step 3: Implement.** `side_provider` never imports by package name. The dispatcher change is one keyword argument.

- [ ] **Step 4: Run and see them pass.** `bash lib/tests/rules-unit.test.sh && bash lib/tests/spine-unit.test.sh && bash lib/tests/spine-dispatch.test.sh && bash lib/tests/spine-latency.test.sh`. Expected: all pass, latency inside its existing bound.

- [ ] **Step 5: Commit.** `git commit -m "Add side facts that bind values from the current call"`

---

### Task 3: The intent records, their rulebook and the message move

Implements loom-REQ-65@1 (quoted in Task 2) for checks 15, 16 and 20, under loom-REQ-68@1 (quoted in Global Constraints). The checks keep every decision. Only their wording moves to the records.

**Files:**
- Create: `plugin/rules/intent.json`, `plugin/intent/rulebook.py`, `lib/tests/rules/emitscan.py`, `lib/tests/rules/test_intent_records.py`
- Modify: `plugin/checks/15-intent-delta-first.py`, `plugin/checks/16-askuserquestion-option-cap.py`, `plugin/intent/candidates.py`, `lib/tests/rules/test_memory_records.py` (import the scan from `emitscan`), `lib/tests/intent-unit.test.sh` and `lib/tests/askuserquestion-option-cap.test.sh` (export a temp `HOME`)

**Interfaces:**
- Consumes: `ruleset.load_area`, `ruleset.render`, `engine.evaluate`, `engine.run(..., state=)`, `facts.FactBase(..., state=)` and the side facts from Tasks 1 and 2.
- Produces:
  - `plugin/intent/rulebook.py`: `INTENT_JSON`, `RECORDS: dict[str, dict]`, `text(rule_id: str, key: str = "main", **kw) -> str`. It appends the plugin root to `sys.path` when absent, as `dispatch._rules` does, then runs `from rulesys import ruleset`.
  - `lib/tests/rules/emitscan.py`: `Scan(root: str, checks: dict, modules: dict, opaque: set)`, with the `Module`, `_assigns` and `is_rulebook_text` helpers moved from `test_memory_records.py:182-331`. `Scan.emitter_args` also treats `deny(...)` and `X.deny(...)` as emitters. No memory check calls `deny`, so the memory scan's results don't change.

**The records.** `plugin/rules/intent.json`, area `intent`, title "Intent rules". Every record has `mode: watch` and `portable: true`.

| id | duty / level | boundary | replaces | condition |
|---|---|---|---|---|
| `delta-answered-before-plan` | forbid / block | tool `Skill` | `intent-delta-first` | `all[now skill_called("superpowers:writing-plans"), now delta_unanswered(Spec, Missing)]` |
| `delta-needs-readable-record` | forbid / block | tool `Skill` | `intent-delta-first` | `all[now skill_called("superpowers:writing-plans"), now record_unreadable(Error)]` |
| `ask-two-options` | forbid / block | tool `AskUserQuestion` | `askuserquestion-option-cap` | `now options_over_cap(Most, Cap)` |
| `capture-session-id` | perform / context | session-start | `intent-candidates` | `now capture_session(Session)` |
| `candidates-come-back` | perform / context | session-start | `intent-candidates` | `now candidates_waiting(Names)` |

Both `perform` records carry `action: "plugin/intent/candidates.py:message"`.

Wording. Each `messages.main` renders to main's text exactly:

| id | statement | route | pointer | messages.main |
|---|---|---|---|---|
| `delta-answered-before-plan` | "A design's Requirements delta gets the owner's yes or no before any plan is written from it." | "Bring each item to the owner in chat, apply the answers to the record with Edit, then retry." | ".claude/rules/loom-process.md, The Requirements delta" | "Take the yes/no on {Spec}'s Requirements delta before writing the plan. {route} Rules: {pointer}. Not in the record yet: {Missing}." |
| `delta-needs-readable-record` | "Loom refuses to start a plan while it can't read the requirements record." | "Fix .claude/requirements.yaml so it loads, then retry." | "docs/reference/intent-record.md in the loom repo" | "The requirements record can't be read: {Error}. {route} Its fields are in {pointer}." |
| `ask-two-options` | "A question put to the owner carries at most two authored options." | "Research more or split the question, then ask again with two options at most." | "the `loom:conventions` skill, The ask contract" | "This question carries {Most} authored options and the cap is {Cap}. A third means it needs research or holds more than one problem, so research more or split it, then ask again with {Cap} at most. Rules: {pointer}." |
| `capture-session-id` | "At session start in an Adopted repo, Loom tells Claude the session id that anchors name." | "" | ".claude/rules/loom-process.md, Capture on the spot" | "Anchors captured in this session name it in `where` as `session {Session}`." |
| `candidates-come-back` | "Requirement candidates the owner hasn't answered come back at the next session start." | "Bring them to the owner at the end of the current task, with each one's exact text." | ".claude/rules/loom-process.md, Capture on the spot" | "Requirement candidates wait for the owner's yes/no: {Names}. {route}" |

`requirements`: `["loom-REQ-60"]` for the two delta records. The other three carry `[]`, since no active REQ covers them. Write a one-sentence `why` per record. Take each from the check's `reason:` header where it has one.

**The message move.**
- Check 15 writes `rulebook.text("delta-needs-readable-record", Error=delta.error_line(e)) + "\n"` and `rulebook.text("delta-answered-before-plan", Spec=os.path.relpath(spec, root), Missing=delta.summary(missing)) + "\n"`. Import `rulebook` beside `delta` and `record`, after the fast path, so every other skill still exits before it.
- Check 16 imports `from intent import rulebook` inside its existing `try`, next to `from guards import common`, so a missing or broken rulebook fails open. It calls `common.deny(rulebook.text("ask-two-options", Most=most, Cap=CAP))`.
- `candidates.message` imports `rulebook` inside the function and calls `rulebook.text("capture-session-id", Session=session_id)` and `rulebook.text("candidates-come-back", Names=names_shown(ids, terms, cap))`. A module-level import would break `rulefacts`, which loads `candidates.py` by path.

- [ ] **Step 1: Move the scan.** Cut the scan into `emitscan.py`, make `test_memory_records.py` import it with its own `CHECKS`, `MODULES` and `OPAQUE`, and run `bash lib/tests/rules-unit.test.sh test_memory_records.py`. Expected: `OK`, same test count as before.

- [ ] **Step 2: Write the failing tests** in `test_intent_records.py`. Copy main's literals into `OLD_*` constants first.

```python
def test_five_records_all_watch(self):
    self.assertEqual(len(rulebook.RECORDS), 5)
    self.assertEqual({r["mode"] for r in rulebook.RECORDS.values()}, {"watch"})

def test_messages_byte_identical_to_main(self):
    self.assertEqual(rulebook.text("ask-two-options", Most=3, Cap=2), OLD_ASK % (3, 2, 2))
    self.assertEqual(rulebook.text("delta-answered-before-plan", Spec="docs/x.md", Missing="a, b"),
                     OLD_DELTA % ("docs/x.md", "a, b"))
    self.assertEqual(rulebook.text("delta-needs-readable-record", Error="boom"), OLD_UNREADABLE % "boom")
    self.assertEqual(rulebook.text("capture-session-id", Session="s1"), OLD_SESSION.format("s1"))
    self.assertEqual(rulebook.text("candidates-come-back", Names="a and b"), OLD_WAIT.format("a and b"))

def test_boundaries_match_check_headers(self): ...       # tools and event lines of 15, 16, 20
def test_no_check_emits_text_outside_a_record(self):     # emitscan over 15, 16, 20 and candidates.py
def test_every_rulebook_call_names_a_real_message(self): ...

# Replay: old check as a subprocess, rule through engine.evaluate with the same fixture.
def test_delta_rules_agree_with_check_15(self):
    # unanswered: deny, answered-rule fires. All answered: pass, neither fires.
    # Bad YAML: deny, unreadable-rule fires. No record or other skill: pass, neither fires.
def test_missing_yq_agrees_with_check_15(self):          # PATH without yq: check denies, unreadable fires
def test_ask_rule_agrees_with_check_16(self): ...        # 3 options deny, two of two pass, options not a list pass
def test_session_records_agree_with_check_20(self):      # adopted with candidates, adopted without, guest, bad YAML
def test_compare_line_agrees_for_each_forbid_check(self):
    v = engine.run("PreToolUse", writing_plans(root), root, "k", {"intent-delta-first": "deny"}, state="adopted")
    self.assertEqual([c["agree"] for c in compare_lines()], [True])
def test_question_text_never_logged(self):               # options labelled SECRET-OPTION, absent from the watch log

class InstalledLayoutTest(unittest.TestCase):
    # copy plugin/ alone into <tmp>/cache/loom-plugin, then from the copy:
    def test_intent_records_load_from_the_copy(self): ...
    def test_checks_15_16_20_from_the_copy(self): ...     # same stdout, stderr and rc as main's literals
    def test_broken_intent_json_in_the_copy(self):
        # 16 exits 0 silent, 20 exits 0 silent, 15 exits 0 for superpowers:brainstorming
```

- [ ] **Step 3: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_intent_records.py`.

- [ ] **Step 4: Implement** the records, `rulebook.py`, the message move and the two runners' temp `HOME`.

- [ ] **Step 5: Run and see them pass.** `bash lib/tests/rules-unit.test.sh && bash lib/tests/intent-unit.test.sh && bash lib/tests/askuserquestion-option-cap.test.sh && bash lib/tests/cwd-drift-guard.test.sh && bash lib/tests/deny-guidance.test.sh && bash lib/tests/spine-check-headers.test.sh`.

- [ ] **Step 6: Commit.** `git commit -m "Move the intent checks' rules into watch-mode records"`

---

### Task 4: The presentation-format rule

Implements the spec's format rule (the intent-area paragraph under Migration order, corrected 2026-12-16) under loom-REQ-60@1 (quoted in Task 1), in watch mode. It has no old check, so it leaves watch only on Frank's yes after he reviews its watch log.

**The item format** is the one Frank settled on 2026-11-27, decisions 13 and 17 in `~/loom-research/2026-11-27-intent-layer/01-brainstorm-state.md`. An item starts at column 0 with `N. <title>`. Its parts are bullets indented under it, in this order:

```
1. Save what a task taught when it ends
   - Problem: Closes skip the memory save, so the next session repeats work.
   - Proposal:
     - Your words (2026-12-16): "save what the task taught"
     - Exact text: loom-REQ-71@1 (ears, owner): "When a TASK ends, the LOOM WORKFLOW shall save the TASK's details."
     - Flags: none.
   - Effect: A close with no save is refused.
   - My pick: Accept, because it's the rule we already follow by hand.
   - Your call: accept, change, or reject.
   - References:
     - loom-REQ-47@1 (active, rev 1): "When a TASK starts, the LOOM WORKFLOW shall pull the memory relevant to that TASK from the LIVE PALACE into the SESSION."
```

**What the parser requires of a requirement item:**
- a title after `N. `
- the seven parts `Problem`, `Proposal`, `Effect`, `My pick`, `Your call`, `References`, each present and non-empty, in that order
- under Proposal, `Your words (YYYY-MM-DD): "<quote>"`, then `Exact text: <id>@<rev> (<type>, <source>): "<text>"`, then `Flags: <text>`
- type `ears`, `bdd` or `ui` (any case) and source `owner`, `agreed` or `proposed`
- for an `ears` item, the quoted text passes `ears.parse(text, systems)`
- `Your call` reads `accept, change, or reject.` word for word
- every cited id has an entry under References carrying double-quoted text. A cited id is another `<project>-REQ-<n>` or a bead id found in `<root>/.beads/issues.jsonl`, anywhere in the item outside References.

**What it tolerates:** extra prose lines or sub-bullets inside any part, `References: none` when the item cites nothing, and a `proposed` item whose Your words reads `Your words: none yet` with no date. It doesn't require a verify line. The spec puts the verify line in the record (decision 15), and `plugin/intent/check.py` already gates the record.

**Glossary-term items.** A term item's Exact text reads `Term NAME (<source>): "<definition>"`. It needs the same seven parts and the same Proposal sub-lines. It skips the EARS check, because a definition isn't a requirement. It skips the ID and type, since a term has neither. A term item with an `<id>@<rev>` head is a gap.

**Files:**
- Create: `lib/tests/rules/test_delta_format.py`
- Modify: `plugin/intent/rulefacts.py`, `plugin/rules/intent.json`, `plugin/rulesys/cond.py`, `plugin/rulesys/facts.py`

**Interfaces:**
- Consumes: `delta.section`, `ears.parse(text, systems)`, `rulefacts.load_record`, the side-fact machinery from Task 2.
- Produces:
  - `cond.FACTS["delta_format_gap"] = 1`, in `NOW_ONLY`, with phrases "the write leaves a changed Requirements delta item outside the standard format", "every changed Requirements delta item follows the standard format", "delta format gap", "a delta item skipped the format". `facts.SIDE_FACTS` gains it.
  - `rulefacts.SPEC_GLOB = "docs/superpowers/specs/*.md"`, `rulefacts.GAP_CAP = 3`, `rulefacts.PARTS = ("Problem", "Proposal", "Effect", "My pick", "Your call", "References")`.
  - `rulefacts.after_text(tool_name, tool_input, current) -> str | None`, a copy of `plugin/intent/gate.py:121-147` and its `_replace`, with a comment pointing there. Importing `gate` would put `plugin/intent` and `plugin/spine` on the dispatcher's path (`gate.py:17-18`).
  - `rulefacts.format_gaps(section: str, project: str, systems: set, bead_ids: set) -> list[str]`, one phrase per failing item, in order.
  - `rulefacts.gap_summary(gaps: list, cap: int = GAP_CAP) -> str`, the first `cap` phrases joined by `. `, plus `. <k> more items have gaps too` when cut.
  - `rulefacts.delta_format_gap(payload, root, state, memo) -> list[tuple[str]]`

**A gap phrase** is `<label> needs <parts>`. The label is the Exact text's id with its rev, `the term NAME`, or `Item <n>` when neither can be read. Parts join like `candidates._join`, and come in this order:

1. `a title`
2. `a <Part> part` for each missing, empty or out-of-order part, in `PARTS` order, with `an` before a vowel (`an Effect part`)
3. `your words with a date`
4. `an exact text with ID and source tag`
5. `EARS text that passes plugin/intent/ears.py (<CODE>)` for an `ears` item, `CODE` being the first error's text before `:`
6. `a Flags line`
7. `the your-call line "accept, change, or reject."`
8. `<id> listed under References` for each cited id without a quoted References entry

`systems` is the record's glossary terms whose status isn't `retired`. **The provider** fires only for Write, Edit or MultiEdit whose target, made relative to the real root, matches `SPEC_GLOB`. It needs a record that loads, and a rebuilt text whose delta section isn't empty and differs from the file's current one. Anything else gives `[]`.

**The record** `delta-item-format`:

| Field | Value |
|---|---|
| duty / level / mode | forbid / block / watch |
| boundary | `[{"at": "tool", "tool": "Write\|Edit\|MultiEdit", "match": "path docs/superpowers/specs/*.md"}]` |
| condition | `{"now": {"fact": "delta_format_gap", "args": ["Gap"]}}` |
| statement | "Each item a Requirements delta brings for a yes or no follows the standard presentation format." |
| route | "Give each item a title, then Problem, Proposal with your words and exact text and flags, Effect, My pick, Your call and References." |
| pointer | "docs/reference/intent-rules.md in the loom repo, delta-item-format" |
| why | "Frank settled the format on 2026-11-27 so he can decide each item from what it says. Each item gets its own answer." |
| requirements | `["loom-REQ-60"]` |
| messages.main | "A Requirements delta item skips the standard format. {Gap}. {route} Rules: {pointer}." |

- [ ] **Step 1: Write the failing tests** in `test_delta_format.py`. `GOOD` is the example item above.

```python
def test_conforming_item_has_no_gaps(self):
    self.assertEqual(rulefacts.format_gaps(GOOD, "loom", SYS, set()), [])

def test_missing_problem_and_flags(self):
    self.assertEqual(rulefacts.format_gaps(drop(GOOD, "Problem", "Flags"), "loom", SYS, set()),
                     ["loom-REQ-71@1 needs a Problem part and a Flags line"])

def test_parts_out_of_order(self): ...               # Effect before Proposal gives "an Effect part"
def test_ears_failure_names_the_code(self):
    self.assertIn("EARS text that passes plugin/intent/ears.py (UNKNOWN_SYSTEM)",
                  rulefacts.format_gaps(GOOD, "loom", {"TASK"}, set())[0])
def test_undated_your_words(self): ...
def test_proposed_may_say_none_yet(self): ...
def test_owner_source_may_not_say_none_yet(self): ...
def test_your_call_wording(self): ...
def test_cited_req_needs_reference(self): ...        # cite loom-REQ-12 in Effect, no References entry
def test_bead_citation_needs_reference(self): ...    # loom-ab12 in bead_ids
def test_references_none_when_nothing_cited(self): ...
def test_extra_prose_tolerated(self): ...
def test_no_verify_line_needed(self): ...
def test_term_item_passes_without_ears(self): ...
def test_term_item_with_id_head_is_a_gap(self): ...
def test_item_without_title(self): ...               # "Item 1 needs a title"
def test_summary_caps_at_three(self): ...

# provider
def test_write_of_new_spec_with_gap_fires(self): ...
def test_edit_outside_delta_of_legacy_spec_is_quiet(self):
    # fixture: the 2026-12-15 spec's delta section verbatim, then an Edit to its Intent section
    self.assertEqual(rulefacts.delta_format_gap(edit_payload, root, "adopted", {}), [])
def test_edit_that_fixes_the_delta_is_quiet(self): ...
def test_non_spec_path_is_quiet(self): ...
def test_no_record_is_quiet(self): ...
def test_unmatched_old_string_is_quiet(self): ...

# record and engine
def test_record_valid_and_watch(self): ...
def test_watch_never_blocks_and_logs(self):          # engine.run gives no block, one rule line fired True
def test_file_body_never_logged(self):               # a Problem holding SECRET-BODY, absent from the watch log
def test_render_names_the_gap(self):
    self.assertEqual(ruleset.render(rec, Gap="loom-REQ-71@1 needs a Flags line"),
        "A Requirements delta item skips the standard format. loom-REQ-71@1 needs a Flags line. "
        "Give each item a title, then Problem, Proposal with your words and exact text and flags, "
        "Effect, My pick, Your call and References. Rules: docs/reference/intent-rules.md "
        "in the loom repo, delta-item-format.")
def test_format_fact_from_a_plugin_only_copy(self): ...   # FactBase.now from the copy fires on a fixture repo
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_delta_format.py`.

- [ ] **Step 3: Implement.** Update `test_five_records_all_watch` in Task 3's file to six.

- [ ] **Step 4: Run and see them pass.** `bash lib/tests/rules-unit.test.sh && bash lib/tests/intent-unit.test.sh`.

- [ ] **Step 5: Commit.** `git commit -m "Watch the Requirements delta presentation format"`

---

### Task 5: The generated intent page and its gates

Implements loom-REQ-65@1 (quoted in Task 2) for the docs view, and keeps loom-REQ-70@1 gated: "If a rule neither enforces an action nor generates needed text, then the LOOM WORKFLOW shall keep an open bead against the rule until the rule is removed or made to act." All six records enforce (`forbid` or `perform`), so none needs a bead.

**Files:**
- Create: `docs/reference/intent-rules.md` (generated)
- Modify: `plugin/rulesys/generate.py:128-143`, `lib/tests/rules/test_generate.py`, `docs/reference/intent-record.md:285-297`

**Interfaces:**
- Consumes: `cond.side_facts_used`, `facts.SIDE_FACTS` (Task 2).
- Produces: `generate.render` adds, under "Probes and escape hatches" and only when the area uses one, the line "A side fact is read from outside the event log, for the current call only." then `- \`<name>\`: \`<provider ref>\`` per side fact. The no-probes sentence prints only when the area uses no probe, no fn and no side fact. Memory and compaction pages stay byte-identical.

- [ ] **Step 1: Write the failing tests.** Add `"intent"` to the area tuples in `test_generated_prose_has_no_em_dash_or_semicolon`, `test_sentences_are_25_words_or_fewer_in_page_prose`, `test_live_pages_are_current` and the plugin-only copy loop. Then add:

```python
def test_intent_page_lists_side_facts(self):
    page = generate.render("intent")
    self.assertIn("- `delta_unanswered`: `plugin/intent/rulefacts.py:delta_unanswered`", page)

def test_memory_page_unchanged_by_side_fact_section(self):
    self.assertNotIn("side fact", generate.render("memory"))
```

- [ ] **Step 2: Run and see them fail.** `bash lib/tests/rules-unit.test.sh test_generate.py && bash lib/tests/rules-generated.test.sh`. Expected: `intent-rules.md is stale`.

- [ ] **Step 3: Implement** the side-fact section. Run `python3 -I plugin/rulesys/generate.py --write intent`. In `intent-record.md`, replace the hand-written deny line at lines 293 to 295 with a link to `delta-answered-before-plan` (the link target is `intent-rules.md#delta-answered-before-plan`). That line has drifted from `plugin/checks/15-intent-delta-first.py:58-63`.

- [ ] **Step 4: Run the whole gate once.** `script/test`. Expected: the closing summary lists no failed files. Then `pgrep -fa bd-post-rewrite` prints nothing.

- [ ] **Step 5: Commit.** `git add docs/reference/intent-rules.md docs/reference/intent-record.md plugin/rulesys/generate.py lib/tests/rules/test_generate.py && git commit -m "Generate the intent rules page and gate it"`

---

## Out of this plan

- Promotion to `enforce`. The three forbid records that replace a check need 20 firings with zero disagreements (`python3 -I plugin/rulesys/watch.py stats <repo>`). `delta-item-format` and both `perform` records need Frank's yes after he reviews their watch log. Deleting the old checks' decision logic follows promotion.
- Stating the format in `plugin/rules/sections/15-intent-capture.md`, so agents read it before writing a delta. That prose becomes a generated `guide` section in step 3.
- "A blanket yes to a list binds nothing." Chat can't be hooked, so it becomes a `guide` record in step 3, with a REQ-70 bead unless it generates needed text.
- The record guard family (`05-*`, `10-intent-apply-gate`), migration step 5.
