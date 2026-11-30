# Intent Layer Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give loom a per-project requirements record, guarded by an apply gate on the plugin spine, then seed it, ratify it and replay the migration rulings against it.

**Architecture:** The record is `.claude/requirements.yaml`. Stdlib Python modules in `plugin/intent/` read it through `yq`, check it and render `.claude/rules/requirements.md`. Two spine checks in `plugin/checks/` guard it: `loom-state-guard` protects the files the spine trusts, and `intent-apply-gate` refuses binding changes without a transcript-verified owner reply. The Adopted pre-commit checks the staged record and regenerates the rules file.

**Tech Stack:** Python 3 stdlib run as `python3 -I`, bash, `yq` v4 (mikefarah) as a subprocess, `unittest`, loom's `script/test`.

**Spec:** `docs/superpowers/specs/2026-11-27-intent-layer-design.md` (approved 2026-11-29, commit a1e51a8). The spine it builds on is described in `docs/reference/loom-plugin.md`.

## Global Constraints

- Python is stdlib only and runs as `python3 -I`. No package installs (loom's constitution forbids them).
- YAML is read only through `yq -o=json` (mikefarah v4) as a subprocess. Never hand-parse YAML.
- Every check is one executable file in `plugin/checks/` with the `# field: value` header from `docs/reference/loom-plugin.md`: `check`, `event`, `tools`, optional `match`, `fail`, `reason`, `added`. Exit 0 allows, exit 0 with stdout adds context, exit 2 denies with one stderr line naming the next step.
- A check never emits `permissionDecision: "allow"`.
- Checks get the hook payload on stdin and `LOOM_STATE`, `LOOM_REPO_ROOT`, `LOOM_REPO_KEY` and `LOOM_TRANSCRIPT` (the main session's transcript) in the environment.
- IDs take the form `<project>-REQ-<n>` and are never reused. `budget: 40` caps active requirement items.
- Status values: `proposed`, `active`, `retired`. Source values: `owner`, `agreed`. Type values: `ears`, `bdd`, `ui`. Change values: `propose`, `activate`, `update`, `retire`, `reinstate`, `revisit`. Retire reasons: `superseded`, `removed`, `rejected`. Revisit outcomes: `kept-retired`, `reinstated`.
- Binding fields of an item: `text`, `type`, `clarifies`, `source`, `anchor`. A term's binding field: `definition`. `verify` and `why` aren't binding.
- Replay material stays in `~/loom-research/2026-11-27-intent-layer/replay/` and never enters git. Several rulings quote Liza rules.
- Text a person reads (docs, deny lines, commit messages, code comments) follows Frank's prose rules: no em dashes, no semicolons, contractions, short active sentences.
- Commits carry no `Co-Authored-By` and no `Claude-Session` trailer.
- Workers run the suite as `script/test </dev/null`, as a plain background command, and never wait on it with a `pgrep` loop.
- Python unit tests live in `lib/tests/<area>/test_*.py` and run from a `lib/tests/<area>-unit.test.sh` wrapper, as `lib/tests/spine-unit.test.sh` does.

## Review Focus

1. **Malformed payloads reach a fail-closed guard on every call.** `loom-state-guard` runs on every Edit, Write, MultiEdit and Bash call in all 10 Adopted repos. A crash denies every call. A non-string command, a missing `tool_input`, a NUL byte or a 1 MB command must allow or deny, never crash (Task 4).
2. **Transcript entries that aren't the owner or aren't shown text.** Compaction summaries, `isMeta` entries, tool results, pasted hook output and sidechain entries must never count as an owner reply or as a showing (Tasks 3 and 8).
3. **Edits the gate can't reproduce.** Claude Code's Edit tool may match `old_string` with quote normalization the gate doesn't copy. When the gate can't build the after-state it denies, so an unchecked edit can't land (Task 8).
4. **Shown text that differs only in typography.** A curly quote or a line wrapped differently in chat. Whitespace and case fold, so a re-wrapped BDD scenario matches. Curly against straight quotes doesn't, and the deny says to show the exact text (Tasks 3 and 8).
5. **A reply near midnight.** Transcript timestamps are UTC. `reply.date` compares against the owner entry's date in the machine's local time, so a reply at 23:30 local isn't refused for landing on the next UTC day (Task 3).

---

### Task 1: Probe whether owner bang commands reach PreToolUse (central, attended)

**Files:**
- Modify: `docs/reference/loom-plugin.md` (Probe results table, new row Q10)

**Interfaces:**
- Produces: a yes or no that sets the guard's `loom off` deny line in Task 4.

- [ ] **Step 1: Build a throwaway probe.** In the scratchpad, make a folder marketplace with one plugin whose PreToolUse hook appends its stdin to a log file, `defaultEnabled: false`, enabled at local scope in a scratch git repo. Same shape as the spine's Q1 to Q9 probe.
- [ ] **Step 2: Ask Frank to type `! echo loom-bang-probe`** in an interactive session in that repo.
- [ ] **Step 3: Read the log.** A payload whose command is `echo loom-bang-probe` means yes. Note any field that tells a bang command apart from a Bash tool call.
- [ ] **Step 4: Record Q10** in the Probe results table, then remove the probe plugin, its marketplace entry and the scratch repo.
- [ ] **Step 5: Commit.**

```bash
git add docs/reference/loom-plugin.md
git commit -m "Record whether owner bang commands reach PreToolUse (probe Q10)"
```

### Task 2: Harden the dispatcher (loom-g7p6)

**Files:**
- Modify: `plugin/spine/dispatch.py`, `plugin/spine/registry.py`, `plugin/spine/log.py`
- Test: `lib/tests/spine/test_dispatch.py`, `lib/tests/spine/test_registry.py`, `lib/tests/spine/test_log.py` (create)

**Interfaces:**
- Produces: `log.ROTATE_BYTES = 2_000_000`. `log.append` rotates `hooks.jsonl` to `hooks.jsonl.1` (replacing an older `.1`) when the append would push it past `ROTATE_BYTES`. `log.read` yields `.1` records first, then the current file's.
- Produces: `registry.parse_header` raises `HeaderError` on an empty `# match:` value, a repeated key, or a key outside `check, event, tools, match, fail, reason, added, priority`.

- [ ] **Step 1: Write the failing tests.**
  - `test_matcher_error_is_a_crash`: a closed check whose matcher raises (payload `tool_input.file_path` = `"a\x00b"`) makes the dispatcher deny with `Check <name> crashed.`, and an open one is skipped with an `error` record logged.
  - `test_empty_match_rejected`, `test_duplicate_key_rejected`, `test_unknown_key_rejected`: each raises `HeaderError` naming the key.
  - `test_rotation`: with `ROTATE_BYTES` patched to 500, appending 10 records of about 100 bytes leaves `hooks.jsonl.1` and `hooks.jsonl`, and `read` yields all records written since the last rotation in order.
- [ ] **Step 2: Run them and see them fail.** `bash lib/tests/spine-unit.test.sh </dev/null`. Expected: the 5 new tests fail.
- [ ] **Step 3: Implement.** In `run_tool_event`, call `registry.matches` per check inside a `try`. An exception becomes that check's `error` outcome, so the `fail` field decides. Validate the header in `_read_header` and `parse_header`. Add rotation to `log.append` and two-file reading to `log.read`.
- [ ] **Step 4: Run the full suite.** `script/test </dev/null`. Expected: all pass, including `spine-check-headers.test.sh` against the fixture checks.
- [ ] **Step 5: Commit**, citing loom-g7p6, and close the bead.

### Task 3: Transcript helpers for the gate

**Files:**
- Modify: `plugin/spine/owner.py`
- Test: `lib/tests/spine/test_owner.py`

**Interfaces:**
- Produces: `owner.latest_showing(transcript_path: str, needle: str) -> Optional[str]`. Returns the `timestamp` string of the newest `type: "assistant"` entry, sidechain entries skipped, whose text blocks contain `needle`. Matching uses the same fold and word boundaries as `owner_said`: `(?<![\w-])` + needle + `(?![\w-])` over whitespace-collapsed, casefolded text.
- Produces: `owner.owner_said(transcript_path, quote, after, on_date=None) -> bool`. New optional `on_date` (`"YYYY-MM-DD"`). When given, an owner entry counts only if its timestamp, converted to the machine's local time, falls on that date.

- [ ] **Step 1: Write the failing tests** with small JSONL fixtures written by the test.
  - `test_latest_showing_newest_wins`: two assistant entries carry the needle, and the later timestamp comes back.
  - `test_latest_showing_skips_sidechain_and_tool_use`: a sidechain assistant entry and a `tool_use` block containing the needle don't count, so the result is `None`.
  - `test_latest_showing_folds_whitespace`: needle `"Given a USER\nWhen X"` matches text `"Given a USER   When X"`.
  - `test_latest_showing_curly_quotes_differ`: needle `'say "hi"'` doesn't match text `'say “hi”'`.
  - `test_latest_showing_id_boundary`: needle `loom-REQ-2@3` doesn't match `loom-REQ-2@31`.
  - `test_owner_said_on_date_local`: with `TZ=America/Chicago` set through `time.tzset()`, an owner entry at `2026-11-30T05:30:00Z` counts for `on_date="2026-11-29"` and not for `"2026-11-30"`.
  - `test_owner_said_skips_compact_summary`: an `isCompactSummary` user entry with the quote doesn't count.
- [ ] **Step 2: Run them and see them fail.** `bash lib/tests/spine-unit.test.sh </dev/null`.
- [ ] **Step 3: Implement** both functions in `owner.py`, reusing `_read`, `_text`, `_norm` and `parse_ts`.
- [ ] **Step 4: Run the full suite.** `script/test </dev/null`. Expected: all pass.
- [ ] **Step 5: Commit.**

### Task 4: The state guard check (loom-ypqm)

**Files:**
- Create: `plugin/checks/05-loom-state-guard.py`
- Modify: `plugin/spine/report.py` (a `noted` count per check), `lib/tests/spine-latency.test.sh` (label), `docs/reference/loom-plugin.md` (a "Shipped checks" section, the latency figure)
- Test: `lib/tests/spine/test_check_state_guard.py`, `lib/tests/spine/test_report.py`

**Interfaces:**
- Consumes: the payload on stdin, `LOOM_REPO_KEY`, `log.append` from `plugin/spine/log.py`.
- Produces: log records `{"kind": "note", "check": "loom-state-guard", "note": "names-protected", "target": <command, first 200 chars>}`. `report.py` counts them per check as `noted`.

Header, exact:

```
#!/usr/bin/env -S python3 -I
# check: loom-state-guard
# event: PreToolUse
# tools: Edit|Write|MultiEdit|Bash
# fail: closed
# reason: An agent can't rewrite the files Loom trusts, which are session transcripts, exception records and the repo state.
# added: 2026-11-29, intent layer phase 1 (loom-ypqm)
```

Protected paths, after expanding `~` and `$HOME` and resolving against the payload's `cwd`, then `realpath`:
- any `.jsonl` file under `$HOME/.claude/projects/` (session and worker transcripts). Other files there, like Claude Code's memory notes, stay writable.
- anything under `$HOME/.loom/state/`
- any path ending in `/.claude/workflow.json`

Rules, in order:
1. Edit, Write or MultiEdit whose `file_path` is protected: deny with `Loom's own state files are off limits to tools. <path> is one of them.`
2. Bash containing a simple command (split on `;`, `&&`, `||`, `|`) whose first word's basename is `loom` and second word is `off`: deny. Task 1's answer picks the line. If bang commands don't reach PreToolUse: `Switching Loom off is the owner's move. Ask them to run ! loom off.` If they do: `Switching Loom off is the owner's move. Ask them to run loom off in a terminal.`
3. Bash naming a protected path (tokens split on whitespace, quotes stripped, a leading `>` or `>>` stripped) together with a write shape: deny with `This command would write <path>, one of Loom's own state files.` A write shape is one of:
   - a `>`, `>>` or `>|` redirect whose target is protected
   - `rm`, `mv`, `tee` or `truncate` with any protected argument
   - `cp` whose last argument is protected
   - `dd` whose `of=` value is protected
   - `sed` with an `-i` flag and a protected argument
4. Any other Bash naming a protected path: allow, and append the `note` record.
5. Everything else: allow, silently.

- [ ] **Step 1: Write the failing tests.** Run the check as a subprocess with a temp `HOME`.
  - `test_edit_transcript_denied`, `test_write_state_denied`, `test_edit_workflow_json_denied`: exit 2.
  - `test_bash_append_transcript_denied`: `echo x >> ~/.claude/projects/p/s.jsonl` exits 2.
  - `test_bash_sed_i_exceptions_denied`: `sed -i '/used/d' ~/.loom/state/k/exceptions.jsonl` exits 2.
  - `test_bash_loom_off_denied`: `loom off --remove-tracked` and `cd x && plugin/bin/loom off` both exit 2.
  - `test_bash_read_transcript_noted`: `python3 -I scan.py ~/.claude/projects/p/s.jsonl` exits 0 with no stdout and appends one `note` record.
  - `test_bash_cp_from_transcript_noted`: `cp ~/.claude/projects/p/s.jsonl /tmp/x` exits 0 and appends a `note` record.
  - `test_edit_project_memory_md_allowed`: an Edit of `~/.claude/projects/p/memory/MEMORY.md` exits 0.
  - `test_bash_loom_exception_allowed`: `loom exception intent-apply-gate --last-deny` exits 0.
  - `test_unrelated_calls_silent`: `ls`, an Edit of `src/a.py`. Exit 0, no stdout, no record.
  - `test_malformed_payloads_never_crash`: missing `tool_input`, `command` as a list, `file_path` as `None`, a NUL in the command, a 1,000,000-character command. Each exits 0 or 2, never anything else.
  - `test_report_counts_noted` in `test_report.py`.
- [ ] **Step 2: Run them and see them fail.** `bash lib/tests/spine-unit.test.sh </dev/null`.
- [ ] **Step 3: Implement** the check, `chmod +x`, and the `noted` column in `report.py`.
- [ ] **Step 4: Run the full suite.** `script/test </dev/null`. Expected: all pass. `spine-check-headers.test.sh` validates the new header, and `spine-latency.test.sh` now times a call that runs the guard, still under 250 ms. Rename its printed label to `spine median, guard running` and put the measured median in `docs/reference/loom-plugin.md`.
- [ ] **Step 5: Document** the guard in a new "Shipped checks" section of `docs/reference/loom-plugin.md`: what it protects, the rules, and that a disguised write gets past it (decision 22).
- [ ] **Step 6: Commit**, citing loom-ypqm, and close the bead.

### Task 5: The EARS parser

**Files:**
- Create: `plugin/intent/ears.py`, `lib/tests/intent-unit.test.sh`
- Test: `lib/tests/intent/test_ears.py`

**Interfaces:**
- Produces: `ears.parse(text: str, systems: set[str]) -> Parsed` and `ears.smells(text: str, parsed: Optional[Parsed] = None) -> list[str]`. `Parsed` has `ok: bool`, `errors: list[str]`, `pattern`, `where`, `while_`, `when`, `if_`, `system`, `negated`, `response`.

- [ ] **Step 1: Copy the grammar.** Take `parse`, `smells`, `Parsed` and their constants from `~/loom-research/2026-11-27-intent-layer/B-ears-check/ears_check.py`. Drop `SYSTEMS` (callers pass the glossary), `classify_change`, `to_red`, `check_line`, `run_corpus` and `main`. Don't copy `corpus.json`. Make it run on Python 3.9 (`Optional[...]` instead of `X | None`).
- [ ] **Step 2: Write the tests**, adapted from that folder's `test_ears_check.py`. Use only its RE'09 public examples, with `systems={"CONTROL SYSTEM", "ENGINE CONTROL SYSTEM"}`. Add `test_caps_glossary_subject`: `"When a SKILL searches memory, the SKILL shall request twice the drawers it needs."` parses with `systems={"SKILL"}`, and fails with `systems={"MEMORY HUB"}`.
- [ ] **Step 3: Create `lib/tests/intent-unit.test.sh`**, a copy of `spine-unit.test.sh` pointed at `lib/tests/intent`.
- [ ] **Step 4: Run the full suite.** `script/test </dev/null`. Expected: all pass.
- [ ] **Step 5: Commit.**

### Task 6: Record loader and checker

**Files:**
- Create: `plugin/intent/record.py`, `plugin/intent/check.py`, fixtures under `lib/tests/fixtures/intent/`
- Test: `lib/tests/intent/test_record.py`, `lib/tests/intent/test_check.py`

**Interfaces:**
- Consumes: `ears.parse`, `ears.smells`.
- Produces: `record.RecordError(Exception)`. `record.load_path(path: str) -> dict`. `record.load_bytes(data: bytes) -> dict`. Both run `yq -o=json` and raise `RecordError` with one line. A missing `yq` or a non-mikefarah `yq` gives `yq v4 (mikefarah) is needed to read the requirements record. Install it from https://github.com/mikefarah/yq.`
- Produces: `check.problems(rec: dict, rules_text: Optional[str] = None) -> list[str]`, one line per problem. `rules_text` is wired in Task 7.
- Produces: `check.flags(rec: dict) -> list[str]`, the weak-word smells of proposed and active `ears` items, for review.
- Produces: CLI `python3 -I plugin/intent/check.py RECORD [--rules RULES]`. It prints problems and exits 1 when there are any, or exits 0. A `RecordError` prints its line and exits 1.

The checker fails on each condition in the spec's "The checker" list except drift (Task 7). Field rules:
- Record: `project`, `budget` (int), `glossary` (list), `requirements` (list).
- Item: `id` matching `^<project>-REQ-[0-9]+$`, `type`, `status`, `rev` (int, 1 or more), `text`, `verify`, and a non-empty `history`.
- Active item: `source` plus `anchor` with `quote`, `date` and `where`.
- Retired item: `retired` with `date`, `reason` and `why`. A superseded one also needs a non-empty `by`.
- Term: `term`, `status`, `definition`, `history`.
- History entries with `change` of `activate`, `update`, `retire` or `reinstate` need `reply` with `text` and `date` (decision 23).
- Caps terms are found as runs of capitalized words. Literal caps text that isn't a term (env var names, acronyms) is the builder's call, and gets one fixture.

- [ ] **Step 1: Write the fixtures.** One valid record (`valid.yaml`) plus one file per failure. `test_check.py` asserts `problems(valid) == []` and that each failure fixture yields exactly one problem naming the offending item. Fixtures cover a repeated ID, a dangling `by`, a dangling `clarifies`, a child citing a stale parent rev, a child whose parent isn't `ears`, an `ears` item failing the parser, an item with no glossary term, an undefined caps term, an EARS subject that isn't a term, a `bdd` item (no checker yet), a child citing a retired parent, an anchor missing `where`, an item missing `verify`, an activate entry missing `reply`, 41 active items with `budget: 40`, and a retired term still used by an active item.
- [ ] **Step 2: Write `test_record.py`:** `load_bytes` round-trips a small record, raises `RecordError` on bad YAML, and raises the install line when `PATH` holds no `yq`.
- [ ] **Step 3: Run them and see them fail.** `bash lib/tests/intent-unit.test.sh </dev/null`.
- [ ] **Step 4: Implement** `record.py` and `check.py`.
- [ ] **Step 5: Run the full suite.** `script/test </dev/null`. Expected: all pass.
- [ ] **Step 6: Commit.**

### Task 7: Generator and the suite test

**Files:**
- Create: `plugin/intent/generate.py`, `lib/tests/requirements-record.test.sh`
- Modify: `plugin/intent/check.py` (drift rule)
- Test: `lib/tests/intent/test_generate.py`

**Interfaces:**
- Consumes: `record.load_path`, `check.problems`.
- Produces: `generate.render(rec: dict) -> str`, deterministic, ending in one newline. CLI `python3 -I plugin/intent/generate.py RECORD [--out PATH]` writes to `PATH`, or stdout when there's no `--out`.
- Produces: `check.problems(rec, rules_text)` adds `generated file is stale, run plugin/intent/generate.py` when `rules_text != render(rec)`.

The rendered file opens with a line saying Loom generates it from `.claude/requirements.yaml` and edits get lost. It carries the two standing lines from the spec's "Files" section, the active glossary, and the active `owner` and `agreed` items, each child under its parents. No anchors, no history. The rest of the layout is the builder's call.

- [ ] **Step 1: Write the failing tests.**
  - `test_render_excludes_inactive`: proposed and retired items and retired terms are absent.
  - `test_render_children_under_parents`: a `bdd` child follows its parent.
  - `test_render_deterministic`: two renders are equal.
  - `test_drift_detected`: `problems(rec, render(rec) + "x")` holds the stale line.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement** `generate.py` and the drift rule.
- [ ] **Step 4: Write `lib/tests/requirements-record.test.sh`.** If `.claude/requirements.yaml` exists in the repo, run `check.py` on it with `--rules .claude/rules/requirements.md` and fail on exit 1. If it doesn't, print `PASS: no record yet` and exit 0.
- [ ] **Step 5: Run the full suite.** `script/test </dev/null`. Expected: all pass.
- [ ] **Step 6: Commit.**

### Task 8: The apply gate

**Files:**
- Create: `plugin/intent/gate.py`, `plugin/checks/10-intent-apply-gate.py`, `docs/reference/intent-record.md`
- Modify: `docs/reference/loom-plugin.md` ("Shipped checks"), `mkdocs.yml` (nav entry beside `loom-plugin.md`, if the nav lists it)
- Test: `lib/tests/intent/test_gate.py`, `lib/tests/intent-gate.test.sh` (end to end through `plugin/spine/dispatch.py`)

**Interfaces:**
- Consumes: `record.load_bytes`, `record.RecordError`, `owner.latest_showing`, `owner.owner_said`, `owner.format_ok`.
- Produces: `gate.after_text(tool_name: str, tool_input: dict, current: Optional[str]) -> Optional[str]`. It returns the file text after the call, or `None` when it can't build it: an Edit or MultiEdit whose `old_string` is missing, or occurs more than once without `replace_all`, or a missing current file for an Edit.
- Produces: `gate.Change` with fields `kind` (`activate`, `update`, `retire`, `reinstate`), `key` (item ID or term), `needle`, `entry` (the new history entry or `None`). Also `gate.binding_changes(before: dict, after: dict) -> list[Change]`, which raises `gate.GateDeny(line)` for a removal, a duplicate key, an update with no rev bump, or a missing or mismatched history entry.
- Produces: `gate.bash_line(command: str) -> Optional[str]`, the deny line for a Bash command naming the record, or `None` when it's allowed.
- Produces: `gate.verify(change: Change, transcript: str) -> Optional[str]`, the deny line or `None`.

Header, exact:

```
#!/usr/bin/env -S python3 -I
# check: intent-apply-gate
# event: PreToolUse
# tools: Edit|Write|MultiEdit|Bash
# match: path .claude/requirements.yaml
# fail: closed
# reason: No requirement goes active without the owner's reply on that item.
# added: 2026-11-29, intent layer phase 1
```

The steps follow the spec's "The apply gate" section, with these specifics:
- A worker (`agent_id` in the payload) gets `Workers can't change the requirements record.`
- In `bash_line`, a simple command naming the record passes only when it starts with `yq` (no `-i`, no short-flag cluster containing `i`, no `--inplace`), `grep`, `cat`, `head`, `tail`, `wc`, or `git` followed by `add`, `diff`, `show`, `status`, `log`, `blame` or `commit`. Any `>` other than `2>&1`, `2>/dev/null` or `>/dev/null` refuses. The deny line is `Change .claude/requirements.yaml with Edit or Write so the apply gate can check the owner's replies. Read it with Read.`
- `after_text` returning `None` denies with `The apply gate couldn't rebuild this edit. Read the file again and retry with an exact old_string.`
- An unparseable after-state denies with `This edit leaves .claude/requirements.yaml unparseable: <first yq error line>.` An unparseable current file is replaced by `git show HEAD:<path>` from the edited file's repo. An absent one is replaced by an empty record.
- The needle is the new `text` (a term's new `definition`) for an activation or a text-changing update. For any other change it's `<id>@<rev>` with the after-change rev, or the term name for a term.
- `verify` denies when `owner.format_ok(transcript)` is false (`Loom can't read this transcript's format, so the apply gate can't verify replies.`), when `latest_showing` finds no showing, or when `owner_said(transcript, entry.reply.text, after=<showing ts>, on_date=entry.reply.date)` is false. The line names the key and says to show the owner the change and record their reply word for word.

- [ ] **Step 1: Write the failing unit tests** in `test_gate.py`. Each builds a before and after dict plus a JSONL transcript.
  - `test_proposed_items_pass`: writing a seed of proposed items gives no changes.
  - `test_activate_with_reply_passes`: the text was shown, then the owner typed `Accept.` on that date.
  - `test_activate_without_showing_denied`, `test_reply_before_showing_denied`, `test_reply_by_assistant_denied`.
  - `test_update_needs_rev_bump`: changed `text`, same `rev`, raises `GateDeny`.
  - `test_update_clarifies_needs_id_rev_shown`: needle `loom-REQ-2@2`.
  - `test_retire_needs_reply`, `test_reject_needs_none`: a proposed item retiring as `rejected` gives no change.
  - `test_removal_denied`.
  - `test_verify_and_why_not_binding`: changing `verify` gives no change.
  - `test_term_definition_change_binding`.
  - `test_batch_reply_serves_many`: one `Accept all.` serves 3 activations.
  - `test_after_text_edit_multiedit_write`: success cases, plus `None` for a missing, duplicated or absent `old_string`.
  - `test_bash_line`: `cat`, `yq '.requirements' F`, `git add F` and `git diff F` are allowed. `yq -i`, `yq -Pi`, `sed -i`, `git checkout -- F`, `cat F > x` and `echo >> F` are denied.
  - `test_compact_summary_reply_ignored`: the reply only inside an `isCompactSummary` entry is denied.
- [ ] **Step 2: Write `lib/tests/intent-gate.test.sh`.** Feed `dispatch.py PreToolUse` payloads for a temp Adopted repo with `CLAUDE_PLUGIN_ROOT=plugin`. Assert exit 2 and the `intent-apply-gate` deny for an unverified activation. Assert exit 0 for a verified one. Assert the worker deny for a payload with `agent_id`.
- [ ] **Step 3: Run them and see them fail.**
- [ ] **Step 4: Implement** `gate.py` and the check (`chmod +x`).
- [ ] **Step 5: Run the full suite.** `script/test </dev/null`. Expected: all pass, including the header validation and latency tests.
- [ ] **Step 6: Document.** Write `docs/reference/intent-record.md` (record fields, lifecycle, the gate's rules and limits, how to grant an exception with `loom allow intent-apply-gate`). Add the gate to "Shipped checks" in `loom-plugin.md`.
- [ ] **Step 7: Commit.**

### Task 9: Pre-commit regeneration and the yq status line

**Files:**
- Create: `plugin/intent/precommit.py`
- Modify: `plugin/lib/githooks.sh` (`githooks_run`), `plugin/spine/status.py` (`issues`), `plugin/bin/loom` (`cmd_status`), `docs/reference/intent-record.md`
- Test: `lib/tests/intent-precommit.test.sh`, `lib/tests/spine/test_status.py` (create if absent)

**Interfaces:**
- Consumes: `record.load_bytes`, `check.problems`, `generate.render`.
- Produces: `python3 -I plugin/intent/precommit.py`, run from the repo toplevel. It exits 0 to let the commit through and 1 to refuse, with one stderr line.
- Produces: `status.issues(state)` adds `This repo has a requirements record, and yq v4 (mikefarah) is missing. Install it from https://github.com/mikefarah/yq.` when `<root>/.claude/requirements.yaml` exists and no mikefarah v4 `yq` runs.

`precommit.py` does this:
1. If `git diff --cached --name-only` lists neither `.claude/requirements.yaml` nor `.claude/rules/requirements.md`, exit 0.
2. If the index holds no record, exit 0.
3. Load the staged record with `git show :.claude/requirements.yaml`. A `RecordError` refuses with its line.
4. Run `check.problems(rec)` with no rules text. The first problem refuses.
5. Render. If it differs from `git show :.claude/rules/requirements.md` (or that's absent), write `.claude/rules/requirements.md` and `git add` it.

The checker runs before regeneration, so a bad record never stages a generated file. That's a plan ruling against the spec's listed order. The outcome is the same, minus a stray stage.

`githooks_run` calls it for `pre-commit` when the state is `adopted`, after the chained hook, as `python3 -I "$_GITHOOKS_DIR/../intent/precommit.py"`. Guest is skipped.

- [ ] **Step 1: Write the failing tests** in `intent-precommit.test.sh`, each in a temp Adopted repo with the shim installed by `loom adopt`.
  - Staging a valid record with no rules file commits, and the commit holds a rules file equal to `generate.py` output.
  - Staging an invalid record refuses with the checker's line, and nothing new is staged.
  - A commit touching only `README.md` doesn't run `yq`. Prove it with a `PATH` whose `yq` is a script that exits 1.
  - A record commit with that failing `yq` refuses with the install line.
  - A partly staged record (staged rev 1, working tree rev 2) generates from the staged copy.
- [ ] **Step 2: Write `test_status.py::test_yq_missing_issue`:** with a record present and `PATH` lacking `yq`, `issues()` holds the install line.
- [ ] **Step 3: Run them and see them fail.**
- [ ] **Step 4: Implement** `precommit.py`, the `githooks_run` call, the status issue, and a `yq:` line in `cmd_status` when a record exists.
- [ ] **Step 5: Run the full suite.** `script/test </dev/null`. Expected: all pass.
- [ ] **Step 6: Document** the pre-commit step in `docs/reference/intent-record.md`.
- [ ] **Step 7: Commit.**

### Task 10: Draft the seed (central)

**Files:**
- Create: `.claude/requirements.yaml`, `.claude/rules/requirements.md` (generated)

- [ ] **Step 1: Dispatch a fresh subagent** that hasn't seen the rulings. Its only source is `git show 74a5e97:docs/superpowers/specs/2026-11-26-mempalace-upstream-design.md`. Its brief carries the field rules from Task 6 and the record format from `docs/reference/intent-record.md`. It writes at most 40 requirement items plus the glossary they need, all `proposed` with a `propose` history entry, each `agreed`-shaped anchor quoting the spec with `where: "docs/superpowers/specs/2026-11-26-mempalace-upstream-design.md@74a5e97, <section>"`.
- [ ] **Step 2: Check it.** `python3 -I plugin/intent/check.py .claude/requirements.yaml` exits 0, apart from drift, which the next step fixes.
- [ ] **Step 3: Generate and commit.** The pre-commit writes the rules file. With every item still proposed, it holds only the header and standing lines.

### Task 11: Ratify the seed (central, attended)

- [ ] **Step 1: Present batches** of at most 5 requirement items in the spec's requirement-item format, each with its exact text as plain text in the chat message.
- [ ] **Step 2: Apply Frank's answers with Edit.** An accepted item goes `active` with `source: agreed` and an `activate` entry carrying his reply word for word. A rejected one retires as `rejected`. A changed one comes back whole in the next batch. The gate checks each edit.
- [ ] **Step 3: Keep the tally** (accepted unedited, changed, rejected) and count the gate's denies from `hooks.jsonl`. Write both to `~/loom-research/2026-11-27-intent-layer/replay/ratification.md`.
- [ ] **Step 4: Commit** after each batch. The pre-commit regenerates the rules file.

### Task 12: Replay and decide (central, attended)

- [ ] **Step 1: Have Frank mark each of the 27 rulings** keep or reverse, before he sees any score. Source: `~/loom-research/2026-11-27-intent-layer/replay/progress-2026-11-26-migration.md` (R1 to R22, plus the 5 final-review rulings at lines 116 to 122). Save his marks to `replay/marks.md`.
- [ ] **Step 2: Dispatch a fresh subagent** with only the ratified record and the 27 rulings. It scores each one `agrees`, `disagrees` or `silent`, citing the item ID it relied on.
- [ ] **Step 3: Write `replay/report.md`.** Include catches (reversed and `disagrees`), reversed rulings scored `agrees`, and kept rulings scored `disagrees`. Then the verdict: stop if none were reversed, stop if catches number fewer than half the reversed rulings, otherwise go to phase 2.
- [ ] **Step 4: Retire** the record's one-shot migration items with reason `removed`, through the gate, and commit.
- [ ] **Step 5: Bring Frank the verdict** and record it in the brainstorm state file.

---

## Calls Claude made in this plan

1. The gate denies when it can't rebuild an edit, instead of allowing. The spec left this to the builder and suggested allowing. Claude Code's Edit can match with quote normalization the gate doesn't copy, so allowing could let an unchecked edit land.
2. The pre-commit runs the checker before it regenerates.
3. Log rotation keeps one old file at 2 MB.
4. The guard's "logged" Bash calls become `note` records, and `loom-hook-report` gains a `noted` count.
5. Python checks use `#!/usr/bin/env -S python3 -I`.
6. The Bash read forms the gate allows are `yq` without in-place flags, `grep`, `cat`, `head`, `tail` and `wc`.
7. Tasks 1, 10, 11 and 12 run centrally. Tasks 2 to 9 are subagent-driven.
8. The existing beads loom-g7p6 and loom-ypqm become Tasks 2 and 4 under the new epic, instead of getting duplicates.
9. The guard protects only `.jsonl` files under `~/.claude/projects/`, so memory notes there stay writable. Copying a transcript out counts as a read.
