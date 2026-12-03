# MemPalace in Loom

## Bottom line

A fresh session should cost Frank nothing. When a task starts, Loom pulls the memory that task needs from MemPalace into the session. When a task ends, Loom makes Claude save what mattered, and Claude says in one line what it saved. Frank can pull memory in by hand with `/recall`. If MemPalace is down, that's a blocker: Loom runs stock recovery steps, and when they fail it hands Frank instructions to fix it.

Spine checks do the parts that mustn't depend on Claude remembering: the health check, the recall at task start and the save at task end. A process-rule piece carries the judgment: what's worth saving, when to search on the fly and how to handle a memory that may be out of date. It all ships with the plugin, so every repo running the current Loom gets it.

This is the first project under loom-REQ-46, "The LOOM WORKFLOW shall naturally read from and write to the LIVE PALACE at every appropriate step."

## Why

Frank, on the original MemPalace six months ago: "The feeling was that it didn't matter if I had to start a fresh session, because claude would pull in all the relevant context for the task at hand, and would remember important details across sessions and tasks."

That's gone. On 2026-12-03 Frank rewound a session past a compaction because "the compacted version was showing pretty deep cluelessness on what we'd discussed on MemPalace", and chose a huge context over losing the thread. When this works, he won't need to.

Three findings shape the design:

- **Nudges don't get memory used.** The 11-26 migration spec measured a claim nudge firing 73 times while Claude dispatched the search twice. `session-startup` ran in 2 of 16 sessions. The memory tools were deferred in all 18 sessions that listed them.
- **Prompt residency is the trap.** The 09-18 drawer `drawer_loom_decisions_0f89148bef9ef0cdd9ae158c` measured Claude's self-retractions quadrupling above about 600K tokens of context. Its conclusion: "Conventions don't need to be in the prompt. They need to be reachable from it." Memory pulled in at task start has to be small and per task.
- **Old Loom had the spots.** It read memory at session start and on a bead claim, and wrote at bead close, in `/explore`, in design cycles and in the diary. The 11-26 handoff says to bring each piece back separately, with a reason, never by re-running `install.sh`.

## Decided by Frank, 2026-12-03

All in session d8663304-50ad-4645-851a-5f6b79919365.

1. Success is the original feeling: a fresh session costs nothing, because Claude pulls in the context for the task at hand and remembers important details across sessions and tasks.
2. Important details are decisions and their reasons, what went wrong and what fixed it, standing preferences and where things live. Raw conversation isn't saved. "I think that looks right in general."
3. Recall on the fly is the exception, mostly in brainstorms: "I mention something that wasn't recent in that session and it needs to pull up a memory on the fly". A slash command lets Frank pull it in: "Maybe it would be best done as a slash command, so I can pull context in when needed."
4. Claude decides what to save at the end of a task and tells Frank in one line. Nothing waits on Frank. "I agree on your call."
5. A memory may be out of date. Memories carry their date and a replaced one is marked replaced. Claude checks a remembered detail before acting on it. "I agree on your proposal as being reasonable".
6. It's part of Loom: "any system running the current Loom should have what Loom is using".
7. An outage is a blocker: "require that we fix MemPalace and count it as a blocker if its down."
8. Recovery is built in: "have stock routines built in, down to when it fails, when possible, giving instructions on what to do to fix it."
9. Approach 2 below: "Go with 2."
10. Liza's exclusion was about her personal memories, not the project: "the purpose of not including Liza memories were we weren't saving Liza's personal memories. I'm comfortable with all future work on Liza being pulled in." So LIZA CONTENT narrows back to the Liza app's personal memories, and Liza repos get memory like any other.
11. A machine with no hub configured counts as memory not set up, not memory down, and tasks proceed: "I agree on your pick." Moving memory between machines may come later: "We may want a way to transfer memory between meachines also."

## Goals

- A fresh session starts a task with that task's memory.
- What a task taught gets saved when it ends.
- Frank can pull any memory in on demand.
- A down MemPalace stops work and gets fixed.
- Memory that's out of date is marked or checked, never trusted blind.

## Non-goals

- Mining transcripts or saving raw conversation (decision 2).
- MemPalace's own auto-save and wake-up hooks. The 11-26 spec ruled them out.
- Bringing back old Loom skills (`session-startup`, `/explore`, `/design-a-cycle`, the diary). Each comes back separately later, with its own reason.
- Changing MemPalace itself, or the hub's setup beyond what recovery needs.
- Moving memory between machines. Frank said it may come later (decision 11), so it gets a follow-up bead.
- Restoring the archived `liza_base` development drawers. Decision 10 covers future Liza work only.

## Anti-goals

The build fails, even if it runs, if any of these happen:

- Claude gets dumber because recall floods the context.
- Work goes on silently while memory is down.
- A second writer opens the palace, which breaks loom-REQ-42.
- The end-of-task save turns into a form Claude fills with filler.

## Approaches

Frank picked the second.

1. **Conventions only.** A process rule tells Claude to search at task start and save at task end, plus `/recall` and a session-start health check. It's cheap and all text, but everything except the health check depends on Claude following a rule. That's the shape the 11-26 spec measured failing.
2. **Hooks at the task boundaries, conventions for judgment.** Spine checks run the recall at task start, ask for the save at task end and test the hub's health. Claude keeps the judgment: what's worth saving, searching on the fly and `/recall`. Each check costs latency only at the task boundaries it watches.

## The design

### Tasks

A task is a unit of Loom work with a start and an end. Version 1 watches two kinds:

- **A bead:** it starts when it's claimed (`bd update <id> --claim`) and ends when it's closed (`bd close <id>`).
- **A brainstorm:** it starts when `superpowers:brainstorming` is invoked. Its end isn't a single tool call, so the process rule asks for the save when the design doc is approved.

Plans and SDD runs are made of beads, so their beads carry them.

A session can also pick up a task already in flight: a fresh, resumed, cleared or compacted session continuing a bead claimed earlier. No claim fires then, so the SessionStart check also recalls for in-progress beads: the one or two most recently updated, within the same 2,500-character cap.

### Health and recovery

A shared module checks the hub the way the runbook (`memory-server/docs/upstream-hub.md`, section 3) does: the unit is active, a `serverinfo.json` names the hub's pid with host `127.0.0.1` and port `8765`, and the port is listening. It reads files and sockets only, so it takes milliseconds.

- **Not set up:** a machine with no hub configured (no `mempalace-hub.service` unit and no `serverinfo.json`) counts as memory not set up. The session start says so once, with a pointer to the runbook's install section, and nothing is blocked (decision 11). Recall and the save check stay quiet there.
- **At session start,** a SessionStart check runs it. On failure it runs the stock routine: restart `mempalace-hub.service`, wait for `serverinfo.json` and check again. If the hub is still down, the session's opening context says memory is down and gives the instructions below.
- **At every task start,** the task-start check runs it again, since the hub can die mid-session. While memory is down, a task start is denied with the same instructions. That's the blocker.
- **The instructions,** when the routine fails, come from the runbook: the `systemctl` and `journalctl` lines, the four config traps and the rollback section. They name what failed.
- **Local fallback stays off.** A proxy that loses the hub can open the palace itself. That's a second writer, and it hides the outage. If MemPalace has a setting that turns the fallback off, the deploy files set it. If not, a proxy over 60MB RSS counts as memory down: it's a second writer, which breaks loom-REQ-42. The instructions name the proxy's pid and its session's working directory so Frank can restart that session (runbook trap 4). After the stock routine restarts the hub, it checks for proxies that fell back during the outage and names those sessions too.

### Recall at task start

When a bead is claimed or a brainstorm opens, a check builds a query from the task (the bead's title and description from `bd show --json`, or the brainstorm's arguments) and searches MemPalace through the hub. It adds the result to context:

- At most 5 distinct drawers, from a search asking for 10, since the 11-26 trial found a caller needs about twice the limit to see distinct drawers.
- Each with its drawer id, wing and room, its filing date and the start of its text, capped at 400 characters.
- At most 2,500 characters in all.
- Headed by one line saying these are dated memories to check before acting on, with `mempalace_get_drawer` for the full text.
- No wing filter. The trial found wing filters hurt older queries, and decision 11 of the intent layer lets lessons cross projects.

A failed search after a healthy check is treated as the hub being down.

### Save at task end

When a bead is closed, a check asks for the save. It passes when either holds since the task started in this session (its claim, or the session's start when the claim came earlier):

- the transcript, or a subagent transcript of this session, shows a MemPalace write (a `mempalace_add_drawer`, `mempalace_kg_add` or `mempalace_kg_supersede` call), or
- Claude's chat text holds a line starting `Memory: nothing to save`, with the reason.

Otherwise it denies, naming what's worth saving and the way out. Either way Claude tells Frank in one line, which is loom-REQ-53's notice, so the way out costs nothing extra and leaves no trace in the repo. Claude decides what to save. The check enforces the moment, not the content. `mempalace_update_drawer` doesn't count, since editing an old drawer isn't saving this task.

While memory is down, the close is denied too, with the fix instructions. Under decision 7 an outage is a blocker, and closing would lose what the task taught.

### Recall on the fly

- **Claude searches on its own** when Frank mentions something the session doesn't hold. The process rule says so.
- **`/recall <topic>`** is a plugin command. It searches MemPalace for the topic and brings the results into the session with their dates, the same way as task-start recall but with Frank choosing the topic.

### What gets saved, and where

The process-rule piece carries this.

- **Decisions with their reasons** go in a drawer in the project's wing, room `decisions`.
- **What went wrong and what fixed it** goes in the project's wing, room `lessons`.
- **Where things live** goes in the project's wing, room `places`.
- **Frank's standing preferences** go in wing `owner`, room `preferences`, since they cross projects.
- **A single-valued fact that changes,** like which store loom's memory runs on, goes in the knowledge graph. When it changes, `mempalace_kg_supersede` replaces it.
- **A drawer replaced by a newer one** gets a knowledge-graph fact, `<new drawer id> supersedes <old drawer id>`. The old drawer stays.
- **Before acting on a remembered detail,** Claude checks it against the code or the record.

The MemPalace tools are deferred in sessions, so the rule and the checks' deny lines name the `ToolSearch` line that loads them.

### The process rule

A new piece in `plugin/rules/sections/` carries the judgment above: what counts as a task, what to save and where, searching on the fly, `/recall`, the one-line save notice, staleness and the brainstorm-end save. It reaches every repo that runs `loom adopt` or `loom guest`.

### Where it runs

Everywhere the current Loom runs (decision 6), Adopted and Guest alike. Memory lives in MemPalace, outside the repo, so a Guest repo stays clean. That last point is Claude's call.

## Requirements delta

Thirteen new items, one new term and one term update, from the discussion in session d8663304-50ad-4645-851a-5f6b79919365 on 2026-12-03. Each anchor quotes Frank's typed words and names that session in `where`. The yes/no happens in chat in the session that applies them.

Term:

- New, TASK: "A unit of Loom work with a start and an end: a bead from claim to close, or a brainstorm."
- Updated, LIZA CONTENT: "The Liza app's own personal memories, such as its fact wings and the knowledge-graph facts about the people in them. Work on the Liza project isn't LIZA CONTENT." It narrows the 2026-12-03 definition to what Frank meant (decision 10), so loom-REQ-43 keeps her personal memories out without blocking project work.

Items:

1. loom-REQ-47@1 (EARS, owner): "When a TASK starts, the LOOM WORKFLOW shall pull the memory relevant to that TASK from the LIVE PALACE into the SESSION."
   - Anchor: "it didn't matter if I had to start a fresh session, because claude would pull in all the relevant context for the task at hand"
2. loom-REQ-48@1 (EARS, owner): "When a TASK ends, the LOOM WORKFLOW shall save the TASK's important details to the LIVE PALACE so they carry across sessions and tasks."
   - Anchor: "would remember important details across sessions and tasks"
3. loom-REQ-49@1 (EARS, agreed): "When the LOOM WORKFLOW saves a TASK's important details, the LOOM WORKFLOW shall save decisions with their reasons, failures with their fixes, standing preferences and where things live."
   - Anchor: "I think that looks right in general." That was Frank's reply to Claude's list of what counts as important.
4. loom-REQ-50@1 (EARS, agreed): "The LOOM WORKFLOW shall not save raw conversation to the LIVE PALACE."
   - Anchor: the same reply.
5. loom-REQ-51@1 (EARS, owner): "When Frank mentions something the SESSION does not hold, the SESSION shall pull up the memory from the LIVE PALACE on the fly."
   - Anchor: "I mention something that wasn't recent in that session and it needs to pull up a memory on the fly"
6. loom-REQ-52@1 (EARS, owner): "The LOOM WORKFLOW shall give Frank a slash command that pulls memory on a topic into the SESSION."
   - Anchor: "Maybe it would be best done as a slash command, so I can pull context in when needed."
7. loom-REQ-53@1 (EARS, agreed): "When the LOOM WORKFLOW saves memory at the end of a TASK, the SESSION shall tell Frank in one line what it saved."
   - Anchor: "I agree on your call." That was Frank's reply to Claude's pick: Claude decides and tells him in a line.
8. loom-REQ-54@1 (EARS, agreed): "When a newer decision or fact replaces a remembered one, the LOOM WORKFLOW shall mark the older one as replaced in the LIVE PALACE."
   - Anchor: "I agree on your proposal as being reasonable". That was Frank's reply to Claude's staleness proposal.
9. loom-REQ-55@1 (EARS, agreed): "When the SESSION acts on a remembered detail, the SESSION shall first check it against the code or the record."
   - Anchor: the same reply.
10. loom-REQ-56@1 (EARS, owner): "If the LIVE PALACE is down, then the LOOM WORKFLOW shall treat it as a blocker until it is fixed."
    - Anchor: "require that we fix MemPalace and count it as a blocker if its down"
11. loom-REQ-57@1 (EARS, owner): "If the LIVE PALACE is down, then the LOOM WORKFLOW shall run its stock recovery routines and give Frank instructions to fix it when they fail."
    - Anchor: "have stock routines built in, down to when it fails, when possible, giving instructions on what to do to fix it"
12. loom-REQ-58@1 (EARS, owner): "The LOOM WORKFLOW shall bring its memory behavior to every repo that runs the current Loom."
    - Anchor: "any system running the current Loom should have what Loom is using"
13. loom-REQ-59@1 (EARS, agreed): "If the machine has no LIVE PALACE configured, then the LOOM WORKFLOW shall report memory as not set up and let tasks proceed."
    - Anchor: "I agree on your pick." That was Frank's reply to Claude's proposal for machines without the hub.

All thirteen parse as strict EARS. The checker's advisory smells flag five as compound responses (48, 49, 55, 57, 59). Each is one behavior in Frank's terms, so they stay.

## Calls Claude made

Check these. None came from Frank.

1. Version 1's tasks are beads and brainstorms. Plans and SDD runs are covered through their beads.
2. A brainstorm's end isn't a single tool call, so its save comes from the process rule at design-doc approval, not a check.
3. Recall caps: 5 drawers from a search for 10, 400 characters each, 2,500 in all.
4. Recall runs with no wing filter.
5. The end-of-task check passes on a MemPalace write since the task started, or on Claude's `Memory: nothing to save` notice (see call 13).
6. Where things go: the project's wing with rooms `decisions`, `lessons` and `places`, plus wing `owner`, room `preferences`.
7. A replaced drawer gets a `supersedes` fact in the knowledge graph and stays in place.
8. The health check reads files and sockets the way the runbook's section 3 does, and the stock routine is a unit restart plus a recheck.
9. Guest repos get memory too.
10. The "Claude searches on its own" half of on-the-fly recall lives in the process rule, not a check, because no tool call marks the moment.
11. A session continuing an in-progress bead gets recall at session start, for the one or two most recently updated in-progress beads.
12. The save check counts writes since the task started in this session, including subagent transcripts. `mempalace_update_drawer` doesn't count.
13. The way out of the save is Claude's one-line chat notice, `Memory: nothing to save`, not a line in the close reason. Nothing lands in the repo.
14. While memory is down, closing a bead is denied too.
15. Without a fallback off switch, a proxy over 60MB counts as memory down, and the recovery routine names any session whose proxy fell back.
16. The TASK term drops "a plan run", since plans are covered through their beads.
17. Wing names follow the live palace: the repo's lowercase base name with `-` turned to `_`. Recall marks a drawer that a `supersedes` fact has replaced.

## Left to the builder

- Whether the recall check calls `mempalace search` (it forwards to the hub, about 1.9 seconds, most of it Python startup) or speaks to the hub's HTTP endpoint directly.
- How the check turns a bead or brainstorm into a query.
- File names, check numbers, priorities and deny-line wording.
- How the save check finds the bead's claim time in the transcript.
- The `/recall` command's output layout.

## Limits

- What counts as important is Claude's judgment. The save check makes Claude decide, but can't judge the decision.
- A brainstorm's save rests on the process rule.
- Claude searching on its own mid-task rests on the process rule. `/recall` is Frank's lever when it doesn't.
- Task-start recall adds a second or two at each bead claim and brainstorm start.

## Planning probes

- What `mempalace search` does when the hub is down: forward, fail or open the palace locally. The recall check must never open it locally.
- Whether MemPalace has a setting that turns off the proxy's local fallback.
- Whether a PostToolUse context from the spine reaches the model after a Bash `bd update --claim`, and after a Skill call.
- Whether the Skill tool's PreToolUse and PostToolUse fire with the skill name in the payload.

## Sources

- `docs/superpowers/specs/2026-11-26-mempalace-upstream-design.md`, "Findings for the Loom revival".
- `handoffs/2026-11-26-mempalace-upstream.md`, "Reviving Loom later".
- `memory-server/docs/upstream-hub.md`, sections 2 to 4.
- MemPalace drawer `drawer_loom_decisions_0f89148bef9ef0cdd9ae158c`, context residency.
- `docs/superpowers/specs/2026-12-02-intent-capture-design.md`, for the Requirements delta and anchors.
- The 2026-12-03 discussion in session d8663304-50ad-4645-851a-5f6b79919365, quoted above.
