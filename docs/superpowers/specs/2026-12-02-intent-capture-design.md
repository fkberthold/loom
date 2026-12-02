# Intent capture, revised

## Bottom line

Requirements come only from what the owner says, at the altitude the owner talks at. The brainstorm is the discussion stage: Claude probes for holes there, and the owner's pushback ("that's an implementation detail, I'm not worried about it") marks where to stop. The yes/no stage then asks only "did I put down what you said?" Intent stated mid-task is captured on the spot as a candidate and ratified at the end of the task.

The apply gate, the state guard and the pre-commit stay as phase 1 built them. The gate gains one check: every item's anchor must quote words the owner typed. That makes a seed drafted from a document impossible, which is where phase 1 went wrong. The 40-item budget becomes a warning. Loom's own record replaces its 40 seed items with six items from the 2026-12-02 discussion.

This revises `docs/superpowers/specs/2026-11-27-intent-layer-design.md`. The sections it supersedes are listed under "What this supersedes".

## Why

Phase 1 ran to the end and stopped. The details are in `~/loom-research/2026-11-27-intent-layer/replay/report.md`.

- The seed was 40 items drafted from the 11-26 spec, which Claude wrote. Frank ratified 50 of 55 entries unedited, mostly with "accept all".
- Frank kept all 27 migration rulings. Afterward he said most questions were "getting deep into the weeds of implementation, so I'll look at them and shrug with a 'it looks close enough'."
- The scorer's 3 disagreements were false alarms raised by a mechanism-level item, loom-REQ-21. The intent item above it, loom-REQ-18, agreed with all three rulings.
- None of the 40 items came from Frank's own words. Decision 15 of the 11-27 design meant each anchor to hold his words, with the EARS text derived from them.
- Phase 1 tripped its own anti-goal. The 11-27 design named "nearly every proposed item promoted unedited" as the signal of rubber-stamping.

The cause is decision 2's "ratified" clause: "If I either requested it, or ratified it, it goes into requirements." Approving a spec counted as ratifying every detail in it. The spec was Claude's write-up, so the seed carried Claude's altitude. The gate, the guard and the pre-commit worked as built, and none of them depends on altitude.

## Decided by Frank, 2026-12-02

1. Record the verdict as stop because of altitude, and reassess the capture system: "we need to reassess our implementaiton of the requirements capture system."
2. The migration's intent fits in a few items: recall, one healthy store, Liza stays out, nothing lost, no deletion without his say-so. "That feels right, and covers us for the switch over."
3. "mempalace should naturally be part of Loom's actions at every appropriate spot, both reading and writing." It starts now: "Let's start now with it." That ends the accepted gap of no memory surfacing until the revival.
4. No item count measures done. "If I ask you to make a calculator it's going to need a different item count than a new social media platform."
5. A discussion stage feeds the yes/no stage, and the altitude Frank talks at sets the altitude of the items. The brainstorm fills holes he hadn't thought of. "If In brainstorm my response is 'that's an implementation detail, I'm not worried about it' then we've gone too deep."
6. Intent stated outside a brainstorm is captured on the spot: "we're going to have to capture it on the spot, and it might trigger a fresh brainstorm round."
7. Ratification of a mid-task capture waits for the end of the task, unless the new intent changes the work in progress. Then it happens right away.
8. Approach 1 below. If Claude ignores a statement and marches on: "I just push harder or call a skill."
9. This work comes before the MemPalace project: "Let's get capture first." loom-REQ-46 becomes the first real capture, and the MemPalace project starts with it in hand.
10. Capture is piloted in loom only. It runs only where `.claude/requirements.yaml` exists, and never in Guest repos. "at this time I'm not working with any of the other adopted repos, so this is a safe bet either way."
11. Retiring loom's 40 seed items and its unused terms counts as one decision in a batch, with every `ID@rev` and term name listed. "Yes, your pick is sensible."

## Goals

- Every item hangs off words the owner typed.
- Items sit at the owner's altitude, set topic by topic.
- Claude finds the holes in discussion, not in the yes/no stage.
- Intent stated mid-task reaches the record.
- The yes/no stage asks only whether the owner's words were rendered right.

## Non-goals

- A command for writing candidates (`loom req`). Hand edits haven't drifted.
- A hook that spots intent statements in the owner's messages. That's approach 2, held back until misses show up.
- Re-checking items written before this change.
- Capture in any repo but loom, for now (decision 10).
- Phase 2 of the 11-27 design. It's dropped, not deferred.

## Anti-goals

The change fails, even if it runs, if any of these happen:

- The owner shrugs through a batch. That signal replaces the 11-27 design's "nearly every item promoted unedited".
- An item is more detailed than anything the owner said on its topic.
- A document Claude wrote becomes the source of items again.
- Capture interrupts a task that the new intent doesn't change.

## Approaches

Frank picked the first.

1. **Conventions plus one gate check.** The brainstorm ends with a Requirements delta. On-the-spot capture and the end-of-task yes/no become a Loom process rule. The gate gains the anchor check, and the budget becomes a warning. Capture depends on Claude noticing an intent statement, with Frank's pushback as the backstop. (The builder check later added a small SessionStart check that lists waiting candidates.)
2. **The same plus a capture hook.** A new spine check reads each owner message for intent phrasing ("never", "always", "make sure", "I want") and reminds Claude to capture. It fires on ordinary phrasing, and it's still a reminder Claude can ignore. The 11-26 spec measured a reminder like it firing 73 times while Claude acted twice. It comes back only if misses show up, first as logging only to measure them.
3. **A capture command.** Dropped. The 11-27 design said to build `loom-req` only if hand edits drift, and they haven't.

## The design

### Where items come from

An item hangs off words the owner typed, in one of two ways:

- **`owner`:** the owner stated the intent. The anchor quotes that statement.
- **`agreed`:** Claude worded an intent and the owner agreed to it in discussion. The anchor quotes the owner's reply.

Nothing else is a source. A spec, a plan or a design doc can explain an item but can't anchor one. That replaces decision 2's "ratified" clause: ratifying means agreeing in discussion, with the reply on record.

An item Claude raises itself, like a hole the owner hadn't considered, goes to the owner as a question in discussion first. The owner's answer is its anchor. The yes/no reply can never serve as the anchor too: an `agreed` anchor must come from an owner message typed before the item's exact text was last shown, and the reply must come after it. Otherwise a batch answered "accept all" would anchor every item in it, which is phase 1's failure at a smaller size.

### The discussion stage

The brainstorm is the discussion stage. `superpowers:brainstorming` already runs it, and Loom adds rules on top:

- Claude probes for holes at the owner's altitude: failures, edge cases, "what would make this a failure even if it works". The owner's answers become items.
- Altitude is set per topic, by how deep the owner went on it. An item is never more detailed than what the owner said on its topic. Claude may add an item the owner didn't state, but only at that depth, and the yes/no batch marks it as Claude's.
- When the owner says a question is implementation detail, that topic has gone too deep. Claude stops there and settles the rest itself, under loom's ask contract.
- Discussion is done when every reason the owner gave has an item, and the next question would be one the owner would call implementation detail.

### The Requirements delta

A brainstorm's design doc ends with a "Requirements delta" section. It lists each new or changed item in the review-item format of the 11-27 design, with the exact text as plain text. The owner reads it together with the design. The yes/no itself happens in chat, in the session that applies the changes, because a reply counts only in the session that showed the text. The anchors can still name the discussion's session. Changes to the record are applied with Edit after the owner's reply, through the gate.

The delta at the end of this doc is the first one.

### On-the-spot capture

When the owner states an intent during a task:

1. Claude writes it to the record right away as a `proposed` item and says so in one line. The owner's words go in the `owner` anchor. The `text` is Claude's EARS version, so the checker and the pre-commit pass it, and any new term goes in as `proposed` too. The yes/no at the end of the task asks whether that version says what the owner meant.
2. The words already govern the current session as an instruction. The record carries them into later sessions.
3. At the end of the task, Claude brings the yes/no. When the intent raises questions, that becomes a short brainstorm round first.
4. When the intent changes the work in progress, the yes/no and any round happen right away, since the task stops anyway.
5. A candidate the session ends on stays `proposed` and comes back in the next session, because a reply counts only in the session that showed the text. A new SessionStart spine check brings it back: when the record holds `proposed` items or terms, the session's opening context lists them as waiting for the owner's yes/no. That's information at the start of a session, not a reminder mid-task, and it costs one `yq` read per session start in a repo with a record.

### The anchor check

The apply gate gains one rule, applied after its existing ones:

- When an Edit or Write creates an item, or changes an item's `anchor` or `source`, the anchor's `quote` must appear in a message the owner typed, on the anchor's `date` in local time.
- The anchor's `where` names the session the words came from. The gate reads that session's transcript, from the same project folder as the current one. With no session named, it reads the current session. So a delta discussed today can be applied in a later session, after the check exists.
- It uses the same matching as the reply check: case and whitespace fold, word boundaries hold, and only typed or queued owner entries count.
- It applies to `proposed` items too, since on-the-spot capture writes them.
- On an `agreed` item's activation, the anchor's owner message must come before the latest showing of the item's exact text, as the reply must come after it. So the reply can't be its own anchor.
- Items already in the record aren't re-checked.
- The deny line names the item and says to quote the owner's words exactly, or to ask the owner to state the intent.

Terms get no anchor, as now.

### The budget

`budget` stays in the record, and it becomes a warning threshold. When active items exceed it, the checker prints a warning and still exits 0, and the pre-commit doesn't refuse. The warning asks whether every item still sits at the owner's altitude. Loom's own record keeps `budget: 40`.

### The process rule

A new piece in `plugin/rules/sections/` carries the capture rules into `.claude/rules/loom-process.md`: where items come from, the discussion stage's altitude rules, the Requirements delta, and on-the-spot capture with its end-of-task timing.

The piece reaches every repo that runs `loom adopt` or `loom guest`, so its text sets the scope itself (decision 10). The rules apply only in an Adopted repo that already has `.claude/requirements.yaml`. A Guest repo never captures, since Guest leaves no footprint in the repo. Rolling out to the other Adopted repos waits until the MemPalace project has used capture and loom-lh1m gives the five repos with hooks in `.beads/hooks` a Loom pre-commit.

### Loom's record

Loom's record is the first to move.

- All 40 seed items retire. The six items below supersede the ones they cover, and the rest retire as `removed`, with the why "seed pitched at implementation altitude, replaced by the 2026-12-02 discussion".
- The superseded items are loom-REQ-1 and loom-REQ-2 (by loom-REQ-42), loom-REQ-3 (by loom-REQ-41), loom-REQ-18 (by loom-REQ-43), loom-REQ-26 (by loom-REQ-44), loom-REQ-34 (by loom-REQ-46), and loom-REQ-35 and loom-REQ-38 (by loom-REQ-45).
- Terms no active item uses retire as `removed`. That's HUB, PROXY, OLD PALACE, DOLT STORE, LOADER, ROOM MAP, CUTOVER, CLEANUP, MIGRATION, SKILL and REVIVAL.
- The retirements go to Frank as one decision, with every `ID@rev` and term name listed so the gate sees each (decision 11). The six new items go in batches of at most 5.
- The record's other content stays: retired items remain readable.

## Requirements delta

Six new items and two new terms, plus one term update. Each item's exact text is in quotes.

Terms:

- New, MEMORY STORE: "Any store that holds or held loom's memory: the live palace, the old palace, the Dolt store and the archive."
- New, LOOM WORKFLOW: "Loom's skills, hooks, checks and processes, in any project that uses Loom."
- Updated, LIZA CONTENT: "Anything from the Liza project: its wings, its drawers and the knowledge-graph facts about it." It now covers Liza's KG facts, matching "all Liza, archive, don't use".

Items:

1. loom-REQ-41@1 (EARS, agreed): "The SESSION shall pull up relevant memory at least as well as sessions did before the move to Dolt."
   - Anchor: Frank's reply "That feels right, and covers us for the switch over." (2026-12-02, chat, session d8663304-50ad-4645-851a-5f6b79919365), to Claude's wording "Claude remembers what matters at least as well as before the Dolt move."
2. loom-REQ-42@1 (EARS, agreed): "The LIVE PALACE shall be one shared store, free of the corruption, hangs and bloat that drove Frank off the original MemPalace."
   - Anchor: the same reply.
3. loom-REQ-43@1 (EARS, agreed): "The LIVE PALACE shall not hold LIZA CONTENT."
   - Anchor: the same reply.
4. loom-REQ-44@1 (EARS, agreed): "The ARCHIVE shall keep recoverable everything left out of the LIVE PALACE."
   - Anchor: the same reply.
5. loom-REQ-45@1 (EARS, agreed): "The SESSION shall not delete a MEMORY STORE or its data without Frank's say-so."
   - Anchor: the same reply.
6. loom-REQ-46@1 (EARS, owner): "The LOOM WORKFLOW shall naturally read from and write to the LIVE PALACE at every appropriate step."
   - Anchor: "mempalace should naturally be part of Loom's actions at every appropriate spot, both reading and writing." (Frank, 2026-12-02, chat, the same session)
   - Flag: "appropriate" is a weak word to the checker. It's Frank's word, and which steps are appropriate is mechanism for the MemPalace project to settle.

All six parse as strict EARS. They're applied after the anchor check lands, so the first delta goes through it.

## What this supersedes in the 11-27 design

- Decision 2's "ratified" clause, as narrowed above.
- Calls 3 and 4 (seed items `agreed` from the spec, seeded from `74a5e97`). No seed comes from a document.
- Call 7 (`budget: 40` as a cap). It's a warning now.
- Call 11's expectation that a seed from an approved spec "should mostly pass unedited". That expectation was the rubber stamp.
- The Phase 1 seed and replay steps, which are done.
- The whole "Phase 2, only if the replay passes" section. The replay stopped, so it doesn't run.

Everything else stands: the files, fields, lifecycle, types, glossary rules, review-item format, generated file, checker, apply gate, guard and pre-commit.

## Calls Claude made

Check these. None came from Frank.

1. Every item's anchor quotes the owner's typed words, and the gate checks it. That's what turns "items come from what you said" into code.
2. `agreed` now means the owner agreed to Claude's wording in discussion, anchored to the reply. Before, it meant source text the owner ratified.
3. The anchor check runs on create and on anchor or source change, never on old items.
4. Altitude stop signals ("that's implementation detail") stay in the brainstorm's design doc. They aren't stored in the record.
5. The budget turns into a warning but keeps its field and its value of 40.
6. All 40 seed items retire, including the ones at the owner's altitude. The six new items replace those with versions anchored to Frank's words.
7. The process rule ships as a new section piece, so every Adopted repo gets it on its next `loom adopt`.
8. A candidate captured mid-task is written as `proposed` right away, so it survives a crash before the end of the task.
9. LIZA CONTENT's definition widens to include Liza's KG facts, so loom-REQ-43 covers what rulings R19, R21 and R22 archived.
10. An anchor's `where` names its session, and the gate reads that transcript. Without it, the delta discussed in this session couldn't be applied once the check lands in a later one.
11. An item Claude raises goes to the owner as a question first, and the owner's answer anchors it. The gate refuses an `agreed` anchor typed after the item's text was last shown.
12. An on-the-spot candidate's `text` is Claude's EARS version, and the owner's words sit in the anchor. Raw words would fail the checker.
13. A SessionStart spine check lists waiting candidates. It's the one hook point taken from the dropped phase 2, because nothing else would bring a candidate back.
14. A delta's yes/no happens in the session that applies it.

## Left to the builder

- The rule piece's file name, its number prefix and its exact wording.
- The anchor check's place in `plugin/intent/gate.py`, and its deny line wording.
- How the checker prints the budget warning, and whether `loom status` shows it.
- How the anchor's `where` names a session (the session id is the transcript's file name).
- The SessionStart check's file name, its wording, and how it caps a long list of candidates.
- The order of the two record changes (retire, then add, or one Edit).

## Limits

- Capture depends on Claude noticing an intent statement. Frank's backstop is pushing back or calling a skill.
- Pasted text inside an owner message counts as typed, so a pasted document could still anchor items. A planning probe checks whether the transcript marks pasted spans the gate could skip.
- Meaning still isn't checked. A reply can be recorded on an item it didn't answer.
- A reply still counts only in the session that showed the text. An anchor can name an earlier session of the same project, but the check runs only when the item is created or its anchor changes, so a transcript Claude Code later cleans up doesn't matter.

## Planning probes

- Whether the transcript marks pasted text inside an owner message, and how.

## Sources

- `docs/superpowers/specs/2026-11-27-intent-layer-design.md`, the design this revises.
- `~/loom-research/2026-11-27-intent-layer/replay/report.md`, the replay and its altitude finding.
- `~/loom-research/2026-11-27-intent-layer/01-brainstorm-state.md`, items 1 to 26.
- The 2026-12-02 discussion in this session, quoted above.
