# Loom Plugin Spine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn Loom into one Claude Code plugin, off by default and switched per repo by a `loom` CLI. In an Adopted or Guest repo, one hook dispatcher per event runs registered checks and logs every outcome. The plugin ships with zero real checks.

**Architecture:** The plugin lives in `plugin/`, and the repo root becomes its marketplace. Three `hooks.json` entries call one Python dispatcher. It resolves repo state through the common git dir, runs matching check files in filename order, and logs to `~/.loom/logs/<repo-key>/hooks.jsonl`. A bash CLI (`plugin/bin/loom`) does the switching: it writes settings, assembles the rules file, sets up beads and chains Loom's git hooks.

**Tech Stack:** bash, Python 3.11+ stdlib run as `python3 -I`, git, the Claude Code plugin system (CLI 2.1.332), bd.

**Spec:** `docs/superpowers/specs/2026-11-27-loom-plugin-spine-design.md`

## Global Constraints

- The plugin manifest sets `"defaultEnabled": false`. Plugin id is `loom@loom`, from marketplace `loom`, GitHub source `fkberthold/loom` (public).
- Companions switched with Loom are `superpowers@claude-plugins-official` and `beadpowers@beadpowers-dev`. `beadpowers-dev` is GitHub `fkberthold/beadpowers`.
- There are exactly three repo states: `off`, `adopted`, `guest`. In an Off repo the dispatcher exits 0 with no output and writes nothing.
- Hook output is capped at 10,000 characters. SessionStart output stays under 9,000.
- A PreToolUse deny is exit 2 plus stderr. Never emit `permissionDecision: "allow"`, which would skip the user's permission prompts.
- The constitution allows bash plus `python3 -I` stdlib kernels. No package installs and no jq dependency.
- Since 3.11, `python3 -I` drops the script dir from `sys.path`. Every Python entry point inserts its own directory first.
- No environment variable bypasses any check. The old `LOOM_*_SKIP` variables are ignored.
- Logs go to `~/.loom/logs/<repo-key>/hooks.jsonl` and exceptions to `~/.loom/state/<repo-key>/exceptions.jsonl`. Nothing Loom writes while running lands inside a repo.
- Tests are bash files `lib/tests/spine-*.test.sh`, run by `script/test`. Python units live in `lib/tests/spine/test_*.py` and run through `lib/tests/spine-unit.test.sh`.
- Tests set `HOME` to a temp dir and never touch the real `~/.claude` or `~/.loom`.
- Before Task 2, run `script/test` and record the failing files in the ledger. A task passes when it adds no failing file.
- Text a person or agent reads follows Frank's prose rules: no em dashes, no semicolons, contractions, sentences of 25 words or fewer. That covers deny lines, the status line, CLI output and docs.
- Commits carry no `Co-Authored-By` or `Claude-Session` trailer. Work stays on branch `frank/loom-plugin-spine`.
- The CLI never prompts. Frank runs it as `! loom adopt`, where stdin isn't a terminal, so choices are flags.

## Review Focus

1. **Transcript format drift.** A Claude Code update drops or renames `origin`. Owner verification fails closed and logs a `verify-format` error, so the report shows it. Test: Task 5.
2. **Concurrent retries.** Two workers retry the same excepted call at once. Exactly one gets the grant. Test: Task 6.
3. **Huge or broken payloads.** A PostToolUse payload carries a multi-megabyte `tool_response`, or stdin isn't JSON. The dispatcher fails open fast and logs one error. Test: Task 4.
4. **A tracked hooks folder.** `core.hooksPath` points at a tracked folder (husky). `loom guest` writes nothing tracked, reports the guards missing and exits 1. Test: Tasks 9 and 11.
5. **Settings files with other content.** `.claude/settings.json` already holds permissions or other plugins. `loom adopt` then `loom off --remove-tracked` leaves the file byte-for-byte equal. Test: Task 10.

## File map

```
.claude-plugin/marketplace.json     marketplace "loom", one plugin, source ./plugin
plugin/.claude-plugin/plugin.json   name loom, no version (installs track the commit), defaultEnabled false
plugin/hooks/hooks.json             PreToolUse, PostToolUse, SessionStart -> spine/dispatch.py <Event>
plugin/checks/.gitkeep              the registry, empty in this project
plugin/spine/state.py               repo discovery, repo key, state, JSON CLI
plugin/spine/log.py                 ~/.loom paths, JSONL append and read
plugin/spine/registry.py            check headers, loading, matching, validate CLI
plugin/spine/dispatch.py            the dispatcher
plugin/spine/status.py              SessionStart status line and its issue sources
plugin/spine/owner.py               owner verification
plugin/spine/exceptions.py          exception requests and grants, CLI
plugin/spine/report.py              per-check summary, dodges, nudges, CLI
plugin/spine/rules.py               rules assembly and name check, CLI
plugin/spine/settings.py            JSON merges for settings and workflow.json, CLI
plugin/rules/sections/*.md          one rules section per returned piece
plugin/bin/loom                     the CLI
plugin/bin/loom-hook-report         wrapper for report.py
plugin/lib/githooks.sh              shim install, chaining, removal, runner
plugin/lib/guards.sh                Guest pre-commit, commit-msg, pre-push guards
plugin/lib/exclude.sh               the BEGIN LOOM block in the common dir's info/exclude
lib/tests/fixtures/spine/           fixture checks, fake claude, fake bd
docs/reference/loom-plugin.md       probe results, state commands, check format
```

---

### Task 1: Probe the plugin mechanics (central, attended)

Central runs this task, not a worker. It touches `~/.claude`.

**Files:**
- Create: `docs/reference/loom-plugin.md` (section `## Probe results`)
- The scratch plugin lives in the session scratchpad and never gets committed.

- [ ] **Step 1: Back up** `~/.claude/settings.json`, `~/.claude/plugins/installed_plugins.json` and `~/.claude/plugins/known_marketplaces.json` to `~/.loom/backups/<date>-probe/`.
- [ ] **Step 2: Build the probe marketplace in the scratchpad.**
  - The marketplace is `.claude-plugin/marketplace.json`: name `loom-probe-mkt`, plugin `loom-probe`, source `./probe`.
  - Add `probe/.claude-plugin/plugin.json` with `defaultEnabled: false`.
  - Add `probe/hooks/hooks.json`, registering PreToolUse and SessionStart to `probe/hooks/log.sh`.
  - `log.sh` appends its stdin, plus whether `CLAUDE_PLUGIN_ROOT` and `CLAUDE_ENV_FILE` are set, to `<scratch>/probe.log`.
  - At PreToolUse, `log.sh` also prints `{"hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":"PROBE-CONTEXT-7731"}}`.
- [ ] **Step 3: Answer each question with evidence** (the command and its result) under `## Probe results` in `docs/reference/loom-plugin.md`. If hooks don't fire under `claude -p` because the scratch folder isn't trusted, ask Frank to open one interactive session there and accept trust.

| # | Question | How |
|---|---|---|
| Q1 | Does a relative `./probe` source install? | `claude plugin marketplace add <dir>`, then `claude plugin install loom-probe@loom-probe-mkt --scope local` in a scratch git repo |
| Q2 | Which files do `install --scope local` and `--scope project` write? Do they add a user-scope `enabledPlugins` entry or `extraKnownMarketplaces`? | diff the three settings files and `installed_plugins.json` |
| Q3 | Do hooks fire in that repo and stay silent in another? | `claude -p "Run: echo probe"` in each, then read probe.log |
| Q4 | Inside a worker, what are `transcript_path`, `session_id` and `agent_id`? | `claude -p` asking for one general-purpose subagent that runs `echo sub` |
| Q5 | Does project `true` beat user `false` in `enabledPlugins`? Does a direct JSON edit take effect next session? | set user false and project true, rerun Q3 |
| Q6 | Does PreToolUse `additionalContext` reach the model? | ask `claude -p` to quote any line containing PROBE-CONTEXT |
| Q7 | Is `CLAUDE_ENV_FILE` set at SessionStart, and do its exports reach the Bash tool? | write `export LOOM_PROBE=1` to it, then `echo $LOOM_PROBE` |
| Q8 | After an edit to `log.sh` in the marketplace dir, does the next session run the edit? Or a cached copy until `claude plugin update`? | edit, rerun Q3 |
| Q9 | With a marketplace `loom` already added from a folder, does a project's `extraKnownMarketplaces` entry for `loom` (GitHub) replace it? | add both, run `claude plugin marketplace list` |

- [ ] **Step 4: Remove the probe.** Run `claude plugin uninstall loom-probe@loom-probe-mkt` at each scope used, then `claude plugin marketplace remove loom-probe-mkt`. Diff the backups against the live files. Only probe entries may differ, and they must be gone.
- [ ] **Step 5: Check the plan's assumptions.**
  - The plan assumes yes to Q1, Q5, Q6 and Q7.
  - It derives the main transcript from either Q4 path.
  - Record each mismatch as a ledger ruling and adjust the owning task before dispatching it.
  - If Q1 or Q5 fails, stop and take it to Frank. Plugin scoping is the spine.
- [ ] **Step 6: Commit** `docs/reference/loom-plugin.md`.

### Task 2: Plugin skeleton and state resolver

**Files:**
- Create: `.claude-plugin/marketplace.json`, `plugin/.claude-plugin/plugin.json`, `plugin/hooks/hooks.json`, `plugin/checks/.gitkeep`, `plugin/spine/state.py`, `plugin/spine/log.py`, `plugin/spine/dispatch.py` (stub)
- Test: `lib/tests/spine-manifest.test.sh`, `lib/tests/spine-unit.test.sh`, `lib/tests/spine/test_state.py`

**Interfaces:**
- Produces:
  - **`state.find_repo(cwd: str) -> Repo | None`**, with `Repo(toplevel, common_dir, main_root)`.
    - It uses file reads only, no git subprocess. Walk up to `.git`.
    - A `.git` file means a linked worktree. Read its `gitdir:`, then that dir's `commondir`.
    - `main_root` is the common dir's parent when the common dir is named `.git`. Otherwise it's `toplevel`. All paths are realpaths.
  - **`state.repo_key(main_root: str) -> str`** returns `f"{basename(main_root)}-{sha1(main_root)[:8]}"`. That's today's formula (`loom/scripts/loom-guest:32-38`) applied to the main checkout.
  - **`state.resolve(cwd: str) -> State`**, with `State(name, root, main_root, repo_key, guest: dict)`.
    - Guest when `<main_root>/.claude/workflow.json` has `guest.active == true`.
    - Otherwise Adopted when `"state": "adopted"` is in `<toplevel>/.claude/workflow.json` or `<main_root>/.claude/workflow.json`.
    - Otherwise Off. A missing cwd, a non-repo, or unreadable or invalid JSON all count as absent.
  - **`python3 -I plugin/spine/state.py [cwd]`** prints `State` as JSON and exits 0.
  - **`log.py`:**
    - `loom_home() -> str` returns `$HOME/.loom`.
    - `log_path(repo_key) -> str` and `state_dir(repo_key) -> str`.
    - `now() -> str` returns UTC ISO with milliseconds and a `Z`.
    - `append(repo_key, record: dict) -> None` adds `ts`, makes the dirs, and writes the line with one `os.write` on an O_APPEND fd.
    - `read(repo_key) -> Iterator[dict]` skips bad lines.
  - **`dispatch.py <Event>`** for now reads stdin, resolves state from the payload's `cwd` and exits 0 silently. Task 4 builds the real loop.

- [ ] **Step 1: Write the failing tests** in `lib/tests/spine/test_state.py`. Each builds temp repos with `git init`.
  - `test_main_checkout_off`: no config means `name == "off"`.
  - `test_adopted_from_committed_config`: `{"state":"adopted"}` means `"adopted"`, and `repo_key` matches `^<basename>-[0-9a-f]{8}$`.
  - `test_guest_from_main_root_in_linked_worktree`:
    - Put a guest config in the main checkout, then `git worktree add` a worktree with no config.
    - Resolving from a subdir of the worktree gives `"guest"`.
    - `main_root` is the main checkout, and `repo_key` equals the main checkout's key. This is spec review focus 3.
  - `test_repo_key_matches_old_formula`: equals `basename + "-" + sha1(realpath)[:8]`.
  - `test_non_repo_is_off`: a plain temp dir and a missing path both give `"off"` with `root is None`.
  - `test_bad_json_is_absent`: a workflow.json containing `{` gives `"off"`.
- [ ] **Step 2: Write `lib/tests/spine-manifest.test.sh`.** Use `python3 -I -c` for JSON. It asserts:
  - `plugin.json` has `name == "loom"` and `defaultEnabled is False`.
  - `marketplace.json` has `name == "loom"` and exactly one plugin, `loom`, with source `./plugin`.
  - `hooks.json` registers exactly PreToolUse and PostToolUse (matcher `*`) plus SessionStart (matcher `startup|resume|clear|compact`).
  - Each event has one command, `python3 -I "${CLAUDE_PLUGIN_ROOT}/spine/dispatch.py" <Event>`, with `timeout: 60`.
  - `plugin/` holds no `skills/`, `commands/` or `agents/` directory.
- [ ] **Step 3: Write `lib/tests/spine-unit.test.sh`.** It runs `python3 -I -m unittest discover -s lib/tests/spine -t lib/tests/spine -v` from the repo root and exits with its code.
- [ ] **Step 4: Run** `bash lib/tests/spine-manifest.test.sh; bash lib/tests/spine-unit.test.sh`. Expected: FAIL, with missing files and modules.
- [ ] **Step 5: Implement** the files above.
- [ ] **Step 6: Run** both tests, then `script/test`. Expected: both PASS, and no new failing file against the baseline.
- [ ] **Step 7: Commit** with "Add the Loom plugin skeleton and repo state resolver (loom-4xuv)".

### Task 3: Check registry

**Files:**
- Create: `plugin/spine/registry.py`
- Create fixture checks in `lib/tests/fixtures/spine/checks/`: `10-fixture-deny.sh`, `11-fixture-deny-two.sh`, `20-fixture-context.sh`, `21-fixture-context-two.sh`, `30-fixture-crash-closed.sh`, `31-fixture-crash-open.sh`, `32-fixture-hang.sh`, `50-fixture-banner.sh`, `51-fixture-big.sh`
- Test: `lib/tests/spine/test_registry.py`, `lib/tests/spine-check-headers.test.sh`

**Interfaces:**
- Consumes: none.
- Produces:
  - **`Check(name, path, event, tools: re.Pattern | None, match_kind: "path" | "command" | None, match_value, fail: "open" | "closed", reason, added, priority: int | None)`**.
  - **`HeaderError(path, message)`**.
  - **`parse_header(path) -> Check`**.
    - The header is the leading run of `# key: value` lines after an optional shebang.
    - Every check requires `check`, `event`, `fail`, `reason` and `added`.
    - PreToolUse and PostToolUse also require `tools`, a regex full-matched on `tool_name`. SessionStart also requires an int `priority`.
    - `match` is optional: `path <glob>` or `command <regex>`.
    - `check` must equal the filename minus its leading `NN-` and extension, and the file must be executable.
  - **`load(checks_dir, event) -> tuple[list[Check], list[HeaderError]]`** returns that event's checks sorted by filename. Bad files go in the error list.
  - **`matches(check, payload, root) -> bool`**.
    - `tools` must match first.
    - For `path`, the candidates are `tool_input.file_path`, `tool_input.notebook_path`, and, for Bash, each whitespace token of `command` with quotes stripped. Each candidate is made relative to `root` when it's under it, then run through `fnmatch`.
    - For `command`, it's `re.search` on Bash `command`.
  - **`target(payload) -> str`**:
    - For Bash, `command.strip()`.
    - For tools with `file_path` or `notebook_path`, that path's realpath.
    - Otherwise, `tool_name`.
  - **`python3 -I plugin/spine/registry.py validate DIR...`** prints each `HeaderError` and exits 1 when there's any.
- Fixture behavior:
  - `10`: `tools: Bash`, `match: command ^echo loom-fixture-deny`, `fail: closed`. It writes `Use echo loom-fixture-ok instead.` to stderr and exits 2.
  - `11`: the same, with name `fixture-deny-two`.
  - `20` and `21`: `tools: Edit|Write`, `match: path notes/*.md`. They print `fixture context one` and `fixture context two`.
  - `30` and `31`: `match: command loom-fixture-crash`. `fail: closed` and `fail: open` respectively. Both exit 7.
  - `32`: sleeps 60.
  - `50`: SessionStart, priority 10, prints 200 characters. `51`: priority 20, prints 12,000 characters.

- [ ] **Step 1: Write the failing tests** in `test_registry.py`:
  - `test_parse_valid_header`: `10` parses with `fail == "closed"` and `match_kind == "command"`.
  - `test_missing_field_raises`: a temp check without `reason` raises `HeaderError` naming `reason`.
  - `test_name_must_match_filename`.
  - `test_sessionstart_needs_priority`.
  - `test_not_executable_raises`.
  - `test_load_filters_event_and_sorts`: PreToolUse gives the names from `10` through `32` in filename order.
  - `test_matches_command_and_tools`: `10` matches Bash `echo loom-fixture-deny x` but not Bash `ls` or Edit.
  - `test_matches_path_relative_to_root`: `20` matches Edit `<root>/notes/a.md` but not `<root>/src/a.md`.
  - `test_matches_path_in_bash_token`: a check with `match: path .claude/requirements.yaml` and `tools: Bash` matches `sed -i s/a/b/ '.claude/requirements.yaml'`.
  - `test_target_forms`.
- [ ] **Step 2: Write `lib/tests/spine-check-headers.test.sh`.**
  - `registry.py validate plugin/checks lib/tests/fixtures/spine/checks` exits 0. This is the spec's header suite test.
  - A temp dir holding one check without `fail` makes it exit 1, and the output names `fail`.
- [ ] **Step 3: Run** both. Expected: FAIL.
- [ ] **Step 4: Implement** `registry.py` and the fixtures.
- [ ] **Step 5: Run** both. Expected: PASS.
- [ ] **Step 6: Commit** with "Add the check registry and fixture checks (loom-4xuv)".

### Task 4: Dispatcher run loop, log and status line

**Files:**
- Modify: `plugin/spine/dispatch.py`
- Create: `plugin/spine/status.py`
- Test: `lib/tests/spine-dispatch.test.sh`, `lib/tests/spine-latency.test.sh`, `lib/tests/spine/test_dispatch.py`

**Interfaces:**
- Consumes: `state.resolve`, `registry.load`, `registry.matches`, `registry.target`, `log.append`, `log.read`, `log.state_dir`.
- Produces:
  - **`run_check(check, payload, env, timeout=10.0) -> Result`**, with `Result(kind: "allow" | "deny" | "context" | "error", text)`.
    - Exit 0 with empty stdout is allow. Exit 0 with stdout is context.
    - Exit 2 is deny, and the text is the first stderr line.
    - Any other exit, or a timeout, is error.
  - **`check_env(state, payload) -> dict`** adds `LOOM_STATE`, `LOOM_REPO_ROOT`, `LOOM_REPO_KEY` and `LOOM_TRANSCRIPT` to the environment. `LOOM_TRANSCRIPT` is the raw `transcript_path` until Task 5.
  - **Checks dir:** `$CLAUDE_PLUGIN_ROOT/checks`, falling back to the dir two levels above `dispatch.py`.
  - **Log records:**
    - One per matched check: `{"kind":"check","session","agent","event","tool","check","outcome":"allow|deny|context|exception|error","ms"}`. Deny and exception records add `target`, cut to 200 characters. `agent` is `agent_id` or `"main"`.
    - One per call: `{"kind":"call","session","agent","event","tool","outcome":"pass|deny|context|error"}`.
    - One per failure: `{"kind":"error","check": <name or "_dispatcher" or "_header">,"error": <first 300 chars>}`.
  - **PreToolUse:**
    - Matching runs before any process starts.
    - The first deny ends the run and exits 2 with the deny text below.
    - Context texts are joined with a blank line and sent as `hookSpecificOutput.additionalContext`.
    - A `fail: closed` error becomes a deny with the line `Check <name> crashed. Ask the owner to look at the Loom log.` A `fail: open` error allows and logs.
  - **PostToolUse:** a deny prints `{"decision":"block","reason": <line>}` and exits 0. Context works as at PreToolUse.
  - **SessionStart:**
    - Output is additionalContext with `status.line(state, n_checks)` first, then check texts in priority order (lower first).
    - The total stays at 9,000 characters or fewer. A text that doesn't fit gets cut to fit, followed by `[cut, full text in <path>]`. Later checks get only that pointer line.
    - Full texts are saved to `<state_dir>/session-start/<check>.txt`.
    - When the state is Guest with `bd_mode == "personal"` and `CLAUDE_ENV_FILE` is set, append `export BEADS_DIR=<loom_home>/guests/<repo_key>/.beads` to it.
  - **Dispatcher crash:** anywhere, it logs an error under the repo key (or `_unknown`), exits 0 and prints nothing.
  - **`status.line(state, n_checks) -> str`** returns `Loom: <state>. Checks: <n>.` followed by each issue from `status.issues(state)` as a sentence. After 3 issues it adds `Run loom status for more.`
  - **`status.issues(state) -> list[str]`** starts with one source. Error records newer than `<state_dir>/last-session-start` give `<k> hook errors since the last session. Run loom-hook-report.` SessionStart rewrites the marker after reading it. Tasks 7, 8 and 9 add sources.
- Deny text for the main session (exact):

```
Loom check <name> blocked this. <check line>
If you think the check is wrong here, ask the owner. Name the check and say why. If they agree, run `loom exception <name> --last-deny --quote '<their words>'` and retry once.
```

- Deny text when the payload has `agent_id` (exact):

```
Loom check <name> blocked this. <check line>
You're a worker, so don't ask the owner yourself. Report this block to the main session and stop this step. Retry once the main session says the owner agreed.
```

- [ ] **Step 1: Write the failing tests** in `lib/tests/spine-dispatch.test.sh`.
  - Setup: temp `HOME`, temp repos, and a temp plugin root whose `checks/` holds copies of the named fixtures. `CLAUDE_PLUGIN_ROOT` points at the temp root.
  - Run `python3 -I plugin/spine/dispatch.py <Event>` with payloads built in the test.
  - `off_repo_silent`: an Off repo with a Bash payload exits 0 with empty stdout and stderr, and `$HOME/.loom` doesn't exist.
  - `first_deny_wins`: an Adopted repo with `10` and `11`, Bash `echo loom-fixture-deny`.
    - It exits 2, and stderr names `fixture-deny` and not `fixture-deny-two`.
    - The log has one deny record and no record for `fixture-deny-two`.
  - `context_merged`: `20` and `21`, Edit `notes/a.md`. The stdout JSON additionalContext holds both texts.
  - `no_match_one_record`: Bash `ls` exits 0 and writes exactly one `call` record with outcome `pass` and zero `check` records.
  - `crash_closed_denies` and `crash_open_allows_logs_error`.
  - `worker_deny_text`: with `agent_id` in the payload, stderr contains `You're a worker`.
  - `sessionstart_budget`: `50` and `51`.
    - Output is under 9,000 characters, starts with `Loom: adopted. Checks: 2.` and holds `50`'s text whole.
    - It has a `[cut, full text in` pointer, and the saved file holds 12,000 characters.
  - `sessionstart_reports_errors`: one error record newer than the marker puts `1 hook errors` in the status line.
  - `guest_personal_env_file`: the env file holds `export BEADS_DIR=$HOME/.loom/guests/<key>/.beads`.
  - `non_json_stdin_fails_open`: stdin `nope` exits 0 and leaves one error record under `_unknown`.
  - `huge_payload`: PostToolUse with a 5 MB `tool_response` exits 0 within 5 seconds. This is Review Focus 3.
  - `never_allow_decision`: no stdout captured in this file contains `permissionDecision`.
- [ ] **Step 2: Write `test_dispatch.py`.**
  - `test_run_check_timeout`: `32` with `timeout=0.5` gives kind `error` in under 2 seconds.
  - `test_run_check_protocol`: each exit form maps to its kind.
- [ ] **Step 3: Write `lib/tests/spine-latency.test.sh`.**
  - Run 30 no-match Bash payloads in an Adopted temp repo against the real empty `plugin/checks`.
  - Print `spine no-match median: <n> ms`. Fail when the median is over 250 ms.
- [ ] **Step 4: Run** the three tests. Expected: FAIL.
- [ ] **Step 5: Implement.**
- [ ] **Step 6: Run** the three tests, then `script/test`. Expected: PASS, with no new failing file.
- [ ] **Step 7: Commit** with "Run registered checks through one dispatcher per event (loom-4xuv)".

### Task 5: Owner verification

**Files:**
- Create: `plugin/spine/owner.py`
- Modify: `plugin/spine/dispatch.py` (`LOOM_TRANSCRIPT` becomes the main transcript)
- Test: `lib/tests/spine/test_owner.py`

**Interfaces:**
- Consumes: none.
- Produces:
  - **`main_transcript(transcript_path, session_id) -> str`**. A path of the form `<dir>/<session_id>/subagents/<name>.jsonl` maps to `<dir>/<session_id>.jsonl`. Any other path comes back unchanged.
  - **`owner_entries(transcript_path) -> Iterator[tuple[datetime, str]]`** yields entries with `type == "user"` and `origin.kind == "human"`.
    - It skips any entry with `isMeta`, `isCompactSummary`, `isSidechain` or `toolUseResult`.
    - The text is the content string, or the joined `text` blocks of a content list. A `tool_result` block never counts.
  - **`owner_said(transcript_path, quote, after: str | None) -> bool`** collapses whitespace, casefolds, and does a substring match against entries with a timestamp later than `after`.
  - **`format_ok(transcript_path) -> bool`** is true when at least one `type == "user"` entry has an `origin` key.

- [ ] **Step 1: Write the failing tests.** A helper `write_transcript(path, entries)` writes JSONL.
  - `test_typed_prompt_counts`: a human string `"Yes, run it"` makes `owner_said(p, "yes, run it", None)` true.
  - `test_tool_result_does_not_count`: the quote only inside a `tool_result` block with `toolUseResult` set gives false. This is spec review focus 1.
  - `test_meta_reminders_notifications_do_not_count`: the quote in an `isMeta` entry, in a `<system-reminder>` string without `origin`, or in an entry with `origin.kind == "task-notification"` gives false each time.
  - `test_compact_summary_does_not_count`.
  - `test_after_bound`: a prompt at 10:00 with `after` 10:05 gives false. A prompt at 10:10 gives true.
  - `test_pasted_content_counts`: the quote inside `<pasted_content>` in a human entry gives true.
  - `test_main_transcript_from_worker_path` and `test_main_transcript_main_path_unchanged`.
  - `test_format_drift`: user entries with no `origin` key make `format_ok` false and `owner_said` false. This is Review Focus 1.
- [ ] **Step 2: Run** `bash lib/tests/spine-unit.test.sh`. Expected: FAIL.
- [ ] **Step 3: Implement** `owner.py`. Set `LOOM_TRANSCRIPT` in `check_env` from `main_transcript(payload["transcript_path"], payload["session_id"])`.
- [ ] **Step 4: Run** it again. Expected: PASS.
- [ ] **Step 5: Commit** with "Verify the owner's words against the live transcript (loom-4xuv)".

### Task 6: Exceptions

**Files:**
- Create: `plugin/spine/exceptions.py`
- Modify: `plugin/spine/dispatch.py`, `lib/tests/spine-dispatch.test.sh`
- Test: `lib/tests/spine/test_exceptions.py`

**Interfaces:**
- Consumes: `owner.owner_said`, `owner.format_ok`, `log.read`, `log.append`, `log.state_dir`, `registry.load`.
- Produces:
  - **`add(repo_key, check, target, session=None) -> dict`** appends `{"kind":"request","id": <12 hex>,"ts","check","target","session"}` to `<state_dir>/exceptions.jsonl`.
  - **`add_from_last_deny(repo_key, check) -> dict`** takes `target` and `session` from the newest deny record for that check. It raises `NoDeny` when there's none.
  - **`grant(repo_key, check, target, transcript, session) -> dict | None`** holds `fcntl.flock` on `<state_dir>/exceptions.lock` throughout.
    - Find the newest unused request for this `check` and `target`. `after` is the newest deny record's `ts` for the same check, target and session.
    - The owner grants by typing the fixed phrase `loom allow <check>`. When `owner_said(transcript, f"loom allow {check}", after)` is true, append `{"kind":"used","id","ts"}` and return the request.
    - When `format_ok` is false, log a `verify-format` error and return None.
  - **`python3 -I plugin/spine/exceptions.py add --repo-key K --check C (--target T | --last-deny)`** prints `Recorded. Retry the call once.` It finds the registry the way the dispatcher does (`$CLAUDE_PLUGIN_ROOT/checks`, else file-relative). An unknown check exits 2 with `No Loom check named C.`
  - **New main-session deny text.** Replace `DENY_MAIN` in `dispatch.py` with (exact):

```
Loom check <name> blocked this. <check line>
If you think the check is wrong here, ask the owner. Name the check and say why. If they agree, they type `loom allow <name>`. Then run `loom exception <name> --last-deny` and retry once.
```

  - **Dispatcher:** on a PreToolUse deny, call `grant(...)` with `registry.target(payload)` before emitting the deny. A grant logs an `exception` record (with target), counts as allow, and the remaining checks still run.

- [ ] **Step 1: Write the failing unit tests:**
  - `test_grant_once`: the first grant returns the request and the second returns None.
  - `test_no_grant_without_owner_words`.
  - `test_no_grant_when_owner_spoke_before_deny`.
  - `test_exact_target_only`.
  - `test_add_from_last_deny` and `test_add_from_last_deny_raises_without_deny`.
  - `test_concurrent_grant`: two `subprocess` workers call `grant` together, and exactly one gets a non-None result. This is Review Focus 2.
- [ ] **Step 2: Add dispatch cases** to `spine-dispatch.test.sh`:
  - `exception_allows_once`:
    1. A Bash `echo loom-fixture-deny` is denied.
    2. `exceptions.py add --last-deny` runs, and the transcript gets a human `"loom allow fixture-deny"` entry after the deny.
    3. The retry exits 0 and the log has an `exception` record.
    4. A third try is denied.
  - `worker_exception_uses_main_transcript`:
    - The payload has `agent_id`, and its `transcript_path` is `<dir>/<sid>/subagents/agent-x.jsonl`.
    - The owner's words exist only in `<dir>/<sid>.jsonl`. The retry exits 0.
  - `env_skip_ignored`: with `LOOM_EDIT_WRITE_GUARD_SKIP=1` and `LOOM_FIXTURE_DENY_SKIP=1` set, it's still denied.
- [ ] **Step 3: Run** both. Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** both. Expected: PASS.
- [ ] **Step 6: Commit** with "Let the owner grant a one-call exception (loom-4xuv)".

### Task 7: Hook report and nudges

**Files:**
- Create: `plugin/spine/report.py`, `plugin/bin/loom-hook-report`
- Modify: `plugin/spine/status.py`
- Test: `lib/tests/spine/test_report.py`, `lib/tests/spine-report.test.sh`

**Interfaces:**
- Consumes: `log.read`, `state.resolve`.
- Produces:
  - **`dodges(records) -> Counter[str]`**. For each deny check record, look at the next 3 `call` records with the same session and agent. If one has a different `tool` than the denied call, count one dodge for that check.
  - **`summarize(records, since: str | None) -> dict[str, dict]`** gives each check `fires`, `denies`, `exceptions`, `errors` and `dodges`.
  - **`nudges(records, now, window_days=14, threshold=3) -> list[str]`**. A check with 3 or more exceptions or dodges in the window gives `Check <name> had <x> exceptions and <y> dodges in 14 days. Fix or drop it? That's the owner's call.`
  - **`loom-hook-report [--repo-key K] [--since ISO] [--json]`** prints a table with columns `check fires denies exceptions errors dodges`. The repo key defaults to the cwd's.
    - The bash wrapper runs `exec python3 -I "$(dirname "$(readlink -f "$0")")/../spine/report.py" "$@"`.
  - **`status.issues`** gains `nudges(...)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_dodge_counted`: deny Edit, then calls Bash, Edit, Edit gives 1.
  - `test_no_dodge_after_window`: deny Edit, then Edit, Edit, Edit, Bash gives 0.
  - `test_dodge_scoped_to_agent`.
  - `test_summarize_counts`.
  - `test_nudge_threshold`: 3 exceptions in 14 days nudges, while 2 don't, and 3 from 20 days ago don't.
  - In `spine-report.test.sh`: the report on a fixture log prints the header columns and one row per check, `--json` parses, and a SessionStart in a repo with a nudge-worthy log holds the nudge text.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** with "Report each check's fires, denies, exceptions and dodges (loom-4xuv)".

### Task 8: Rules sections and assembly

**Files:**
- Create: `plugin/rules/sections/10-planning.md`, `plugin/rules/sections/20-beads.md`, `plugin/spine/rules.py`
- Modify: `plugin/spine/status.py`
- Test: `lib/tests/spine/test_rules.py`, `lib/tests/spine-rules.test.sh`

**Interfaces:**
- Consumes: `state.resolve`.
- Produces:
  - **`assemble(sections_dir) -> str`** returns the header below plus each section in filename order. Sections are separated by one blank line, and the result ends with one newline. The same input always gives the same bytes.
  - **`referenced_names(text) -> set[str]`** collects names in four forms:
    - slash commands: `/name` preceded by start, space or backtick, with no further `/`
    - `loom:<name>`
    - `scripts/<name>`
    - `skills/<name>`, `commands/<name>` and `bin/<name>`
  - **`missing_names(text, plugin_root) -> list[str]`** returns referenced names the plugin doesn't carry.
    - "Carries" means `commands/<n>.md`, `skills/<n>/` or `bin/<n>` exists.
    - `superpowers:*` and `beadpowers:*` are allowed, since those plugins switch on with Loom.
    - These built-ins are allowed: `compact`, `clear`, `context`, `help`, `config`, `plugin`.
  - **`python3 -I plugin/spine/rules.py assemble`** prints the assembled file. **`rules.py check`** exits 1 listing missing names.
  - **`status.issues`** gains a drift issue when `<root>/.claude/rules/loom-process.md` differs from `assemble()`: `Loom's rules file is out of date. Ask the owner to run loom adopt.` In a Guest repo it says `loom guest`.
- Each section's first line is `<!-- piece: <name> -->`.
- The assembled header (exact):

```
# Loom process rules

> Loom writes this file. `loom adopt` or `loom guest` rewrites it, so edits here get lost.
>
> Each Loom session starts with a status line that begins "Loom:". If you don't see one, the Loom plugin isn't loaded here. Tell the user to run `loom status`.
```

- `10-planning.md` (exact):

```
<!-- piece: planning -->
## Planning

Don't use plan mode. Plan with `superpowers:brainstorming`, then `superpowers:writing-plans`.

In a project with a `.beads` directory, run `beadpowers:create-beads` on the saved plan before executing it. Claim and close each task's bead as it runs.
```

- `20-beads.md` (piece: beads) copies five subsections from `## Bead conventions` in `templates/rules/loom-conventions.md`:
  - `Files:`
  - `RED:`
  - `AUTOFAN-EXCLUDE:`
  - the splitting heuristic
  - `--limit 0`

  Cut every sentence saying a fan-out detector or lifecycle shell exists, since neither ships. Each convention stays a rule for writing bead descriptions.

- [ ] **Step 1: Write the failing tests:**
  - `test_assemble_deterministic_and_headed`.
  - `test_shipped_sections_have_no_missing_names`.
  - `test_missing_names_catches_unreturned`: a temp section naming `/explore` and `loom/scripts/loom-fanout-detect` returns both.
  - `test_superpowers_refs_allowed`.
  - In `spine-rules.test.sh`:
    - `rules.py check` exits 0 on the shipped sections. This is the spec's existence gate.
    - A SessionStart in an Adopted repo whose rules file has one changed byte holds the drift issue.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** with "Assemble the rules file from returned pieces only (loom-4xuv)".

### Task 9: Git hooks and Guest guards

**Files:**
- Create: `plugin/lib/githooks.sh`, `plugin/lib/guards.sh`, `plugin/lib/exclude.sh`, and `plugin/bin/loom` (only the `git-hook` subcommand)
- Modify: `plugin/spine/status.py`
- Test: `lib/tests/spine-githooks.test.sh`

**Interfaces:**
- Consumes: `state.py` JSON CLI.
- Produces:
  - **`githooks_dir`** echoes `git rev-parse --git-path hooks` made absolute. Every worktree shares it.
  - **`githooks_install <state> <loom_bin> <name>...`** handles each hook name in turn:
    - An existing Loom shim gets rewritten.
    - Any other existing hook moves to `<name>.loom-chained`.
    - Then it writes the shim below and makes it executable.
    - It returns 1 with a message, writing nothing, unless the hooks dir is inside the repo's own common git dir (ruled after the Task 9 reviews: an in-tree folder breaks husky v9, and a global or shared `core.hooksPath` spreads Guest shims to unrelated repos). In Guest it also refuses a bare common dir (a bare repo with worktrees), since Guest config needs a main checkout.
  - **`githooks_remove`** deletes Loom shims and moves each `<name>.loom-chained` back to `<name>`.
  - **`githooks_status <state>`** prints `<name> ok` or `<name> missing` for each expected hook, and returns 1 when any is missing.
    - Adopted expects pre-commit.
    - Guest expects pre-commit, commit-msg and pre-push.
  - **`githooks_run <name> [args]`**:
    1. Run `<name>.loom-chained` first with the same args. For pre-push, stdin is saved and fed to both.
    2. Stop on its failure.
    3. Then run the guard for the current state: Guest runs `guard_<name with - as _>`, and Adopted has nothing yet.
  - **`plugin/bin/loom git-hook <name> [args]`** sources the libs and calls `githooks_run`.
  - **`guards.sh`:**
    - **`guard_pre_commit`** refuses staged paths matching any of these:
      - the exclude block's patterns
      - `.beads/` (allowed when guest `bd_mode == "host"`)
      - `.claude/workflow.json`, `.claude/rules/loom-*` and `.claude/requirements.yaml`
      - `docs/superpowers/` and `.superpowers/`

      The message lists the files and says `Guest mode keeps Loom's files out of this repo. Unstage them with git restore --staged <file>.`
    - **`guard_commit_msg <file>`** first drops comment lines and lines starting `Co-Authored-By:`, `Claude-Session:` or containing `Generated with [Claude Code]`. It then refuses when the rest matches, case-insensitive, any of these:
      - `\bloom\b`
      - `\bloom-[a-z0-9]{3,5}(\.[0-9]+)*\b`
      - `\bsuperpowers\b` or `\bbeadpowers\b`
      - `\b<bd_prefix>-[a-z0-9]+` (when the guest config has a `bd_prefix`)
    - **`guard_pre_push`** refuses any stdin line whose remote branch name matches the loom bead ID or personal prefix pattern above.
  - **`exclude.sh`:**
    - `exclude_path` is `git rev-parse --git-path info/exclude` made absolute.
    - `exclude_add PATTERN...` merges into the block, deduped. `exclude_remove` strips the block. `exclude_patterns` prints the block's lines.
    - A block opens with any line starting `# BEGIN LOOM`, so old blocks still match. New blocks open with `# BEGIN LOOM (Loom guest mode manages this block)` and close with `# END LOOM`.
  - **`status.issues`** gains a missing-hooks issue when an expected hook file lacks `loom-shim v1`: `Loom's git hooks aren't installed here. Ask the owner to run loom adopt.` In a Guest repo it says `loom guest`.
- Shim (exact, with `<...>` filled at install):

```bash
#!/usr/bin/env bash
# loom-shim v1. Loom manages this file. `loom off` removes it.
LOOM_BIN='<absolute path to plugin/bin/loom>'
export LOOM_STATE_AT_INSTALL='<adopted|guest>'
if [ -x "$LOOM_BIN" ]; then exec "$LOOM_BIN" git-hook <name> "$@"; fi
echo "Loom's CLI is missing at $LOOM_BIN." >&2
if [ "$LOOM_STATE_AT_INSTALL" = guest ]; then
  echo "Guest guards can't run, so this is refused. Restore the CLI or delete $0." >&2
  exit 1
fi
[ -x "$0.loom-chained" ] && exec "$0.loom-chained" "$@"
exit 0
```

- [ ] **Step 1: Write the failing tests** with temp repos, a temp HOME, and guest config written directly:
  - `install_chains_existing`: an existing pre-commit that touches a marker file still runs on commit, and the guard runs after it.
  - `bd_style_hook_survives`:
    - A pre-commit that stages a generated file keeps working after install.
    - After `githooks_remove`, the original is restored byte-identical. This is spec review focus 2.
  - `guest_refuses_staged_loom_files`: after `git add -f .claude/workflow.json`, the commit fails with the message.
  - `host_beads_allowed`: with `bd_mode` host, a staged `.beads/issues.jsonl` commits.
  - `commit_msg_guard`:
    - Refused: `Fix parser (loom-4xuv)`, `Weave the loom`, and a message with the personal prefix ID.
    - Passed: `Fix parser`, and `Fix parser` followed by a `Co-Authored-By: Claude <noreply@anthropic.com>` line.
  - `pre_push_guard`: pushing `fix/guest-<key>-abc1` to a local bare remote is refused, and `fix/parser` passes.
  - `worktree_shares_hooks`: install from the main checkout, and a commit from a linked worktree runs the guard.
  - `tracked_hooks_dir_refused`: with `core.hooksPath=.husky` and a tracked `.husky/pre-commit`, install returns 1 and `git status --porcelain` is unchanged. This is Review Focus 4.
  - `missing_cli_guest_fails_closed`: a guest shim whose `LOOM_BIN` doesn't exist refuses the commit.
  - `exclude_block_round_trip`: patterns added in a linked worktree land in the common dir's `info/exclude`. Remove leaves earlier lines intact.
  - `sessionstart_names_missing_hooks`: an Adopted repo with no shim has the missing-hooks issue in its status line. This is spec review focus 7.
- [ ] **Step 2: Run** `bash lib/tests/spine-githooks.test.sh`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** it again, then `shellcheck plugin/lib/*.sh plugin/bin/loom`. Expected: PASS, with no shellcheck findings.
- [ ] **Step 5: Commit** with "Chain Loom's git hooks and add the Guest guards (loom-4xuv)".

### Task 10: The loom CLI: adopt, off, status, exception

**Files:**
- Modify: `plugin/bin/loom`
- Create: `plugin/spine/settings.py`, `lib/tests/fixtures/spine/fake-claude`, `lib/tests/fixtures/spine/fake-bd`
- Test: `lib/tests/spine/test_settings.py`, `lib/tests/spine-cli.test.sh`

**Interfaces:**
- Consumes: `state.py` CLI, `rules.py assemble`, `githooks_install`, `githooks_remove`, `githooks_status`, `exceptions.py add`, `log.read`.
- Produces:
  - **`settings.py`:**
    - `set_plugins(path, changes: dict[str, bool | None])`. `None` removes a key, and an emptied `enabledPlugins` is removed too.
    - `set_marketplaces(path, changes: dict[str, dict | None])`.
    - `workflow_set(path, key, value)` and `workflow_del(path, key)`.
    - All of them keep other keys and their order, write 2-space indent with a trailing newline, make parent dirs, and delete a file that ends up `{}`.
    - CLI forms:
      - `settings.py plugins PATH id=true|false|none ...`
      - `settings.py marketplaces PATH name=github:owner/repo|none ...`
      - `settings.py workflow PATH set KEY JSON`
      - `settings.py workflow PATH del KEY`
  - **`loom adopt`** prints one `changed: ...` or `ok: ...` line per step:
    1. Refuse when not in a git repo, or in a Guest repo, with `This repo is in Guest mode. Run loom off first.` and exit 1.
    2. If `~/.claude/plugins/known_marketplaces.json` lacks `loom`, run `claude plugin marketplace add fkberthold/loom`.
    3. If `~/.claude/plugins/installed_plugins.json` lacks `loom@loom`, run `claude plugin install loom@loom --scope user`. Install writes `false` at user scope, which is right: the plugin stays off until a repo says `true` (probe Q2, Q5). If `~/.claude/settings.json` has `loom@loom: true`, set it to `false`.
    4. In `<root>/.claude/settings.json`, set `enabledPlugins` true for the three plugin ids. Set `extraKnownMarketplaces` `loom` to GitHub `fkberthold/loom` and `beadpowers-dev` to GitHub `fkberthold/beadpowers`.
    5. In `<root>/.claude/workflow.json`, set `state` to `"adopted"`, and record under `loom_added` exactly which `enabledPlugins` and `extraKnownMarketplaces` keys step 4 added (keys already present with the same value aren't recorded). `loom off` removes only recorded keys (ruled after the Task 10 review: off stripped a companion key the repo had before Loom).
    6. Write `<root>/.claude/rules/loom-process.md` from `rules.py assemble`.
    7. If `.beads/` exists, report ok. If `bd` is on PATH, run `bd init --non-interactive`. Otherwise report `skipped: bd not found`.
    8. Run `githooks_install adopted <realpath of this script> pre-commit`, after beads so bd's own hooks get chained.
    9. If `~/.local/bin/loom` is missing or dangling, link it to this script's realpath.
    10. Print `Loom: adopted. Commit .claude/ (and .beads/ if it's new) to share it.`
  - **`loom off [--remove-tracked]`**:
    - **Off:** runs `githooks_remove` and `exclude_remove` first, so a leftover shim or exclude block goes even when the config vanished or a guest run failed partway. Then it prints `Loom is already off here.` and exits 0.
    - **Guest:**
      - Remove the three ids from `.claude/settings.local.json`.
      - Remove the guest block from `.claude/workflow.json` and the rules file.
      - Run `exclude_remove` and `githooks_remove`.
      - Print the personal beads path and keep it.
    - **Adopted without the flag:** list what it would remove, then exit 1 with `This repo commits Loom's state. loom off --remove-tracked removes these from the working tree, then you commit that.`
    - **Adopted with the flag:**
      - Remove the plugin and marketplace keys from `.claude/settings.json`.
      - Remove `state` from workflow.json, and remove the rules file.
      - Run `githooks_remove`.
      - Never remove `.beads/`.
  - **`loom status`** prints the state and repo key. Then it prints each of these as `ok` or `MISSING` with a short reason:
    - plugin installed
    - enabled at the right scope (project for Adopted, local for Guest)
    - not enabled at user scope. When it is, the reason reads `Loom would load in every repo.`
    - folder trusted: `~/.claude.json` `projects[<main_root or an ancestor>].hasTrustDialogAccepted`
    - git hooks
    - rules file current
    - last session seen: the newest SessionStart `call` record, or `never`
    - hook errors since the last session

    It exits 1 when any line is MISSING. Off prints `Loom is off here.` and exits 0.
  - **`loom exception <check> (--target T | --last-deny)`** calls `exceptions.py add` with this repo's key.
  - Any unknown subcommand, or no args, prints usage and exits 2.
- **`fake-claude`** appends its args to `$HOME/claude-calls.log`. For `plugin install loom@loom --scope user`, it writes `installed_plugins.json` in the shape `docs/reference/loom-plugin.md` records and sets `enabledPlugins["loom@loom"] = false` in `$HOME/.claude/settings.json`. For `marketplace add`, it writes `known_marketplaces.json`.
- **`fake-bd`** logs its args and, for `init`, creates `.beads/` in its cwd.
- Tests put both first on `PATH`.

- [ ] **Step 1: Write the failing settings tests:**
  - `test_set_plugins_preserves_other_keys`.
  - `test_none_removes_and_empty_map_dropped`.
  - `test_file_deleted_when_empty`.
  - `test_key_order_kept`.
- [ ] **Step 2: Write the failing CLI tests:**
  - `adopt_fresh_repo`:
    - All three files are written, `state.py` says adopted, and the rules file equals `rules.py assemble`.
    - The pre-commit shim exists.
    - `claude-calls.log` holds `marketplace add` and `install`.
    - `~/.local/bin/loom` resolves to `plugin/bin/loom`.
  - `adopt_twice_is_noop`: the second run prints only `ok:` lines, and file checksums don't change.
  - `adopt_preserves_other_settings`: a `settings.json` with `permissions` and another plugin is byte-identical after `adopt` then `off --remove-tracked`. This is Review Focus 5.
  - `adopt_from_subdir`: files land at the toplevel.
  - `adopt_refuses_in_guest`.
  - `adopt_chains_existing_hook`.
  - `off_adopted_needs_flag`:
    - Without the flag, it exits 1 and files are unchanged.
    - With the flag, the keys are gone, `.beads/` remains and the state is off.
  - `status_plugin_not_loaded`: an Adopted repo, plugin not installed, no trust entry. It exits 1 with MISSING for installed and trusted. This is spec review focus 5.
  - `status_fresh_clone`: a clone of a repo with committed Adopted config, no hooks and no plugin. Status names both missing and exits 1. This is spec review focus 7.
  - `status_user_scope_bleed`: a user `settings.json` enabling `loom@loom` gives MISSING with `Loom would load in every repo.`
  - `exception_last_deny`: with `CLAUDE_PLUGIN_ROOT` at a temp root holding the fixtures and a deny in the log, `loom exception fixture-deny --last-deny` records a request with that deny's target.
  - `usage_exits_2`.
- [ ] **Step 3: Run** both. Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** both, then `shellcheck plugin/bin/loom` and `script/test`. Expected: PASS, with no new failing file.
- [ ] **Step 6: Commit** with "Add loom adopt, off, status and exception (loom-4xuv)".

### Task 11: The loom CLI: guest

**Files:**
- Modify: `plugin/bin/loom`
- Test: `lib/tests/spine-cli-guest.test.sh`

**Interfaces:**
- Consumes: everything Task 10 consumes, plus `exclude_add`.
- Produces **`loom guest [--beads=personal|host|none]`**:
  1. In an Adopted repo, refuse with `This repo commits Loom's state, so Guest mode can't hide it. Run loom off --remove-tracked first.` and exit 1.
  2. Pick the beads mode: the flag, else the recorded mode on a re-run. Otherwise print the choices and exit 2. The choices are personal (`~/.loom/guests/<key>/.beads`), host (offered only when `.beads/` exists) and none.
  3. All files go to `main_root` from `state.py`, even when run from a worktree. In `<main_root>/.claude/workflow.json`, set `guest` to `{"active": true, "bd_mode", "repo_key", "bd_prefix"}`. `bd_prefix` is `guest-<repo_key>` for personal, else null.
  4. Refuse (exit 1, naming the path, removing any block this run added) when `.claude/workflow.json`, `.claude/settings.local.json` or `.claude/rules/loom-process.md` is tracked (`git ls-files`) or can't be ignored (`git check-ignore` returns 1 after the block is added), since exclude can't hide those (ruled after the Task 11 review). Run `exclude_add` with `.claude/workflow.json`, `.claude/settings.local.json`, `.claude/rules/loom-process.md`, `docs/superpowers/`, `.superpowers/`, `.claude/requirements.yaml` and `.claude/rules/requirements.md`.
  5. Do adopt's steps 2 and 3. Then set the three plugin ids true in `<main_root>/.claude/settings.local.json`.
  6. Write the rules file at `<main_root>/.claude/rules/loom-process.md`.
  7. For personal beads, make `~/.loom/guests/<key>/`, then run `BD_NON_INTERACTIVE=1 bd init --init-if-missing --prefix guest-<key>` inside it. That's how `loom/scripts/loom-guest` does it today.
  8. Run `githooks_install guest <bin> pre-commit commit-msg pre-push`. If it refuses, finish the other steps, then exit 1 with `Guest guards aren't installed: <reason>`.
  9. Do adopt's step 9, the CLI link.
  10. Print `Loom: guest. Nothing Loom writes here gets committed.`

- [ ] **Step 1: Write the failing tests:**
  - `guest_needs_beads_choice`: with no flag and no host beads, it exits 2 and lists personal and none. With host `.beads/`, host is listed too.
  - `guest_personal_tree_clean`:
    - After `loom guest --beads=personal`, `git status --porcelain` is empty. This is the spec's core Guest anti-goal.
    - The guest block, the local settings, the exclude block and three shims all exist.
    - `fake-bd` was called with `--prefix guest-<key>`.
  - `guest_from_worktree_writes_main`: run from a linked worktree, the files land in the main checkout, and `state.py` from the worktree says guest.
  - `guest_off_round_trip`:
    - `loom off` removes the exclude block, the local settings keys and the shims, and restores chained hooks.
    - The personal workspace remains, and the state is off.
  - `guest_refuses_in_adopted`.
  - `guest_tracked_hooks_dir`: with a husky-style tracked hooks dir, it exits 1, the other steps are done, and the tree stays clean. This is Review Focus 4.
  - `guest_rerun_keeps_mode`: a second run with no flag exits 0 and keeps `bd_mode`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** it, then `shellcheck plugin/bin/loom`. Expected: PASS.
- [ ] **Step 5: Commit** with "Add loom guest, where nothing Loom writes gets committed (loom-4xuv)".

### Task 12: Retire the old entry points and document the plugin

**Files:**
- Delete: `loom/scripts/loom-guest`, `commands/loom-guest.md`, `commands/loom-adopt.md`, `lib/tests/loom-guest.test.sh`
- Modify: every file `grep -rlnE '(^|/)scripts/loom-guest|commands/loom-(guest|adopt)|/loom-(guest|adopt)\b' --exclude-dir=.git --exclude-dir=site .` lists, plus `mkdocs.yml` if needed
- Modify: `docs/reference/loom-plugin.md`, `docs/how-to/guest-mode.md`

**Interfaces:**
- Consumes: the CLI from Tasks 10 and 11.
- Produces: no code interface.
- Keep `lib/info-exclude.sh`, `lib/refuse-on-guest.sh` and `skills/loom-adopt/`. Old hooks and skills still use them, and they return later as their own pieces.

- [ ] **Step 1: Delete and fix references.**
  - Run the grep and delete the four files.
  - In each remaining hit, replace `/loom-guest` with `loom guest` and `/loom-adopt` with `loom adopt`. Point readers at `docs/reference/loom-plugin.md`.
  - A test that only checked a deleted file loses that case.
- [ ] **Step 2: Write the docs.**
  - `docs/reference/loom-plugin.md` gains sections: `Repo states`, `State commands`, `Check files` (header fields and the exit protocol), `Exceptions`, `Log and report`, `Developing loom` (the local marketplace override).
  - `docs/how-to/guest-mode.md` gets rewritten around `loom guest`.
- [ ] **Step 3: Run** `script/test`. Expected: no new failing file, and `docs-mkdocs-strict` passes.
- [ ] **Step 4: Commit** with "Retire the old guest and adopt entry points (loom-4xuv)".

### Task 13: Roll out to loom (central, attended)

Central runs this task, not a worker.

- [ ] **Step 1: Add the dev override.** Run `claude plugin marketplace add ~/repos/loom` at user scope. Check Task 1 Q9's answer first. If a project's GitHub entry would replace it, record the workaround from Q9 in `docs/reference/loom-plugin.md`.
- [ ] **Step 2: Adopt loom.** In `~/repos/loom`, run `plugin/bin/loom adopt`, then `loom status`. Expected: every line ok except `last session seen: never`.
- [ ] **Step 3: Check it live.** Ask Frank to open a fresh session in `~/repos/loom`.
  - Its first context shows `Loom: adopted. Checks: 0.`, and `loom status` now shows a last session.
  - A fresh session in another repo shows no `Loom:` line, and `~/.loom/logs/` gains no key for that repo.
- [ ] **Step 4: Record latency.** Put the `spine no-match median` from `bash lib/tests/spine-latency.test.sh` in `docs/reference/loom-plugin.md`.
- [ ] **Step 5: Commit** loom's `.claude/settings.json`, `.claude/workflow.json` and `.claude/rules/loom-process.md`, plus the docs.
- [ ] **Step 6: Ask Frank** whether to merge `frank/loom-plugin-spine` to main and push. The GitHub marketplace serves only pushed code.

### Task 14: Move the planning rules and switch the companions (central, Frank's OK)

Central runs this task, not a worker. Each step changes every repo, so each waits for Frank's OK. Send the two asks in one message, in his review-item format (Problem, Proposal, Effect, My pick, Your call, References).

- [ ] **Step 1: Ask about the global rules.** The proposed edit removes the first paragraph of `~/.claude/CLAUDE.md`, from "Do not use EnterPlanMode." through "as it runs." The voice, trailer and MemPalace sections stay. Apply it on his OK.
- [ ] **Step 2: Ask about the companions.** Run `claude plugin disable superpowers@claude-plugins-official --scope user` and `claude plugin disable beadpowers@beadpowers-dev --scope user` on his OK.
- [ ] **Step 3: Verify.** A fresh session in an Off repo lists no superpowers or beadpowers skills. A fresh session in loom lists both.
- [ ] **Step 4: Name each repo's state.** Ask Frank to name the state of every other repo. Record his answers in `~/loom-research/2026-11-27-intent-layer/01-brainstorm-state.md`. Run `loom adopt` or `loom guest --beads=<his pick>` in each one as he names it. Committing in those repos is his call.
- [ ] **Step 5: Update the memory.** Run `bd remember --key intent-layer-research-2026-11-27` with this text: spine done, intent layer phase 1 next. Its doc gains the apply gate as the first check and pre-commit regeneration.

---

## Calls made in this plan

None came from Frank. Check these.

1. The plugin lives in `plugin/`, with the marketplace at the repo root. Unreturned pieces stay outside `plugin/`, so they never load.
2. The dispatcher and kernels are `python3 -I` stdlib. Each call is JSON work, and one Python process beats several jq or Python calls from bash. The CLI and git hooks stay bash.
3. The repo key keeps today's formula, applied to the main checkout found through the common git dir. Every worktree shares one key.
4. Guest config stays in the main checkout's `.claude/workflow.json`, found through the common git dir. Adopted is marked by `"state": "adopted"` in the committed `workflow.json`.
5. The CLI never prompts. Choices are flags (`--beads=`, `--remove-tracked`), and `.beads/` is never removed.
6. The CLI writes `enabledPlugins` and `extraKnownMarketplaces` itself. It calls `claude plugin` only to add the marketplace and install.
7. The rules file is `.claude/rules/loom-process.md`, so it never overwrites an older `loom-conventions.md`. The planning rules become a section in `plugin/rules/sections/`, and the old monolith template stays as source for later pieces.
8. An exception binds to an owner prompt sent after the deny it answers, containing the fixed phrase `loom allow <check>` (ruled 2026-11-28 after the Task 5 review: an agent-chosen quote let a fragment of a refusal count). Each phrase buys one grant: the next grant for that check and session needs a phrase newer than the last one used. Requests and denies match on a sha256 of the full target, never a cut prefix (ruled after the Task 6 review). `--last-deny` takes the exact target from the log, so agents never retype a long command.
9. `loom exception` is a fifth subcommand. `loom git-hook` is an internal sixth.
10. Guest personal beads reach the session through `CLAUDE_ENV_FILE` at SessionStart.
11. Nudge threshold: 3 exceptions or 3 dodges for one check within 14 days. Latency gate: no-match median under 250 ms.
12. A Guest shim fails closed when the CLI vanishes. An Adopted shim fails open with a warning.
13. Check protocol: exit 0 silent is allow, exit 0 with stdout is context, exit 2 is deny, and anything else is a crash. Checks time out after 10 seconds.
14. The commit-msg guard refuses the whole word "loom", loom bead IDs, the personal prefix, "superpowers" and "beadpowers".
15. A PostToolUse deny becomes `decision: block` feedback, with no exception flow, since the tool already ran.

## After this plan

The intent layer's phase 1 comes next. Its design doc gets updated first: the apply gate registers as the first check, and requirements regeneration joins the pre-commit hook from Task 9.
