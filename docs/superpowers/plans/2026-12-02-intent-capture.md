# Intent Capture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every requirement hang off words the owner typed, capture intent on the spot, and move loom's record from the 40-item seed to six items from the 2026-12-02 discussion.

**Architecture:** The apply gate gains an anchor check that reads owner messages through `plugin/spine/owner.py`, with pasted spans stripped. The checker's budget becomes a warning. A new SessionStart spine check lists candidates waiting for a yes/no. A new process-rule piece carries the capture rules. Task 6 applies loom's record move through the live gate.

**Tech Stack:** Python 3 stdlib run as `python3 -I`, `yq` v4 (mikefarah) as a subprocess, bash, `unittest`, loom's `script/test`.

**Spec:** `docs/superpowers/specs/2026-12-02-intent-capture-design.md` (approved 2026-12-02, commit b6159ef). It revises `docs/superpowers/specs/2026-11-27-intent-layer-design.md`. The record and gate rules are in `docs/reference/intent-record.md`.

## Global Constraints

- Python is stdlib only and runs as `python3 -I`. No package installs.
- YAML is read only through `yq -o=json` (mikefarah v4), via `plugin/intent/record.py`.
- Every check is one file in `plugin/checks/` with the `# field: value` header from `docs/reference/loom-plugin.md`. Exit 0 allows, exit 0 with stdout adds context, exit 2 denies with one stderr line naming the next step. A check never emits `permissionDecision: "allow"`.
- Checks get the payload on stdin and `LOOM_STATE`, `LOOM_REPO_ROOT`, `LOOM_REPO_KEY` and `LOOM_TRANSCRIPT` (the main session's transcript) in the environment.
- The anchor check runs only on items created or whose `anchor` or `source` changed. It never re-checks existing items.
- Reply checks keep their current meaning. Only the anchor check strips pasted spans.
- Text a person reads (deny lines, docs, rule text, commit messages, code comments) follows Frank's prose rules: no em dashes, no semicolons, contractions, short active sentences.
- Commits carry no `Co-Authored-By` and no `Claude-Session` trailer.
- Build in a worktree. `~/repos/loom` is the live plugin folder, and plugin hooks load at session start or `/reload-plugins`.
- Python unit tests live in `lib/tests/<area>/test_*.py` and run from `lib/tests/<area>-unit.test.sh`.
- Run the full suite in the foreground as `script/test </dev/null > <log>`. 14 files fail on main before this work (loom-4wmx). Compare the FAILED lines against that list, and treat only new failures as yours.

## Review Focus

1. **An anchor quote that sits inside a pasted block.** Pasted text is wrapped in `<pasted_content id="N">` and `</pasted_content id="N">` in the owner's message. A quote found only inside that span must fail the anchor check (Tasks 1 and 2).
2. **An anchor naming a session with no transcript here.** A typo or another project's session id must deny with a line that names the session, never crash (Task 2).
3. **A Write that rewrites the whole record.** Unchanged old items without anchors must pass. Only new items and changed anchors get checked (Task 2).
4. **Curly quotes or re-wrapped lines in an anchor quote.** Whitespace and case fold, so re-wrapping passes. A curly quote against a straight one doesn't, and the deny says to quote exactly (Task 2).
5. **A record the SessionStart check can't read.** A missing `yq`, bad YAML or no record must print nothing and exit 0, so a session always starts (Task 4).

---

### Task 1: Owner helpers for anchors

**Files:**
- Modify: `plugin/spine/owner.py`
- Test: `lib/tests/spine/test_owner.py`

**Interfaces:**
- Produces: `strip_pasted(text: str) -> str`. Removes every `<pasted_content id="N">...</pasted_content id="N">` span, matched by the same id, and returns the rest.
- Produces: `session_path(current_path: str, session_id: str) -> str`. The transcript `<session_id>.jsonl` in the same folder as `current_path`.
- Produces: `Transcript.owner_said(quote, after=None, on_date=None, before=None, typed_only=False) -> bool`. `before` is a timestamp string. Rows at or after it don't count. `typed_only=True` matches against the owner's text with pasted spans stripped.
- Produces: `Transcript.owner_said_when(quote, on_date=None, typed_only=False) -> Optional[str]`. The raw timestamp of the earliest owner row that matches, or None.
- The module function `owner_said(...)` gains the same `before` and `typed_only` keywords.

- [ ] **Step 1: Write the failing tests** in `test_owner.py`:
  - `test_strip_pasted_removes_matched_span`: `strip_pasted('a <pasted_content id="7">secret</pasted_content id="7"> b')` returns text with no `secret`, and keeps `a` and `b`.
  - `test_strip_pasted_leaves_unmatched_ids`: an open tag with id 7 and a close tag with id 8 strip nothing.
  - `test_owner_said_typed_only_skips_paste`: an owner row whose only match sits inside a pasted span gives `False` with `typed_only=True` and `True` without it.
  - `test_owner_said_before_bound`: an owner row at 10:00 matches with `before` at 11:00 and doesn't with `before` at 09:00.
  - `test_owner_said_when_earliest`: two matching owner rows at 10:00 and 12:00 give the 10:00 raw timestamp.
  - `test_session_path_same_folder`: `session_path("/p/proj/abc.jsonl", "def")` is `/p/proj/def.jsonl`.
- [ ] **Step 2: Run them and see them fail.** `bash lib/tests/spine-unit.test.sh </dev/null`
- [ ] **Step 3: Implement** in `owner.py`. `Transcript` keeps a second folded text per owner row, built from `strip_pasted` of the raw text, so one read serves both modes.
- [ ] **Step 4: Run them and see them pass.** Same command. The existing owner tests still pass.
- [ ] **Step 5: Commit.** `git commit -m "Let owner checks skip pasted text and bound by time (intent capture)"`

### Task 2: The anchor check

**Files:**
- Modify: `plugin/intent/gate.py`, `plugin/checks/10-intent-apply-gate.py`
- Test: `lib/tests/intent/test_gate.py`, `lib/tests/intent-gate.test.sh`

**Interfaces:**
- Consumes: Task 1's `strip_pasted`, `session_path`, `Transcript.owner_said(..., before=, typed_only=)` and `Transcript.owner_said_when`.
- Produces: `anchor_session(where) -> Optional[str]`. The session id from a `where` string matching `session <uuid>` (lowercase hex, 8-4-4-4-12), or None.
- Produces: `anchor_changes(before: dict, after: dict) -> list[str]`. Keys of items that are new, or whose `anchor` or `source` changed, in record order.
- Produces: `verify_anchors(after: dict, keys: list[str], transcript) -> Optional[str]`. The first deny line, or None. `transcript` is a path or an `owner.Transcript` for the current session.
- Produces: `verify_anchor_order(after: dict, changes: list[Change], transcript) -> Optional[str]`. For each item `activate` change whose anchor names no session or the current one, the earliest owner row matching the quote must come before the latest showing of the change's needle.
- Changes: `verify_all(changes, transcript)` accepts a path or an `owner.Transcript`, so the check file reads the current transcript once.

Deny lines, word for word (`<ID>`, `<quote>`, `<date>`, `<session>` filled in, and `<quote>` cut to 57 characters plus `...` past 60):
- `<ID> has no anchor quoting the owner. Quote the owner's words in anchor.quote, with anchor.date, or ask the owner to state the intent.`
- `<ID>'s anchor quote "<quote>" isn't in anything the owner typed on <date> in session <session>. Quote the owner's words exactly, or ask the owner to state the intent.`
- `<ID>'s anchor names session <session>, and Loom can't find its transcript in this project. Name a session from this project, or quote the owner from this one.`
- `<ID>'s anchor comes from a message typed after its text was last shown, so the reply can't be its own anchor. Anchor it to what the owner said before.`
- An unreadable format reuses `FORMAT_DENY`.

- [ ] **Step 1: Write the failing tests** in `test_gate.py`, with transcripts built by the file's `human` and `assistant` helpers:
  - `test_new_item_without_anchor_denied`: a new proposed item with no `anchor` gets the "has no anchor" line.
  - `test_new_item_anchor_typed_passes`: a new proposed item with `source: owner` and a quote the owner typed that day passes.
  - `test_anchor_inside_paste_denied`: the quote appears only inside a pasted span, so the "isn't in anything the owner typed" line comes back.
  - `test_anchor_curly_quote_denied`: the owner typed a straight apostrophe and the anchor has a curly one. Denied.
  - `test_anchor_rewrapped_passes`: the quote differs from the typed text only in line breaks. Passes.
  - `test_anchor_wrong_date_denied`: the quote matches, but on another local date. Denied.
  - `test_anchor_names_other_session`: `where` names a session whose transcript file in the same folder holds the quote. Passes, and the current transcript doesn't hold it.
  - `test_anchor_missing_session_denied`: `where` names a session with no file. The "can't find its transcript" line comes back.
  - `test_unchanged_items_not_rechecked`: a Write of the whole record leaves three old items without anchors untouched and adds one anchored item. Passes.
  - `test_anchor_change_rechecked`: an existing item's `anchor.quote` changes to words the owner never typed. Denied.
  - `test_reply_as_anchor_denied`: an `agreed` item activates, and its anchor quote is the same "Accept all." typed after the text was shown. The "can't be its own anchor" line comes back.
  - `test_anchor_before_showing_passes`: the anchor reply comes before the showing and a separate reply comes after. Passes.
  - `test_anchor_order_skipped_for_other_session`: the anchor names an earlier session. Activation checks only the reply.
- [ ] **Step 2: Add one end-to-end case** to `intent-gate.test.sh`: a Write that adds an item whose anchor the transcript doesn't hold exits 2, and its stderr starts with the item ID.
- [ ] **Step 3: Run them and see them fail.** `bash lib/tests/intent-unit.test.sh </dev/null` and `bash lib/tests/intent-gate.test.sh </dev/null`
- [ ] **Step 4: Implement** in `gate.py`, and wire it into `check_edit` in the check file. Build one `owner.Transcript` from `LOOM_TRANSCRIPT`, then run `verify_all`, then `verify_anchors(after, anchor_changes(before, after), t)`, then `verify_anchor_order(after, changes, t)`. The first line found denies. A different session's transcript is read only when an anchor names it, at most once per session per call. The current session id is the base name of `LOOM_TRANSCRIPT` without `.jsonl`.
- [ ] **Step 5: Run them and see them pass.** Same commands, plus `bash lib/tests/spine-check-headers.test.sh </dev/null`.
- [ ] **Step 6: Commit.** `git commit -m "Refuse a requirement whose anchor the owner didn't type (intent capture)"`

### Task 3: The budget becomes a warning

**Files:**
- Modify: `plugin/intent/check.py`, `plugin/intent/precommit.py`
- Test: `lib/tests/intent/test_check.py`, `lib/tests/intent-precommit.test.sh`

**Interfaces:**
- Produces: `check.warnings(rec: dict) -> list[str]`. One line when active items exceed `budget`: `record: <n> active items exceed budget <b>. Check that each still sits at the owner's altitude.`
- Changes: `check.problems` no longer reports the budget. A non-integer `budget` is still a problem.
- Changes: the CLI prints problems, then each warning prefixed `warning: `. It exits 1 only when there are problems.
- Changes: the pre-commit prints warnings to stderr and goes on.

- [ ] **Step 1: Update the tests.** In `test_check.py`, `over-budget.yaml` gives `problems == []` and exactly one `warnings` line naming 41 and 40. Add `test_cli_warning_exits_zero`: the CLI on `over-budget.yaml` prints a line starting `warning: record: 41` and exits 0. In `intent-precommit.test.sh`, a staged record over budget commits, and stderr holds the warning.
- [ ] **Step 2: Run them and see them fail.** `bash lib/tests/intent-unit.test.sh </dev/null` and `bash lib/tests/intent-precommit.test.sh </dev/null`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them and see them pass.** Same commands, plus `bash lib/tests/requirements-record.test.sh </dev/null`.
- [ ] **Step 5: Commit.** `git commit -m "Turn the requirements budget into a warning (intent capture)"`

### Task 4: Candidates come back at session start

**Files:**
- Create: `plugin/intent/candidates.py`, `plugin/checks/20-intent-candidates.py`
- Test: `lib/tests/intent/test_candidates.py`

**Interfaces:**
- Produces: `candidates.waiting(rec: dict) -> tuple[list[str], list[str]]`. The IDs of `proposed` items and the names of `proposed` terms, in record order.
- Produces: `candidates.message(ids: list[str], terms: list[str], session_id: Optional[str] = None, cap: int = 10) -> str`. Up to two lines, joined with a newline (Ruling R9b):
  - When `session_id` is given, first exactly: `Anchors captured in this session name it in `where` as `session <session_id>`.`
  - When any candidates wait, then exactly: `Requirement candidates wait for the owner's yes/no: <names>. Bring them to the owner at the end of the current task, with each one's exact text.` `<names>` lists the IDs, then each term as `the term <NAME>`, joined with commas and a final "and". Past `cap` names it ends with `and <k> more`.
  - Empty when there's no session id and nothing waits.
- The check passes the payload's `session_id` to `message`, so in a repo with a readable record every session start prints at least the session line.
- The check header:

```
# check: intent-candidates
# event: SessionStart
# fail: open
# reason: Candidates the owner hasn't answered come back when the next session starts.
# added: 2026-12-02, intent capture
# priority: 50
```

- [ ] **Step 1: Write the failing tests** in `test_candidates.py`:
  - `test_waiting_lists_proposed_only`: a record with one active, two proposed and one retired item, plus one proposed term, gives the two proposed IDs and the term.
  - `test_message_empty_when_none`: `message([], [])` is `""`.
  - `test_message_session_line`: `message([], [], session_id="abc")` is exactly the session line with `session abc`.
  - `test_message_names_items_and_terms`: `message(["loom-REQ-47"], ["FOO"])` is the exact sentence above, with `loom-REQ-47 and the term FOO`.
  - `test_message_session_then_candidates`: with a session id and one candidate, the session line comes first and the candidates sentence second.
  - `test_message_caps_long_lists`: 12 IDs with `cap=10` lists 10 and ends the list with `and 2 more`.
  - `test_check_silent_without_record`: running the check file with `LOOM_REPO_ROOT` set to an empty folder prints nothing and exits 0.
  - `test_check_silent_on_bad_yaml`: the same with an unparseable record, and with `PATH` holding no `yq`.
  - `test_check_prints_message`: a record with one proposed item, and a payload with a `session_id`, prints both lines and exits 0.
  - `test_check_prints_session_line_alone`: a readable record with nothing proposed prints only the session line.
- [ ] **Step 2: Run them and see them fail.** `bash lib/tests/intent-unit.test.sh </dev/null`
- [ ] **Step 3: Implement** `candidates.py` and the check file. The check reads `$LOOM_REPO_ROOT/.claude/requirements.yaml` with `record.load_path`. Any `RecordError` or a missing file means no output and exit 0.
- [ ] **Step 4: Run them and see them pass.** Same command, plus `bash lib/tests/spine-check-headers.test.sh </dev/null` and `bash lib/tests/spine-dispatch.test.sh </dev/null`.
- [ ] **Step 5: Commit.** `git commit -m "List requirement candidates when a session starts (intent capture)"`

### Task 5: The capture rule and the docs

**Files:**
- Create: `plugin/rules/sections/15-intent-capture.md`
- Modify: `.claude/rules/loom-process.md` (regenerated), `docs/reference/intent-record.md`, `docs/reference/loom-plugin.md`, `docs/superpowers/specs/2026-11-27-intent-layer-design.md` (one pointer line under its title)
- Test: `lib/tests/spine/test_rules.py` (existing tests cover the new piece), `lib/tests/spine-rules.test.sh`

- [ ] **Step 1: Write the piece** with exactly this text:

```
<!-- piece: intent -->
## Requirements capture

These rules apply in an Adopted repo that has `.claude/requirements.yaml`. Guest repos never capture.

### Where items come from

Every item hangs off words the owner typed. Either the owner stated the intent (`source: owner`, and the anchor quotes the statement), or you worded it and the owner agreed in discussion (`source: agreed`, and the anchor quotes that reply). A spec, plan or design doc can explain an item but never anchors one. The apply gate refuses an anchor the owner didn't type.

### The brainstorm is the discussion stage

- Probe for what the owner hasn't considered, at the owner's altitude. Their answers become items.
- Altitude is set per topic. Never write an item more detailed than what the owner said on its topic.
- When the owner calls a question implementation detail, that topic has gone too deep. Stop there and settle the rest yourself.
- An item you raise goes to the owner as a question first. Their answer is its anchor.
- Discussion is done when every reason the owner gave has an item and the next question would be implementation detail.

### The Requirements delta

A brainstorm's design doc ends with a "Requirements delta" section that lists each new or changed item with its exact text, and records the session id of the discussion. Take the yes/no in chat in the session that applies the changes, then apply them with Edit. Anchors from the discussion name its session in `where`, as `session <id>`.

### Capture on the spot

When the owner states an intent during a task:

1. Write it to the record right away as a `proposed` item. Your EARS version goes in `text`. The owner's words go in an `owner` anchor whose `where` names this session as `session <id>`, from the line at session start. Say so in one line.
2. The words bind this session now. The record carries them into later sessions.
3. At the end of the task, bring the yes/no. When the intent raises questions, run a short brainstorm round first.
4. When the intent changes the work in progress, do the yes/no and any round right away.
```

- [ ] **Step 2: Regenerate loom's rules file.** `python3 -I plugin/spine/rules.py assemble > .claude/rules/loom-process.md`
- [ ] **Step 3: Update `docs/reference/intent-record.md`.** Add a "Where items come from" section (the two sources, the anchor check, pasted text skipped, `where` naming a session). Add the five new deny lines to the deny table, including the "isn't in this session's transcript" line from Ruling R9a. Change the budget row and text to say it warns. Add a short "Capture" section that points at the rule piece and the SessionStart check. Remove the limit that says a pasted document can anchor items, since Task 2 closes it.
- [ ] **Step 4: Update `docs/reference/loom-plugin.md`.** Add `intent-candidates` under "Shipped checks", with its header and what it prints.
- [ ] **Step 5: Add the pointer** under the 11-27 spec's title: `Revised by docs/superpowers/specs/2026-12-02-intent-capture-design.md, which lists the sections it supersedes.`
- [ ] **Step 6: Run the tests.** `bash lib/tests/spine-unit.test.sh </dev/null` and `bash lib/tests/spine-rules.test.sh </dev/null`. Then the full suite, `script/test </dev/null > <log>`, and compare its FAILED lines against the 14-file baseline.
- [ ] **Step 7: Commit.** `git commit -m "Ship the requirements capture rules and document the anchor check (intent capture)"`

### Task 6: Move loom's record (central, attended)

Runs on main after the branch merges and Frank runs `/reload-plugins`, so the anchor check is live. The anchors name session `d8663304-50ad-4645-851a-5f6b79919365`.

- [ ] **Step 1: Confirm the gate is live.** A read of the record logs an `intent-apply-gate` allow in `~/.loom/logs/loom-b8c3706b/hooks.jsonl`, and `plugin/checks/20-intent-candidates.py` is in the loaded checks.
- [ ] **Step 2: Show batch 1.** Items loom-REQ-41@1 to loom-REQ-45@1 from the spec's Requirements delta, in the review-item format, with each exact text as plain text.
- [ ] **Step 3: Show batch 2.** loom-REQ-46@1, the two new terms, the LIZA CONTENT update with its exact new definition, and one retirement decision. That decision lists all 40 seed items as `ID@1` and the 11 terms by name (decision 11).
- [ ] **Step 4: Apply with Edit** after each reply. Don't restate any text or `ID@rev` between Frank's reply and the Edit. New items carry `propose` and `activate` entries, with anchors per the spec. Superseded items get `retired.by` per the spec. The rest retire as `removed` with the why "seed pitched at implementation altitude, replaced by the 2026-12-02 discussion".
- [ ] **Step 5: Check and commit.** `python3 -I plugin/intent/check.py .claude/requirements.yaml` exits 0. Commit, and the pre-commit regenerates the rules file with six active items. Push.
- [ ] **Step 6: Record it.** Close the beads, note the result in the epic, and add an item to `~/loom-research/2026-11-27-intent-layer/01-brainstorm-state.md`.

---

## Calls made in this plan

1. The anchor-order rule applies to `owner` and `agreed` items alike. The spec named `agreed`, but a reply can't be its own anchor for either.
2. The order rule runs only when the anchor is in the current session. An anchor from another session was checked when the item was created.
3. Pasted spans are stripped for anchors only. Replies keep their current matching, so nothing that passes today starts failing.
4. Candidates get their own module (`plugin/intent/candidates.py`), so the SessionStart check stays a thin wrapper that unit tests can reach.
5. The SessionStart check is fail open with priority 50, since a crash there must never block a session.
6. Loom's `.claude/rules/loom-process.md` is regenerated in Task 5, so the status line doesn't report it stale after the merge.
7. Tasks 1 to 5 are subagent-driven. Task 6 runs centrally and attended.
