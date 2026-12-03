# Memory

Loom pulls memory from MemPalace when a task starts and asks for a save when a bead closes. Four spine checks do this, and `/recall` lets the owner pull memory in by hand. The code lives in `plugin/memory/` and the checks in `plugin/checks/`. The time budget, the fake `/proc` hook and the hub-and-recovery step the four checks share live in `plugin/memory/gate.py`. The rule every session reads is the Memory piece of `.claude/rules/loom-process.md`, built from `plugin/rules/sections/16-memory.md`.

All four checks run in Adopted and Guest repos alike. All four are fail open, so an unexpected exception exits 0 with nothing more printed. The only blocks are the ones listed below.

## When memory is pulled in

| Moment | Check | Event | Memory down |
|---|---|---|---|
| Session start | `memory-session` | SessionStart | Prints fix steps, never blocks |
| `bd update --claim` | `memory-claim` | PreToolUse, Bash | Blocks the claim |
| `superpowers:brainstorming` | `memory-brainstorm` | PreToolUse, Skill | Blocks the brainstorm |
| `bd close` | `memory-close` | PreToolUse, Bash | Blocks the close |

At session start the check recalls for the two most recently updated in-progress beads in `LOOM_REPO_ROOT`. It lists them with `bd list --status in_progress --json --limit 0`. At a claim it runs `bd show <id> --json` and builds the query from the bead's title and description, falling back to the bead id. A brainstorm's query is its args. With no args it's the latest message the owner typed in `LOOM_TRANSCRIPT`, minus any pasted spans. With neither, the check skips the recall, but a down hub still blocks.

## What recall shows

Recall shows at most 5 distinct drawers. It searches with limit 10, folds chunks of one drawer into one entry, and sets no wing filter. Each entry is cut to 400 characters. A whole recall is capped at 2,500 characters. At session start each of the two beads gets 1,250.

Each entry is dated and names its wing and room. The header line is:

```
Memory for <label>, from MemPalace. Each entry is dated. Check one against the code or the record before acting on it. Full text: mempalace_get_drawer with its id.
```

The label is `bead <id>` for a bead and `this brainstorm` for a brainstorm. A bead with no id reads `a bead in flight`. When no entry fits under the cap, recall prints nothing, not the header alone. Each entry line is:

```
- <drawer id> (<wing>/<room>, filed <YYYY-MM-DD>): <text>
```

An unknown date reads `filed unknown`. An entry that a current `supersedes` fact has replaced reads `(<wing>/<room>, filed <date>) replaced by <new drawer id>: <text>`. Metadata fields are cut to 80 characters and collapsed to one line, so a drawer can't forge an entry line.

Recall gets 4 seconds. Each replacement lookup gets at most 1 second. A replacement it can't check in time renders unmarked.

## Time budget

Each memory check keeps a 9-second budget inside the spine's fixed 10. The check's own health check runs first and can take 2 seconds. Recovery then spends at most 6: a restart capped at 3 seconds, then health polls. So the down path takes about 8 seconds. A check skips recall when under 3.25 seconds remain, and prints the line below. A brainstorm with no args checks the clock before it reads the transcript. The close check stops reading the transcript at the 9-second mark, and the close passes.

```
Recall was skipped to stay inside the check's time limit. Run /recall <topic> to pull it in.
```

## Down and not set up

MemPalace is down when any of these holds:

- no `serverinfo.json` matches the palace in `~/.mempalace/config.json`, and the hub unit exists. Both paths are compared after `realpath`, so a trailing slash or a symlink still matches
- `serverinfo.json` has no valid port
- the `/healthz` check fails or returns something other than 200
- a process whose `/proc/<pid>/comm` is `mempalace-mcp` is over 60,000 KB resident

MemPalace is not set up when there is no hub unit (`~/.config/systemd/user/mempalace-hub.service`) and no matching `serverinfo.json`. Tasks then run without memory. The claim, brainstorm and close checks print nothing. Session start prints:

```
Memory isn't set up on this machine (no MemPalace hub), so tasks run without it. To set it up, follow memory-server/docs/upstream-hub.md section 1 in the loom repo.
```

## Recovery

Loom restarts the hub with `systemctl --user restart mempalace-hub.service`, then polls health. The restart is capped at 3 seconds. A fat proxy alone gets no restart, because restarting the hub can't fix a proxy in local mode. Only restarting that Claude Code session can. Polling stops as soon as only a fat proxy is left. Hub calls ignore `http_proxy`.

When Loom restarts the hub and it comes back, the check prints this line and carries on. When the hub came back by itself before the restart, the check prints nothing and carries on:

```
MemPalace was down (<detail>). Loom restarted mempalace-hub.service and it's back.
```

When it fails, the session-start check prints these steps:

```
MemPalace is down: <detail>.
1. systemctl --user status mempalace-hub.service
2. journalctl --user -u mempalace-hub.service -n 100 --no-pager
3. systemctl --user restart mempalace-hub.service
4. The hub runbook is memory-server/docs/upstream-hub.md in the loom repo. Section 2 lists the four config traps, and section 3 the full checks.
```

For each fat proxy it adds a line:

```
A MemPalace proxy fell back to local mode (pid <pid>, <MB> MB, session in <cwd>). Restart that Claude Code session.
```

When only a fat proxy is down, steps 1 to 4 are left out.

The claim, brainstorm and close checks deny with exit 2 and this line on stderr:

```
MemPalace is down (<detail>), and that blocks tasks until it's fixed. Try systemctl --user restart mempalace-hub.service, and if it stays down see memory-server/docs/upstream-hub.md in the loom repo.
```

For a fat proxy alone the last sentence reads `Restart the Claude Code session in <cwd>.` A search that fails after the hub looked healthy denies with the detail `the search failed`. The exception is a search that fails in a check where Loom just restarted the hub. The first search after a restart can be slow, so the claim and brainstorm checks print the skip line from the time budget section instead of denying, and exit 0.

## The save check

`memory-close` asks for a save before `bd close`. It matches `bd close` and reads each bead id from the command. It needs `LOOM_TRANSCRIPT`. Without it, or with memory not set up, the close passes.

A close passes in any of three ways:

- a MemPalace write since the task started. The writes that count are `mempalace_add_drawer`, `mempalace_kg_add` and `mempalace_kg_supersede`, subagents included. `mempalace_update_drawer` doesn't count. A write whose result came back as an error doesn't count either. A write whose result isn't in the transcript yet, or can't be read, counts as saved, so an unreadable transcript never blocks a close.
- an assistant line starting `Memory: nothing to save`, written in the main session. A decline written by a subagent doesn't count. The text after `save` must not run on into a word, so `Memory: nothing to saved` doesn't count. A line indented 4 columns or more, or inside a code fence, doesn't count.
- a `--reason` on the close command itself (`--reason`, `-r` or `--reason=<value>`) that starts with `Memory: nothing to save`, ignoring leading whitespace. The same word boundary applies, so `Memory: nothing to saved` doesn't count. It covers every id in that close, and the check exits at once without reading the transcript. When a close carries several reason values, the decline covers its ids only if every value starts with it. When one command closes the same id twice, every close of it needs the decline.

The values of `--reason`, `-r`, `--reason-file` and `--session` are never read as bead ids.

A decline line written in the same message as the close can't be seen. Claude Code writes a message to the transcript only after the PreToolUse hooks return. Measured on one close, the decline's transcript entry was stamped 20:47:16.434 and the check ran from 20:47:17.57 to 20:47:21.03 and denied. The `--reason` decline avoids this because it's part of the command the check receives.

A task starts at this session's latest claim of the bead. When this session never claimed it, the task starts at the session's start. So closing a bead claimed in an earlier session needs a save or a decline line in this session.

When neither is in the transcript yet, the check reads it again every 0.25 seconds for up to 2 seconds before it denies. The wait covers a save or decline from an earlier message that's still being written. It can't catch one from the same message, for the reason above. If the 9-second budget runs out before the check can decide, the close passes without a word.

Without either, the close is denied with this line on stderr, one per bead:

```
Save what bead <id> taught before closing it: decisions and why, what went wrong and what fixed it, standing preferences, where things live. Use mempalace_add_drawer or mempalace_kg_add (load them with ToolSearch select:mcp__mempalace__mempalace_add_drawer,mcp__mempalace__mempalace_kg_add). If nothing is worth keeping, close it with --reason "Memory: nothing to save, <why>".
```

## /recall

`/recall <topic>` is in `plugin/commands/recall.md`. It loads `mempalace_search`, `mempalace_get_drawer` and `mempalace_kg_query` with ToolSearch, then searches with limit 10 and no wing or room filter. It shows up to 5 distinct drawers with the id, wing and room, filing date and an excerpt. It marks a drawer that a `supersedes` fact replaced. If MemPalace is down it says so and gives the fix steps.

## What to save and where

The rule tells the agent what to save at the end of a task and to tell the owner in one line what it saved.

| What | Where |
|---|---|
| Decisions and their reasons | the project's wing, room `decisions` |
| What went wrong and what fixed it | room `lessons` |
| Where things live | room `places` |
| The owner's standing preferences | wing `owner`, room `preferences` |

The project's wing is the repo's base name in lowercase, with `-` turned to `_`. Raw conversation is never saved. When a fact changes, `mempalace_kg_supersede` replaces it. When a new drawer replaces an old one, the agent adds `<new drawer id> supersedes <old drawer id>` with `mempalace_kg_add` and leaves the old drawer in place. A brainstorm has no closing tool call, so the agent saves what it settled when the owner approves the design doc.
