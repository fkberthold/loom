# Event-log spike (loom-41om)

## Bottom line

Partial yes for architecture B. Claude Code's hooks can keep a complete, ordered log of tool calls, prompts and subagent ends in this repo, cheaply enough to run on every event. It's good enough to derive tool-call facts like "memory was saved since the claim". It can't be the only source, because some facts never reach a hook.

Facts the log can't see:

- the owner's `!` commands
- work a git hook does (bd post-rewrite, pre-commit)
- what bd did, as opposed to the command that asked
- anything outside a Claude Code session with the plugin on
- assistant text, so a decline typed in chat
- a cancelled tool call's end
- a call whose tool name or input fails validation
- a permission-dialog denial, told apart from a cancel
- the full command, as specified (80 chars)

The derivation agreed with check 32 on 121 of 178 replayed closes with the 80-char target, and on 173 of 178 with the full command. So the log has to keep whole commands, or the claimed bead ids parsed out of them. Of the 5 left, 2 are text declines the log can't see and 3 are shortcuts in my derivation's parsing.

Latency is fine only in-process. A check run as its own process added a median 18.5 ms. Run in-process by the spine, it adds about 0 to 1 ms per event.

## What was built

- `plugin/checks/01-event-log.py` registers for PreToolUse, PostToolUse, PostToolUseFailure, UserPromptSubmit, SessionStart, Stop and SubagentStop. It appends one JSON line per event to `~/.loom/events/<sha1 of git common dir, 16 hex>.jsonl`. Each line has `seq`, `time`, `session_id`, `agent_id`, `tool_use_id`, `event`, `tool`, `target` and `cwd`. It adds `agent_type` when present, `interrupt` on an interrupted failure and `failed` when a PostToolUse result reports failure as data, as MemPalace does.
- After review (2026-12-14), a prompt's text is never logged. That's the owner's decision. A UserPromptSubmit line carries `prompt_len` and `record_reply` (`accept`, `reject` or null), and `target` is null. Bash commands and file paths are logged whole, since the derivation below needs them.
- `seq` comes from a sidecar `.seq` file under `flock`, so worktrees share one counter and one log. The lock is tried without blocking for up to 200 ms. If it can't be had, the event is dropped and a line is appended to `<key>.dropped`. Every file is mode 0600.
- A payload with no `hook_event_name` or no `cwd` logs nothing. Before that fix, my own profiling run (`echo '{}' | python3 ... 01-event-log.py`, with no log folder override) wrote an all-null line to the live `~/.loom/events/e651b80755591cbb.jsonl` at 2026-12-14T01:29Z, using the process cwd. No test wrote it. I left the file in place for the owner to remove.
- `LOOM_EVENT_LOG=0` turns it off. `LOOM_EVENT_LOG_MAX_BYTES` (default 20 MB) rotates the log to `.jsonl.1`, and `seq` carries on across the rotation.
- The spine gained a multi-event `event:` header, the Stop and SubagentStop events and a `listen: yes` header. A listen check is a `.py` file with `handle(payload)`, called in-process. Its output and exceptions are dropped. On Stop and SubagentStop the spine drops every deny and every bit of context, since exit 2 on Stop keeps the turn going.
- `lib/tests/spine/test_event_log.py` has 16 tests. It covers no block and no output on every event, bad stdin and an unwritable folder. It checks the fields, the off switch, rotation and the shared worktree log. It runs 20 concurrent writers (seq 1 to 20, no gaps) and asserts the added median stays under 10 ms.

## Latency

The RED line was under 10 ms median per event.

| How it ran | Added median |
|---|---|
| Own process (`python3 -I -S`) | 18.5 ms |
| In-process via `listen: yes`, dispatcher end to end | -0.4, 0.0 and 1.2 ms over three runs |
| `handle()` alone, 500 calls | 0.074 ms (p95 0.090 ms) |

A bare `python3 -I -S -c pass` costs about 10 ms here, and importing `json` adds about 6 ms of that 18. So no check that starts its own Python can meet 10 ms. The dispatcher's own median with the live checks is 136 ms (`lib/tests/spine-latency.test.sh`), so the log is noise next to it.

## Completeness

### Live, from the spine that's running now

The installed spine (main, before loom-mqfw) registers only PreToolUse and PostToolUse. It writes one `kind: call` record per event to `~/.loom/logs/loom-b8c3706b/hooks.jsonl`, with session and agent but no `tool_use_id`. `event-log-spike/live_compare.py` sets those beside the transcripts for the window the log covers, 2026-12-10T02:02Z to 2026-12-14T01:33Z.

- The transcripts hold 3,003 unique tool calls across main and 54 subagents.
- Results: 2,917 ok, 62 denied by a hook, 22 tool errors, 2 still in flight.
- The log holds 3,006 PreToolUse and 2,928 PostToolUse records. Twenty of them (10 each) came from a latency test writing into the live log, under session `lat`. Without those it's 2,996 and 2,918.
- 2 of the 22 errors are calls to a tool named `bash`, which the docs say fire no hook at all. So 3,001 calls should have fired PreToolUse. 2,996 did. I couldn't attribute the other 5. They're 3 subagent Bash and Monitor calls and 2 Edits, all with ok results and a cwd in the repo. I suspect the spine read the repo as off for a moment, since workers were changing `.claude/workflow.json` in that period, but I didn't prove it.
- The 2,918 PostToolUse records are 1 more than the 2,917 ok results. I suspect one errored call still fired PostToolUse, but I didn't find which.
- 50 of 55 agents matched their PreToolUse count to their transcript call count exactly, once the `lat` records were taken out of main.

### Replayed through the dispatcher

`event-log-spike/replay.py` rebuilt hook payloads from both session transcripts and their 329 subagent transcripts. It fed them in time order through the dispatcher's event functions, with a scratch plugin holding only the event log. `event-log-spike/completeness.py` read the result.

- 24,675 lines, one per replayed event. `seq` is strictly increasing with no gaps.
- 11,879 PreToolUse. 11,792 paired with exactly one PostToolUse (11,610) or PostToolUseFailure (182). None paired twice. No Post without a Pre. No Post before its Pre.
- The 87 unpaired are the hook denials, 1 permission rejection and the calls in flight. The docs say all of these fire PreToolUse and no Post event.

The replay proves the log keeps what it's given. It doesn't prove the harness gives every event, since the payloads are rebuilt by rule from the transcript. The live numbers above are the evidence for that.

### Cancelled and interrupted calls

None of the 11,879 replayed calls was interrupted. So this history tests nothing here, and the docs carry the answer:

- "Cancelling a running tool does not fire this hook" (PostToolUseFailure).
- `Esc` cancels PostToolUse hooks at once. `Ctrl+Enter` gives them 10 seconds.
- Stop "doesn't run if the stoppage occurred due to a user interrupt". The `Interrupt` event (v2.1.335 and later) covers that case. The machine runs 2.1.346, so it's available but not registered.

So a cancelled call leaves a PreToolUse with no partner. A derivation has to treat a Pre with no Post as "outcome unknown". Check 32 already counts an unseen result as saved, and my derivation does the same.

### Ordering

`seq` is the order lines reach the lock, and the 20-writer test shows it's strict. The docs say PostToolUse "fires concurrently when Claude makes parallel tool calls". So within one batch of parallel calls, `seq` is arrival order, not the order of the blocks in the message. I suspect PreToolUse for a batch also overlaps, but the docs don't say. Across batches the order holds, since a hook that isn't async is awaited.

This is what makes check 32's 2 s retry go away. The retry exists because a save in the same message reaches the transcript late. The save's PreToolUse is in the log as soon as its hook runs. If a parallel save and close race, the close can still log first, so the log narrows the race and doesn't remove it.

## Subagents

The docs say PreToolUse and PostToolUse fire inside subagents and carry `agent_id` and `agent_type`. SubagentStop carries `agent_id`, `agent_type`, `agent_transcript_path` and `last_assistant_message`. The live log agrees: 54 subagents' calls landed with their own agent ids. Stop and SessionEnd don't reliably fire on sidechains (`docs/reference/claude-code-hook-semantics.md`), so a subagent's end should come from SubagentStop, never Stop.

## Blind spots

| What | Does any hook see it? | Other source |
|---|---|---|
| Owner `!` commands | No. Probed 2026-11-29 (`docs/reference/loom-plugin.md` Q10). Neither PreToolUse nor UserPromptSubmit fires. | The transcript's `<bash-input>` and `<bash-stdout>` entries. One in this history. |
| Git hooks (bd post-rewrite, pre-commit) | Only the git command that set them off, as a Bash call. Not the hook's own work. | `git reflog` for ref moves, the hook's own log, `bd history <id> --events`. |
| bd writes | The command, up to 80 chars. Not whether it worked. A bd write from a git hook or the owner's terminal, not at all. | `bd history <id> --events` and the bd events journal. |
| Outside Claude Code | No. Nor a session without the plugin, a cwd outside an adopted repo or `LOOM_EVENT_LOG=0`. | git reflog, bd history, other sessions' transcripts. |
| Assistant text (a decline typed in chat) | No. Stop's `last_assistant_message` has only the turn's last text, after any close in it. | The transcript. 2 of 178 closes rested on a text decline. |
| Cancelled tool calls | PreToolUse only. | The transcript, or the unregistered `Interrupt` hook. |
| Unknown tool name or input that fails validation | No hook at all. | The transcript. 2 calls in this history. |
| Permission-dialog denial | PreToolUse only, so it looks like a cancel. `PermissionDenied` covers auto mode only. | The transcript's tool_result. |
| UserPromptExpansion, PostToolBatch, SubagentStart, PreCompact, SessionEnd | Not registered. The docs list 35 events and the spike took the 7 the bead named. | Register them if a derivation needs them. |

## Derivation

`event-log-spike/derive.py` holds `saved_since_claim()`, about 40 lines of stdlib over the log format. It follows check 32's rules so a disagreement points at the data, not at a rule. The task starts at the last main-thread claim of the bead in the session, else at the session's first event. A save is a MemPalace write after that from any agent whose result didn't fail, and a result not yet seen counts. A `--reason "Memory: nothing to save..."` on the close declines.

`compare()` found every `bd close` in both sessions and their subagents, 178 bead closes in all. It ran check 32's own `closed_ids`, `task_start`, `saved_since` and `declined_since` with every transcript cut at the close's time plus the 2 s retry window. It then ran the derivation over the replayed log.

| Target kept | Agree | Disagree |
|---|---|---|
| 80 chars, as specified | 121 | 57 |
| Whole command (`--full`) | 173 | 5 |

With 80 chars, 52 of the 57 are a claim the log missed. The claim sat past char 80 behind a `cd /home/.../.worktrees/<name> && ` prefix. With no claim the start falls back to the session's first event, and an older save then counts. That's the worst kind of error for a gate, since it passes a close that should be asked for its save. Three more were reason declines past char 80, and 2 were text declines.

With the whole command, the 5 left are:

- 2 text declines (loom-5h94, twice). The log can't see them.
- 2 closes where my regex read a decline that check 32 rejects. Check 32 maps `--reason` values to ids by position and wants every value to decline. My derivation took any decline.
- 1 claim inside a subshell, `(bd update loom-6518.6 --claim ...)`. My split on whitespace missed it. Check 32's shell parser didn't.

So the 3 are my shortcuts, and reusing check 32's parsers would close them. With those fixed I expect 176 of 178, with the 2 text declines the only gap [INFERRED, not rerun].

## What this means for architecture B

1. The log works as a store for tool-call facts. It's complete to within 5 of 3,001 live calls, strictly ordered and cheap in-process.
2. It must keep whole commands, or parsed facts like claimed ids, never a truncated prefix.
3. Some rules need a second source. A text decline needs the transcript. A bd outcome needs bd's history. An owner `!` command needs the transcript.
4. A derivation must read a Pre with no Post as "unknown", never as "didn't happen".
5. Going live needs loom-mqfw merged first, for PostToolUseFailure and UserPromptSubmit. Then a few days of real sessions would show whether the 5 missing PreToolUse records recur.

## Files

- `plugin/checks/01-event-log.py`, the listen check
- `plugin/spine/registry.py`, `plugin/spine/dispatch.py`, `plugin/hooks/hooks.json`, the spine changes
- `lib/tests/spine/test_event_log.py`, the tests
- `lib/tests/spine-manifest.test.sh`, `lib/tests/settings-parity.test.sh`, for the two new events and multi-event headers
- `docs/reference/loom-plugin.md`, the `event` and `listen` header fields
- `handoffs/research-2026-12-13/event-log-spike/`, with `replay.py`, `completeness.py`, `derive.py` and `live_compare.py`

To rerun the derivation:

```bash
python3 handoffs/research-2026-12-13/event-log-spike/replay.py "$SCRATCH" ~/.claude/projects/-home-fkberthold-repos-loom
python3 handoffs/research-2026-12-13/event-log-spike/completeness.py "$SCRATCH"/events/*.jsonl
python3 handoffs/research-2026-12-13/event-log-spike/derive.py "$SCRATCH"/events/*.jsonl ~/.claude/projects/-home-fkberthold-repos-loom [--full]
python3 handoffs/research-2026-12-13/event-log-spike/live_compare.py ~/.loom/logs/loom-b8c3706b ~/.claude/projects/-home-fkberthold-repos-loom
```
