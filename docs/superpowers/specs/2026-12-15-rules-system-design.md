# Loom rules system: design

Status: draft for owner review. Discussion in session d8663304-50ad-4645-851a-5f6b79919365, 2026-12-14 to 2026-12-15.

Grounded in the rules exploration (MemPalace drawers `drawer_loom_explorations_8f55397e0385d48bacf5e1c0` and `drawer_loom_explorations_68d169a41eeb1ab27c2b06d9`), the step-A prototype (branch `frank/loom-o7zd`) and the step-B event-log spike (loom-41om, merged). Research docs: `handoffs/research-2026-12-13/rules-inventory.md`, `rules-external.md` and `event-log-spike.md`.

## Intent

Frank asked for "a cleaner system for managing Loom's process", in the style of a CLIPS rules system. Today Loom's rules live in about 456 prose statements (350 to 400 unique) across rules files, skills and docs, plus 22 hand-written spine checks. 315 statements have no enforcement. 136 are written 3 or more times, and the inventory found 16 places where copies disagree. Each check hard-codes its own condition and wording, so a check and the prose describing it drift apart.

The design gives every rule one source: a record. Records hold the rule's statement, when it applies, its condition as data, how strict it is and the route an agent should take. A small evaluator matches records against facts drawn from an event log and a few side sources. Every block message, the reference docs, the future web interface and the state part of a handoff are generated from the records and facts.

Frank's words that set the shape:

- On scope: "I agree, option 1 is the way to go." Every rule becomes a record, including the 315 prose-only ones.
- On power: "These should actually have the power to block and force actions at the various boundaries."
- On rollout: "Agreed. Let's start with watch first."
- On conditions: "Conditions as data."
- On handoffs, asked as a guess: "this would also deal with things like handoffs etc?"

## Goals

1. One record per rule. Each record is the only place its rule is stated. Prose that mentions the rule is generated from the record or points at it.
2. Records enforce. At each boundary Claude Code allows, a record can block an action, refuse to let a turn or compaction end until an obligation is met, or have the hook perform the action itself.
3. Every block carries guidance (REQ-64): the rule's route, a pointer to where the rule is documented, and the file-a-bead footer. All three come from the record.
4. Conditions are readable data, so any view can show why a rule fired or would fire.
5. Four generated views: block and context messages, the reference docs, the web interface (REQ-63, still proposed) and the state section of handoffs.
6. Watch first. A migrated rule logs what it would decide before it is allowed to block.

## Non-goals

- A general rules engine. Loom's rules rarely chain (the record guard is the one real case), so the evaluator is a small stdlib matcher, not Rete. The records carry over to a real engine if chaining grows.
- Building the web interface. This design only makes the records and facts its source. The interface waits for its own exploration (Frank's order: rules system, then web UX).
- Logging Frank's prompt text. The privacy decision from the spike stands: prompt length and an accept or reject flag only.
- Guarding against malicious agents. Per Frank, the agents take the shortest route, and the fix is process and guidance, not walls.

## Anti-goals

- A rule that blocks with a flat refusal. Every block must say how to do what the agent was trying to do, or where to read the rules, and how to file a bead (REQ-64).
- A record whose condition lives only in code. That brings back the drift between statement and behavior this design exists to remove.
- A new rule that blocks real work before its watch log has shown it matches the check it replaces.
- Hook latency that makes sessions feel slow. Facts come from the log, not from fresh `bd` calls on every tool call.

## Constraints

- The plugin is stdlib-only Python. Nothing under `plugin/` may import from `hooks/`, `lib/` or `scripts/`.
- The spine dispatcher (`plugin/spine/dispatch.py`) runs checks in filename order. Exit 2 denies, and only the first stderr line is kept. `with_footer()` adds the file-a-bead guidance.
- Hook capabilities, confirmed against the Claude Code hooks docs on 2026-12-15:
  - PreToolUse can block a tool call.
  - Stop can refuse the end of a turn and send the agent back with a reason. SubagentStop does the same for subagents, but Loom's notes say stop events don't reliably fire in subagents, so worker duties are enforced at tool calls.
  - PreCompact can block compaction with exit 2. On exit 0 its output feeds the compaction summary. The exact JSON fields need checking before use.
  - UserPromptSubmit can block a prompt. No rule here needs that.
  - SessionStart and SessionEnd can't block. They can add context or show a message.
- The event log (`plugin/checks/01-event-log.py`) writes `~/.loom/events/<hash>.jsonl` with mode 0600. It logs whole Bash commands and never prompt text. It is in-process (`listen: yes`), takes 0 to 1 ms, and turns off with `LOOM_EVENT_LOG=0`.
- Gate, don't advise: freshness of generated text and the record schema are enforced by suite tests.
- Tests never touch live `~/.loom` or `.git/loom` state (`lib/tests/live-state-guard.sh`).

## Approaches considered

**Scope.** Option 1, every rule becomes a record (chosen by Frank). Option 2, only enforced rules become records and prose-only rules stay prose. Option 1 won because most repetition and drift live in the prose-only rules, and the generated views need every rule as data.

**Conditions.** Conditions as data (chosen by Frank): a pattern over facts in a small fixed vocabulary, with an escape hatch to a named Python function for the rare condition the vocabulary can't say. Conditions as code: each record points at Python predicates, as the prototype does. Data won because generated guidance and the watch log need to show why a rule fired, and code-only conditions let the statement and behavior drift apart again.

**Rollout.** Watch first (chosen by Frank), or enforce from day one. Watch first won because records now block real work, so a wrong record is costly.

## The design

### The record

One record per rule, in JSON under `plugin/rules/`, one file per area (memory, dispatch, beads, intent, git, docs and so on). The prototype's fields stay, with these changes:

| Field | Meaning |
|---|---|
| `id` | Stable kebab-case name. |
| `statement` | The rule in one plain sentence. The only authored wording of the rule. |
| `duty` | `forbid` (block an action until a condition holds), `oblige` (something must happen before a boundary passes), `perform` (the hook does the action itself) or `guide` (no enforcement, the rule only generates text). |
| `boundary` | Where it applies: a tool call (with tool and match pattern), `stop`, `subagent-stop`, `compact`, `session-start`. |
| `condition` | A pattern over facts (below). Absent for `guide`. |
| `level` | `block`, `nudge` or `context`, as in the prototype. |
| `mode` | `watch` or `enforce`. Every migrated rule starts in `watch`. |
| `route` | What the agent should do instead, written per rule. Required for `block` and `nudge`. |
| `pointer` | Where the rule is documented for a human or agent. |
| `why` | The rule's reason, with any incident that led to it. Generated into the docs next to the statement. My call: reasons are part of the record, so the long rationale in `loom:conventions` and `CLAUDE.md` becomes generated text too. |
| `portable` | True when the rule holds in any project. Only portable records may generate into `templates/rules/loom-conventions.md`, which other projects adopt as-is. |
| `requirements` | REQ ids the rule serves. |
| `messages` | Templates for the generated text, filled from the record and the matched facts. |

Frank's caveat on loom-REQ-65: "A rule that isn't in any way enforced, either directly by actually locking/forcing action(behavior around compact), or indirectly by generating needed text (memories, or rules like how we express suggested requirements) is in some fashion a break and we need to have a bead against it to either remove it, or make itdo something." So every record must do one of two things. It enforces (`forbid`, `oblige` or `perform`), or it generates text something needs: a block message, memory, or rules an agent reads to do the work, like the requirement presentation format. A suite gate lists any record that does neither, and fails unless the record names an open bead in a `bead` field. The bead's job is to remove the rule or make it act (loom-REQ-70).

Prose-only rules become `duty: guide` records. They generate the docs and rules-file text that today is written by hand, and they get a `pointer`. A rule found to be dead or a duplicate during migration is listed for Frank's yes or no before it is cut. My call: copies of a rule that disagree (the inventory found 16) go on the same per-area list, with the builder's proposed winner and the reason. Frank answers one list per area, so step 3 waits on him once per area, not once per rule.

### Conditions as data

A condition is a small expression over facts:

- Fact patterns with variables: `claimed(B)`, `closed(B)`, `saved_memory(B)`, `merged(branch)`, `pushed(ref)`, `edited(path)`, `handoff_written(session)`.
- Time words over the ordered log: `before`, `since`, `exists`, `not`.
- Example, the memory-close rule: `forbid close(B) unless saved_memory(B) since claimed(B)`.
- Escape hatch: a condition may name a function, `fn: "plugin/rules/fns.py:name"`, when the vocabulary can't express it. Each use is listed in the generated docs so the hatch stays visible and rare.

The concrete syntax (JSON tree or a short string grammar) is left to the builder. It must parse with the stdlib, and the generated views must be able to print it back in plain words.

### The fact layer

Facts reach the evaluator through one interface, so a rule never knows which source a fact came from.

- **The event log** gives tool-call facts: claims, closes, memory saves, merges, pushes, edits, skill calls, denials. The spike showed 2,996 of 3,001 live calls captured, and the derivation matched check 32 on 173 of 178 closes with whole commands logged.
- **Side sources** cover what hooks can't see: owner `!` commands and typed declines (session transcript), work done inside git hooks (git reflog) and bd's own writes (`bd history --events`). These are read only when a rule asks for a fact that needs them, and the result is cached per session.
- Facts are derived event-calculus style: a fact holds from the event that starts it until an event that ends it.

**Probe facts.** Some conditions depend on live state, not history: whether the MemPalace hub is up, how much of a time budget is left, whether a recall found anything. My call: these are probe facts. A probe is a named stdlib function that the fact layer calls only when a matched rule needs it, once per hook call, with its own time limit. Probes are part of the vocabulary (`hub_up()`, `recall_found(B)`), listed in the generated docs, and distinct from the `fn` escape hatch, which replaces a whole condition. The work some checks do (the recall itself, a hub restart, adding context) is a `perform` action: the record names it and owns its wording, and the code that does the work stays in `plugin/memory/`. So for checks 25, 30 and 31, "delete the old decision logic" means their conditions move into records while their input and output code stays.

Gathering facts is the cost, not evaluation. Research measured 50 rules over 100 facts at 0.9 ms in sqlite views and 11.6 ms in naive Datalog, against about 450 ms for one `bd list`. Fresh `bd` or `git` calls on the hot path are out.

### Enforcement at the boundaries

| Boundary | Hook | What a record can do |
|---|---|---|
| Tool call | PreToolUse | `forbid`: deny the call with the route and footer. |
| End of turn | Stop | `oblige`: refuse the stop and name the unmet duty. |
| Compaction | PreCompact | `oblige`: hold compaction until the duty is met. `perform`: write the generated state view into the summary. |
| Subagent end | SubagentStop | `oblige`, as a bonus only. Worker duties are enforced at their tool calls. |
| Session start | SessionStart | `perform` and `context` only. It can't block. |

Today the dispatcher drops every deny on Stop and SubagentStop on purpose (`LISTEN_EVENTS` in `plugin/spine/registry.py`), and PreCompact isn't registered. Enforcing at those boundaries reverses that decision for `oblige` records only, and adds PreCompact to the registry and `hooks.json`. Plain checks keep their listen-only behavior there.

Every block goes through `with_footer()`. The message is generated from the record: statement, route, pointer, then the footer.

An `oblige` rule that refuses a stop needs a way out so a session can't loop forever. My call: after the same rule refuses the same stop 2 times running, it lets the stop through and logs that it gave up. The builder can tune the count.

### Watch first

- A rule in `mode: watch` runs its full evaluation and writes its decision to a watch log beside the event log. It never blocks.
- Where an old check still runs, the watch log records both decisions side by side.
- Promotion to `enforce` is a record edit made in an ordinary bead. My call on the bar: at least 20 real firings with zero disagreements against the old check. A rule with no old check needs Frank's yes after reviewing its watch log.
- After promotion the old check's decision logic is deleted, and its file shrinks to gathering facts or goes away.

### The generated views

1. **Messages**: block, nudge and context text, built at decision time.
2. **Docs**: a reference page per area, plus generated sections inside the rules files (`.claude/rules/*.md`) and skills. Hand-written prose and generated sections sit between markers. A suite test fails when a generated section is stale.
3. **Web interface**: out of scope here, but it reads the same records and facts.
4. **Handoff state view**: what's merged, pushed, claimed, open or in flight, plus the suite result, built from facts at compaction and session start. The written part of a handoff (decisions, reasons, Frank's preferences) stays hand-written, and REQ-50 still forbids saving raw conversation. My call: handoffs are in this design but built last, after the fact layer is proven on the memory rules.

### Migration order

1. **Memory area plus the first forced action.** Rebuild the step-A prototype's 10 records on the new schema with conditions as data. This proves the condition vocabulary, the fact layer and watch mode against check 32, the rule the spike already compared. The same step adds the first `oblige` rule, chosen by Frank: "a handoff note exists before compaction". It proves enforcement at PreCompact and catches the stale-handoff failure seen on 2026-12-14. It has no old check, so it leaves watch on Frank's yes.
2. **Remaining enforced checks**, one area at a time, each starting in watch.
3. **Prose-only rules** as `guide` records, area by area, replacing hand-written copies with generated sections. Dead or duplicate rules are listed for Frank's yes or no.
4. **Handoff state view** and the compaction duties.
Frank named one rule for the intent area's early records: "We have a standard req format (on the list of things that should come up and be enforced by the new system)". He clarified: "When a rule is presented, we have a standard format, my wording, source etc." The format was agreed on 2026-11-27 (`~/loom-research/2026-11-27-intent-layer/01-brainstorm-state.md`, decisions 13, 15, 17 and the locked list) but never reached the repo's rules. Corrected 2026-12-16: an earlier version of this list paraphrased the format and dropped parts of it. The settled format for one item (decisions 13 and 17):

```
N. <title>
   - Problem: ...
   - Proposal: "Your words" (owner's words with their date), then the exact text
     word for word as it will land (ID, source tag, EARS passing plugin/intent/ears.py),
     then "Flags" (anything the owner should weigh)
   - Effect: ...
   - My pick: ... (with the reason)
   - Your call: accept, change, or reject.
   - References: every bead, requirement or item it mentions, listed or summarized
```

Items are "a little less telegraphic", bullets welcome, still self-contained and short. Each record also carries its verify line (decision 15). Rejected proposals stay in the record as retired, reason `rejected` (decision 17).

Each item gets its own answer. A blanket yes to a list binds nothing. This becomes a `forbid` record on presenting a delta that skips the format, with a route that names the missing parts.

5. **The record guard** (loom-mqfw) last, if at all. It is the one rule set that chains, it's live and safety-critical, and it works. Whether it moves is decided after step 3.

Each step is its own bead or epic, and the suite stays green between steps.

## Left to the builder

- The condition syntax and the evaluator's internals, within the stdlib.
- The file layout under `plugin/rules/` and the watch log's format.
- How side-source facts are cached.
- Marker syntax for generated sections in prose files.
- Whether the prototype's emit scanner is reused or replaced.

## Event log lifetime (decided 2026-12-15)

The spike decision was to delete the log when the spike ended. This design makes it permanent. Frank: "I think 30 days, but also needs to be based on activity, if I put somethign aside for 6 months, we don't want to lose all the information."

- The log stays local, mode 0600, with no prompt text.
- Retention counts **active days**, days on which the repo logged any event, not calendar days. A repo left alone for 6 months keeps its last 30 active days.
- My call: an event about work that is still open (an open bead, an active exploration) is never pruned, however old. It goes once that work closes and 30 active days have passed.
- Facts older than the log, like a long-open bead's claim, come from one `bd` call at compaction or session start, off the hot path.

## Requirements delta

Five new items from the discussion in session d8663304-50ad-4645-851a-5f6b79919365. Each anchor quotes Frank's typed words and names that session in `where`. Each text passes the strict EARS check in `plugin/intent/ears.py`. The yes or no happens in chat before any plan is written.

1. loom-REQ-65@1 (EARS, agreed): "The LOOM WORKFLOW shall generate every statement of a rule from that rule's single record."
   - Anchor: "I agree, option 1 is the way to go." That was Frank's reply to Claude's option 1: every rule becomes a record, including the ones nothing enforces. Typed 2026-12-14.
2. loom-REQ-66@1 (EARS, owner): "When an action reaches a hook boundary that a rule forbids, the LOOM WORKFLOW shall block the action."
   - Anchor: "These should actually have the power to block and force actions at the various boundaries." Typed 2026-12-14.
3. loom-REQ-67@1 (EARS, owner): "When a SESSION reaches a hook boundary with a required action still undone, the LOOM WORKFLOW shall hold the boundary until the action is done."
   - Anchor: the same words as loom-REQ-66, split so each item has one behavior.
4. loom-REQ-68@1 (EARS, agreed): "When a rule moves into the rules system, the LOOM WORKFLOW shall log what the rule would decide without blocking, until its decisions match the check it replaces."
   - Anchor: "Agreed. Let's start with watch first." That was Frank's reply to Claude's watch-first rollout. Typed 2026-12-15.
5. loom-REQ-69@1 (EARS, owner): "While work is set aside, the LOOM WORKFLOW shall keep that work's recorded history, however long it is set aside."
   - Anchor: "if I put somethign aside for 6 months, we don't want to lose all the information." Typed 2026-12-15.
6. loom-REQ-70@1 (EARS, owner): "If a rule neither enforces an action nor generates needed text, then the LOOM WORKFLOW shall keep an open bead against the rule until the rule is removed or made to act."
   - Anchor: "is in some fashion a break and we need to have a bead against it to either remove it, or make itdo something." Frank's caveat on loom-REQ-65, typed 2026-12-16. Captured on the spot and answered right away.

## Calls made while planning step 1 (2026-12-16)

The plan (`docs/superpowers/plans/2026-12-16-rules-core-step1.md`) found these against the real code. Each is my call.

- **Auto compaction is never blocked.** Per the hooks docs, a PreCompact block reaches the user only on a manual `/compact`. On auto compaction nothing reaches the agent, and a block during a context-limit recovery fails the request. So `handoff-before-compact` blocks a manual `/compact` only. On auto compaction it performs instead: it writes the generated state view into the summary and logs the missed duty. The duty also fires at Stop once the context-budget check reports the session is near its limit, so the agent writes the note before auto compaction comes.
- **Side-effect probes go through Frank's yes.** Records whose probes do work (recall, hub restart, bug beads) read as unknown in watch, so they can't reach 20 matching firings. They leave watch on Frank's yes after he reviews their watch log, like rules with no old check.
- **Agreement is compared per check**, since one check (32) holds two records.
- **New record fields:** `replaces` (the check a record replaces), `action` (what a `perform` record does) and `bead` (REQ-70).
- **Retention keeps open beads only for now.** Nothing links an event to an active exploration yet.
- **The code lives in `plugin/rulesys/`**, since `plugin/rules/` already holds prose sections.
