# Loom intent record

Revised by docs/superpowers/specs/2026-12-02-intent-capture-design.md, which lists the sections it supersedes.

## Bottom line

Loom gets a per-project record of what the owner asked for or ratified. It lives in git as `.claude/requirements.yaml`. A generated `.claude/rules/requirements.md` holds only the active, binding items, and Claude Code loads it in every session with no tool call.

Phase 1 builds four pieces on the Loom plugin's hook spine: a generator, a checker, an apply gate and a regeneration step in the Adopted pre-commit. The apply gate is the spine's first real check. It refuses any edit that makes or changes a binding item unless the session transcript shows the owner's reply to that exact text. Phase 1 then seeds loom's record by hand from the 11-26 MemPalace design doc and replays the migration's 27 rulings against it. Phase 2 gets built only if the replay shows the record would have caught rulings Frank would reverse.

## Intent

Loom records plans in beads and lessons in MemPalace. It doesn't record intent. During the 11-26 migration the controller made 27 rulings on Frank's behalf and listed them only at the end. Nothing held his intent in a form a session had to read.

The record holds what the owner requested or ratified. Each item keeps the owner's own words beside an exact, strictly formed text. The active part sits in front of every session. Frank's framing: "It's key that we capture my intention, not abdicate it."

## Goals

- Owner's intent kept in their own words.
- Exact ratified text beside those words.
- No binding change without the owner's reply on it.
- Only active, binding items reach context.
- Retired and rejected items stay readable and checked.
- Requirements never cross projects.
- Proof the record helps before more tooling gets built.

## Non-goals

- Searching requirements across projects.
- Requirements in MemPalace, beads or bd memories.
- The UI type's format (a later discussion).
- An LLM inside the gate.
- Hooks outside the spine.
- A record in a Guest repo (phase 2).

## Anti-goals

The build fails, even if it runs, if any of these happen:

- Rubber-stamping. The signal is nearly every proposed item promoted unedited.
- The record says what Claude understood, not what the owner said.
- Retired text reaches context.
- Review items get too pithy (bare references) or too long (reasoning to scroll back through).
- One project's requirements show up in another project's session.

## Constraints

- One record per project, in git, in YAML.
- Hooks run only as spine checks: one file each in `plugin/checks/`, with the header and exit protocol in `docs/reference/loom-plugin.md`. Nothing goes into `settings.json`.
- No package installs. Loom's constitution forbids them. PyYAML isn't on the system `python3`. `yq` v4 (mikefarah) is installed on this machine, and any repo with a record needs it.
- Gate, don't advise. Every correctness check runs in `script/test`, and the Adopted pre-commit runs the checker on the staged record.
- Frank's prose rules for any text a person reads.
- Replay material stays local. Several rulings quote Liza matching rules.
- Review items follow the settled format (below).

## Approaches

Two were weighed. Frank picked the first (decision 14).

1. **Seed, replay, then build.** Seed loom's record by hand, build only what the seed needs, and replay the migration rulings. Build the rest only if the replay passes.
2. **Build v1 whole, then use it.** The same files plus a `loom-req` command, the conflict check, a delta section in the brainstorming design doc and a ruling-capture hook. Then measure over the next 4 to 6 plans. Six pieces before any measurement.

Two more were dropped before the vote:

- **A single markdown file as the record.** It puts each item's history in git log, away from the item. That cuts against decisions 4 and 10.
- **MemPalace as the store.** Its knowledge graph has no project column, and its default search crosses projects. That cuts against decision 11.

Decision 21 later added the apply gate and the pre-commit regeneration to approach 1. Without the gate, nothing mechanical stops Claude from ratifying the seed on Frank's behalf.

## Decided by Frank

Items 1 to 20 date from 2026-11-27.


1. Loom's missing element is a record of the developer's intent.
2. "If I either requested it, or ratified it, it goes into requirements."
3. Every requirement has an ID, a date, a status, and a reason on every change.
4. An update keeps the ID and bumps a revision. Citations pin it, as in `loom-REQ-1@2`. A supersede retires the ID and links its replacement.
5. Only active requirements sit in context. Retired ones stay readable on demand.
6. The conflict check scans retired items too. A match counts as a conflict, and its resolution is noted on the retired item.
7. One-way flow: a proposal, the owner's review, then apply.
8. A UX sketch attaches to an individual requirement.
9. Per-project git file, in YAML so it can be filtered.
10. Requirements never leak across projects. Lessons may.
11. Proposals come in batches of at most 5, each item self-contained, in the settled format.
12. Provenance values are `owner`, `agreed` and `proposed`. Only `owner` and `agreed` bind. `owner` replaced `frank` because loom is open source.
13. Every item carries a `verify:` line.
14. Every item names at least one glossary term, and the glossary defines each term.
15. Every binding item carries an anchor, the owner's own words. A review item shows, word for word, the text that will be written.
16. Each item has a type (`ears`, `bdd` or `ui`) with its own checker. EARS comes first. A `bdd` or `ui` item must clarify an EARS parent, and that link replaces any "why not EARS". A combined review item shows parent and child together.
17. The `ui` type waits for its own format discussion. It's low priority for now.
18. A rejected proposal stays in the record as retired, reason `rejected`.
19. A requirement review item keeps the full format, with the exact text inside Proposal.
20. An `agreed` item's anchor holds the source text the owner ratified (quoted, with where it came from) and the owner's reply to the item, word for word, with its date. Flags compare the EARS text against the source text. An `owner` item's anchor is the owner's own words. Decision 23 moves the reply into the history entry.
21. Spine first. The hook spine was built as its own project (epic loom-5nd9, merged 2026-11-29). Phase 1 registers the apply gate as the spine's first check, and regeneration joins the Adopted pre-commit with the suite as backstop. The hook-free constraint is gone.
22. Loom protects the files its gates trust with a guard check, `loom-state-guard` (2026-11-29, loom-ypqm). Frank: "Agreed." The OS sandbox was the alternative, for an agent that sets out to deceive.
23. Every history entry that activates, updates, retires or reinstates an item or term carries the owner's reply, word for word, with its date. The `agreed` anchor keeps the source text and drops its own `reply` (2026-11-29). Frank: "agreed, the record's worthwhile."

## The design

### Files

- `.claude/requirements.yaml` is the record. It holds the glossary and every item in every status, with anchors and history. Claude Code loads only `.md` files under `.claude/rules/`, so this file never loads by itself.
- `.claude/rules/requirements.md` is generated from it and never hand-edited. It holds the active glossary and the active items whose source is `owner` or `agreed`. It also carries two standing lines. Plan tasks cite requirements as `ID@rev` and carry the text inline. Retired and rejected items are in `.claude/requirements.yaml`, to read when asked why something changed. The Adopted pre-commit regenerates it, so a stale copy never depends on an agent remembering.
- The generator, the checker and the EARS parser live in `plugin/intent/`, and the gate in `plugin/checks/`. Every Adopted repo's pre-commit and every session's gate run them, so they ship in the plugin. loom's suite tests them.

IDs take the form `<project>-REQ-<n>` and are never reused. The project prefix keeps two projects' `REQ-1` apart if text ever travels between them.

### Fields

```yaml
project: loom
budget: 40                      # most active requirement items allowed
glossary:
  - term: MEMORY HUB
    status: active              # proposed | active | retired
    definition: "The mempalace-hub service that serves loom's palace on 127.0.0.1:8765."
    history:
      - {date: 2026-11-28, change: propose, reason: "seed"}
      - {date: 2026-11-28, change: activate, reason: "seed ratification",
         reply: {text: "Accept both.", date: 2026-11-28}}
requirements:
  - id: loom-REQ-1
    type: ears                  # ears | bdd | ui
    status: active              # proposed | active | retired
    source: agreed              # owner | agreed, set when the item binds
    rev: 1
    text: "When a SKILL searches memory, the SKILL shall request twice the drawers it needs."
    anchor:                     # agreed: the source text the owner ratified
      quote: "Callers ask for about twice the drawers they want."
      date: 2026-11-26
      where: "docs/superpowers/specs/2026-11-26-mempalace-upstream-design.md@74a5e97, decision 5"
    verify: lib/tests/search-limit.test.sh
    why: drawer_loom_decisions_<id>        # optional
    history:
      - {rev: 1, date: 2026-11-28, change: propose, reason: "seed from the 11-26 design doc"}
      - {rev: 1, date: 2026-11-28, change: activate, reason: "seed ratification",
         reply: {text: "Accept.", date: 2026-11-28}}

  - id: loom-REQ-2              # a child
    type: bdd
    status: active
    source: agreed
    rev: 1
    clarifies: [loom-REQ-1@1]
    text: |
      Given a SKILL that needs 5 drawers
      When the SKILL searches memory
      Then the SKILL requests 10 drawers
    anchor: {...}
    verify: none
    history: [...]

  - id: loom-REQ-7              # superseded
    status: retired
    retired: {date: 2026-12-10, reason: superseded, by: [loom-REQ-31], why: "..."}
    history:
      - {date: 2026-12-10, change: retire, reason: superseded, reply: {...}}
      - {date: 2027-02-04, change: revisit, request: "...", outcome: kept-retired, reason: "..."}

  - id: loom-REQ-9              # a rejected proposal
    status: retired
    retired: {date: 2026-11-28, reason: rejected, why: "<the owner's reply, quoted>"}
```

The examples are illustrations, not seed items.

A history entry's `change` is one of `propose`, `activate`, `update`, `retire`, `reinstate` and `revisit`.

### Lifecycle

- **Proposed.** The item has no source yet. It becomes active only through the owner's answer on that item. A reply binds only the items it answers, and anything unanswered stays proposed.
- **Source.** `owner` when the anchor is the owner's own words, with `quote`, `date` and `where`. `agreed` when the owner ratified text someone else drafted. Its anchor quotes that source text with `date` and `where`.
- **Reply.** Every change that activates, updates, retires or reinstates an item or a glossary term adds a history entry carrying the owner's reply to it, word for word, with its date. The apply gate checks that reply against the transcript.
- **Update.** Same ID, `rev` goes up by one, and a history entry carries the reason and the reply. The old text stays in history. A change to any binding field of an active item bumps `rev`. The binding fields are `text`, `type`, `clarifies`, `source` and `anchor`. `verify` and `why` aren't binding, so editing them needs no reply and no new rev.
- **Supersede.** The old item retires with reason `superseded` and a `by` list. The new item gets a fresh ID.
- **Remove.** The item retires with reason `removed`.
- **Reject.** A proposal retires with reason `rejected`, and its `why` quotes the owner's reply. Nothing bound, so the gate doesn't check it.
- **Revisit.** When a conflict hits a retired item and the owner resolves it, a history entry records the outcome, `kept-retired` or `reinstated`. A reinstated item keeps its ID and bumps `rev`.

### Types and children

- `ears` is the default. The others exist only to clarify an EARS item.
- A `bdd` or `ui` item lists its parents in `clarifies`, each pinned to a revision. A scenario where two rules meet can name two parents.
- A parent must be `ears`, and active or proposed in the same change.
- When a parent's `rev` goes up, every child citing the old revision fails the checker until it's re-ratified. When a parent retires, its children retire or move to the replacement in the same change.
- A child adds nothing beyond its parents. Code can't check that, so review flags carry it in phase 1, and the conflict check joins in phase 2. When a child needs a new fact, the parent gets updated first.
- A parent's `verify:` can point at its child, since a Gherkin scenario is runnable.
- A type is allowed only once its checker exists. Phase 1 builds only the EARS checker, so a `bdd` or `ui` item fails until then.

### Glossary

- Terms are written in caps in requirement text, like the LOGIN PAGE.
- Every requirement names at least one active term.
- Every caps term in a requirement must be defined.
- The subject of an EARS sentence must be a glossary term.
- Terms carry a status and history and go through the same review and the same gate.
- Retiring a term that an active item still uses fails the checker.

### Review items

Proposals arrive in batches of at most 5. Each item reads cold, with no bare references. Any requirement or bead it mentions gets summarized in its References block.

A general decision item:

```
N. <title>
   - Problem: ...
   - Proposal: ...
   - Effect: ...
   - My pick: ... (with the reason, and the alternative and when it wins)
   - Your call: accept, change, or reject.
   - References:
     - <each ID or bead mentioned, summarized>
```

A requirement item adds the owner's words before Proposal and flags after it. Proposal carries the exact text that will be written:

```
4. Lockout after failed logins (update)
   - Problem: Typos lock real users out. You asked to raise the limit from 3 to 5.
   - Your words (2026-11-27, chat): "There will be 5 login attempts allowed."
   - Proposal, written word for word:
     - app-REQ-1@2 (EARS): "When a USER fails login 5 times in a row,
       the AUTH SERVICE shall lock the ACCOUNT."
     - app-REQ-2@1 (BDD, clarifies app-REQ-1@2):
         Given a USER with 4 failed logins in a row
         When the USER fails login again
         Then the AUTH SERVICE locks the ACCOUNT
     - verify: app-REQ-1 by app-REQ-2's scenario, run in lib/tests/lockout.test.sh
   - Flags: app-REQ-1 invented "in a row". app-REQ-2 adds nothing beyond app-REQ-1.
   - Effect: A 4th typo no longer locks anyone out. Beads citing app-REQ-1@1 get flagged as stale.
   - My pick: Accept. The flagged words are the only part that's mine, so check those.
   - Your call: accept, change, or reject.
   - References:
     - app-REQ-1@1 (active): "When a USER fails login 3 times in a row, the AUTH SERVICE
       shall lock the ACCOUNT."
```

For an `agreed` item, "Your words" becomes "Source text", quoted with where it came from. Flags name every fact the text adds to or drops from the owner's words (or the source text), and anything a child adds beyond its parents. The commit writes exactly the Proposal text and nothing else, with the owner's reply in the history entry. "Change" brings the item back, whole, with new exact text.

The exact text sits in the chat message as plain text, with no markup inside it, so the gate can find it in the transcript. Item IDs appear in full with the rev they'll have after the change, as `app-REQ-1@2`, for the same reason.

### The generated file

It holds only active `owner` and `agreed` items and active glossary terms. It leaves out anchors and history to stay small. Children sit with their parents. Layout is the builder's call.

### The checker

A suite test, `lib/tests/requirements-record.test.sh`, runs it in `script/test` against loom's record and against fixtures. The Adopted pre-commit runs it on the staged record. It fails when any of these is true:

- The generated file differs from a fresh generation.
- A field is missing, or a status, source, change or reason value is out of range.
- An ID repeats, or a `by`, `clarifies` or revision citation points nowhere.
- A child cites a parent revision that isn't current, or a parent that isn't `ears`.
- An `ears` item, proposed or active, fails the EARS parser.
- A requirement has no glossary term, a caps term has no definition, or an EARS subject isn't a term.
- An item has a type with no checker yet.
- A binding item's anchor lacks `quote`, `date` or `where`, or any item has no `verify:`.
- A history entry that activates, updates, retires or reinstates lacks `reply`.
- Active requirement items exceed `budget`.

The EARS parser adapts research B's `ears_check.py` (stdlib only, deterministic, about 340 lines). The glossary comes from the YAML instead of its hard-coded list. Its weak-word smells never fail the test. They show up as review flags, because in B's corpus they predicted most of the invented facts.

The checker gets its own fixture tests, one per failure above.

### The apply gate

The gate is one spine check, `plugin/checks/10-intent-apply-gate.py`. It sees every Edit, Write and MultiEdit of the record, and every Bash command that names it.

```
# check: intent-apply-gate
# event: PreToolUse
# tools: Edit|Write|MultiEdit|Bash
# match: path .claude/requirements.yaml
# fail: closed
# reason: No requirement goes active without the owner's reply on that item.
# added: 2026-11-29, intent layer phase 1
```

It runs these steps in order, and the first failure denies.

1. **Workers are refused.** A worker reports the change to the main session, which shows the owner and applies it.
2. **Bash naming the record is refused** unless it only reads it (`yq` without an in-place flag, `grep`, `cat`) or is `git add`, `diff`, `show`, `status`, `log`, `blame` or `commit`. Either way it must have no output redirection. Git commands that rewrite the file (`checkout`, `restore`, `stash`, `apply`) are refused. The deny says to use Edit or Write.
3. **Edit, Write and MultiEdit get compared.** The gate builds the file as it would be after the call and compares it with the file now, both parsed through `yq`. An edit that leaves the record unparseable is refused. When the current file doesn't parse, the gate compares against the committed version. A missing file counts as an empty record, so writing the seed's proposed items passes.
4. **It lists the binding changes.** That means:
   - an item or term that becomes active
   - an active item whose binding fields change (`text`, `type`, `clarifies`, `source`, `anchor`)
   - an active term whose `definition` changes
   - an active one that retires
   - a retired one reinstated

   A binding change to an active item without a `rev` bump is refused, since only the gate sees the before and after. Removing an item or term from the file is refused outright, since IDs live forever.
5. **It checks each change's reply.**
   - The change's entry is the item's last history entry in the after-state. It must be new, its `change` must match the kind of change, and its `rev` must equal the item's new rev. A missing or mismatched entry denies.
   - The gate then looks through the main session's transcript. It needs an assistant message that shows the change, followed by a message the owner typed that contains `reply.text`, on `reply.date` in the machine's local time.
   - "Shows the change" means the new text (or a term's new definition) appears in the message. For a change that keeps the text (a retirement, a reinstatement, new `clarifies`), the item's full ID at its after-change rev appears instead, as `loom-REQ-2@3`. A retirement keeps its rev. A term with no new definition shows its name.
   - The latest such showing counts, so a reply from before the text last changed doesn't.
   - One owner message can serve as the reply for several items, as when the owner answers a batch with "Accept all".
6. **The deny names the next step.** Example: "loom-REQ-4 rev 2 has no owner reply after its exact text was shown. Show the owner the text, then record their reply word for word."

The owner check reuses the spine's `plugin/spine/owner.py`. An entry counts only when its origin kind is `human` and the owner typed or queued it. Matching uses word boundaries, with whitespace and case folded. Assistant text is matched the same way, from the main transcript's text blocks, skipping sidechain entries.

An owner who wants one change through anyway types `loom allow intent-apply-gate`, as for any spine check. The history entry still needs its `reply`, since the checker requires it.

Limits:

- **Meaning isn't checked.** A generic reply like "Accept." can be recorded on an item it didn't answer, as long as it came after that item was shown. The gate checks order and words. Review and the diff carry meaning.
- **Only this session counts.** A batch answered in a session that ended gets shown again.
- **Indirect writes slip past.** A Bash command that writes the record without naming it (a script, say) isn't seen. In phase 1 every ratification happens in an attended session. A pre-commit approval check waits for phase 2.
- **Its inputs can be forged.** The gate trusts the transcript, which an agent can write. See the next section.

### Protecting the gate's inputs (loom-ypqm, decision 22)

The spine trusts three things an agent can write:

- the session transcript, where an appended line could fake an owner reply or a `loom allow`
- `~/.loom/state/<repo-key>/exceptions.jsonl`, where deleting "used" lines would reuse a phrase
- `.claude/workflow.json`, where flipping the state turns every check off mid-session

Loom adds a second spine check, `loom-state-guard`, registered before the gate. It's fail closed and runs on Edit, Write, MultiEdit and Bash.

- Edit, Write and MultiEdit on those files are refused.
- Bash commands that name them with a plain write shape are refused. That covers an output redirect, `rm`, `mv`, `cp`, `tee`, `sed -i` and `truncate`.
- A Bash call of `loom off` is refused. Switching state is the owner's move.
- Other Bash commands that name them pass and get logged, so `loom-hook-report` shows them.

That stops the dodges the 11-27 transcript mining found, which were switching tools and changing a path. A deliberate, disguised write still gets through. Only an OS sandbox would stop that.

### Regeneration in the pre-commit

The Adopted pre-commit (`loom git-hook pre-commit`, in `plugin/lib/githooks.sh`) gains one step after any chained hook.

1. If the staged diff touches neither `.claude/requirements.yaml` nor `.claude/rules/requirements.md`, it does nothing. Unrelated commits never pay for it.
2. It generates from the staged record (`git show :.claude/requirements.yaml`) and compares the content, not the mtime, with the staged `.claude/rules/requirements.md`. If they differ, it writes the fresh file and stages it.
3. It runs the checker on the staged record. A failure refuses the commit with the checker's first message.

It fails closed. When `yq` or the generator is missing, it refuses the commit and names the fix, since letting it through would leave the rules file stale. It finds `plugin/intent/` beside `plugin/lib/`, the way `githooks.sh` already finds the spine.

The suite stays the backstop in loom. Guest repos exclude the record, so they get no pre-commit step. The five Adopted repos whose hooks folder is bd's `.beads/hooks` have no Loom pre-commit yet (loom-lh1m). Neither matters in phase 1, which runs in loom only.

## Phase 1, step by step

1. **Archive the rulings.** Done 2026-11-29. The whole migration ledger, with its 27 rulings (R1 to R22 plus the 5 final-review rulings at lines 116 to 122), is at `~/loom-research/2026-11-27-intent-layer/replay/progress-2026-11-26-migration.md`. It stays local.
2. **Build,** test first, under loom's normal bead flow, in this order:
   1. loom-g7p6, the dispatcher hardening. The gate is the first fail-closed check, and today a matcher error skips closed checks too.
   2. `loom-state-guard`, per decision 22.
   3. The checker, the EARS parser and the generator.
   4. The apply gate.
   5. Pre-commit regeneration.
3. **Draft the seed.** A fresh subagent that hasn't seen the rulings drafts it from `git show 74a5e97:docs/superpowers/specs/2026-11-26-mempalace-upstream-design.md` only. That commit predates the plan (14:36) and the first task commit (14:54). Three later commits (16:41 to 17:02) folded rulings R19, R21 and R22 into the spec, so the current spec would leak answers. The seed holds at most 40 requirement items, plus the glossary they need, all `proposed`.
4. **Ratify the seed** in batches of at most 5 requirement items. Central records each reply in the item's history, and the gate checks it. Accepted items go active. Rejected ones retire as `rejected`. Changed ones come back whole in the next batch. The report counts the gate's denies during ratification, from `hooks.jsonl`.
5. **Replay.**
   - Frank marks each of the 27 rulings keep or reverse, before seeing any score.
   - A fresh subagent sees only the ratified record and the rulings. It scores each ruling as one of three:
     - agrees: an active item settles the question the way the ruling did
     - disagrees: an active item settles it the other way
     - silent: no item covers it
   - A catch is a reversed ruling scored disagrees.
6. **Stop or go.**
   - Stop if Frank reverses none of the 27.
   - Stop if catches number fewer than half of the reversed rulings.
   - Otherwise go to phase 2.
   - The report also lists reversed rulings scored agrees (the spec itself carried the error) and kept rulings scored disagrees (false alarms). Neither one gates.

The record stays either way. Items about one-shot migration steps retire with reason `removed` once the replay is done. The gate and the guard stay too, since the spine needs the guard whatever the replay says.

One limit on what the replay shows. It shows whether the record covers the drift, not whether a session would have obeyed it, since the controller already had the spec. Phase 2's measure tests obedience.

## Phase 2, only if the replay passes

Sketched here and decided then, in this order (decision 14):

1. **Proposal and apply.** The proposal is a git diff shown as review-item batches, and the commit is the apply. A running brainstorm puts it in a "Requirements delta" section of its design doc. A `loom-req` command gets built only if hand edits start to drift.
2. **Conflict check.** A dispatched judge reads the whole active, retired and rejected set against a proposal, including each child against its parents. A conflict with no concrete scenario gets downgraded. The judge reports coverage, such as "checked 23 active, 9 retired". It advises, and the owner decides.
3. **Ruling capture.** SDD rulings get saved before the ledger is deleted and enter the record as `proposed` items.
4. **Inherited loom-wide set.** `.claude/rules/requirements-inherited.md` travels as an owned template, like `loom-conventions.md`. A project narrows or waives an item only through a ratified change.

The hook points mapped on 2026-11-27 arrive as spine checks, each with the piece it guards:

- **Session start:** a status line, like "23 active, 3 proposed waiting on you, generated file current". It's a nudge, and requirement text never goes through it.
- **Proposal file written:** at most 5 items, every field present, every ID summarized in References, and the conflict check's coverage line. It gates that the check ran, never its verdict.
- **Record edited:** regeneration right after the edit, which also covers Guest repos.
- **Plan file written:** every cited ID exists, is active and cites the current rev, and its inline text matches the record.
- **SDD workspace deleted:** refused until its Ruling lines are saved as proposed items. This is how ruling capture works without changing superpowers.
- **Testing:** no hook. The suite checks that every active item's verify target exists.
- **`bd close`:** refused when the bead cites a `REQ-n@rev` that has moved on or retired.
- **Pre-commit:** every binding change in the staged record has an approval the gate recorded, once proposals arrive outside attended sessions.

The measure runs over the next 4 to 6 SDD plans with the record loaded. Keep the record if reversed rulings per plan fall to half the replay's rate or less. Kill it if any of these happen:

- active items hit the budget with no retirements
- fewer than half the plans cite IDs
- nearly every proposed item gets promoted unedited

Also later: the BDD checker when the first `bdd` item is proposed, the `ui` format discussion, and `Implements: ID@rev` on beads with a stale-citation check.

## Calls Claude made

Check these. None came from Frank.

1. An EARS subject must be a glossary term. That's stricter than "at least one term".
2. Glossary terms are written in caps so the checker can find them.
3. Seed items are `agreed`, because the spec's text is Claude's write-up of Frank's decisions.
4. The seed comes from the spec at `74a5e97`, before any ruling.
5. Frank marks reversals before he sees the scores.
6. One-shot migration items retire after the replay.
7. `budget: 40` lives in the YAML, so raising it shows in the diff. The gate doesn't check it.
8. Weak-word smells are review flags and never fail the checker.
9. Replay material stays out of git.
10. A reinstated item keeps its ID and bumps `rev`.
11. Seed ratification records a tally (accepted unedited, changed, rejected) as phase 2's baseline. It doesn't gate phase 1, since a seed from a spec Frank already approved should mostly pass unedited.
12. The gate checks that the exact text was shown before the reply. That turns decision 15 into code.
13. Retiring an active item needs a reply. Rejecting a proposal doesn't, since nothing bound.
14. Items and terms never leave the file. The gate refuses a removal.
15. Only the current session's transcript counts.
16. Bash may read the record or commit it with git, nothing else (call 29 lists the git commands).
17. An edit that leaves the record unparseable is refused.
18. The pre-commit regenerates and stages the rules file, then runs the checker on the staged record.
19. A pre-commit approval check waits for phase 2.
20. The generator, checker and parser ship in `plugin/intent/`, since every Adopted repo runs them.
21. A repo with a record needs `yq` v4. Without it the gate denies with an install hint, and `loom status` reports it.
22. loom-g7p6 lands before the gate.
23. A change to a binding field bumps `rev`, so a re-ratified child has a new rev to show. `verify` and `why` aren't binding.
24. Review items write IDs in full with the after-change rev (`loom-REQ-2@3`), since the gate looks for that string.
25. The gate finds a change's reply on the item's last history entry, and refuses a binding change without a rev bump.
26. Reply dates compare in the machine's local time.
27. One owner message can answer several items.
28. The pre-commit runs only when the staged diff touches the record or its rules file, and fails closed when `yq` or the generator is missing.
29. Bash may run only `git add`, `diff`, `show`, `status`, `log`, `blame` and `commit` on the record.

## Left to the builder

- The generated file's layout.
- How to read YAML. Piping `yq -o=json` into `python3 -I` is one route that needs no install.
- Module names under `plugin/intent/` and the gate's number prefix.
- How the parser takes its glossary from the YAML.
- Fixture design for the checker and gate tests.
- How literal caps text (env var names, acronyms) is told apart from glossary terms.
- The exact read-only Bash forms the gate allows.
- How the gate applies an Edit or MultiEdit to build the after-state. When `old_string` isn't found, allow, since the tool fails anyway.

## Planning probes

- Whether a `!` command the owner types reaches PreToolUse. If it does, the guard's `loom off` refusal would block the owner too, and the owner would run state commands in a terminal.

## Sources

- Brainstorm state: `~/loom-research/2026-11-27-intent-layer/01-brainstorm-state.md`
- Research synthesis: `~/loom-research/2026-11-27-intent-layer/S-synthesis.md`, built from reports A to E beside it
- EARS parser and corpus: `~/loom-research/2026-11-27-intent-layer/B-ears-check/`
- Migration rulings: `~/loom-research/2026-11-27-intent-layer/replay/progress-2026-11-26-migration.md`, lines 29 onward
- Spine design: `docs/superpowers/specs/2026-11-27-loom-plugin-spine-design.md`
- Spine reference (check format, exceptions, log): `docs/reference/loom-plugin.md`
- Owner verification: `plugin/spine/owner.py`
- Hook point map: `~/.claude/projects/-home-fkberthold-repos-loom/d8663304-50ad-4645-851a-5f6b79919365.jsonl`, 2026-11-27 20:38 UTC
