# MemPalace in Loom Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Loom pulls a task's memory from MemPalace when the task starts, asks for a save when a bead closes, offers `/recall` and treats a down hub as a blocker with stock recovery.

**Architecture:** A stdlib package, `plugin/memory/`, talks to the MemPalace hub over HTTP and reads transcripts. Four spine checks use it: one at SessionStart and three at task boundaries (bead claim, brainstorm start, bead close). A process-rule piece and a plugin command carry the judgment. The design's Requirements delta was ratified before this plan, per loom-REQ-60.

**Tech Stack:** Python 3 stdlib run as `python3 -I`, `urllib` against the hub's HTTP endpoint, `systemctl --user`, bash, `unittest`, loom's `script/test`.

**Spec:** `docs/superpowers/specs/2026-12-03-mempalace-in-loom-design.md` (approved 2026-12-03, commit 4e6590d). The spine is described in `docs/reference/loom-plugin.md`. The hub runbook is `memory-server/docs/upstream-hub.md`.

## Requirements

Ratified 2026-12-03 (commits 8fb6939, 92553fd, ced8a6c). Each task cites the ones it implements.

- loom-REQ-46@1: "The LOOM WORKFLOW shall naturally read from and write to the LIVE PALACE at every appropriate step."
- loom-REQ-42@1: "The LIVE PALACE shall be one shared store, free of the corruption, hangs and bloat that drove Frank off the original MemPalace."
- loom-REQ-47@1: "When a TASK starts, the LOOM WORKFLOW shall pull the memory relevant to that TASK from the LIVE PALACE into the SESSION."
- loom-REQ-48@1: "When a TASK ends, the LOOM WORKFLOW shall save the TASK's important details to the LIVE PALACE so they carry across sessions and tasks."
- loom-REQ-49@1: "When the LOOM WORKFLOW saves a TASK's important details, the LOOM WORKFLOW shall save decisions with their reasons, failures with their fixes, standing preferences and where things live."
- loom-REQ-50@1: "The LOOM WORKFLOW shall not save raw conversation to the LIVE PALACE."
- loom-REQ-51@1: "When Frank mentions something the SESSION does not hold, the SESSION shall pull up the memory from the LIVE PALACE on the fly."
- loom-REQ-52@1: "The LOOM WORKFLOW shall give Frank a slash command that pulls memory on a topic into the SESSION."
- loom-REQ-53@1: "When the LOOM WORKFLOW saves memory at the end of a TASK, the SESSION shall tell Frank in one line what it saved."
- loom-REQ-54@1: "When a newer decision or fact replaces a remembered one, the LOOM WORKFLOW shall mark the older one as replaced in the LIVE PALACE."
- loom-REQ-55@1: "When the SESSION acts on a remembered detail, the SESSION shall first check it against the code or the record."
- loom-REQ-56@1: "If the LIVE PALACE is down, then the LOOM WORKFLOW shall treat it as a blocker until it is fixed."
- loom-REQ-57@1: "If the LIVE PALACE is down, then the LOOM WORKFLOW shall run its stock recovery routines and give Frank instructions to fix it when they fail."
- loom-REQ-58@1: "The LOOM WORKFLOW shall bring its memory behavior to every repo that runs the current Loom."
- loom-REQ-59@1: "If the machine has no LIVE PALACE configured, then the LOOM WORKFLOW shall report memory as not set up and let tasks proceed."

## Global Constraints

- Python is stdlib only and runs as `python3 -I`. Never import MemPalace's own package, and never run the `mempalace` CLI from a check. The CLI opens the palace locally when the hub doesn't answer.
- The hub is reached only over HTTP. Health is `GET <base>/healthz` with a 2-second timeout. A tool call is `POST <base>/mcp` with a JSON-RPC 2.0 `tools/call` body, headers `Content-Type: application/json` and `X-MemPalace-Exact: 1`, plus `Authorization: Bearer <token>` only when `<state dir>/token` exists. The result is `json.loads(payload["result"]["content"][0]["text"])`.
- `<base>` comes from the `serverinfo.json` under `~/.mempalace/server/<key>/` whose `palace_path` equals `palace_path` in `~/.mempalace/config.json`: `<scheme or http>://<host>:<port>`, with a wildcard host dialed as `127.0.0.1`.
- A search asks for `limit: 10` and the query is at most 250 characters.
- Recall shows at most 5 distinct drawers, each cut to 400 characters, with at most 2,500 characters in all. No wing filter.
- The hub's unit is `mempalace-hub.service`. A proxy is any process whose command line holds `mempalace-mcp`, and over 60,000 KB of resident memory means it's in local mode.
- Every memory check is `fail: open`. Its denies come from its own logic, never from a crash.
- Every check is one file in `plugin/checks/` with the `# field: value` header from `docs/reference/loom-plugin.md`. Exit 0 allows, exit 0 with stdout adds context, exit 2 denies with one stderr line. A check never emits `permissionDecision: "allow"`.
- Tests never touch the real hub, the real `~/.mempalace` or the real systemd. They point `HOME` at a temp folder, run a fake hub on a random port and inject the command runner.
- Text a person reads (deny lines, context, docs, rule text, commit messages, comments) follows Frank's prose rules: no em dashes, no semicolons, contractions, short active sentences, no Oxford comma.
- Commits carry no `Co-Authored-By` and no `Claude-Session` trailer.
- Unit tests live in `lib/tests/memory/test_*.py` and run from a new `lib/tests/memory-unit.test.sh`, modeled on `lib/tests/intent-unit.test.sh`.
- Run the full suite in the foreground as `script/test </dev/null > <log>`. 14 files fail on main before this work (loom-4wmx). Only a failure outside that list is yours.

## Review Focus

1. **The hub dies between the health check and the search.** The task check must deny with the down line, never crash or hang (search timeout 3 seconds). Test in Task 6.
2. **A drawer with huge, multi-line or non-text content, or a hub reply that isn't the expected shape.** Rendering must stay within the caps and never crash. A bad reply counts as the hub being down. Test in Task 3.
3. **A repo where `bd` isn't available or isn't a beads repo.** The SessionStart in-flight recall must skip quietly. Test in Task 5.
4. **A bead claimed in an earlier session.** The save check must measure from this session's start, and must count writes made by this session's subagents. Test in Task 4.
5. **A machine with no hub at all.** Nothing is blocked. The session start says once that memory isn't set up, and the task checks stay silent. Test in Tasks 5 and 6.

---

### Task 1: Hub status and search

**Implements:** loom-REQ-56@1, loom-REQ-59@1, loom-REQ-42@1 (a proxy in local mode is a second writer).

**Files:**
- Create: `plugin/memory/__init__.py` (empty), `plugin/memory/hub.py`, `lib/tests/memory-unit.test.sh`
- Test: `lib/tests/memory/test_hub.py`, with a shared fake hub in `lib/tests/memory/fakehub.py`

**Interfaces:**
- Produces: `@dataclass Status: state: str, detail: str, base_url: Optional[str] = None, token: Optional[str] = None, fat: list = field(default_factory=list)`. `state` is one of `"ok"`, `"down"` or `"not_set_up"`. `fat` holds `Proxy` entries.
- Produces: `@dataclass Proxy: pid: int, rss_kb: int, cwd: str`.
- Produces: `class HubError(Exception)`, raised by `call_tool` and `search` with a one-clause message.
- Produces: `status(home: Optional[str] = None, run=subprocess.run) -> Status`. Not set up means no `~/.config/systemd/user/mempalace-hub.service` and no matching `serverinfo.json`. Down means the `serverinfo.json` is missing or doesn't match, `/healthz` fails or any proxy is fat. `detail` names what failed in one clause.
- Produces: `fat_proxies(proc: str = "/proc") -> list[Proxy]`, read from `/proc/<pid>/cmdline`, `/proc/<pid>/status` (`VmRSS`) and `/proc/<pid>/cwd`.
- Produces: `call_tool(st: Status, name: str, arguments: dict, timeout: float = 3.0) -> dict`, the decoded result. Raises `HubError` on any network, HTTP or shape failure.
- Produces: `search(st: Status, query: str, limit: int = 10) -> list[dict]`, the `results` list of `mempalace_search`. The query is cut to 250 characters. Raises `HubError`.

- [ ] **Step 1: Write the fake hub** in `fakehub.py`: a `http.server` on `127.0.0.1` port 0 in a thread, answering `/healthz` with 200 and `/mcp` with a canned `tools/call` response, plus a helper that writes `config.json`, `serverinfo.json` and optionally `token` under a temp `HOME`. Each test can set the canned reply, make `/mcp` hang or stop the server.
- [ ] **Step 2: Write the failing tests** in `test_hub.py`:
  - `test_not_set_up_without_unit_or_serverinfo`: empty temp `HOME` gives `state == "not_set_up"`.
  - `test_ok_with_healthy_hub`: fake hub up gives `state == "ok"` and the right `base_url`.
  - `test_down_when_healthz_fails`: serverinfo present, hub stopped, gives `state == "down"` and a `detail` naming the health check.
  - `test_down_when_unit_exists_but_no_serverinfo`: unit file present, no serverinfo, gives `"down"`.
  - `test_serverinfo_must_match_palace`: a serverinfo for another `palace_path` is ignored.
  - `test_wildcard_host_dials_loopback`: host `0.0.0.0` gives a `127.0.0.1` base.
  - `test_token_sent_when_present`: with a `token` file the fake hub sees `Authorization: Bearer <token>`, and without it no such header.
  - `test_search_returns_results_and_cuts_query`: a 400-character query reaches the hub as 250 characters, and the canned results come back.
  - `test_search_raises_on_bad_shape`: a reply without `result.content[0].text` raises `HubError`.
  - `test_search_times_out`: a hanging `/mcp` raises `HubError` within about 3 seconds.
  - `test_fat_proxy_found`: a fake `/proc` tree with a `mempalace-mcp` process at `VmRSS: 230000 kB` gives one `Proxy`, and `status` reports `"down"` naming its pid.
- [ ] **Step 3: Run them and see them fail.** `bash lib/tests/memory-unit.test.sh </dev/null`
- [ ] **Step 4: Implement `plugin/memory/hub.py`.**
- [ ] **Step 5: Run them and see them pass.** Same command.
- [ ] **Step 6: Commit.** `git commit -m "Reach the MemPalace hub over HTTP and tell up from down (memory)"`

### Task 2: Recovery and fix instructions

**Implements:** loom-REQ-57@1, loom-REQ-56@1.

**Files:**
- Create: `plugin/memory/recovery.py`
- Test: `lib/tests/memory/test_recovery.py`

**Interfaces:**
- Consumes: Task 1's `status`, `Status`, `Proxy`.
- Produces: `recover(home: Optional[str] = None, run=subprocess.run, sleep=time.sleep, wait_s: float = 6.0) -> tuple[Status, bool]`. When the status is `"down"` from the hub, it runs `systemctl --user restart mempalace-hub.service`, then polls `status` every 0.5 seconds up to `wait_s`. It returns the final status and whether it restarted. It never restarts for `"ok"`, for `"not_set_up"` or when the only fault is fat proxies, since a restart can't fix those.
- Produces: `instructions(st: Status) -> str`, the fix steps as plain lines, exactly:
  - first line: `MemPalace is down: <detail>.`
  - for fat proxies, one line each: `A MemPalace proxy fell back to local mode (pid <pid>, <rss MB> MB, session in <cwd>). Restart that Claude Code session.`
  - otherwise these lines:
    - `1. systemctl --user status mempalace-hub.service`
    - `2. journalctl --user -u mempalace-hub.service -n 100 --no-pager`
    - `3. systemctl --user restart mempalace-hub.service`
    - `4. The hub runbook is memory-server/docs/upstream-hub.md in the loom repo. Section 2 lists the four config traps, and section 3 the full checks.`
- Produces: `down_line(st: Status) -> str`, one line for a deny: `MemPalace is down (<detail>), and that blocks tasks until it's fixed. Try systemctl --user restart mempalace-hub.service, and if it stays down see memory-server/docs/upstream-hub.md in the loom repo.` For fat proxies it ends instead with `Restart the Claude Code session in <cwd>.`

- [ ] **Step 1: Write the failing tests:**
  - `test_recover_restarts_and_comes_back`: down, then a fake runner records the restart and the fake hub starts. Returns `"ok"` and `True`.
  - `test_recover_gives_up_after_wait`: the hub never comes back. Returns `"down"` and `True` within `wait_s` (inject `sleep`).
  - `test_recover_skips_ok_and_not_set_up`: no restart call for either.
  - `test_recover_skips_fat_only`: a fat proxy with a healthy hub. No restart.
  - `test_instructions_lines`: the exact lines above for a hub fault, and the proxy line for a fat proxy.
  - `test_down_line_is_one_line`: no newline in `down_line`, and it names the detail.
- [ ] **Step 2: Run them and see them fail.** `bash lib/tests/memory-unit.test.sh </dev/null`
- [ ] **Step 3: Implement `plugin/memory/recovery.py`.**
- [ ] **Step 4: Run them and see them pass.**
- [ ] **Step 5: Commit.** `git commit -m "Restart a down MemPalace hub and give fix steps when that fails (memory)"`

### Task 3: Recall queries and rendering

**Implements:** loom-REQ-47@1, loom-REQ-54@1 (replacements marked), loom-REQ-55@1 (the header says to check before acting).

**Files:**
- Create: `plugin/memory/recall.py`
- Test: `lib/tests/memory/test_recall.py`

**Interfaces:**
- Consumes: Task 1's `Status`, `search`, `call_tool`, `HubError`.
- Produces: `bead_query(bead: dict) -> str`, the bead's `title`, a period, then its `description`, with whitespace collapsed and cut to 250 characters.
- Produces: `text_query(text: str) -> str`, collapsed and cut to 250 characters.
- Produces: `distinct(results: list[dict], n: int = 5) -> list[dict]`, the first `n` results with distinct `drawer_id`, a chunk id `<drawer>_chunk_NNNNNN` counting as its drawer.
- Produces: `replaced_by(st: Status, drawer_id: str) -> Optional[str]`, the id of a drawer with a current `supersedes` fact pointing at this one, from `mempalace_kg_query` with `direction: "incoming"`. `None` on any `HubError`.
- Produces: `render(entries: list[dict], label: str, total: int = 2500, each: int = 400) -> str`. Empty for no entries. Otherwise the header line, exactly `Memory for <label>, from MemPalace. Each entry is dated. Check one against the code or the record before acting on it. Full text: mempalace_get_drawer with its id.`, then one line per entry: `- <drawer_id> (<wing>/<room>, filed <YYYY-MM-DD>)<marker>: <text>`. `<marker>` is ` replaced by <id>` or empty. `<text>` is the entry's text with whitespace collapsed and cut to `each` characters, ending in `...` when cut. Lines that would pass `total` are dropped.
- Produces: `recall(st: Status, query: str, label: str, total: int = 2500) -> str`: `search` for 10, `distinct` to 5, mark replacements, `render` with that `total`. Raises `HubError` from `search`.

- [ ] **Step 1: Write the failing tests:**
  - `test_bead_query_shape_and_cut`.
  - `test_distinct_folds_chunks`: two chunks of one drawer count once.
  - `test_render_caps`: 5 entries of 2,000 characters each give lines cut to 400 and a total within 2,500.
  - `test_render_handles_odd_text`: multi-line, empty, missing and non-string text, and a missing `filed_at`, all render without raising.
  - `test_render_marks_replaced`: an entry with a replacement shows ` replaced by <id>`.
  - `test_recall_against_fake_hub`: the full path against the fake hub gives the header and at most 5 lines.
  - `test_replaced_by_none_on_error`: a hub error gives `None`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement `plugin/memory/recall.py`.**
- [ ] **Step 4: Run them and see them pass.**
- [ ] **Step 5: Commit.** `git commit -m "Build task queries and render capped, dated recall (memory)"`

### Task 4: Save evidence in transcripts

**Implements:** loom-REQ-48@1, loom-REQ-53@1.

**Files:**
- Create: `plugin/memory/save.py`
- Test: `lib/tests/memory/test_save.py`, fixtures under `lib/tests/fixtures/memory/`

**Interfaces:**
- Produces: `WRITE_TOOLS = ("mempalace_add_drawer", "mempalace_kg_add", "mempalace_kg_supersede")`. A tool name matches when it equals one of these or ends with `__` plus one of these, so `mcp__mempalace__mempalace_add_drawer` counts.
- Produces: `DECLINE = "Memory: nothing to save"`.
- Produces: `task_start(transcript_path: str, bead_id: str) -> Optional[str]`, the timestamp of this session's latest Bash tool call whose command claims `bead_id` (`bd update <id> ... --claim`), else the timestamp of the session's first entry.
- Produces: `transcripts(transcript_path: str) -> list[str]`, the main transcript plus `<dir>/<session_id>/subagents/*.jsonl` for its session.
- Produces: `saved_since(paths: list[str], since: Optional[str]) -> bool`, true when any assistant entry at or after `since` holds a `tool_use` of a write tool.
- Produces: `declined_since(transcript_path: str, since: Optional[str]) -> bool`, true when any main-session assistant text at or after `since` has a line starting with `DECLINE`.

- [ ] **Step 1: Write the fixtures and failing tests:**
  - `test_task_start_finds_claim`: the claim's timestamp comes back.
  - `test_task_start_falls_back_to_session_start`: no claim in this transcript, so the first entry's timestamp comes back.
  - `test_saved_by_main_session`: an `mcp__mempalace__mempalace_add_drawer` call after the claim counts.
  - `test_saved_by_subagent`: the call sits only in a subagent transcript and still counts.
  - `test_save_before_claim_ignored`: a write before the claim doesn't count.
  - `test_update_drawer_does_not_count`.
  - `test_declined_line`: an assistant line `Memory: nothing to save, it was a typo fix.` counts. The same words in a user entry or mid-line don't.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement `plugin/memory/save.py`.**
- [ ] **Step 4: Run them and see them pass.**
- [ ] **Step 5: Commit.** `git commit -m "Find a task's memory save or its decline in the transcript (memory)"`

### Task 5: The SessionStart check

**Implements:** loom-REQ-47@1 (tasks in flight), loom-REQ-56@1, loom-REQ-57@1, loom-REQ-59@1.

**Files:**
- Create: `plugin/checks/25-memory-session.py`
- Test: `lib/tests/memory/test_check_session.py`

**Interfaces:**
- Consumes: Tasks 1 to 3.
- The header:

```
# check: memory-session
# event: SessionStart
# fail: open
# reason: A session starts with memory working, or with the steps to fix it, and with recall for any task already in flight.
# added: 2026-12-03, MemPalace in Loom
# priority: 30
```

- Behavior, in order:
  1. `status()`. For `"not_set_up"`, print exactly `Memory isn't set up on this machine (no MemPalace hub), so tasks run without it. To set it up, follow memory-server/docs/upstream-hub.md section 1 in the loom repo.` and stop.
  2. For `"down"`, call `recover()`. If it comes back, print `MemPalace was down (<detail>). Loom restarted mempalace-hub.service and it's back.` and go on. If not, print `instructions()` and stop.
  3. In-flight recall: run `bd list --status in_progress --json --limit 0` in `LOOM_REPO_ROOT` with a 5-second timeout. Any failure or non-JSON means skip quietly. Take the 2 most recently updated beads and print `recall(st, bead_query(b), "bead <id>", total=1250)` for each, so the two together stay within 2,500 characters.
  4. Exit 0. Any exception exits 0 with nothing printed after what was already printed.

- [ ] **Step 1: Write the failing tests**, running the check file as a subprocess with a temp `HOME`, a fake hub, a fake `systemctl` on `PATH` that records its arguments and a fake `bd` on `PATH`:
  - `test_not_set_up_line`.
  - `test_ok_with_no_beads_prints_nothing`.
  - `test_recovers_and_says_so`: the hub comes up after the fake restart.
  - `test_down_prints_instructions`: it stays down.
  - `test_inflight_recall_two_newest`: three in-progress beads give recall for the two newest only.
  - `test_bd_missing_skips_quietly`: no `bd` on `PATH` and the hub OK give no output and exit 0.
- [ ] **Step 2: Run them and see them fail.** Then `bash lib/tests/spine-check-headers.test.sh </dev/null` passes for the new header once it exists.
- [ ] **Step 3: Implement the check file**, executable like the others.
- [ ] **Step 4: Run them and see them pass,** plus `bash lib/tests/spine-dispatch.test.sh </dev/null`.
- [ ] **Step 5: Commit.** `git commit -m "Check memory at session start and recall tasks in flight (memory)"`

### Task 6: The task checks

**Implements:** loom-REQ-47@1, loom-REQ-48@1, loom-REQ-53@1, loom-REQ-56@1.

**Files:**
- Create: `plugin/checks/30-memory-claim.py`, `plugin/checks/31-memory-brainstorm.py`, `plugin/checks/32-memory-close.py`
- Test: `lib/tests/memory/test_check_tasks.py`

**Interfaces:**
- Consumes: Tasks 1 to 4.
- Headers. Each also carries `fail: open` and `added: 2026-12-03, MemPalace in Loom`.

| File | check | event | tools | match | reason |
|---|---|---|---|---|---|
| 30-memory-claim.py | memory-claim | PreToolUse | Bash | `command \bbd\s+update\b[^\n]*--claim` | Claiming a bead pulls in its memory, and memory down blocks the claim. |
| 31-memory-brainstorm.py | memory-brainstorm | PreToolUse | Skill | (none) | Opening a brainstorm pulls in its memory, and memory down blocks it. |
| 32-memory-close.py | memory-close | PreToolUse | Bash | `command \bbd\s+close\b` | Closing a bead asks for its save, and memory down blocks the close. |

- Shared behavior: `status()` first. `"not_set_up"` exits 0 silently. `"down"` exits 2 with `down_line()`.
- `memory-claim`: the bead id is the word after `update`. It runs `bd show <id> --json` with a 5-second timeout, and on failure uses the id as the query. It prints `recall(st, ..., "bead <id>")`. A `HubError` exits 2 with `down_line()` for a status whose detail is `the search failed`.
- `memory-brainstorm`: it acts only when `tool_input.skill` is `superpowers:brainstorming`, and exits 0 at once otherwise. It prints `recall(st, text_query(args), "this brainstorm")`.
- `memory-close`: the bead id is the word after `close`. It passes when `saved_since(transcripts(T), task_start(T, id))` or `declined_since(T, task_start(T, id))` holds, where `T` is `LOOM_TRANSCRIPT`. Otherwise it exits 2 with exactly: `Save what bead <id> taught before closing it: decisions and why, what went wrong and what fixed it, standing preferences, where things live. Use mempalace_add_drawer or mempalace_kg_add (load them with ToolSearch select:mcp__mempalace__mempalace_add_drawer,mcp__mempalace__mempalace_kg_add). If nothing is worth keeping, say one line starting "Memory: nothing to save" with the reason, then close it.`

- [ ] **Step 1: Write the failing tests**, running each check file as a subprocess with a payload on stdin, a temp `HOME`, a fake hub and a fake `bd`:
  - `test_claim_adds_recall`.
  - `test_claim_denied_when_down`: exit 2, and stderr starts `MemPalace is down`.
  - `test_claim_hub_dies_before_search`: health OK, then `/mcp` fails. Exit 2 with the down line, within the timeout.
  - `test_claim_silent_when_not_set_up`.
  - `test_brainstorm_only_for_brainstorming`: another skill gives exit 0 and no output, and no request reaches the fake hub.
  - `test_brainstorm_adds_recall`.
  - `test_close_passes_after_save`, `test_close_passes_after_decline` and `test_close_denied_without_either`, each with a fixture transcript.
  - `test_close_denied_when_down`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement the three check files.**
- [ ] **Step 4: Run them and see them pass,** plus `bash lib/tests/spine-check-headers.test.sh </dev/null` and `bash lib/tests/spine-dispatch.test.sh </dev/null`.
- [ ] **Step 5: Commit.** `git commit -m "Recall at bead claim and brainstorm start, and ask for the save at close (memory)"`

### Task 7: `/recall`, the memory rule and the docs

**Implements:** loom-REQ-52@1, loom-REQ-51@1, loom-REQ-49@1, loom-REQ-50@1, loom-REQ-53@1, loom-REQ-54@1, loom-REQ-55@1, loom-REQ-58@1.

**Files:**
- Create: `plugin/commands/recall.md`, `plugin/rules/sections/16-memory.md`, `docs/reference/memory.md`
- Modify: `.claude/rules/loom-process.md` (regenerated), `docs/reference/loom-plugin.md`
- Test: `lib/tests/spine/test_rules.py` (existing tests cover the new piece and the command), `lib/tests/spine-rules.test.sh`

- [ ] **Step 1: Write `plugin/commands/recall.md`** with exactly this text:

```
---
description: Pull memories on a topic from MemPalace into this session
argument-hint: <topic>
---
Search MemPalace for: $ARGUMENTS

1. Load the tools with ToolSearch `select:mcp__mempalace__mempalace_search,mcp__mempalace__mempalace_get_drawer,mcp__mempalace__mempalace_kg_query`.
2. Call mempalace_search with the topic as the query, limit 10 and no wing or room filter.
3. Show up to 5 distinct drawers: the id, the wing and room, the filing date and a short excerpt. Mark any drawer that a `supersedes` fact has replaced.
4. Treat what you found as dated notes. Check a detail against the code or the record before acting on it.
5. If MemPalace is down, say so and give the fix steps. Memory down is a blocker.
```

- [ ] **Step 2: Write `plugin/rules/sections/16-memory.md`** with exactly this text:

```
<!-- piece: memory -->
## Memory

Loom keeps memory in MemPalace. Spine checks pull memory in when a task starts and ask for a save when a bead closes. The rest is yours.

### What to save

At the end of a task, save what it taught and tell the owner in one line what you saved:

- decisions and their reasons, in the project's wing, room `decisions`
- what went wrong and what fixed it, in room `lessons`
- where things live, in room `places`
- the owner's standing preferences, in wing `owner`, room `preferences`

Never save raw conversation. The project's wing is the repo's base name in lowercase, with `-` turned to `_`. When nothing is worth keeping, say one line starting `Memory: nothing to save`, with the reason.

### When a memory is out of date

- A single fact that changes, like which store a project uses, goes in the knowledge graph. When it changes, replace it with `mempalace_kg_supersede`.
- When a new drawer replaces an old one, add the fact `<new drawer id> supersedes <old drawer id>` with `mempalace_kg_add`. Leave the old drawer in place.
- Before you act on a remembered detail, check it against the code or the record.

### Pulling memory in

- When a task starts, Loom adds what MemPalace holds for it. Read it as dated notes, not facts.
- When the owner mentions something this session doesn't hold, search MemPalace for it before answering. Don't filter by wing.
- The owner can run `/recall <topic>` to pull memory in themselves.
- A brainstorm has no closing tool call, so save what it settled when the owner approves its design doc.

### When memory is down

Memory down blocks tasks. Loom restarts the hub when it can and gives the fix steps when it can't. Don't work around it. Fix it, or bring the steps to the owner. On a machine with no hub set up, memory is off and nothing is blocked.

The MemPalace tools load with ToolSearch `select:mcp__mempalace__mempalace_search,mcp__mempalace__mempalace_add_drawer,mcp__mempalace__mempalace_kg_add,mcp__mempalace__mempalace_kg_supersede,mcp__mempalace__mempalace_get_drawer`.
```

- [ ] **Step 3: Regenerate loom's rules file.** `python3 -I plugin/spine/rules.py assemble > .claude/rules/loom-process.md`
- [ ] **Step 4: Write `docs/reference/memory.md`**: what Loom does with memory at session start, bead claim, brainstorm start and bead close. The caps. What counts as down and not set up. The recovery steps. The save check's two ways to pass. Each output line and deny line, word for word, from Tasks 2, 3, 5 and 6. `/recall`. The limits from the spec.
- [ ] **Step 5: Update `docs/reference/loom-plugin.md`**: add the four memory checks under "Shipped checks", each with its header and a pointer to `memory.md`.
- [ ] **Step 6: Run the tests.** `bash lib/tests/spine-unit.test.sh </dev/null`, `bash lib/tests/spine-rules.test.sh </dev/null` and `bash lib/tests/memory-unit.test.sh </dev/null`. Then the full suite, `script/test </dev/null > <log>`, and compare its FAILED lines against the 14-file baseline.
- [ ] **Step 7: Commit.** `git commit -m "Add /recall and the memory rule, and document memory in Loom (memory)"`

### Task 8: Go live (central, attended)

Runs on main after the branch merges and Frank runs `/reload-plugins`.

- [ ] **Step 1: Check it live.** The next session start shows no memory line (the hub is up) or the right one. A test bead claimed and closed in a scratch session shows the recall and then the save request. `~/.loom/logs/loom-b8c3706b/hooks.jsonl` logs the four checks.
- [ ] **Step 2: Record it.** Close the beads, note the result in the epic and add an item to `~/loom-research/2026-11-27-intent-layer/01-brainstorm-state.md`.

---

## Calls made in this plan

1. The recall check talks to the hub over HTTP with stdlib Python, never through the `mempalace` CLI, because the CLI opens the palace locally when the hub doesn't answer. Measured: 0.24 seconds a search against about 1.9 for the CLI.
2. No MemPalace setting turns off the proxy's local fallback in 3.12 (read in `mcp_proxy.py`), so a proxy over 60,000 KB counts as memory down.
3. Recall runs at PreToolUse, before the claim or the skill call, since probe Q6 already showed PreToolUse context reaches the model.
4. The checks are split by trigger: one SessionStart check, one Bash check per bd command and one Skill check. The Bash checks use `match:` so they add nothing to other Bash calls.
5. Every memory check is `fail: open`. A bug in a check shouldn't block every claim. Down blocks tasks through each check's own deny.
6. Recovery waits up to 6 seconds for the hub after a restart, inside the 10-second limit a check gets.
7. Not set up means no unit file under `~/.config/systemd/user/` and no matching `serverinfo.json`.
8. A plain hub-search failure after a healthy check counts as down for that call.
9. Tasks 1 to 7 are subagent-driven. Task 8 runs centrally and attended.
10. Every task cites the requirements it implements as `ID@rev`, with the texts in the Requirements section, since the delta was ratified first.
