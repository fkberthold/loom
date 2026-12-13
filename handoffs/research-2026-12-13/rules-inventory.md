# Loom process rules: an internal inventory (2026-12-13)

## Bottom line

Loom states about 456 process rules across its prose. About 69% of them have no mechanical enforcement, and 136 are stated three or more times. The enforcement side is 22 spine checks (18 on main, 3 more on `frank/loom-mqfw`), 4 git-level guards and a test preflight. The rules aren't hard to manage because they chain. They're hard to manage because the prose, the checks and the install layout have drifted apart, and nothing links one copy of a rule to another. I found 16 verified drift cases. Some are dangerous: `/loom-upstream-gc` can `rm -rf` a clone holding unpushed commits. Some are silent: every recipe's `workflow-state` call points at a path that no longer exists. One stateful chain exists in practice, the requirements-record guard on `frank/loom-mqfw`. It's a hand-built production system with its own working memory, and it shows where a rules engine would earn its keep. For the rest, a single declarative rule record would remove most of the pain. It would generate the check headers, the reference docs, the deny text, the recipe boilerplate and the REQ links. Most "state" would be derived from bd, git and the transcript instead of stored.

Counts, with sources:
- Prose rule rows: 156 (lifecycle skills) + 153 (audit, upstream, adopt) + 147 (session, explore, design, conventions, rules sections, agents) = 456. [scratch extraction files, appended below as Appendices A to C, `grep -c '^| [A-Z]*-'`] The sets overlap. For example, the conventions-skill rows restate the dispatch rows. So I'd put the unique count at roughly 350 to 400. [INFERRED]
- Prose-only rows, where the text names no check, script or test: 124 + 105 + 86 = 315 of 456, which is 69%. [awk over the enforced-by column of each appendix]
- Rows stated 3 or more times inside one set: 46 + 43 + 47 = 136. [same files, rows marked 3+]
- Enforcement mechanisms: 18 checks on main [ls plugin/checks], 3 more on mqfw [git diff --stat main...frank/loom-mqfw], 3 Guest git guards plus the Adopted pre-commit [plugin/lib/githooks.sh:164-205], 2 git hooks plus the merge driver [ls -la .git/hooks, scripts/bd-merge-driver.sh], and the `script/test` tool preflight [script/test:21-33].
- Requirements: 21 active, 3 proposed. Every active item says `verify: none`. [.claude/requirements.yaml:650-913]
- Tests: 67 of 132 bash test files read a markdown prose file. [grep -l 'SKILL.md\|commands/.*\.md\|rules/.*\.md' lib/tests/*.test.sh → 67, ls → 132] Many of them pin wording, not behavior ("Locking-spec test", e.g. lib/tests/dispatch-background-default.test.sh:2).
- Lines: 13,865 lines of rule prose [cat of CLAUDE.md, .claude/rules, templates/rules, conventions skill, rules sections, skills, commands | wc -l] against 8,473 lines of enforcement Python [cat plugin/{checks,guards,intent,memory,spine}/*.py | wc -l].

Processed: all sources named in the brief except docs/. I counted docs/ mentions but didn't extract rules from its 127 pages. The three appendix sets were extracted by dispatched readers, who report reading all 4256, 5658 and about 2600 lines in full. I spot-checked 10 of their citations against the files, and all 10 held. [sed -n on bead-lifecycle-shell:72-73,183-184; bugfix-a-bead:102-103; dispatch-middle:14-15; audit-project:272-274,351-352; conventions SKILL:192; loom-upstream-gc.md:113-130; upstream-a-bead:273-274; session-startup:34]

## 1. Cluster tables

Columns: **Stated at** lists every location. **Enf** names what enforces the rule, or "prose". **Kind** is block, nudge, inject, procedure or invariant. **Agree?** says whether prose and enforcement match. **Derivable?** says whether a stored fact could be derived instead.

### 1.1 Dispatcher and deny meta-rules

| id | Rule | Stated at | Enf | Trigger | Kind | Agree? | Derivable? |
|---|---|---|---|---|---|---|---|
| SP-1 | A check that crashes while declared `fail: closed` blocks the call. | plugin/spine/dispatch.py:56-58 (CRASH_LINE), every check header `fail:` | dispatch.py | any hook event | block | yes | n/a |
| SP-2 | Every deny says how to do the thing right and how to report a wrong block (REQ-64). | dispatch.py:28-54, record_guard.py (mqfw) BLOCK texts, .claude/requirements.yaml:904-913 | dispatch.py footer, lib/tests/deny-guidance.test.sh | any deny | inject | Code agrees. The record lags: REQ-64 is still `proposed` though it shipped. | n/a |
| SP-3 | The owner can grant one check past a deny with `loom allow`, and the agent retries once. | dispatch.py:45-50, plugin/spine/exceptions.py | dispatch.py:158 | deny | procedure | yes | Reads the transcript, so derived. |
| SP-4 | A worker reports a block to central and doesn't ask the owner. | dispatch.py:51-54 | dispatch.py | deny with agent_id | inject | yes | Derived from payload agent_id. |
| SP-5 | Loom's rules file names only commands and skills the plugin carries. | plugin/spine/rules.py:28-61 | lib/tests/spine-rules.test.sh | suite | invariant | It checks names only. It misses CV:476-483, which names `/explore`, `/design-a-cycle` and `/audit-project` that the plugin doesn't carry. [Appendix C §1] | n/a |

### 1.2 Loom state and the requirements record

| id | Rule | Stated at | Enf | Trigger | Kind | Agree? | Derivable? |
|---|---|---|---|---|---|---|---|
| ST-1 | An agent can't write transcripts, exception records, hook logs or `.claude/workflow.json`. | 05-loom-state-guard.py:6,110-122 | check 05 (615 lines, plus shellwords.py 510) | PreToolUse Edit/Write/Bash | block | yes | n/a |
| ST-2 | No requirement goes active without the owner's typed reply on that item. | 10-intent-apply-gate.py:7, plugin/rules/sections/15-intent-capture.md:14, docs/reference/intent-record.md | check 10 plus plugin/intent/gate.py (1141 lines) | PreToolUse | block | A false positive: the main `match:` regex `(?i)requirements\|\.claude\|[*?{\[$\`]` sends read-only commands to the gate. I was denied twice for an `awk` read and a `for` loop, with the text "Workers can't change the requirements record." Appendix C's reader hit the same thing. The worker branch replaces the gate's own reason (10-intent-apply-gate.py:134-138). | n/a |
| ST-3 | An anchor quotes words the owner typed, never a spec or plan. | 15-intent-capture.md:14, loom-process.md "Where items come from" | gate.py verify_anchors | Edit of record | block | yes | Derived from the transcript. |
| ST-4 | A brainstorm's Requirements delta gets the yes/no before writing-plans (REQ-60). | 15-intent-capture.md:26, REQ-60 | check 15 | Skill writing-plans | block | Partly. See D5: the conventions file says not to run writing-plans at all in a bead project. | n/a |
| ST-5 | An owner intent stated mid-task is written as `proposed` right away and gets the yes/no at task end. | 15-intent-capture.md:30-35 | prose, with check 20 resurfacing at SessionStart | owner speaks | procedure | yes | n/a |
| ST-6 | `.claude/rules/requirements.md` is regenerated from the record at commit. | plugin/intent/precommit.py:1-6 | Adopted pre-commit (githooks.sh:197-199) | git commit | invariant | yes | It's generated, which is the pattern to copy. |
| ST-7 (mqfw) | The record matches its approved baseline at every Pre/PostToolUse. On a mismatch, every tool but Read, Grep and Glob blocks until the owner types "accept record change" or "reject record change". | record_guard.py:1-33,53-73 (mqfw), 05-loom-state-restore*.py, 05-record-owner-reply.py | 3 new checks, record_guard 574 + snapshot 232 + after 56 lines | Pre, Post, PostFailure, UserPromptSubmit | block plus a chained procedure | **Drifted inside the branch.** See D13. | The baseline is stored in two witnesses. If approvals were commits, git could derive it. [INFERRED] |

### 1.3 Memory

| id | Rule | Stated at | Enf | Trigger | Kind | Agree? | Derivable? |
|---|---|---|---|---|---|---|---|
| ME-1 | A claim pulls in the bead's memory (REQ-47). | 16-memory.md:60, shell A1 (Appendix A LC-18, 7+ sites) | check 30 | `bd update --claim` | inject | The prose wants a search *before* claiming (LC-18). The check recalls *at* the claim. | n/a |
| ME-2 | A brainstorm pulls in its memory. | 16-memory.md:60 | check 31 | Skill brainstorming | inject | yes | n/a |
| ME-3 | A bead's close needs a memory save or the decline `Memory: nothing to save, <why>` (REQ-48). | 16-memory.md:43-50, 32-memory-close.py:30-34, commands/wrap-up.md:137 | check 32 | `bd close` | block | Wrap-up's skip path never names the decline form (Appendix C contradiction 8). | Yes, and it's done: the save window starts at the claim found in the transcript (plugin/memory/save.py:130-145). |
| ME-4 | A brainstorm saves what it settled when the design doc is approved. | 16-memory.md:63 | prose | design approval | procedure | No check exists. | n/a |
| ME-5 | Memory down blocks tasks, Loom runs recovery, then gives fix steps (REQ-56, REQ-57). | 16-memory.md:67 | checks 25, 30, 31, 32 via plugin/memory/gate.py:36 | any memory check | block | yes, though no REQ id is cited in code [grep loom-REQ plugin → only REQ-64] | n/a |
| ME-6 | No hub configured means memory is off and nothing blocks (REQ-59). | 16-memory.md:67 | same checks | same | invariant | yes | n/a |
| ME-7 | When the owner mentions something unknown, search MemPalace first (REQ-51). | 16-memory.md:61 | prose | owner prompt | procedure | No check exists. | n/a |
| ME-8 | Say in one line what you saved (REQ-53). | 16-memory.md:43 | prose | task end | procedure | No check exists. | n/a |
| ME-9 | Mark replaced memory: `kg_supersede` for facts, a `supersedes` triple for drawers (REQ-54). | 16-memory.md:54-55 | prose | replace | procedure | **Drift.** The KG extractor uses `superseded_by` with `kg_invalidate` (agents/kg-relationship-extractor.md:23). mine-history uses `kg_invalidate` plus `kg_add` (Appendix B contradiction 19). | n/a |
| ME-10 | Wing is the repo basename, lowercased, with `-` turned to `_`. | 16-memory.md:50 (pinned at 7 sites by lib/tests/wing-rule-pointers.test.sh:12-19) | test pins wording | any drawer write | invariant | **Drift.** See D8. CLAUDE.md:61 isn't in the pinned list. | Derived by lib/loom-wing-resolve.sh |

### 1.4 Isolation and dispatch

| id | Rule | Stated at | Enf | Trigger | Kind | Agree? | Derivable? |
|---|---|---|---|---|---|---|---|
| DI-1 | Central doesn't merge, push or write bd from inside a worktree. | 06-cwd-drift-guard.py:7, dispatched-agents.md (cwd section), CLAUDE.md | check 06 | Bash | block | yes | Derived from cwd. |
| DI-2 | A worker can't write outside its worktree. | 07-edit-write-pwd-guard.py:6, dispatched-agents.md Pwd section | check 07 | Edit/Write | block | yes | Derived. |
| DI-3 | Central doesn't hand-edit source or test files in main while a bead is in progress. | 08-main-checkout-edit-guard.py:6, shell:260-261 and 8+ sites (LC-28) | check 08 | Edit/Write | block | Partial. The check passes docs and markdown, but the prose bans all central Edit (shell:260-261). The prose also says "this convention carries the rule on its own" (shell:309-310) and never names the check. | Uses bd in_progress, which is derived. But loom-0rxa has been in progress since 2026-09-21 [bd list --status=in_progress → 1 bead], so the guard is armed by a forgotten claim. |
| DI-4 | Worker dispatch is the default. Inline only at ≤ ~15 lines, one non-test file, no new test. Record the choice. | CLAUDE.md:112, loom-conventions.md:25, conventions SKILL:76, shell:295, shell:457, dispatch-middle:113, dispatched-agents.md:917 | prose. The nudge `hooks/dispatch-nudge.sh` was retired in e337e68. | bead middle | procedure | Consistent wording, no enforcement | The `dispatch` field could be derived from Agent calls in the transcript. |
| DI-5 | Background dispatch is the default. | 7 files, 13 lines [grep run_in_background] | lib/tests/dispatch-background-default.test.sh pins prose only | Agent call | procedure | prose matches, behavior unchecked | n/a |
| DI-6 | Never run two full-suite loops in one repo. | CLAUDE.md:127, dispatched-agents.md:1072,1088, loom-conventions.md:30, shell:361,369, dispatch-middle:223,546 | prose | suite | invariant | consistent | n/a |
| DI-7 | Smoke battery steps 0 to 5 run first, each as its own call. | dispatched-agents.md:13-176, CLAUDE.md:170-235, conventions SKILL:111 | lib/tests/dispatched-agents-rule.test.sh pins prose | worker start | procedure | **Drift.** See D1. Also "every committing dispatch" (CV:111) differs from "every dispatched-worker session" (dispatched-agents.md:15-17). | n/a |
| DI-8 | Cross-repo dispatch is unsupported, and a worker aborts on a repo mismatch. | CLAUDE.md:186-206, dispatched-agents.md:45-58,267-320, CV:136-152 | test pins prose | dispatch | block (worker self-abort) | consistent | n/a |
| DI-9 | Worker claims carry a citation or `INFERRED`. | dispatched-agents.md:785-940, CV:156-171, 4 agent files | scripts/loom-claim-provenance (manual), check 35 (central replies at SessionStart) | report | nudge | consistent | Derived from the transcript. |
| DI-10 | Shared worktree or one worktree per agent? | bugfix:102-103,121-122,181-182, feature:134,152,276, commands/dispatch-middle.md:2,23 against dispatch-middle:14-15,535-537 | prose | middle | procedure | **Drift.** See D7. | n/a |

### 1.5 Bead lifecycle procedure (recipes)

Appendix A holds all 156 rows. These are the load-bearing ones.

| id | Rule | Stated at | Enf | Kind | Agree? | Derivable? |
|---|---|---|---|---|---|---|
| LC-14/16 | Write `stage=<x>` at every boundary. "Hooks write claim and close." | shell:61-87, all 6 recipes | prose. 13 calls to `~/.claude/scripts/workflow-state` [grep -rhoE → 13] | procedure | **Broken.** `~/.claude/scripts` doesn't exist [ls → No such file]. Nothing writes claim or close (shell:183-184 against shell:72-73). `.claude/workflow-state.json` was last updated `2026-10-07T17:07:27Z`. | Yes: bd status plus branch, RED and GREEN commits, and merge state. |
| LC-07 | Recipes must not skip A1 (search) or D (capture). | shell:33-36 and 6 more sites | check 32 covers part of D | procedure | Conflicts with light mode (shell:51-53) and the docs recipe (docs:376). | n/a |
| LC-21/22 | Claim with `bd update --claim`. One bead, one branch, one worktree. | 7+ sites | check 30 (memory only), check 08 (partial) | procedure | ok | n/a |
| LC-29 | Inline threshold | see DI-4 | | | | |
| LC-55 | C2 commit body plus a co-author trailer | shell:590-593 and 6 recipes, upstream-a-bead:546 | prose | procedure | Conflicts with the owner's global "Neither trailer" rule (~/.claude/CLAUDE.md, Commit trailers). | n/a |
| LC-57 | Merge `--no-ff` from the main path | shell:613-631 and 6 recipes | prose (check 06 blocks the wrong cwd) | procedure | ok | n/a |
| LC-61/64 | `bd preflight`, close, guarded `bd dolt push`, `git push` | shell:649-729, 6 recipes, CLAUDE.md:481-500 | check 45 nudges `.beads/` commit before push | procedure | ok | n/a |
| LC-02..11 | Recipe preamble: explicit invocation, mode check, `off` refusal, light relaxations | repeated 6 to 8 times (Appendix A) | prose | procedure | Consistent copies | A template could generate them. |
| LC-20 | Dispatch bug-family-researcher at claim | shell:169-173,463-464, cmd/bugfix:14 | check 30 prints a reminder (30-memory-claim.py:17-20) | nudge | **Drift.** shell:169-171 says the hook "automatically dispatches" it. | n/a |

### 1.6 Bead description lines

| id | Rule | Stated at | Enf | Kind | Agree? |
|---|---|---|---|---|---|
| BL-1 | `Files:` line in every bead | 14 files, 45 lines [grep] | scripts/loom-fanout-detect, lib/tests/loom-fanout-detect.test.sh | invariant (degrades conservative) | consistent. But seam-scan reads prose paths instead (shell:225-227), so two detectors answer one question. |
| BL-2 | `RED:` line, optional | 15 files, 48 lines | prose | procedure | consistent |
| BL-3 | `AUTOFAN-EXCLUDE:` keeps a bead out of waves | 8 files, 12 lines | loom-fanout-detect | invariant | consistent |
| BL-4 | `--limit 0` on set-consumed `bd list` and `bd ready` | 16 files, 35 lines | lib/tests/bd-list-unbounded.test.sh (shipped primitives only) | invariant | consistent. The test gates Loom's own files, not agent behavior. |
| BL-5 | Split beads by independence | 20-beads.md:91-98, CLAUDE.md, CV:268 | prose | procedure | consistent |

### 1.7 Asks, planning and design landing

| id | Rule | Stated at | Enf | Kind | Agree? |
|---|---|---|---|---|---|
| AK-1 | Cap options at two | CV:365-378,457-466, loom-conventions.md, 3 files total | check 16 (AskUserQuestion only) | block | CV:376-378 says the cap "gets checked mechanically". CV:463-466 says prose options pass every check. The second is accurate. |
| AK-2 | Only priority and user-held facts reach the user. A gate names its fact or axis. | CV:349-431, loom-conventions.md ask contract | prose | procedure | Conflicts with DCS:143-144 (confirm before spawning beads) and with audit-project's per-item approval (Appendix B contradictions 3 and 4). |
| AK-3 | Don't use plan mode | 10-planning.md:4 | prose (no check on EnterPlanMode) | procedure | n/a |
| AK-4 | Brainstorm, then writing-plans, then create-beads | 10-planning.md:4-6 | check 15 assumes writing-plans | procedure | **Drift.** See D5. |
| AK-5 | `beadpowers:brainstorming` for bead projects | shell:39, feature:56,184, DCS:148, SS:156 and more | prose | procedure | Stale. The installed beadpowers ships only create-beads and using-beadpowers (Appendix A §1.9). |

### 1.8 Tooling and the constitution

| id | Rule | Stated at | Enf | Kind | Agree? |
|---|---|---|---|---|---|
| TC-1 | Forbidden commands and invariants are denied | .claude/project-constitution.md:22-28 | check 12 | block | yes |
| TC-2 | The session hears when yq is missing or the constitution trails tooling by 7 days | 60-constitution-health.py:5-17 | check 60 | inject | The bd memory `yq-required-for-constitution-enforce` still says "no automated check catches this yet". [bd recall] |
| TC-3 | A missing test tool refuses the suite (REQ-61) | script/test:21-33, lib/tests/tool-preflight.test.sh:2 | script/test | block | Enforced, but the REQ says `verify: none`. |
| TC-4 | Canonical test and lint commands | constitution:32-33 against CLAUDE.md:358-362 | check 60 | invariant | **Drift.** See D2. The constitution also says `runtime: bash` and lints only `hooks lib scripts`, while 8,473 lines of plugin Python sit outside the lint. |

### 1.9 Git-level invariants

| id | Rule | Enf | Kind | Notes |
|---|---|---|---|---|
| GI-1 | `.beads/issues.jsonl` equals a `bd export` after any merge or rebase | scripts/bd-merge-driver.sh, .git/hooks/post-rewrite → hooks/post-rewrite.sh | invariant | Derives the file from dolt instead of merging it, which is the TMS idea in miniature. |
| GI-2 | Docs build `mkdocs --strict` before a push | .git/hooks/pre-push → hooks/pre-push-mkdocs-strict.sh | block | ok |
| GI-3 | Commit `.beads/` before a push | check 45 | nudge | ok |
| GI-4 | Guest mode: no Loom files staged, no Loom words in commit messages, no bead ids in pushed branch names | plugin/lib/guards.sh:42-128 | block | ok |
| GI-5 | Guest mode: no `bd remember` against the host bd | hooks/bd-remember-guest-guard.sh, lib/tests/bd-remember-guard.test.sh | block | **Dark.** No registration in ~/.claude/settings.json or plugin/hooks/hooks.json [grep → none]. The test stays green on an unwired rule. |

### 1.10 Session hygiene

| id | Rule | Enf | Kind | Notes |
|---|---|---|---|---|
| SH-1 | Nudge at 400K and 700K tokens, once per tier | check 50 | nudge | CV:192 says compact near 250K. See D4. The tier markers are stored per session. |
| SH-2 | Flag unsourced command citations at SessionStart | check 35 | inject | Derived from the transcript |
| SH-3 | Project trails Loom conventions | check 60, scripts/loom-owned-templates | inject | The `.loom-sync` stamp is stored. The byte compare is derived and truer (Appendix B §3). |
| SH-4 | Prune pytest temp folders | check 70 | invariant | housekeeping |

### 1.11 Audit, adopt, upstream and mine-history (Appendix B, 153 rows)

These are mostly procedure and confirm gates, and they're the most self-contradictory set. It holds 19 contradictions, including three spellings of the default wing, "asks per item" against "applies then reports" (audit-project:30-31,2672 against 2044-2046), and "does not write MemPalace" (2690) against calls to `mempalace_add_drawer` (2338-2343). The safety-relevant one is D9.

### 1.12 Session start, explore and design (Appendix C, 147 rows)

Design-cycle and exploration STATE HEADER fields duplicate KG triples (`emits_bead`, `has_open_thread`). Only `status` records a user decision (Appendix C §3). The session-startup onboarding step (SS:34) depends on `hooks/workflow-mode-onboarding.sh`, retired in e337e68.

## 2. Drift cases (verified unless marked)

- **D1. Base freshness.** CLAUDE.md:216-219 says step 5 "rebases onto the remote tip when any of the three" disagree. dispatched-agents.md:162-166 says that when local `main` leads, rebasing onto `origin/main` "would drop the unpushed merges".
- **D2. Constitution commands.** CLAUDE.md:358-362 says `test: bash lib/tests/*.test.sh`. The file says `script/test` (.claude/project-constitution.md:32). script/test:7-14 says that old value false-greened, because bash ran only the first file.
- **D3. Hand-copied check headers.** docs/reference/loom-plugin.md copies each header by hand. The intent-apply-gate copy lacks the real `command` match. loom-state-guard and claim-provenance have no copy. No test compares them. [scratchpad hdr.py → DIFF 1, NO-COPY 2, SAME 15. grep loom-plugin.md lib/tests → only spine-rules tests]
- **D4. Compaction point.** CV:192 says "near 250K". Check 50 fires at 400K and 700K (50-context-budget.py:6).
- **D5. Planning path.** loom-process.md (10-planning.md:4-6) says brainstorm, then writing-plans, then create-beads. loom-conventions.md "Where a brainstorm's design lands" says the design lands as beads and to skip the spec file. Both files load every session.
- **D6. Stage writers.** bead-lifecycle-shell:72-73 says "Hooks reliably write stage=claim". Lines 183-184 of the same file say "Nothing writes stage=claim".
- **D7. Worktree topology.** bugfix:102-103 says "one shared worktree". dispatch-middle:14-15 says "there is NO single shared worktree".
- **D8. Wing spelling.** audit-project:272-274 says the basename is used "verbatim (no case-folding...)". audit-project:351-352 and 16-memory.md:50 say lowercased with `-` turned to `_`. agents/project-onboarder.md:49 says verbatim.
- **D9. Destructive gc.** upstream-a-bead:273-274 counts unpushed commits as dirty. commands/loom-upstream-gc.md:113-130 checks only `status --porcelain`, then runs `rm -rf "$clone"`. A clone holding only unpushed commits gets deleted.
- **D10. Dead install paths.** 13 prose calls to `~/.claude/scripts/workflow-state`, plus fanout-detect, seam-scan, drift-resolve and the rest, across all three sets. `ls ~/.claude/scripts` → No such file. The plugin ships only `skills/conventions` and `commands/recall.md` [ls plugin/skills plugin/commands]. CLAUDE.md "Editing primitives" still says `~/.claude/...` files are symlinks.
- **D11. REQ links.** All 21 active items say `verify: none`. Only REQ-61, 62 and 64 are cited by any code or test [grep -rno 'loom-REQ-[0-9]*' plugin lib/tests script]. REQ-64 shipped but is still `proposed`.
- **D12. Stale bd memories.** `capture-gate-reads-dolt` describes `bd-close-capture`, deleted 2026-12-03 (0cfc3a9). `mempalace-automine-hooks-stay-disabled` says MemPalace is being retired for Dolt, which the 2026-11-27 upstream cutover reversed (memory `mempalace-upstream-trial-2026-11-26`). `yq-required-for-constitution-enforce` says no check exists, but check 60 has one.
- **D13. mqfw contradicts itself.** 05-loom-state-restore.py's header says it will "put back the requirements record when it no longer matches". 10-intent-apply-gate.py's docstring says "Anything else that changes the record gets the baseline put back". after.py:7-9 and record_guard.py:8-9 say "A mismatch writes nothing" and block until the owner settles. [git show frank/loom-mqfw:<each>]
- **D14. Dark guard.** bd-remember-guest-guard is tested but wired nowhere (GI-5).
- **D15. Apply-gate false positives.** See ST-2. Commit cde92c7 on mqfw is one in a series of fixes for this class.
- **D16. Session-loaded rules go stale.** This session's loaded CLAUDE.md names `hooks/bd-claim-research.sh`. Only versions from 0cfc3a9 up to 20b15bb (2026-12-09) carried that text [git log -S]. The session that wrote REQ-41's anchor has the same id (.claude/requirements.yaml:656), so it has run since at least 2026-12-02.

## 3. Interaction and chaining

Most checks still judge one call alone, as the 2026-12-09 pass found. Five real chains exist now.

1. **Claim to close, derived.** Check 32 reads the most recent claim of the bead from the transcript and counts a save only after it (plugin/memory/save.py:130-145). It chains through the transcript and stores nothing. This is truth maintenance by recomputation, and it works.
2. **The intent chain.** Brainstorm open (check 31 recall) leads to the design doc's delta. Check 15 then refuses writing-plans until the delta is answered. Check 10 gates each Edit to the record. Check 20 resurfaces unanswered candidates at the next SessionStart. Pre-commit regenerates requirements.md. The facts pass between steps through `.claude/requirements.yaml` and the transcript.
3. **The mqfw record guard is a hand-built production system.** Check 10 (PreToolUse) writes an approval note with an expected sha and a 3600 s TTL (record_guard.py:53,215-245). PostToolUse and PostToolUseFailure read the note and either take the new baseline or set a pending state. Every PreToolUse then denies all tools but Read, Grep and Glob while anything is pending. UserPromptSubmit settles it from the owner's typed words. Working memory is the notes, the pending files and two witness copies. That's facts, rules firing on events, and retraction by TTL, in 862 lines of guards plus the gate. On main the rule family takes 2,194 lines. On mqfw it takes 2,859. [wc over gate.py, checks 05, 10, 15, record_guard, snapshot, after, delta, record, precommit] Its headers already disagree with its body (D13). This is the one place a declarative engine would pay for itself.
4. **Deny to exception.** A deny leads to `loom allow` by the owner, then `loom exception --last-deny`, then one retry (dispatch.py:45-50). This chain runs through exceptions.jsonl.
5. **The recipe chain (prose).** The order is A1 recall, claim, seam scan, worktree, RED, GREEN, verify, review, merge, preflight, close plus save, capture, push. The `stage` field was meant to carry it, but nothing writes it now (D10, LC-14). So the only live links in the chain are checks 30 and 32 at its two ends.

Implicit cross-rule conflicts that a rule system would surface on its own:
- LC-28, "central never edits", against the ≤3-line polish exception (shell:420-422).
- AK-2's "no confirm gates" against audit-project's per-item approval.
- LC-07's "never skip D" against light mode.

## 4. Where Frank's pain likely is

1. **The prose describes machinery that isn't there.** That covers the install paths (D10), retired hooks still described as live (LC-16, LC-20, SS:34), skills and commands the plugin doesn't ship, and a stage state stale for two months. An agent following the recipe word for word hits dead ends quietly. [D10, workflow-state.json `updated: 2026-10-07`]
2. **One rule lives in many copies with no link between them.** 136 rows appear 3 or more times. `--limit 0` appears in 16 files, `RED:` in 15 and `Files:` in 14. The dispatch rules sit in CLAUDE.md, the conventions template, the conventions skill, dispatched-agents.md, the shell and dispatch-middle. Each later fix lands in some of the copies (D1, D2, D4, D6, D8).
3. **Complex rules hide in code, and their docs drift from them.** The requirements-record rule grew from 2,194 to 2,859 lines. Its parameters (TTL, witness count, the read-only tool list, the accept and reject phrases) exist only in code. Its headers contradict its body before it even merges (D13). It denies harmless reads (D15).
4. **Prose rules aren't traced to requirements or checks.** `verify: none` is on every REQ, check headers are copied by hand into the docs (D3), and the tests pin wording, not behavior (67 of 132 files). So nothing answers "which rules hold REQ-48, and are they enforced?".
5. **Long skill prose buries the rules and contradicts itself.** audit-project is 2,755 lines with 19 internal contradictions (Appendix B §2). bead-lifecycle-shell is 907 lines and contradicts itself on stage writers and on Phase B's meaning. One of the buried rules is dangerous (D9).

## 5. What one declarative source could generate

**Could be generated or derived** from a rule record (id, trigger, condition, kind, route text, REQ link, parameters, fixtures):
- Check headers, docs/reference/loom-plugin.md sections and deny or route text. That fixes D3, keeps SP-2 consistent and kills D13-style drift.
- Thresholds and constants: the inline bar of 15 lines, context tiers versus the compaction target (D4), the option cap, the TTL, the read-only tool list.
- Bead-line grammars (`Files:`, `RED:`, `AUTOFAN-EXCLUDE:`) shared by loom-fanout-detect, the rules section and the conventions skill.
- Recipe boilerplate. LC-02 to LC-11 are the same text 6 to 8 times. A per-recipe template with phase tables would cover them.
- The bead stage machine, derived from bd status plus branch and commit state instead of the `stage` field (Appendix A §3).
- Install paths, one variable instead of 30+ hard-coded `~/.claude/scripts` strings.
- REQ traceability: fill `verify:` from rule records, and gate it with a suite test, per gate-don't-advise.
- Guest and adopted applicability, which every check already computes from LOOM_STATE.
- The wing rule, the supersession vocabulary (ME-9) and the dirty-clone definition (D9), each as one named definition.

**Needs judgment** and stays prose, citeable by id:
- The ask contract's content: what reaches the user, the case where the alternative wins.
- "Is a human supposed to weigh in?", the gate-or-nudge call itself.
- A1 lineage restatement, bug-family research and assumption audits.
- What is worth saving to memory, and whether a remembered detail still holds (REQ-49, REQ-55).
- Brainstorm altitude and when discussion is done (15-intent-capture.md:18-22).
- Code review, research quality, and whether an `INFERRED` claim is true.

**Stored state that could be derived:** workflow-state's `stage`, `bead`, `dispatch`, `dispatched`, `inline`, `parallel_candidates` and `updated`. Also the `.loom-sync` stamp, the loom-adopt phase state, the mine-history `<out>/wing` file and the design and exploration STATE HEADER fields other than `status`. Possibly the mqfw baseline witnesses, if approvals were commits. [INFERRED] **State that must stay stored:** owner decisions (requirements items, `loom allow` exceptions, audit skip memos, workflow.json mode, exploration status), plus once-per-session nudge markers.

---

The appendices below are the raw extractions, kept as their readers wrote them. They quote source text, so quoted strings keep their original punctuation.


## Appendix A

## Process rules: bead lifecycle shell, dispatch-middle, six recipes, four commands

Processed: 4256 of 4256 lines (all 12 files read in full).

Abbreviations: `shell` = skills/bead-lifecycle-shell/SKILL.md, `dm` = skills/dispatch-middle/SKILL.md, `bugfix`/`feature`/`refactor`/`research`/`cleanup`/`docs` = skills/<x>-a-bead/SKILL.md, `cmd/wab` = commands/working-a-bead.md, `cmd/bugfix`, `cmd/research`, `cmd/dm` = the other commands. **[3+]** marks a rule stated in 3 or more places.

### Rules table

| id | statement (one line) | file:line | trigger | kind | enforced-by named in the text |
|---|---|---|---|---|---|
| LC-01 | Don't invoke the shell directly. If auto-discovered, decline and start at a recipe. | shell:15-21 | Skill tool surfaces shell | procedure | prose |
| LC-02 **[3+]** | Recipes are explicit-invocation only. If auto-discovered for the wrong shape, decline and switch recipe. | bugfix:21-26, feature:31-36, refactor:31-36, research:24-29, cleanup:34-39, docs:33-38 | recipe auto-surfaced | procedure | prose |
| LC-03 **[3+]** | Don't use a recipe for mid-task interruption or context recovery. | bugfix:42-43, feature:58-59, refactor:62-63, research:55-56, cleanup:67-68, docs:71-72 | resuming in-flight bead | procedure | prose |
| LC-04 **[3+]** | Spikes / exploration use brainstorming (or systematic-debugging) until a concrete bead or contract exists. | shell:38-40, bugfix:39-41, feature:55-57, research:51-54 | no concrete bead/contract | procedure | prose |
| LC-05 **[3+]** | A bead of another shape goes to the matching recipe. | bugfix:37-38, feature:49-54, refactor:51-52, research:44-45, cleanup:57-58, docs:60-61, cmd/bugfix:22-24, cmd/research:26-28 | wrong-shape bead | procedure | prose |
| LC-06 **[3+]** | Worktree (A2) may be skipped only for <=1-line fixes or user-global edits. | shell:31-33, shell:191-196, feature:119-121, docs:131-134 | A2 | procedure | prose |
| LC-07 **[3+]** | Recipes MUST NOT skip A1 (MemPalace search) or D (capture). | shell:33-36, shell:864-878, bugfix:268-272, bugfix:290-291, cleanup:387-390, research:21-22, research:370-373 | any bead | invariant | prose |
| LC-08 **[3+]** | Check resolved workflow mode at start of phase A. | shell:44-47, bugfix:47-49, feature:66-68, refactor:67-69, research:60-62, cleanup:72-74, docs:76-78, cmd/wab:174-176 | phase A start | procedure | `~/.claude/scripts/workflow-state mode` |
| LC-09 | `light` mode: print the one-line warning and continue; D becomes recommended. | shell:50-53 | mode=light | inject | prose |
| LC-10 **[3+]** | `off` mode: refuse with the fixed message and stop. | shell:54-57, bugfix:58, feature:78, refactor:81, research:72, cleanup:84, docs:89 | mode=off | block | prose |
| LC-11 **[3+]** | Per-recipe light-mode relaxations (which M-steps become optional). | bugfix:51-57, feature:70-77, refactor:71-80, research:64-71, cleanup:76-83, docs:80-88 | mode=light | procedure | prose |
| LC-12 | Cleanup M2 orphan hunt stays mandatory in every mode. | cleanup:80-82 | mode=light | invariant | prose |
| LC-13 | Docs M4 review-against-code is non-negotiable, even in light. | docs:86-88, docs:259 | mode=light | invariant | prose |
| LC-14 **[3+]** | Write `stage=<x>` at every phase/step boundary. Writes are mandatory. | shell:61-70, shell:869-871, bugfix:62-77, feature:82-99, refactor:85-101, research:76-93, cleanup:88-101, docs:93-108 | each boundary | procedure | `~/.claude/scripts/workflow-state set` |
| LC-15 **[3+]** | Boundary stage values: research@A1, verify@B1, commit@C2, wrap-up@D3. | shell:80-87, shell:146, shell:525, shell:588, shell:733; bugfix:84,227,237,248; feature:106-107,356,374,387; refactor:108-109,313,332,345-346; research:100-101,299,317,333; cleanup:108-109,291,308,319; docs:116-117,331,358,375-376 | boundary | procedure | workflow-state |
| LC-16 **[3+]** | `stage=claim` and `stage=close` are hook-written; verify they stuck. | shell:72-73, shell:83, shell:86; D2 "sets stage close" in bugfix:246-247, feature:385-386, refactor:343-344, research:331-332, cleanup:317-318, docs:373-374 | claim / close | procedure | "Hooks" (see stale section) |
| LC-17 | Stage stale >10 min means discipline broke: read state, advance stage. | shell:94-97 | stale statusline | procedure | statusline `updated` timestamp |
| LC-18 **[3+]** | A1: search MemPalace BEFORE claiming, with per-activity query patterns. | shell:148-167, bugfix:84-87, feature:106-117, refactor:108-121, research:100-107, cleanup:108-120, docs:116-130 | before claim | procedure | prose |
| LC-19 **[3+]** | If A1 finds a sibling/lineage, restate the design in its terms BEFORE tests/code/drafting. | shell:157-158, bugfix:91-95, feature:123-127, refactor:127-132, research:113-116, cleanup:126-128, docs:136-139, cmd/research:14-16 | sibling found | procedure | prose |
| LC-20 **[3+]** | Dispatch bug-family-researcher at claim; use its report before M2/RED. | shell:169-173, shell:181-183, shell:463-464, cmd/bugfix:14-16 | claim of bug bead | nudge (prose says auto-dispatch) | "PreToolUse hook on bd update --claim"; `memory-claim` spine check |
| LC-21 **[3+]** | Claim with `bd update <id> --claim`. | shell:177-179, bugfix:88, feature:118, refactor:122, research:108, cleanup:121, docs:131 | A2 | procedure | `memory-claim` spine check |
| LC-22 **[3+]** | One bead = one worktree = one branch `frank/<bead>` from main, via using-git-worktrees. | shell:186-189, bugfix:88-89, feature:118-119, refactor:122-125, cleanup:121-124 | A2, code change | procedure | prose |
| LC-23 | If A2 is skipped, note the reason in the closing drawer. | shell:198 | A2 skipped | procedure | prose |
| LC-24 | Research skips the worktree and `isolation` by default. Use them only for a tracked docs/ artifact. | research:108-111, research:130-138 | research bead | procedure | prose |
| LC-25 | Run the seam scan after claim. Skip it if A2 was skipped and document the skip. | shell:200-207, shell:232-234 | after claim | procedure | `~/.claude/scripts/loom-seam-scan` |
| LC-26 | Seam scan N>0: mandatorily invoke dispatching-parallel-agents before the middle. | shell:219-223 (softened at shell:228-230) | N>0 | procedure | loom-seam-scan, statusline `PAR:N` |
| LC-27 **[3+]** | Variable middle is dispatched, never typed in central. Default is `/dispatch-middle`. | shell:244-258, shell:299-302, dm:8-12, dm:279-282, dm:513-514, bugfix:99-110, feature:131-141, refactor:136-140, research:120-128, cleanup:132-137, docs:145-150, cmd/dm:25-26 | middle | invariant | prose |
| LC-28 **[3+]** | Central does not Edit/Write/MultiEdit between claim and close. | shell:260-261, shell:356, bugfix:109-110, feature:159, refactor:138-140, cleanup:135-137, docs:149-150, dm:538-539 | claim..close | block (stated) | prose (08-main-checkout-edit-guard enforces part, unnamed) |
| LC-29 **[3+]** | Inline only if <=~15 lines AND one non-test file AND no new test. Even then prefer dispatch. Otherwise record override. | shell:286-304, dm:113-115, dm:122 | choosing inline | invariant | prose |
| LC-30 | Record the choice in workflow-state `dispatch` (`worker` / `inline:<reason>`). | shell:306-310 | middle start | procedure | workflow-state (no reader, per prose) |
| LC-31 | Central does only conversation, contract-lock and integration. | shell:267-278 | whole bead | invariant | prose |
| LC-32 **[3+]** | While pipeline runs, central may only: answer, pre-stage next bead (no claim), revise contract, read-only investigate. | shell:347-353, dm:208-211, feature:159-161, cleanup:144-146 | pipeline running | procedure | prose |
| LC-33 | While pipeline runs, forbidden: edits, parallel code-work, close/merge/push, second pipeline on same bead. | shell:355-359, shell:262-264 | pipeline running | block (stated) | prose |
| LC-34 **[3+]** | Test-author model tier >= implementer. Tier chosen per dispatch. Agent defs stay `model:inherit`. | shell:312-331, dm:154-192, dm:296-299, dm:321-325, dm:416-418, dm:458-460, dm:522-524, dm:542-545 | each Agent call | nudge | `scripts/loom-stage-spend` (telemetry) |
| LC-35 **[3+]** | `run_in_background: true` by default. Foreground only for immediate integration. | shell:333-345, dm:196-221, dm:281-282, dm:515-518 | each dispatch | procedure | prose |
| LC-36 **[3+]** | Never two full-suite loops per repo. After TaskStop, check no orphan bd-post-rewrite. | shell:361-371, dm:223-240, dm:546-549 | suite runs | invariant | prose |
| LC-37 | File the decision drawer BEFORE dispatch, detailed enough to rebuild the change. | shell:373-395 | before dispatch | procedure | prose |
| LC-38 **[3+]** | Briefs put the smoke battery first, use their own worktree, and commit but don't merge/push/close. | shell:399-409, dm:306-307, dm:334, dm:425-431, dm:469-475, feature:347-352 | brief authoring | procedure | `.claude/rules/dispatched-agents.md` battery |
| LC-39 **[3+]** | Each brief gets only its minimal slice. No session-history dump. | shell:273-276, shell:409, dm:49-52, dm:312-313, dm:396-409, dm:415, dm:525, dm:550 | brief authoring | invariant | prose |
| LC-40 **[3+]** | Re-dispatch rule: clean then advance, <=3-line polish by central, substantive rework to a fresh agent (no chaining). | shell:411-429, feature:162-166, refactor:148-150, cleanup:141-142 | pipeline returns | procedure | prose |
| LC-41 **[3+]** | Implementer never weakens the test. On stop-and-report central re-locks contract or re-briefs author. | shell:426-429, dm:336-339, dm:389-392, dm:493-496, dm:540-541, bugfix:188-190, feature:285-286 | test looks wrong | invariant | prose |
| LC-42 **[3+]** | Central re-runs verification after the pipeline regardless. Counts are evidence to spot-check. | shell:431-435, feature:165-166, cleanup:146-147 | pipeline returns | procedure | superpowers:verification-before-completion |
| LC-43 | Run claim-provenance over worker transcripts as part of verify. | shell:437-449, dm:372-387 | pipeline returns | block (F1/F2 fail) | `~/.claude/scripts/loom-claim-provenance` |
| LC-44 | File an INFERRED claim as a bead before acting on it. Size doesn't exempt it. | shell:451-459, dm:386-387 | acting on INFERRED | procedure | prose |
| LC-45 | Phase ownership: A1 subagent, A2 central, middle pipeline, C central, D subagent-drafts/central-files. | shell:461-478 | whole bead | invariant | "bd update --claim PreToolUse hook" for A1 |
| LC-46 | New failure mode on a non-zero bash exit: suspend, TDD the RED test before next non-test edit. | shell:480-509 | new failure seen | procedure | prose (guard hook retired, shell:511-514) |
| LC-47 | Unrelated failure: file a follow-up bead, don't absorb. | shell:506-509 | unrelated failure | procedure | prose |
| LC-48 | Recipes don't restate the branchpoint. They may extend it. | shell:516-521 | recipe authoring | invariant | prose |
| LC-49 **[3+]** | B1: re-run harness from clean shell, exact counts, `git diff --stat` matches scope, state evidence before C. | shell:529-533, bugfix:229-231, feature:358-360, refactor:315-316, cleanup:292-294, research:309-310, docs:343-348 | phase B | procedure | superpowers:verification-before-completion |
| LC-50 **[3+]** | Re-read constitution and run `canonical_commands.test`, not a guess. | bugfix:228, feature:357, refactor:314 | phase B | procedure | `.claude/project-constitution.md` |
| LC-51 | B1 doc-surface audit (primitive chrome / new-removed / non-reference prose). State result. | shell:535-571 | phase B | procedure | prose |
| LC-52 | Non-reference doc drift defaults to file-later bead, except 1-2 line corrections. | shell:557-565 | doc drift found | procedure | prose |
| LC-53 | Failed verification: don't advance stage, return to middle. | shell:573-575, shell:872-874 | B fails | block (stated) | prose |
| LC-54 **[3+]** | C1 code review after each task, or once for single-task. | shell:581-584, bugfix:236, feature:373, refactor:329-331, research:315-316, cleanup:305-307, docs:355-357 | phase C | procedure | superpowers:requesting-code-review |
| LC-55 **[3+]** | C2 commit body names symptom/cause/fix/counts/lineage, with co-author trailer. | shell:590-593, bugfix:237-239, feature:374-378, refactor:332-336, research:317-320, cleanup:308-310, docs:358-361 | commit | procedure | prose |
| LC-56 | Worktree commits use `git -c core.hooksPath=/dev/null commit`. Main-repo commits don't. | shell:595-611 | commit in worktree | procedure | prose |
| LC-57 **[3+]** | C3 merge `--no-ff` from main repo path, announce in one line, no menu. | shell:613-631, bugfix:240, feature:379, refactor:337, research:321-325, cleanup:311, docs:362 | merge | procedure | prose |
| LC-58 | Upstream-shaped bead or PR-convention project: push + PR instead, read off the bead. | shell:633-638, docs:364-366 | integration path | procedure | `upstream-a-bead` skill |
| LC-59 | After merge, remove worktree and delete branch. | shell:640-641 | after merge | procedure | `/cleanup-orphans` |
| LC-60 | Multi-bead: merge in dependency order, verify once, one collateral-fix commit. | shell:643-645 | batched session | procedure | prose |
| LC-61 **[3+]** | D1 `bd preflight`, address output before close. | shell:649-656, bugfix:245, feature:384, refactor:342, research:330, cleanup:316, docs:372 | phase D | procedure | bd preflight |
| LC-62 | Docs projects: `mkdocs build --strict` before close when docs touched. | shell:658-662 | close, docs touched | procedure | `pre-push-mkdocs-strict` git hook + CI |
| LC-63 | D1b docs serving check on full-Diataxis projects. | shell:664-694 | close | nudge | `~/.claude/scripts/loom-docs-serving-check` |
| LC-64 **[3+]** | D2 close, guarded `bd dolt push`, `git push`, status up to date. | shell:696-708, shell:725-729, bugfix:246-247, feature:385-386, refactor:343-344, research:331-332, cleanup:317-318, docs:373-374 | close | procedure | prose |
| LC-65 | No capture behind a close: use `--reason "Memory: nothing to save, <why>"`. | shell:710-713 | close | nudge | `plugin/checks/32-memory-close.py` |
| LC-66 | `bd close` takes `--reason`, never `--notes`. Post-close notes via `--append-notes`. | shell:715-723 | close | procedure | prose |
| LC-67 **[3+]** | D3 default is drawer-author + kg-extractor fan-out. Central reviews and files, never hand-writes. | shell:735-772, shell:786-789, cmd/bugfix:18-20, feature:477-484, refactor:443-451, cleanup:408-414 | phase D3 | procedure | `/wrap-up`, agents drawer-author / kg-relationship-extractor |
| LC-68 | Diary via `mempalace_diary_write` with `entry`, AAAK. | shell:774-777 | D3 | procedure | prose |
| LC-69 | One-line facts go to `bd remember`, multi-paragraph to a drawer. | shell:779-782, research:286-289 | D3 | procedure | prose |
| LC-70 | Recipes cite shell phases by letter, never duplicate. Extensions say "extends phase X with". | shell:793-808, shell:879-880 | recipe authoring | invariant | prose |
| LC-71 **[3+]** | Across-bead: parallel dispatch only for disjoint, independent beads. | shell:817-826, dm:129-139, cmd/wab:16-26, cmd/dm:28-30 | 2+ ready beads | procedure | `loom-fanout-detect` (cmd/wab, dm) |
| LC-72 | Before merging a parallel wave, run `loom-fanout-detect --check-actual`. | dm:141-143 | wave merge | block (exit 1) | `~/.claude/scripts/loom-fanout-detect` |
| LC-73 | Within-bead: parallel only if steps independent and >~5 lines. State the call explicitly. | shell:828-843 | middle start | procedure | prose |
| LC-74 | Workers get relative paths. Central diffs both trees, worker uses `git diff --stat main HEAD`. | shell:845-860 | dispatch / return | procedure | prose |
| LC-75 | No cross-repo dispatch. State the repo from `git rev-parse --show-toplevel`. Worker aborts on mismatch. | dm:242-273, dm:289-290, dm:427-430, dm:471-474 | brief authoring | block (worker abort) | battery step 1 |
| LC-76 **[3+]** | `/dispatch-middle` needs a locked contract (RED:/M1/acceptance). Otherwise go to design first. | dm:116-125, dm:147-152, cmd/dm:15-19 | before dispatch | block (stated) | prose |
| LC-77 **[3+]** | Test-author writes RED only, commits test only, returns verbatim content + failure + SHA + path. | dm:300-317, dm:440-453, bugfix:168-177, feature:242-249 | M3 | procedure | prose |
| LC-78 **[3+]** | Implementer recreates test exactly, confirms RED, minimal GREEN, runs suite, commits test+code. | dm:326-347, dm:488-502, bugfix:181-192, feature:275-291 | M4 | procedure | prose |
| LC-79 **[3+]** | Content-bridge relay by default. Path-capture only for a large test. Never force a shared worktree. | dm:66-108, dm:284-292, dm:349-352, dm:519-521, dm:535-537 | between agents | procedure | prose |
| LC-80 **[3+]** | Central re-runs the test and checks assertion count to confirm faithful recreation. | dm:89-93, dm:366-369, dm:526-528 | verify | procedure | prose |
| LC-81 | Optional verifier (code-reviewer) on the worktree diff. | dm:354-358 | after GREEN | procedure | prose |
| LC-82 | Worker that samples must say `Processed: X of Y`. Brief it in for large sets. | dm:504-506, dm:529-534 | worker return | procedure | prose |
| LC-83 | Router with no arg: `bd ready` top, run fan-out detector, dispatch a wave of >=2, announce, no go-ahead. | cmd/wab:15-26 | no arg | procedure | `~/.claude/scripts/loom-fanout-detect` |
| LC-84 | `--recipe=<name>` skips scoring and dispatches verbatim. | cmd/wab:28-33, cmd/wab:150-152 | override given | procedure | prose |
| LC-85 | `bd show` fails: tell user, stop. | cmd/wab:45 | bad id | block | prose |
| LC-86 | Closed/blocked bead: read evidence, reopen/carry on/stop on first real blocker, say which in one line. | cmd/wab:47-54, cmd/wab:162-163 | status closed/blocked | procedure | prose |
| LC-87 | Route by type. Tasks use keyword scoring, zero goes to bugfix, a tie goes by definitions then title. Announce and don't ask. | cmd/wab:56-121 | routing | procedure | prose |
| LC-88 | Epic: don't dispatch. Point at children. | cmd/wab:123-134 | type=epic | block | prose |
| LC-89 | Dispatch via Skill tool with bead-id. Router then stops narrating. | cmd/wab:136-163 | recipe picked | procedure | prose |
| LC-90 | Router does not claim or modify the bead. | cmd/wab:171-173 | routing | invariant | prose |
| LC-91 **[3+]** | Command with no bead-id: `bd ready`, take top (bugfix/research claim it), announce one line. | cmd/bugfix:10-12, cmd/research:10-12, cmd/dm:11-13 | no arg | procedure | prose |
| BF-01 | M1: systematic-debugging, read code, confirm/correct hypothesis before any test. | bugfix:142-151, bugfix:273-275 | M1 | procedure | prose |
| BF-02 | M2: if root cause diverges, `bd update --description` (or at least `bd comment`). | bugfix:153-164, bugfix:276-281 | M2 | procedure | prose |
| BF-03 | M1-M2 run inline in central or a scout, outside the pipeline. | bugfix:113-116 | M1-M2 | procedure | prose |
| BF-04 | M3 RED reproduces the verbatim symptom string. | bugfix:166-177 | M3 | procedure | prose |
| BF-05 | M4 minimal, focused diff. No adjacent cleanup. | bugfix:186-192 | M4 | procedure | prose |
| BF-06 | M5 add a bug-class test (parameterize / state machine / boundary). | bugfix:194-209, bugfix:282-285 | M5 | procedure | prose |
| BF-07 | M6 full suite. Update tests that enshrine the bug. Escalate when unsure, never weaken. | bugfix:211-223, bugfix:286-289 | M6 | procedure | prose |
| BF-08 | Wrong design: pause at M1, brainstorm, resume at M2 or hand to feature. | bugfix:252-264 | design wrong | procedure | prose |
| BF-09 | Convention bugs: KG triples are load-bearing at D3. | bugfix:249-250 | D3 | procedure | prose |
| FE-01 | M1 brainstorm in central. Lock the contract with the user before the brief. Switch recipe before dispatch if mistyped. | feature:173-207, feature:417-421 | M1 | procedure | prose |
| FE-02 **[3+]** | Brainstorm variant: beadpowers when design lands as beads, superpowers for docs/ spec. Prefer beadpowers on a tie. | feature:183-190, feature:397-413, bugfix:256-261, research:342-347, cmd/wab:132-134 | design needed | procedure | prose |
| FE-03 | M2: >~3 commits or >~2 service boundaries means plan, docs/plans file, child beads, no mega-worker. | feature:209-238, feature:60-62 | multi-task | procedure | prose |
| FE-04 | M3 test pins contract, not implementation. Confirm expected failure. Fix a mis-RED before commit. | feature:251-271, feature:448-454 | M3 | procedure | prose |
| FE-05 | M4: scope to the test, all contract tests GREEN, RED commit precedes GREEN commit in log. | feature:282-300, feature:362-368 | M4 | procedure | prose |
| FE-06 | M5 negative cases + real integration test. No mocking the boundary. Skipping needs a surfaced reason. | feature:302-352, feature:429-434, feature:455-459 | M5 | procedure | prose |
| FE-07 | D3 drawer names WHAT LANDED, covered and uncovered failure surfaces. | feature:389-395 | D3 | procedure | prose |
| FE-08 | Plan only the bead's contract. File follow-ups for the rest. | feature:442-447 | M1 | procedure | prose |
| RF-01 | Refactor + behavior change: split into two beads. | refactor:53-58, refactor:401-406 | scope | procedure | prose |
| RF-02 | Removal goes to cleanup, not refactor. | refactor:59-61 | scope | procedure | prose |
| RF-03 | Read the original design decision before M1. Invariant gone means split. | refactor:127-132 | after A1 | procedure | prose |
| RF-04 | One worker covers M1-M4 in a single dispatch. | refactor:136-154 | middle | procedure | prose |
| RF-05 | M1 states in-scope, unchanged contract, target shape, existing tests. Escalate if not statable. | refactor:156-183 | M1 | procedure | prose |
| RF-06 | M2 characterization tests GREEN on first run, behavior-pinning, committed separately. | refactor:185-230, refactor:387-394, refactor:420-425 | M2 | procedure | prose |
| RF-07 | Use ast-grep if installed (never `sg`). Otherwise manual + one-line nudge. Loom doesn't install it. | refactor:238-252, cleanup:184-194 | restructure / hunt | nudge | prose |
| RF-08 | Run tests every meaningful step. Commit small. | refactor:254-263, refactor:99-101 | M3 | procedure | prose |
| RF-09 **[3+]** | No "while I'm here" edits. File follow-up beads. | refactor:264-269, refactor:407-411, cleanup:257-261, cleanup:368-372, docs:243-248, docs:396-401, bugfix:190-191, research:283-285 | any middle | invariant | prose |
| RF-10 | No test edits during M3. Stop at first RED and investigate. | refactor:270-282, refactor:395-400 | test fails | block (stated) | prose |
| RF-11 | M4 suite passes unchanged and test diff is empty or mechanical. Otherwise escalate, don't commit. | refactor:284-309 | M4 | block (stated) | prose |
| RF-12 | Phase B: state test-diff size explicitly. Surface large test diffs loudly. | refactor:318-324 | phase B | procedure | prose |
| RF-13 | D3 drawer: before/after shape, preserved list, characterization fingerprint, `derived-from` triples. | refactor:346-358 | D3 | procedure | prose |
| RF-14 | Bug surfaced: default split. Fix in scope only if unavoidable and named in M1. | refactor:360-383, refactor:412-419 | bug found | procedure | prose |
| RS-01 | Skip recipe for a single-tool-call lookup. | research:46-50 | quick question | procedure | prose |
| RS-02 | One worker covers M1-M5. Central doesn't search or fetch itself. | research:118-128, research:140-144 | middle | procedure | prose |
| RS-03 | M1 question in 1-2 sentences, else split. Return it for confirmation before M1.5. | research:146-164, cmd/research:18-20 | M1 | procedure | prose |
| RS-04 | M1.5 decompose across five axis pairs. | research:166-185, research:359-363 | M1.5 | procedure | prose |
| RS-05 | M2 internal sources in order, keep verbatim quotes, jump to M4 if answered. | research:187-217, research:364-369 | M2 | procedure | prose |
| RS-06 | M3 only if needed: context7 first, web with year filter, record URL+date. | research:219-240, research:384-386 | M3 | procedure | prose |
| RS-07 | M4 synthesis in drawer shape, answer first, one drawer per decision. | research:242-260 | M4 | procedure | prose |
| RS-08 | M5 returns drawer/KG/follow-ups/remember drafts. Central files them at phase D. | research:262-295 | M5 | procedure | prose |
| RS-09 | M5 drafts with drawer-author + kg-extractor. File the drawer BEFORE D3. | cmd/research:22-24, research:333-336 | M5 | procedure | prose |
| RS-10 | Phase B round-trips filed drawer and KG triples. | research:297-310 | phase B | procedure | mempalace_get_drawer / kg_query |
| RS-11 | Research is no-code. Implementation goes to a sibling bead. | research:379-383 | code appears | procedure | prose |
| RS-12 | Wrong question: pause at M2/M4, brainstorm, resume or split. | research:340-351 | question wrong | procedure | prose |
| CL-01 | Unscoped cleanup: `bd orphans` + `bd stale` before M1. | cleanup:49-53, cleanup:165-166 | before M1 | procedure | prose |
| CL-02 | Public-contract removal: split feature (deprecate) then cleanup. | cleanup:62-66 | scope | procedure | prose |
| CL-03 | M1 lists what is removed and what isn't, at path/symbol level. | cleanup:149-174 | M1 | procedure | prose |
| CL-04 | Reference count far above expectation: stop-and-report. | cleanup:167-170 | M1 | block (stated) | prose |
| CL-05 | M2 orphan hunt BEFORE delete across docs/configs/hooks/symlinks/generated/commands/adjacent repos. A kill-list ~2x the estimate means stop-and-report. | cleanup:176-239, cleanup:354-360, cleanup:381-386 | M2 | procedure | prose |
| CL-06 | M3 one atomic commit with all references. `git rm`. install.sh change in a separate commit. | cleanup:241-261, cleanup:361-367 | M3 | invariant | prose |
| CL-07 | M4: full suite, targeted smoke, zero-hit grep outside the diff. | cleanup:263-287, cleanup:373-380 | M4 | procedure | prose |
| CL-08 | Phase B re-scan `bd orphans`/`bd stale`. New hits become new beads. | cleanup:296-300 | phase B | procedure | prose |
| CL-09 | D3 drawer: removed set, why dead, kill-list size, hunt method. | cleanup:319-333 | D3 | procedure | prose |
| CL-10 | Cleanup needs a refactor or bug fix: block via `bd dep` or split. | cleanup:335-350 | M2 finding | procedure | prose |
| DC-01 | "Document our decision" goes to research. A tracked file is docs. | docs:18-24, docs:62-64 | routing | procedure | prose |
| DC-02 | A single-edit typo is too small for the recipe. Fix it inline. | docs:65-67 | tiny change | procedure | prose |
| DC-03 | Changing code to match the doc means re-pick the recipe. | docs:68-70 | code change | procedure | prose |
| DC-04 | One worker covers M1-M5 in a single dispatch. | docs:143-157 | middle | procedure | prose |
| DC-05 | Central pastes 2-3 verbatim sibling paragraphs with provenance into the brief's Voice field. | docs:159-180, docs:224-228 | brief | procedure | prose |
| DC-06 | M1 states one falsifiable gap. Several gaps means stop-and-report to split. | docs:182-199 | M1 | procedure | prose |
| DC-07 | M2 samples 2-3 sibling docs. Drift repair matches the target doc. | docs:201-228, docs:391-395 | M2 | procedure | prose |
| DC-08 | M3: structure first, minimal drift surgery, runnable examples, no lazy placeholders. | docs:230-255 | M3 | procedure | prose |
| DC-09 | M4: run commands, check names and links, fix don't loosen, code bug means stop-and-report, return a log. | docs:257-298, docs:384-390, docs:402-412 | M4 | procedure | prose |
| DC-10 | M5 drawer only when the doc encodes a decision. Link doc and drawer both ways. | docs:300-327, docs:413-417 | M5 | procedure | prose |
| DC-11 | Phase B: render check, run examples as a sequence, link check, diff matches gap. | docs:329-349 | phase B | procedure | prose |
| DC-12 | D3 closing drawer optional for docs. Diary still recommended. | docs:374-380 | D3 | procedure | prose |

Row count: 156 (46 marked [3+]).

### 1. Names stale machinery

Commands run (in /home/fkberthold/repos/loom):
- `test -e` loop over every named path
- `ls hooks/ plugin/checks/ plugin/bin plugin/skills plugin/commands`
- `ls ~/.claude/` and `ls ~/.claude/scripts/`
- `grep -rln -e "stage=close" -e "stage=claim" plugin hooks lib scripts`
- `grep -n "Worker-brief template\|central agent briefs a worker" skills/bead-lifecycle-shell/SKILL.md`
- `find ~/.claude -path '*beadpowers*' -name SKILL.md`

Results:

1. **Every `~/.claude/scripts/<x>` path resolves nowhere on this machine.** `ls ~/.claude/scripts/` gives `No such file or directory`, and `which workflow-state loom-seam-scan` gives `not found`. That covers workflow-state (shell:47,69; recipe stage tables; cmd/wab:175), loom-seam-scan (shell:206), loom-claim-provenance (shell:442, dm:377), loom-fanout-detect (dm:133,142; cmd/wab:16), loom-stage-spend (dm:182), loom-docs-serving-check (shell:676-677) and statusline.sh (cleanup:275). The repo copies do exist under `scripts/`. `plugin/bin` holds only `loom` and `loom-hook-report`. I think the plugin port dropped the `~/.claude/scripts` symlink install, so the prose now names an install layout that isn't there.
2. **`~/.claude/agents/bug-family-researcher.md`** (shell:171) and `drawer-author.md` (shell:765) don't exist either. `ls ~/.claude/agents/` gives `No such file or directory`. The repo has them at `agents/`.
3. **"The PreToolUse hook on `bd update --claim` automatically dispatches the `bug-family-researcher` subagent"** (shell:169-173). The phase-ownership table repeats it as "auto-dispatched by the `bd update --claim` PreToolUse hook" (shell:463-464). `hooks/bd-claim-research.sh` gives MISS. `plugin/checks/30-memory-claim.py:62-63` only prints a reminder line ("dispatch the bug-family-researcher agent"). shell:181-184 itself says the hook was retired.
4. **"Hooks reliably write `stage=claim` … and `stage=close`"** (shell:72-73, 83, 86). The D2 bullets "(sets stage `close`)" in all six recipes say the same. The grep for writers of `stage=close`/`stage=claim` matches only `lib/tests/loom-stage-spend.test.sh`. No check or hook writes either stage.
5. **`bead-lifecycle-shell § Worker-brief template`** (refactor:141-142, research:140-141, cleanup:139-140, docs:155-157 with fields Subject/Context/Scope/Anti-scope/Voice). The grep for `Worker-brief template` gives rc=1. The shell says templates moved to dispatch-middle (shell:397-409).
6. **`bead-lifecycle-shell § Dispatch discipline — central agent briefs a worker (loom-7p6)`** (refactor:136-137, research:120-121, cleanup:132-134, docs:145-146). That heading doesn't exist (same grep, rc=1). The real heading is "Dispatch discipline — central orchestrates a pipeline (loom-6bv1)" (shell:242).
7. **"see 'What to skip' below"** (shell:748-749). No such section. `grep -n "What to skip"` hits only line 749.
8. **Phase "A3"** (shell:465). No phase A3 is defined.
9. **`beadpowers:brainstorming`** (shell:39; bugfix:258; feature:56,184,402,410; research:52,344; cmd/wab:133). The installed beadpowers ships only `create-beads` and `using-beadpowers`, per `find ~/.claude -path '*beadpowers*' -name SKILL.md`.
10. **cmd/dm:10 "start at the skill's Step 1 (ensure a worktree `frank/<bead>`)"**. dm:284-292 Step 1 is "No shared worktree to set up".
11. **Direct recipe slash commands** `/feature-a-bead`, `/refactor-a-bead`, `/cleanup-a-bead`, `/docs-a-bead` (feature:31, refactor:31, cleanup:34, docs:33, cmd/wab:167-169). `commands/{feature,refactor,cleanup,docs}-a-bead.md` all give MISS. Only bugfix and research have command files. I suspect skill-name slash invocation may still work, but `plugin/skills` holds only `conventions` and `~/.claude/skills` holds no loom recipes. So on this machine none of the six recipe skills may be loadable at all. INFERRED, not tested in a live session.
12. Correctly labelled as retired, with the file confirmed absent: `edit-after-failure-guard` (shell:511-514), `dispatch-nudge` (shell:309-310, dm:23-24), `bd-preflight-docs-strict` (shell:661-662), `bd-claim-research` (shell:183-184). These aren't stale claims.
13. Unnamed live enforcer: `plugin/checks/08-main-checkout-edit-guard.py` refuses central Edit/Write on a source or test file in the main checkout while a bead is in progress. That partly enforces LC-28, but the prose says "this convention carries the rule on its own" (shell:309-310). The check passes docs and markdown, so the docs/research recipes' "no central Edit" rule stays prose only.
14. Named and present: `plugin/checks/32-memory-close.py`, `hooks/pre-push-mkdocs-strict.sh`, `.claude/rules/dispatched-agents.md`, `docs/how-to/recover-from-dispatch-crash.md`, `commands/wrap-up.md`, `commands/cleanup-orphans.md`, `skills/upstream-a-bead`, `skills/session-startup` (steps 1c/6a exist), constitution `canonical_commands.test` (`.claude/project-constitution.md:30-32`), and bd subcommands `preflight`/`orphans`/`stale`/`memories`/`remember`/`comment`/`--append-notes`.

### 2. Contradictions

1. **Shared worktree vs one worktree per agent.**
   - dm:14-15: "Each agent runs in its **OWN `isolation: "worktree"`** — there is NO single shared worktree", and dm:535-537: "DON'T try to force both agents into one shared worktree".
   - bugfix:102-103: "two different, independent dispatched agents in one shared worktree". bugfix:121-122: "in the same worktree". bugfix:181-182: "in the same shared worktree so the committed RED test is on disk".
   - feature:134 "in one shared worktree", feature:152 "in the same worktree", feature:276 "in the same shared worktree".
   - cmd/dm:2 "in one shared worktree" and cmd/dm:23-24 "dispatch the IMPLEMENTER (same worktree) … RED-test-as-file".
   - The bugfix, feature and cmd/dm text also says the implementer inherits "a committed file" (bugfix:109, feature:140), while dm:73-78 relays verbatim content.
2. **Pipeline vs one worker.**
   - shell:244-258 makes the default a test-author then implementer pipeline, superseding "the old loom-yb5 model where one worker covered the full RED→GREEN in a single dispatch" (shell:257-259).
   - refactor:138-139: "briefs ONE worker … covering M1 → M4 in a single dispatch". research:121-123 ("a single worker in one dispatch"), cleanup:134-136 and docs:147-149 say the same.
3. **"Phase B" means two things.**
   - shell:126 and shell:523 define B as verification.
   - shell:467 labels the middle "**B (variable middle):** PIPELINE". research:121 says "phase B is worker territory", cleanup:132 "**Phase B is worker territory.**", docs:146 "Phase B is worker territory".
4. **Central edits during the bead.**
   - shell:260-261: "Do NOT use Edit/Write/MultiEdit yourself between bead-claim and bead-close."
   - shell:420-422: "**Minor polish (≤ 3 lines)** … Central edits in place." feature:163-164 and refactor:149-150 repeat that.
   - Separately, shell:299 says "Pure docs/config/prose edits qualify" for inline, yet docs:147-150 says the docs middle always dispatches ONE worker and "Central does NOT use Edit/Write/MultiEdit".
5. **Who writes `stage=claim`.**
   - shell:72-73: "Hooks reliably write `stage=claim` (on `bd update --claim`)", shell:83: "`claim` (hook-written; verify it stuck)".
   - shell:183-184: "Nothing writes `stage=claim` since loom-ltnw retired the bd-claim-research hook."
6. **bug-family-researcher dispatch.**
   - shell:169-171: "The PreToolUse hook … automatically dispatches the `bug-family-researcher` subagent".
   - shell:181-183: the spine check "reminds you to dispatch the bug-family-researcher agent". cmd/bugfix:14 tells central to dispatch it.
7. **Is phase D mandatory?**
   - shell:34-35: "Activity recipes MUST NOT skip phases A1 … or D (capture)".
   - shell:51-53: light mode makes "Phase D (capture) stays recommended, not mandatory". docs:376 says "the closing drawer is OPTIONAL". shell:712-713 lets a close skip capture with "Memory: nothing to save".
8. **Seam-scan dispatch: mandatory or advisory?**
   - shell:220-221: "**When N > 0, mandatorily invoke `superpowers:dispatching-parallel-agents`**".
   - shell:229-230: "trust your judgment … the value of the scan is the ritualized prompt, not a hard gate."
   - Two detectors also answer the same question. Seam-scan extracts path tokens from prose (shell:225-227). `loom-fanout-detect` uses `Files:` lines (dm:131-134, cmd/wab:16-21).
9. **Research filing order.**
   - research:265-273: the worker returns drafts and "the actual `mempalace_add_drawer` call belongs to central at phase D".
   - research:302-303: phase B checks "Did M5 actually file the drawer?" (B runs before D). research:334: "the drawer was already filed at M5". cmd/research:24: "file it BEFORE phase D3".
   - Who drafts also differs. cmd/research:22-23 has central "dispatch `drawer-author` and `kg-relationship-extractor`" at M5. research:270-277 has the worker invoke them inside its session.
10. **Research M1 confirmer.** research:161-164 has the worker return the question "to central". cmd/research:18-19 says "state the operational question … to the user BEFORE searching".
11. **Docs M5 filer.** docs:303-305 says "instruct the worker to file a decision drawer". shell:475-478 and LC-67 say drafting is subagent work but central files through MemPalace MCP.
12. **Feature stage timing.** feature:88 writes `designing` on "Entering step M1". feature:204 says "When the contract is locked, set stage `designing`", which is the end of M1. feature:91-92 names `red`/`green`, while bugfix:70-71 and shell:90 name `tdd-red`/`tdd-green` for the same step.
13. **Code review.** shell:581-584 says invoke requesting-code-review after each task, "For single-task work, run code review once here" (unconditional). dm:356-358 makes the verifier "Optional in v1; skip for small middles".
14. **Feature plan location vs project rule** (outside the file set, noted for completeness). feature:188-190 and feature:220-221 write a design or plan in `docs/` (`docs/plans/<bead-id>-<slug>.md`). `.claude/rules/loom-conventions.md` says "Don't write a spec file and point a bead at it." Also, every recipe's C2 "Co-author trailer" (shell:592-593 etc.) conflicts with the user's global "Neither trailer" rule.

### 3. Stored state

Every one of these reads or writes `<project>/.claude/workflow-state.json` through `workflow-state` (`lib/workflow-state.sh:346` lists the fields: mode, activity, bead, stage, parallel_candidates, dispatch, dispatched, inline, stage_spend, updated).

- **`stage`** (LC-14/15/16/17, all six recipe stage tables). bd and git can mostly derive it. `bd show` status covers claimed/in_progress/closed. Branch existence and `git log` cover the rest: a RED-only commit means tdd-red done, a GREEN commit means tdd-green, a merge into main means commit/merge done. The transcript shows the last recipe Skill or Agent call. Two signs the stored copy is weak. Nothing writes `claim`/`close` (stale item 4). Workers are told to write stages "inside the worktree" (bugfix:139-140, feature:170-171, refactor:152-154, docs:152-153), which writes the worktree's own `.claude/workflow-state.json`, so central's statusline never sees them. INFERRED from the path resolution in `workflow-state` (cwd-relative), not tested.
- **`bead`**. bd can derive it: `bd list --status=in_progress`. `plugin/checks/08-main-checkout-edit-guard.py:17-19` already falls back to that list and uses the stored bead only to pick among in-progress ones.
- **`dispatch` (`worker` / `inline:<reason>`)** and the `dispatched`/`inline` counters (shell:306-310). The transcript can derive the choice (Agent calls between claim and close) and so can git (`worktree-agent-*` branches merged for the bead). Only the inline *reason* is new information, and it could go in the bead's close reason or notes. The prose says "No hook reads the field". `scripts/statusline.sh:75,128` does read it.
- **`parallel_candidates`** (shell:209-212, written by loom-seam-scan, read by statusline `PAR:N`). It can be recomputed from `bd ready --json --limit 0` at any time, and the stored copy goes stale as soon as a sibling is claimed.
- **`updated`** (staleness timer, shell:74-76, shell:94-97). Derivable from the last `bd` update time or the last commit/tool-call timestamp in the transcript.
- **`stage_spend`** (loom-stage-spend telemetry, shell:327-330, dm:182). The prose describes it as a reader of per-stage spend, which I think comes from transcripts already. It depends on `stage` being right, so it inherits the stage problems above. INFERRED.
- **`mode`** is read from `<project>/.claude/workflow.json` (shell:44-47). That's config, not derivable state, so it reasonably stays stored.
- **Seam-scan skip note, A2-skip note** (shell:198, shell:233-234) live in the closing drawer, which is MemPalace and fine as-is.

## Appendix B

## Process rules, set B (audit / upstream / adopt / docs-scaffold / mine-history + 9 commands)

Processed: 5658 of 5658 lines (all 14 files read in full).

File key (used in the location column):

- `ap` = skills/audit-project/SKILL.md
- `apc` = commands/audit-project.md
- `up` = skills/upstream-a-bead/SKILL.md
- `upc` = commands/upstream-a-bead.md
- `ad` = skills/loom-adopt/SKILL.md
- `ds` = skills/docs-scaffold/SKILL.md
- `dsc` = commands/docs-scaffold.md
- `mh` = skills/loom-mine-history/SKILL.md
- `mhc` = commands/loom-mine-history.md
- `clu` = commands/check-loom-upstream.md
- `cup` = commands/check-upstream-prs.md
- `co` = commands/cleanup-orphans.md
- `gc` = commands/loom-upstream-gc.md
- `li` = commands/lineage.md

**(3+)** after an id marks a rule stated in 3 or more places.

### Rules table

| id | statement (one line) | file:line | trigger | kind | enforced-by named in text |
|---|---|---|---|---|---|
| X-01 (3+) | Every one of these 9 commands is user-invoked only, never model-invoked | apc:3, upc:3, clu:3, cup:3, co:3, gc:3, mhc:3, dsc:3, li:3 | any agent wanting to run the command | invariant | `disable-model-invocation: true` frontmatter |
| AU-01 (3+) | The audit is manual-only; session-startup, recipes and hooks never suggest or run it | ap:3, ap:41-45, apc:2, apc:90-93, ad:53-55 | session start, recipe steps | invariant | `disable-model-invocation: true` (apc:3) |
| AU-02 | Don't run the audit mid-task in another claimed bead | ap:60-61 | bead in progress | procedure | prose |
| AU-03 | For a single-fact question, check directly rather than run the full audit | ap:65-66 | user asks one fact | procedure | prose |
| AU-04 (3+) | Default mode is `--check=all` when `.beads/` + a Diataxis quadrant exist, else `--check=onboarding` | ap:75-76, ap:290-294, ap:392-398 | no `--check` flag | procedure | prose |
| AU-05 (3+) | `--check=tree-sitter`, `constitution` and `drift` run alone and are not part of `--check=all` | ap:77-84, ap:113-118, ap:1305-1309, ap:2166-2167, ap:2391-2392 | flag parse | procedure | prose |
| AU-06 | Run `loom-audit-resolve` first and consume its output, never re-derive root/wing by hand | ap:305-325 | Step 1 | procedure | `~/.claude/scripts/loom-audit-resolve`, `lib/tests/loom-audit-resolve.test.sh` |
| AU-07 (3+) | Root precedence: `--root`, then git toplevel, then cwd | ap:263-265, ap:329-335, apc:41-43, ds:52-59, ds:72-78, ad:81-85, mhc:29-30, mhc:70 | Step 1 / M1 | procedure | `loom-audit-resolve` (ap:306) |
| AU-08 (3+) | Wing precedence: `--wing`, `mempalace.yaml`, constitution `wing:`, then root basename | ap:268-279, ap:341-357, apc:44-47, ad:86-88, mh:53, mh:69-71, mhc:30-31, mhc:71-72 | wing resolution | procedure | `lib/loom-wing-resolve.sh` (ap:270, ap:342) |
| AU-09 (3+) | Don't hardcode loom's primitive set; skip any class whose dir is absent | ap:386-390, ap:1010-1012, ap:1085-1086, ap:1130-1131, ap:1175-1179 | Checks 1-4 | procedure | prose |
| AU-10 | When `docs/` is generated, skip docs/ paths in Checks 1,2,3,5, skip Check 4, emit `[DOC SKIP][GENERATED]`, keep README in scope | ap:408-441, ap:966-970 | `docs_generated=true` | procedure | `lib/docs-generated.sh` |
| AU-11 (3+) | Under `docs/.no-diataxis` skip Checks 4 and 6, still run 1,2,3,5 | ap:400-406, ap:984-987, ap:1160-1163, ap:1258-1263 | opt-out marker present | procedure | prose |
| AU-12 | Wing-variant WARN only when wing auto-detected and a variant holds more drawers; emit before Step 2, don't block; skip if `--wing` given | ap:443-489 | auto-detected wing | nudge | `mempalace_list_wings` |
| AU-13 | Read prior `last_synced` (legacy `hash=`/`date=` fallback) before Step 1c rewrites the stamp | ap:103-109, ap:491-524 | every invocation | procedure | prose (sed snippet) |
| AU-14 (3+) | Every invocation records a CHECK (`last_checked`) without `--synced`, no guest gate, log `[CHECK]` | ap:526-605, ap:2675-2679 | every invocation | procedure | `scripts/loom-sync-stamp`, `scripts/loom-convention-manifest`, `lib/tests/loom-sync-stamp.test.sh` |
| AU-15 (3+) | `last_synced` is written only by `--apply-drift` when N>=1 applied; zero applied never restamps | ap:551, ap:1336-1342, ap:1858-1910, ap:2680-2686 | `--apply-drift` result | invariant | `scripts/loom-sync-stamp --synced`, `plugin/checks/60-constitution-health.py` |
| AU-16 | Opting out of the drift nudge is `LOOM_DRIFT_NUDGE_SKIP=1` only, never inferred from skips | ap:1912-1916 | user rejects all drift items | invariant | `plugin/checks/60-constitution-health.py` (env read at :138) |
| AU-17 | Dispatch `project-onboarder` with root + wing (unless `--check=docs`), wait, show report verbatim | ap:607-614, apc:54-59 | Step 2 | procedure | `agents/project-onboarder.md` |
| AU-18 | Read `.claude/loom-audit-state.json` at Step 2 start and downgrade memo'd checks to PASS; gitignore it on first audit | ap:891-922 | Step 2 | procedure | prose |
| AU-19 | Item 13 is an INFO handoff; never write `.beads/preflight.template` or a config field | ap:657-689 | language is not go | invariant | prose |
| AU-20 | Item 14: solo workspace + bare `bd dolt push` in CLAUDE.md → rewrite to the loom-hsb guard verbatim without asking, then report | ap:691-739 | WARN from onboarder | procedure | prose |
| AU-21 | Item 15: label every regex match `upstream:loom` without asking, then report the undo | ap:741-800 | INFO from onboarder | procedure | prose |
| AU-22 | Item 21 `.deploy`: detect a candidate, then ask (accept / cmd / none / skip); `none` writes `""`, `skip` writes a memo; never write workflow.json here | ap:808-889, ap:2058 | `.deploy` absent | block (ask) | `lib/workflow-config.sh`, `lib/tests/workflow-config-deploy.test.sh` |
| AU-23 | Docs scope is README.* + `docs/**/*.md`; AGENTS/CLAUDE/GEMINI.md excluded; bd from `<root>`, search filtered by wing | ap:946-979 | Step 3 | procedure | prose |
| AU-24 | No in-scope doc files → one skip line, go to Step 4 | ap:981-984 | no docs/README | procedure | prose |
| AU-25 | Tag cardinality `[TRIVIAL]` only for a single unambiguous numeral swap | ap:1014-1036 | Check 1 mismatch | invariant | prose |
| AU-26 | Bead-id citations go through `lib/bd-id-extract.sh`; never write ad-hoc regexes | ap:1042-1063 | Check 2 | procedure | `lib/bd-id-extract.sh` |
| AU-27 | Dead bead-id is `[TRIVIAL]` only when the supersedes chain yields exactly one id | ap:1097-1114 | Check 2 | invariant | prose |
| AU-28 | Drawer citations: wing-scoped search, then unfiltered fallback, before reporting missing | ap:1074-1081, ap:1243-1248 | Checks 2, 5 | procedure | `mempalace_search` |
| AU-29 | Check 4 delegates to `loom-docs-catalogue --check` + `loom-docs-gen --check` when the project ships them | ap:1196-1225 | engines present | procedure | `scripts/loom-docs-catalogue`, `scripts/loom-docs-gen` |
| AU-30 | Check 6 compares mkdocs extension names only, fires only with mkdocs.yml and no opt-out, never `[TRIVIAL]` | ap:1256-1301 | mkdocs.yml present | procedure | prose |
| AU-31 | Convention drift: hash against `<loom>` never `<root>`; empty prior = full drift; differ = `git log --since` over templates/ | ap:1303-1371 | `--check=drift` | procedure | `scripts/loom-convention-manifest` |
| AU-32 | Owned-template byte check runs every time Step 3.3 runs, including the equal-hash branch; `[FAIL]` is a loom bug, not queued | ap:119-122, ap:1388-1418 | `--check=drift` | procedure | `scripts/loom-owned-templates --check` |
| AU-33 | Add an `OWNED_TEMPLATES` entry only for a file with no substitutions and a do-not-edit header | ap:1420-1427 | adding owned template | invariant | `scripts/loom-owned-templates` array |
| AU-34 | Step 3.5 runs only with an apply flag, in order onboarding → convention drift → doc drift | ap:1439-1447 | apply flag | procedure | prose |
| AU-35 (3+) | Each in-tree AUTOFIX calls `refuse_if_guest` per item and skips with a note; print-only handoffs skip the gate | ap:1455-1464, ap:1466-1469, ap:1601-1602, ap:1617-1618, ap:1632-1638 | guest mode | block | `lib/refuse-on-guest.sh` |
| AU-36 (3+) | `bd-hooks`: `bd hooks install` then one absorbing commit with `core.hooksPath=/dev/null` | ap:144-147, ap:1466-1479, ap:1981-1985, apc:31-33, apc:85-88 | item 3 MISS + apply-onboarding | procedure | prose |
| AU-37 (3+) | `workflow-json`: write `{"v":1,"mode":<mode>}` (default full), never overwrite an existing file | ap:148-153, ap:260-262, ap:1481-1488, apc:33-34, apc:38-40 | item 4 MISS + apply-onboarding | procedure | prose |
| AU-38 | `gitignore-worktrees`: append `.claude/worktrees/` and `.claude/workflow-state.json`, each idempotently | ap:154-160, ap:1490-1507, apc:33-34 | item 11 | procedure | prose |
| AU-39 | `loom-conventions-pointer`: append the fixed block; skip if already named or CLAUDE.md absent | ap:171-177, ap:1509-1537 | item 24 MISS | procedure | prose |
| AU-40 | `loom-env-block`: overwrite only the two loom env keys, keep the rest, backup once to `.pre-loom.bak` | ap:161-170, ap:1539-1599 | item 16 | procedure | inline python |
| AU-41 | Items 17/18 resolve by printing a handoff; never run `gh auth login` or prune clones in-audit | ap:178-194, ap:1601-1629 | items 17, 18 | procedure | prose |
| AU-42 | Duplicate hook default: `skip-worktree` + local strip + recovery log, auto-applied | ap:195-222, ap:1631-1676 | item 12 WARN | procedure | `find-hook-dups.sh` (detection) |
| AU-43 (3+) | `dedup-hook-commit` never auto-applies; ask all/some with author count, commit only on typed `all` | ap:223-245, ap:638-640, ap:1678-1745, ap:2059-2060 | item 12 WARN | block (ask) | `LOOM_AUDIT_PROMPT_ANSWER` test hook |
| AU-44 (3+) | `.claude/rules/` content is never drafted or applied; only an empty `[HUMAN AUTHOR]` stub or a suggestion | ap:246-255, ap:1995-2010, ap:2095-2099 | item 7 MISS | invariant | prose |
| AU-45 | Untagged items stay in the queue with a one-line skip note | ap:1747-1749, ap:1933-1936 | apply walk | procedure | prose |
| AU-46 (3+) | `--apply-drift`: owned files at live path first, scaffolds to `.claude/loom-templates/` mirror, skill writes `approve` for all, engine refuses a write without one | ap:123-132, ap:1766-1852 | `--apply-drift` | procedure | `scripts/loom-drift-resolve`, `scripts/loom-owned-templates --items`, `lib/tests/loom-drift-resolve.test.sh` |
| AU-47 | Don't skip `--apply-drift` when the manifest is clean but an owned file drifted | ap:1759-1764 | clean hash | invariant | prose |
| AU-48 | `--apply-trivial`: re-read before each Edit; skip if the text drifted | ap:1918-1936 | `[TRIVIAL]` item | procedure | prose |
| AU-49 (3+) | Apply leaves git dirty and doesn't commit (bd-hooks excepted), run tests or retry | ap:1977-1991, ap:2327-2330, apc:83-88, ad:380-382 | apply step | invariant | prose |
| AU-50 (3+) | Apply flags never touch WARN items (exceptions named: 13, 17, 18) | ap:255-259, ap:1992-1994, apc:37 | WARN item | invariant | prose |
| AU-51 | Present one combined report with the fixed sections and a top-3 summary | ap:2012-2042 | Step 4 | procedure | prose |
| AU-52 | Apply each remaining gap, then report it as Item / Applied / Assumed; only three rows ask first | ap:2044-2067 | Step 4 | procedure | prose |
| AU-53 (3+) | A user-approval gate is a conversational pause; after the prompt STOP, call no tool until a named answer; `--dangerously-skip-permissions` doesn't answer it | ap:2069-2093, ap:1713-1715, ap:2296-2302, apc:68-77, ad:376-379 | any ask | block | prose |
| AU-54 | Findings drawer goes to `<wing>/decisions` only, titled `Project audit: …`; a stop-hook auto-file must use the same room | ap:2101-2136 | WARN/MISS/DOC FIX present | procedure | "MemPalace stop-hook" (ap:2124) |
| AU-55 (3+) | Mine history only with `--mine-history`; otherwise just flag the count | ap:280-288, ap:2138-2145, apc:48-52 | audit end | invariant | `~/.claude/scripts/loom-mine-history --dry-run` |
| AU-56 | Constitution detection never invents a value; undetected stays `""`/`[]`; forbidden/bypass are not detected | ap:2183-2239 | Step 7a | invariant | prose |
| AU-57 | Write detected constitution fields unasked; ask `forbidden:` then `bypass_patterns:` one at a time with a proposal | ap:85-93, ap:2250-2306, apc:12-15 | `--check=constitution` | block (ask) | `LOOM_AUDIT_PROMPT_ANSWER` |
| AU-58 (3+) | Constitution file written UNSTAGED; prose body is a `[HUMAN AUTHOR]` stub, never agent-authored | ap:91-96, ap:2308-2330, apc:16-19 | Step 7d | invariant | prose |
| AU-59 | Mirror the constitution to `<wing>/decisions` and add `uses_*` KG triples | ap:2332-2351, apc:16-18 | Step 7e | procedure | `mempalace_add_drawer`, `mempalace_kg_add` |
| AU-60 (3+) | Re-run: ask per drifted field one at a time; never overwrite prose; no drift = no write | ap:94-97, ap:2353-2384, apc:19-21 | constitution exists | block (ask) | prose |
| AU-61 | Tree-sitter: WARN on `grammar.js` without `tree-sitter.json`; never auto-run `tree-sitter init` | ap:77-84, ap:2386-2471 | grammar.js found | nudge | prose |
| AU-62 | `script/` gaps: scaffold missing scripts as verbatim `exit 2` stubs, ungated, never wire them; memo suppresses | ap:2477-2572, ap:2616-2625 | item 23 | procedure | `templates/scripts/` |
| AU-63 | Migrate `.deploy` into an empty `canonical_commands.deploy`, ungated; never overwrite a set value | ap:2574-2614 | MIGRATE candidate | procedure | `lib/workflow-config.sh`, `lib/loom-script-resolve.sh` |
| AU-64 | Cap output at 250 onboarding + 250 drift lines, then a truncation line | ap:2705-2709 | large report | invariant | prose |
| AU-65 | Never run `bd init`; item 2 stays in the queue | ap:246, ap:2687-2689, apc:35 | item 2 MISS | invariant | prose |
| AU-66 | Never create the MemPalace wing; item 5 stays in the queue | ap:246-247, ap:2690-2693, apc:35-36 | item 5 MISS | invariant | prose |
| AU-67 | When docs disagree with system/beads/palace, the fix is always to the docs | ap:33-39, ap:2732-2736 | any drift item | invariant | prose |
| AU-68 | Audit never modifies bead state | ap:2703-2704 | always | invariant | prose |
| AU-69 | Per approved item: generate fix from template, preview, then write | apc:79-81 | user approves | procedure | prose |
| UP-01 (3+) | Use this recipe only when the fix can't land locally; otherwise switch recipe before dispatch | up:30-32, up:44-48, up:244-247, up:634-640, upc:128-130 | bead picked | procedure | prose |
| UP-02 | Skip for a same-user sibling project and for mid-task recovery | up:49-51, up:58-59 | bead picked | procedure | prose |
| UP-03 | Mode `off` refuses; `light` may merge drafts but keeps the M6 gate | up:61-77 | workflow.json mode | procedure | `bead-lifecycle-shell` |
| UP-04 (3+) | Write `stage=<x>` via workflow-state at each M-step boundary | up:79-99, up:183-184, up:249, up:257, up:299, up:346, up:383, up:438, up:472 | step entry | procedure | `~/.claude/scripts/workflow-state` |
| UP-05 | No bead id given: list open `upstream:work` with `--limit 0`, take top priority, say which, claim | upc:101-106 | no argument | procedure | prose |
| UP-06 | A1 runs three searches; a sibling contribution means restate the lane before going deep | up:105-132, upc:101-103 | phase A1 | procedure | `mempalace_search`, `mempalace_kg_query` |
| UP-07 | A2: claim, worktree `frank/<bead>`; upstream clone lives only in `~/.loom/upstream/` | up:122-126 | phase A2 | procedure | prose |
| UP-08 (3+) | Central locks contract (symptom/diagnosis/fix) and lane before dispatch; the upstream tree decides the lane; announce it | up:138-140, up:188-226, up:249-253, up:610-615, upc:108-113 | M1 | block | prose |
| UP-09 (3+) | Decide the prose-only modifier at M1; RED/GREEN become a before/after grep | up:228-242, up:306-314, up:372-379, up:403-409 | no upstream test harness | procedure | prose |
| UP-10 | Default one worker for M2-M5; inline escape when loom side has no code and upstream change is prose; record `dispatch=inline:<reason>` | up:136-175 | after M1 | nudge | `workflow-state` |
| UP-11 | After M5: clean → M6; ≤3-line polish → central edits; substantive → fresh worker | up:177-180, up:460-464 | worker returns | procedure | prose |
| UP-12 | The brief carries the lane verbatim and the worker doesn't re-decide it | up:182-186 | brief writing | invariant | prose |
| UP-13 (3+) | M2: reuse clone if present, confirm canonical owner, refuse on dirty/unpushed (no auto-stash), fork-detect for PR lane, `gh auth status`; proceed only if all pass | up:255-292, up:616-620, up:647-655 | M2 | block | `lib/loom-upstream.sh` (up:681-683) |
| UP-14 | M3: RED test in upstream clone with native command, branch `loom-<id>`, commit before GREEN; STOP on unexpected failure | up:294-340 | M3, PR lane | procedure | prose |
| UP-15 | M4: minimal fix, full upstream suite green, adapt to CONTRIBUTING first; STOP if non-trivial | up:342-379 | M4 | procedure | prose |
| UP-16 | M5: drafts in `/tmp`, scrub private names/hosts/IDs (bead ids OK), return paths + redaction table incl. unsure rows | up:381-434, up:621-625 | M5 | procedure | prose |
| UP-17 (3+) | M6: show only the redaction table with calls, one question; no M7 without a yes; mandatory in every mode | up:68-69, up:74, up:436-464, up:626-628, upc:115-120 | M6 | block | prose |
| UP-18 | A correction that says the contract was wrong sends you back to M1 | up:466-468 | M6 correction | procedure | prose |
| UP-19 | M7 files in order; push only to the `fork` remote, never `origin` | up:470-489, up:641-646 | M7 | procedure | prose |
| UP-20 | Spawn the watch-bead (title, task, P3, `upstream:watch`, URLs) and block it on the work-bead | up:491-508, up:629-633 | M7 | procedure | prose |
| UP-21 | Phase B adds gh issue/PR, watch-bead and RED-before-GREEN checks, stated with evidence before C | up:510-533 | phase B | procedure | prose |
| UP-22 | C2 commit names upstream, lane, PR URL, watch-bead, drawer, and a co-author trailer | up:541-546 | phase C2 | procedure | prose |
| UP-23 | C3: `git merge --no-ff`, no loom PR, one-line report | up:547-551 | phase C3 | procedure | prose |
| UP-24 | D1/D2: `bd preflight`, `bd close`, `bd dolt push` if remote, `git push` | up:555-558 | phase D | procedure | prose |
| UP-25 | D3: parallel `drawer-author` + `kg-relationship-extractor`, review before filing; drawer has 4 named sections; 3 KG triples | up:562-582, up:693-697, upc:122-126 | phase D3 | procedure | agents named |
| UP-26 | When both lanes tempt, take `--issue-only` and file a follow-up | up:602-606 | M1 tie | procedure | prose |
| AD-00 | loom-adopt is unreturned and not available; `loom adopt` CLI is a different thing | ad:3, ad:8-11, ad:409-411 | any invocation | invariant | prose |
| AD-01 | Explicit only, never auto-suggested | ad:52-55 | — | invariant | prose |
| AD-02 | Skip for a single phase, mid-task, or a non-loom target | ad:68-77 | invocation | procedure | prose |
| AD-03 (3+) | Delegate every phase; never re-implement a primitive or re-enumerate the audit checklist | ad:19-25, ad:34-39, ad:204-209, ad:363-368, ad:399-405 | each phase | invariant | prose |
| AD-04 (3+) | Build the phase list from presence probes; a missing primitive skips with a logged reason, never errors | ad:40-45, ad:116-152, ad:373-375 | run start | procedure | presence probes (ad:123-140) |
| AD-05 | P1 before P4 and P5; P2/P3 order-free | ad:102-106, ad:227-228 | ordering | invariant | prose |
| AD-06 (3+) | Announce/run/show/proceed per phase; no confirm beat between phases; add no gate | ad:46-50, ad:154-191, ad:188-191 | each phase | procedure | prose |
| AD-07 | P1 refusal stops the whole run | ad:211-212 | audit refuses | block | prose |
| AD-08 | P3 refusals are relayed as the outcome, not errors | ad:238-241 | docs-scaffold refuses | procedure | prose |
| AD-09 | Thread the wing P1 resolves into P4 and P5 | ad:207-209, ad:247-248 | after P1 | procedure | prose |
| AD-10 | Record per-phase outcome + mine watermark in `.claude/loom-adopt-state.json`; `--resume` jumps to the unfinished phase | ad:91-98, ad:286-319 | interruption | procedure | prose |
| AD-11 | Close with the 5-section adoption report | ad:321-359 | run end | procedure | prose |
| DS-01 (3+) | docs-scaffold is manual-only; onboarder only reports and names it | ds:3, ds:21-25, dsc:155-156, dsc:189-193, ad:53-55 | — | invariant | `disable-model-invocation: true` |
| DS-02 | Step 0: `refuse_if_guest docs-scaffold`; stop on exit 1 | dsc:165-171 | guest mode | block | `lib/refuse-on-guest.sh` |
| DS-03 (3+) | Refuse without `.claude/workflow.json` and point at `/audit-project` | ds:37-38, ds:90-99, dsc:173-176 | not loom-managed | block | prose |
| DS-04 | Refuse on `<dir>/.no-diataxis` | ds:17-19, ds:39-40, ds:128-137 | opt-out present | block | prose |
| DS-05 | Refuse on a generated docs tree with `[SCAFFOLD SKIP][GENERATED]` | ds:41-44, ds:139-161 | generated docs | block | `lib/docs-generated.sh` |
| DS-06 | Scaffold catalog pages only for present primitive types; drop their nav and index rows | ds:112-122, ds:260-272, ds:319-322 | M2 | procedure | prose |
| DS-07 | Use detected `project_name`/`repo_url` unconfirmed; ask `short_description`; ask `repo_url` with no remote; no placeholders | ds:188-213 | M4 | block (ask) | prose |
| DS-08 (3+) | Write only `[NEW]` files; never overwrite; no per-file question | ds:15-18, ds:166-186, ds:225-242, ds:326-328, dsc:182-186 | M5/M6 | invariant | prose |
| DS-09 | Report a differing mkdocs.yml or docs.yml, don't refuse | ds:244-248 | M5 | nudge | prose |
| DS-10 | Substitute with plain `sed` only | ds:279-284 | M6 | procedure | prose |
| DS-11 | Summary names every left-alone file and dropped catalog page | ds:286-322, dsc:186-187 | M6 end | procedure | prose |
| DS-12 | Never build/serve mkdocs, touch beads/MemPalace, or edit templates | ds:329-339 | always | invariant | prose |
| DS-13 | With `--target`, rewrite `edit_uri` and the workflow path filter; checks run on `<dir>` | ds:60-66, ds:84-88, ds:273-277 | non-default target | procedure | prose |
| MH-01 (3+) | Two-pass cost gate: dry-run first, explicit go-ahead, then the paid pass; silence isn't assent; callers never bypass it | mh:3, mh:45-48, mh:119-153, mh:368-369, mhc:2, mhc:42-46, mhc:95-96, mhc:100-102, ap:2152-2162, ad:49-50, ad:184-186, ad:250-257, ad:369-379 | before paid pass | block | prose |
| MH-02 | Attach a recommendation to the preview (proceed, or smaller `--max-units` with its cost) | mh:132-148 | step 2 | procedure | prose |
| MH-03 (3+) | Read the wing from `<out>/wing`; never re-derive resolution | mh:15-18, mh:54, mh:172, mh:366-367 | filing | invariant | `~/.claude/scripts/loom-mine-history` |
| MH-04 (3+) | Mined drawers go to the project's own `<wing>/decisions`, never loom's wing, never a separate room; provenance as first body line | mh:50-54, mh:219-225, mh:370-373, mhc:10-13, mhc:32-35, mhc:103-107 | filing | invariant | prose |
| MH-05 (3+) | Read `history_mined_through` first; pass `--since-sha` to both passes; empty range → stop | mh:34-38, mh:58-89, mh:104-106, mh:162-163, mhc:36-41, mhc:76-81, mhc:115-118 | step 0 | procedure | `mempalace_kg_query` |
| MH-06 | Empty `drafts.jsonl` → report and stop | mh:194-195 | after real pass | procedure | prose |
| MH-07 (3+) | Filing order is drafts → arcs → triples → watermark, no interleave | mh:199-202, mh:233-234, mh:305-308, mh:374-377, mhc:52-60, mhc:110-114 | step 4 | invariant | prose |
| MH-08 | Dedup-check each draft and arc before adding | mh:210-214, mh:250-251, mhc:52, mhc:108-109 | step 4a/4b | procedure | `mempalace_check_duplicate` |
| MH-09 | Rewrite arc constituents to drawer ids via `ID_MAP`; drop unmapped; don't recluster | mh:237-249, mh:378-381 | step 4b | procedure | prose |
| MH-10 (3+) | Advance watermark only after full filing; invalidate old then add new; skip if unchanged; read `<out>/watermark`, never compute it | mh:269-303, mh:382-392, mhc:61-66, mhc:115-122 | step 4d | invariant | `mempalace_kg_invalidate`, `mempalace_kg_add` |
| MH-11 (3+) | `--resume` reuses the same `$out` and never advances the watermark | mh:39-41, mh:330-362, mh:393-395, mhc:84-88, mhc:123-126 | interrupted run | invariant | prose |
| MH-12 | Forward `--synthesize` through both passes | mh:108-111 | user flag | procedure | prose |
| MH-13 | Close with counts and name the wing | mh:310-328, mhc:65-66 | step 5 | procedure | prose |
| CL-01 | Locate loom via `LOOM_REPO_PATH` (default `$HOME/repos/loom`); never hardcode a user path | clu:11-24 | run start | invariant | prose |
| CL-02 | Candidates = labeled set ∪ keyword-regex set, both `--limit 0` | clu:26-54 | step 1 | procedure | prose |
| CL-03 | Closed loom beads from the last 30 days; fall back to parsing issues.jsonl | clu:56-66 | step 2 | procedure | prose |
| CL-04 | Read-only: never close beads or edit labels | clu:2, clu:121-132 | always | invariant | prose |
| CL-05 | No matches → `## No candidates`, exit 0 | clu:118-119 | empty result | procedure | prose |
| CP-01 (3+) | Auto-close a watch-bead only on MERGED; surface CLOSED/failures; OPEN is a no-op; keep going past failures | cup:2, cup:168-178, cup:180-187, cup:245-263 | sweep | invariant | `lib/tests/check-upstream-prs.test.sh` |
| CP-02 | Watch-bead description carries the PR URL the sweep parses | cup:151-155, cup:165-166 | spawn/sweep | invariant | prose |
| CP-03 | Cadence is wired by the user via the wake-up scheduler | cup:191-194 | scheduling | procedure | prose |
| CO-01 | Run from the main root; `cd` out of an agent worktree first | co:20-22 | start | procedure | "cwd-drift guard" |
| CO-02 | Orphan = dead lock PID, or closed bead + merged branch; prune without asking | co:13-18, co:26-28, co:55-59, co:81-90 | inventory | procedure | prose |
| CO-03 | Commit dirty WIP before `git worktree remove`; `git branch -d` only, never `-D` | co:94-116 | prune | invariant | prose |
| CO-04 | SIGTERM, then SIGKILL only if alive; `bd-post-rewrite` after TaskStop is top priority | co:77-79, co:118-126 | leftover process | procedure | prose |
| CO-05 | Report naming every branch | co:128-139 | after prune | procedure | prose |
| CO-06 | Re-run the step-1 inventory after pruning | co:141-145 | after prune | procedure | prose |
| CO-07 | Never prune an alive + open worktree, the main worktree, or the session's own; listing-only on request | co:147-154 | prune | invariant | prose |
| GC-01 (3+) | Prune a clone only if clean AND unreferenced by an open watch-bead; no per-clone ask, no override flag | gc:2, gc:160-170, gc:178-180, gc:248-301, gc:327-340 | each clone | block | prose |
| GC-02 | Report pruned and refused slugs, naming the gate that fired | gc:303-325 | sweep end | procedure | prose |
| GC-03 | Cache root honors `LOOM_HOME` | gc:184-195 | start | procedure | `lib/loom-upstream.sh` |
| LI-01 | Dispatch `bug-family-researcher` with the topic; return its report verbatim; say "no close prior art" outright | li:136-153 (concat lines; file lines 6-23) | `/lineage <topic>` | procedure | `agents/bug-family-researcher.md` |

Note on line numbers: every location uses the file's own line numbers except where marked "concat". `upc`, `li` and `dsc` were read concatenated. Their own lines are: upc = concat − 93 (so upc:101-106 is file lines 8-13), li = concat − 130, dsc = concat − 153. Rows above that cite `upc:`, `dsc:`, `li:` use the concatenated numbers. Subtract those offsets for the file line. X-01's frontmatter is line 3 of every command file.

Row count: 153 rules (43 marked 3+).

### 1. Names stale machinery

Checked with `test -e` from the repo root, `ls ~/.claude/scripts`, `ls plugin/commands plugin/skills`, and bd `--help`.

- **`~/.claude/scripts/*` is absent on this machine.** `ls -la ~/.claude/scripts` → `No such file or directory`. Repo copies exist under `scripts/`. Named at:
  - `~/.claude/scripts/loom-audit-resolve`: ap:306, apc:46, ad:88
  - `~/.claude/scripts/loom-drift-resolve`: ap:126, ap:1751, ap:1848, ap:2684
  - `~/.claude/scripts/loom-mine-history`: ap:2143, mh:3, mh:99, mh:158, mh:338, mh:400, mhc:17, mhc:132, ad:132, ad:418
  - `~/.claude/scripts/workflow-state`: up:95 (and `workflow-state` at up:160)
- **None of these skills or commands ship in the plugin.** `ls plugin/commands` → `recall.md`. `ls plugin/skills` → `conventions`. `ls ~/.claude/commands` → no such directory. `ls ~/.claude/skills` → only `synced`. So `/audit-project`, `/upstream-a-bead`, `/docs-scaffold`, `/loom-mine-history`, `/check-*`, `/cleanup-orphans`, `/loom-upstream-gc` and `/lineage` have no install path. loom-adopt says so of itself (ad:8-11). The other 13 files don't.
- **`find-hook-dups.sh`** named bare as the detector (ap:221, ap:634). It's `scripts/find-hook-dups.sh`. It exists, but the bare name doesn't resolve from `<root>`.
- **`hooks/*.sh` as loom's hook primitive class.** `ls hooks` → `bd-remember-guest-guard.sh post-rewrite.sh pre-push-mkdocs-strict.sh`. Loom's guards moved to `plugin/checks/NN-*.py` (18 files). The prose still treats `hooks/*.sh` as the source of truth:
  - Check 1 cardinality row ap:1007, Check 3 ap:1135, Check 4 catalog ap:1173
  - docs-scaffold catalog ds:110
  - item-15 keyword regex ap:755, ap:762, plus clu:40, clu:48, clu:71
  On loom itself, "N hooks" claims are counted against 3 files and miss the 18 checks.
- **`hooks/bd-worktree-preseed.sh`** is used as the worked example at clu:86. It was retired in loom-27ft.5 (`test -e` → missing).
- **`/audit-project --apply`** at ad:35, ad:110, ad:195. No `--apply` flag exists. The real flags are `--apply-onboarding`, `--apply-trivial` and `--apply-drift` (ap:123-141).
- **`skills/scripts-scaffold/SKILL.md`** at ad:128, ad:223 → missing. `templates/scripts/` exists, so the P2 probe passes and delegates to a primitive that isn't there. Audit Step 9 (ap:2477) now owns the scaffold.
- **"MemPalace stop-hook" auto-filing** at ap:2124-2130. `plugin/hooks/hooks.json` registers only `SessionStart`, `PreToolUse` and `PostToolUse` (grep for `Stop` → none).
- **`bd list --since=30d`** at clu:61. Running `bd list --since=30d --limit 1` → `Error: unknown flag: --since`. The real flag is `--closed-after`. The text has a fallback (clu:64-66), but the primary command always fails.
- **Onboarder item count.** ap:616 says "enumerates 20 items". `agents/project-onboarder.md` lists 25 (its lines 24-293).
- **docs-scaffold** "10th INFO check" (ds:378). The Diataxis check is onboarder item 8 (`agents/project-onboarder.md:61`).
- **Wing chain "steps 2 or 3"** at ap:445. The chain has four rungs now (ap:344-356), and auto-detect is rungs 2-4.
- These exist and are fine: `scripts/loom-audit-resolve`, `lib/loom-wing-resolve.sh`, `lib/docs-generated.sh`, `scripts/loom-convention-manifest`, `scripts/loom-sync-stamp`, `plugin/checks/60-constitution-health.py`, `lib/bd-id-extract.sh`, `scripts/loom-docs-catalogue`, `scripts/loom-docs-gen`, `scripts/loom-owned-templates`, `scripts/loom-drift-resolve`, `lib/refuse-on-guest.sh`, `lib/workflow-config.sh`, `lib/loom-script-resolve.sh`, `lib/loom-upstream.sh`, `lib/loom-mine-history.sh`, `plugin/checks/12-constitution-enforce.py`, `plugin/checks/06-cwd-drift-guard.py` (the "cwd-drift guard" at co:22), `lib/tests/loom-adopt.test.sh`, `lib/tests/check-upstream-prs.test.sh`, `lib/tests/loom-drift-resolve.test.sh`, `lib/tests/workflow-config-deploy.test.sh`, and `commands/wrap-up.md` (§6 deploy hint at its line 157).

### 2. Contradictions

1. **Default wing spelling.**
   - Basename used verbatim: ap:272-274 "used verbatim (no case-folding, no `_`↔`-` substitution …)". Same at apc:45-47 and ad:87-88.
   - Lowercased with `-`→`_`: ap:351-352 "Basename of the resolved root, lowercased, with `-` turned to `_`". Same at mh:53 and mh:71.
   - mhc:31 says "`-`→`_`" with no lowercasing.
   - ap:445 calls auto-detect "steps 2 or 3" of a chain that now has four rungs.
2. **Constitution fields.**
   - apc:14-15: "confirm each field with the user **one field at a time**".
   - ap:2255: "**Detected fields are written, not confirmed.**" ap:87-90 agrees ("write the detected fields … ask only `forbidden:` and `bypass_patterns:`").
3. **Per-item approval against act-then-report.**
   - Approval first:
     - apc:68-69: "require explicit user approval per item"
     - apc:79-81: "When they approve … preview it, and only then write to disk"
     - ap:30-31: "The user approves fixes per item — nothing is auto-applied unless the user asks"
     - ap:2672: "Does not write to disk without user approval"
     - ap:2696-2697: "the skill emits the suggested-fix line and waits for per-item approval"
   - Act, then report: ap:2044-2046 "For each non-auto-applied gap, apply the suggested fix … then report it". ap:2064: "Everything else is the skill's call."
4. **How many gates.**
   - ap:2055: "Three rows still ask".
   - ap:2077 and ap:2084: "any of the four questions above", "each of the four".
   - The per-field re-run gate at ap:2370 is a fourth ask that the list of three leaves out.
5. **WARN items untouched.**
   - ap:1992-1994: "Does not touch WARN items … apply flags never auto-resolve them". Same at ap:255-257 and apc:37 ("WARN items are never auto-applied").
   - ap:1663: `dedup-hook-skip-worktree` (an item 12 WARN) "is safe to auto-apply on `--apply-onboarding`".
   - ap:712-717: item 14 WARN is rewritten without a question.
   - ap:257-259 lists item 13 as a WARN exception, but ap:665 says item 13 is "INFO/handoff only".
6. **MemPalace writes.**
   - ap:2690: "**Does not write to MemPalace.**"
   - ap:2104-2105 files a findings drawer. ap:2338-2343 calls `mempalace_add_drawer` and `mempalace_kg_add`.
7. **Bead writes and the item 15 gate.**
   - ap:2703: "**Does not modify beads or MemPalace state.**"
   - ap:772: `bd label add <id> upstream:loom` on every match, unasked.
   - clu:108-109 ("item 15's interactive labeling gate") and clu:129-130 ("which has its own y/N/skip gate") describe a gate that ap:787-795 removed.
8. **Commits.**
   - ap:1979-1981: "**Does not commit.** … The `[AUTOFIX:bd-hooks]` recipe is the one exception". ap:2330: "never commit on the user's behalf".
   - ap:1723-1724: `dedup-hook-commit` runs `git commit`.
9. **`/loom-upstream-gc` per-clone ask.**
   - Ask per clone: ap:181-183 "actual removal is per-clone y/N gated", ap:1614 "gates per-clone with y/N", up:686 "interactive prune", gc:353 "(interactive prune slash command)".
   - No ask: gc:178-180 "The per-clone ask in that drawer was retired under loom-42cw", gc:295 "there's no prompt between them and the `rm -rf`".
10. **docs-scaffold approval.**
    - Per-file approval: ad:219-220 "per-file approval-gated, mirroring `docs-scaffold`'s shape", ad:234-235 "per-file preview", ad:306-307 "'exists — identical / would-overwrite' logic".
    - No question: ds:232-233 "There's no per-file question". ds:238-240 says overwriting "is gone".
11. **loom-adopt gating.**
    - No gates: ad:46 "Announce each phase, gate none of them". ad:188: "`loom-adopt` still adds no gate of its own."
    - Gates: ad:366 "This skill sequences and gates between them". ad:403: "only sequencing + gating + reporting".
12. **Mine-history wing resolution.**
    - Don't resolve: mh:17 "Do not duplicate resolution logic here". mh:366: "Do NOT re-implement repo/wing resolution".
    - Resolve: mh:69-71, step 0, "Resolve it the way the wrapper does, through the shared chain in `lib/loom-wing-resolve.sh`". This runs before the wrapper, so `<out>/wing` doesn't exist yet.
13. **Provenance tag.**
    - It's a tag: mh:51-53 "distinguished by the `provenance:mined` tag". mh:327-328: "or by the `provenance:mined` tag". mhc:10-11: "decision drawers tagged `provenance:mined`".
    - It isn't: mh:219-220 "Upstream MemPalace has no tag tool". mhc:34: "(not a tag, since upstream has none …)".
14. **Catalog page paths.**
    - ds:108-109: `docs/reference/commands/index.md` and `docs/reference/agents/index.md`.
    - ap:1171-1172: `docs/reference/slash-commands/index.md` and `docs/reference/subagents/index.md`.
    - So a scaffolded project's catalog is invisible to audit Check 4.
15. **gitignore recipe.**
    - apc:33-34: `gitignore-worktrees` "appends `.claude/worktrees/`" only.
    - ap:154-157 and ap:1490-1500: appends both `.claude/worktrees/` and `.claude/workflow-state.json`.
16. **Issue-only watch-beads are never reconciled.** This is a gap between two files.
    - up:474-477 has the issue-only lane spawn a watch-bead from an issue URL with no PR.
    - cup:165 and cup:229 parse only `/pull/<N>` URLs, and cup:230-232 SKIPs a bead without one.
    - So the "closes SLOW" promise at up:19-21 never fires for that lane.
17. **Dirty-clone definition.**
    - up:272-278 counts unpushed commits as dirty (`log --branches --not --remotes`) and sends the user to `/loom-upstream-gc`.
    - gc:267-273 checks only `git status --porcelain` and then runs `rm -rf`. A clone holding only unpushed commits passes the gate and its commits are deleted.
18. **Fallback file.** clu:65 parses "the project's `.beads/issues.jsonl`" to find *loom's* closed beads, which live in `$LOOM_REPO/.beads/issues.jsonl`.
19. **Rules outside this file set.** These conflict with instructions loaded in this session, not with each other.
    - up:546 asks for a "Co-author trailer". The user's global CLAUDE.md says "Neither trailer".
    - mh:284-293 replaces a KG fact with `kg_invalidate` + `kg_add`. `.claude/rules/loom-process.md` says to replace a changed fact with `mempalace_kg_supersede`.

### 3. Stored state

These rules read or write stored state that could be derived instead.

- **`.claude/.loom-sync` `last_checked` / `last_synced`.** Rules AU-13, AU-14, AU-15 (ap:491-605, ap:1858-1916).
  - The stamp records what a project was *told*. ap:1397-1399 and ap:1907-1910 admit the byte comparison (Step 3.3a) is the truer signal.
  - `last_checked` is informational only (ap:550).
  - Drift could be computed by comparing the project's files with `templates/`, as 3.3a already does for owned files. The mirror under `.claude/loom-templates/` gives a byte baseline for scaffolds too.
- **`.claude/loom-audit-state.json`.** Rules AU-18, AU-20, AU-22, AU-42, AU-62 (ap:891-922, ap:1648-1676).
  - Skip memos are real user choices and can't be derived.
  - The `dedup-hook-skip-worktree` entry holds only a fixed recovery snippet and a hook name. `git ls-files -v .claude/settings.json` (an `S` flag) tells you skip-worktree is set, and the snippet is constant text.
- **`workflow-state stage=<x>`** at every M-step (UP-04, up:79-99). The stage can mostly be derived:
  - from upstream clone branch existence and RED/GREEN commits (`git log loom-<id>`)
  - from `/tmp/issue-<id>.md` / `/tmp/pr-<id>.md` presence
  - from whether a watch-bead exists
  "Paused at M6" is the one stage that needs a record (up:97-99).
- **`dispatch=inline:<reason>`** (up:160-161). The reason is a judgment and stays. The inline/dispatched fact itself shows in whether an agent transcript exists.
- **`.claude/loom-adopt-state.json`** per-phase `done/skipped/pending` (AD-10, ad:286-319). The skill also says every phase re-detects its own satisfied state idempotently (ad:294-309), so the per-phase status is derivable. The P4 watermark duplicates the KG fact (next bullet).
- **`history_mined_through` KG fact + `<out>/watermark`** (MH-05, MH-10). The cursor could be derived as the newest anchor SHA among `provenance: mined` drawers in the wing. The text forbids computing it (mh:389-392) only to avoid a HEAD the engine didn't examine. The loom-adopt state file stores a second copy (ad:291-292).
- **`<out>/wing`** (MH-03). This file stores a value the shared resolver derives on demand, and step 0 already derives it (contradiction 12).
- **Watch-bead description carrying PR/issue URLs + "fork-detection cached in watch-bead notes"** (UP-20, up:570-571, CP-02).
  - The fork fact is one `gh repo view <user>/<repo> --json parent` away, the same call M2 runs anyway.
  - The PR state is derived live by `gh pr view`, which is correct.
- **`workflow.json` `.deploy` vs constitution `canonical_commands.deploy`** (AU-22, AU-63). Two stored homes for one fact, plus a migration rule to keep them in step (ap:2576-2583). One home, with the other read through `loom_resolve_command`, would remove the migration.
- **`.claude/settings.json.pre-loom.bak`** (AU-40). A one-time backup. Git history already holds the prior tracked version.

## Appendix C

## Process rules, set C (session-startup, explore, design-a-cycle, create-beads, commands, conventions skill, rules sections, agents)

Read in full: 195 + 360 + 288 + 91 + 53 + 33 + 230 + 11 + 513 + 6 + 29 + 34 + 42 + 83 + 622 (agents/*.md) lines. Processed: all of them.

Abbreviations: SS = skills/session-startup/SKILL.md, EXS = skills/explore/SKILL.md, DCS = skills/design-a-cycle/SKILL.md, CBS = skills/create-beads/SKILL.md, EXC = commands/explore.md, DCC = commands/design-a-cycle.md, WU = commands/wrap-up.md, RC = plugin/commands/recall.md, CV = plugin/skills/conventions/SKILL.md, S10/S15/S16/S20 = plugin/rules/sections/{10-planning,15-intent-capture,16-memory,20-beads}.md, RP = plugin/spine/rules.py, BFR/DA/KGX/PO = agents/{bug-family-researcher,drawer-author,kg-relationship-extractor,project-onboarder}.md, TPL = templates/rules/loom-conventions.md (byte-identical to .claude/rules/loom-conventions.md, `diff -q` → no output), CMD = CLAUDE.md, DIS = .claude/rules/dispatched-agents.md.

**(3+)** marks a rule stated in three or more places.

### Table

| id | statement (one line) | file:line | trigger | kind | enforced-by named in text |
|---|---|---|---|---|---|
| SS-01 | Run the startup routine before any other work on a cold start, and never mid-task | SS:3, SS:7-13, SS:194 | session start, /clear, compaction | procedure | prose |
| SS-02 | Resolve workflow mode first. full runs all steps, light runs the listed subset and says so, off skips and doesn't prime or pick | SS:17-32 | startup | procedure | `~/.claude/scripts/workflow-state mode` (absent on this machine, see stale list) |
| SS-03 | If the onboarding hook asked for a mode, settle it first, recommend full, offer light as the one alternative, mention off only | SS:34-46 | no workflow.json | procedure (ask) | "SessionStart onboarding hook" (retired, see stale list) |
| SS-04 | Run `bd prime`, `bd stats`, `bd ready -n 10` | SS:50 | startup step 1 | procedure | prose (bd prime auto-fires) |
| SS-05 | In-progress beads outrank ready work. Emit a RESUME? header with diary cue, skip it when empty | SS:52-59, SS:128, SS:190-191 (3+) | startup | inject | prose |
| SS-06 | On a gap over 3 days emit a "Since you were last here" digest (closed beads, diary, git log). Skip at ≤3 days | SS:61-67 | gap >3d from transcript mtime | inject | prose |
| SS-07 | Check last 3 CI runs. On failure, run `gh run view` for the failing job and print it inline. Skip the view when green | SS:69 | startup | inject | prose; names `~/.claude/scripts/loom-docs-serving-check` as wrap-up complement |
| SS-08 | Surface each active design cycle (open markers or soundness≠green) as one line, INFO only, skip when none | SS:71-77, DCS:42-43, DCS:252-257 (3+) | startup | inject | prose |
| SS-09 | Surface active explorations from the `explorations` room by status field, skip rested/promoted, INFO only | SS:84-94, EXS:24-25, EXS:218-228, EXS:266-267, EXS:277-278, EXS:356-357, CMD:331-334 (3+) | startup | inject | prose |
| SS-10 | Print a one-line constitution fingerprint. Absent in a loom-managed project means one soft `/audit-project` nudge. Silent when not managed | SS:96-113, CV:506-509, DIS:40-46 (3+) | startup | inject / nudge | prose |
| SS-11 | Surface the convention-drift note if it fired, pointing at `/audit-project --apply-drift`. Never re-derive drift | SS:115 | SessionStart note present | nudge | `plugin/checks/60-constitution-health.py`, `scripts/loom-sync-stamp`, `scripts/loom-convention-manifest` |
| SS-12 | liza_base only: run `devbox run python -m scripts.triage_complaints list`, show `>>` rows only, never auto-triage or file beads | SS:116-126 | project is liza_base | procedure | `constitution-enforce` hook (named as the thing that refuses the wrong form) |
| SS-13 | Prime palace with `mempalace_status` + `mempalace_kg_stats`, flag zero drawers or facts | SS:129, SS:27 (light skips) | full mode | procedure | prose |
| SS-14 | Recover context: session-close search, diary read, decision drawers from last ~24h. Don't skip MemPalace | SS:130-133, SS:190 | full mode | procedure | prose |
| SS-15 | Run `bd stale --status in_progress --days 7` and `bd memories <keyword>` | SS:135-137 | full mode | procedure | prose |
| SS-16 | Reconcile `bd ready` against latest drawers and flag divergence before acting | SS:138, SS:191 | startup | procedure | prose |
| SS-17 | Default pick is top of `bd ready` or the user-named bead, then `bd show` | SS:139 | startup | procedure | prose |
| SS-18 | Run the fan-out detector. A wave of ≥2 is dispatched in parallel without asking, announced in one line | SS:141-151 | ready beads exist | procedure (no gate) | `~/.claude/scripts/loom-fanout-detect` (absent on this machine) |
| SS-19 | Invoke the process skill for the bead's shape before coding or filing | SS:152-164, SS:192 | bead picked | procedure | prose |
| SS-20 | State the pick (bead, skill, next action) then claim and start. Don't wait for a yes | SS:166, SS:193, CV:420-431 instance | bead picked | procedure (no gate) | prose |
| SS-21 | Hand off to the activity recipe matching the bead's shape | SS:168 | after pick | procedure | prose (names recipes "coming", see stale) |
| SS-22 | No startup step may fail the skill. Each degrades to a skip line | SS:59, SS:67, SS:69, SS:77, SS:94, SS:113, SS:115, SS:122, SS:151 (3+) | any step error | invariant | prose |
| EX-01 | Use /explore for a nascent idea. Design-ready goes to /design-a-cycle, locked goes to a recipe, one-shot goes to research-a-bead | EXS:39-65, EXC:50-53 | idea arrives | procedure | prose |
| EX-02 | Exploration and design cycle are not beads or epics. Never file, claim or RED/GREEN them | EXS:22-28, EXS:332-336, EXC:50-51, DCS:14-20, DCS:273-276, DCC:31-33, CV:472-474, CMD:298-300 (3+) | above-bead work | invariant | prose |
| EX-03 | Tiers 1+2 run in-thread. Tiers 3+4 go out as a deep-research round only when a thread needs grounding, never every turn | EXS:90-107, EXS:119-121, EXS:337-341, EXC:20-23 (3+) | each explore turn | procedure | prose |
| EX-04 | Every deep-research brief, in any skill, instructs peer-reviewed literature by default | EXS:99-106, EXS:342-344, CV:493-495, CMD:342-350 (3+) | invoking deep-research | procedure | prose (no gate; "v1 has no hook backstop" EXS:358-360) |
| EX-05 | Central writes nothing but the capture during an exploration | EXS:109-115, EXS:341, EXC:24-25 (3+) | exploration | invariant | prose |
| EX-06 | No idea argument means ask first. An existing active drawer is read and advanced, never re-seeded | EXC:8-18 | /explore invoked | procedure | prose |
| EX-07 | Seed from `templates/exploration/EXPLORATION.md.template` by sed, `grep '{{'` must be empty, file to `<wing>/explorations` | EXS:142-159, EXC:16-18 | open | procedure | prose |
| EX-08 | Keep the `# EXPLORATION` title and `<!-- tag: exploration status: active -->` marker in the body | EXS:161-164 | seed | procedure | prose |
| EX-09 | Only firm findings go to `## Findings` (with source + tier) and KG triples. In-flight stays in `## Inquiry log` | EXS:166-171, EXS:184, EXS:348-352, EXC:23-24 (3+) | after a round | procedure | prose |
| EX-10 | Update STATE HEADER fields (status, tiers-touched, open-threads, current-understanding, last-touched) on every touch | EXS:173-177, EXS:199-216 | each touch | procedure | prose |
| EX-11 | Batch tightly-clustered `update_drawer` writes into one call, never defer a whole capture | EXS:207-215, DCS:186-192, CMD:77-87 (3+) | precipitation | procedure | prose (loom-n2b9 upstream) |
| EX-12 | At exit state the read in numbers off 3 signals, recommend one exit, name the other. Never auto-promote, auto-rest or flip on implicit assent | EXS:232-259, EXS:353-357, EXC:27-42 (3+) | exit point | procedure (user gate) | prose |
| EX-13 | REST sets `status=rested` + `rested-on` | EXS:263-267, EXC:44-45, CV:479-480 (3+) | user says rest | procedure | prose |
| EX-14 | PROMOTE opens /design-a-cycle, adds `grounded_in` edge, sets `status=promoted` + `promoted-to` | EXS:271-279, EXC:46-48, CV:480-481, CMD:333-336 (3+) | user says promote | procedure | prose |
| EX-15 | Exploration drawers live in the `explorations` room, not `decisions`. Prior-art searches include that room | EXS:129-135, EXS:345-347, SS:86 (3+) | capture, search | invariant | prose |
| DC-01 | Step 0 always reads the STATE HEADER + KG first. Never re-scaffold over a live cycle | DCS:82-96, DCS:277-279, DCC:8-10, DCC:13-15 (3+) | every invocation | procedure | prose |
| DC-02 | No topic argument means ask before scaffolding | DCC:10-11 | /design-a-cycle invoked | procedure | prose |
| DC-03 | Scaffold from `templates/design-doc/` only when Step 0 found nothing, sed, `grep '{{' DESIGN-DOC.md` empty, file to `<wing>/decisions`, start cycle 0 red | DCS:98-124, DCC:17-19 | no drawer | procedure | prose |
| DC-04 | Propose the next cadence step from state and drive one step | DCS:126-141 | each invocation | procedure | prose |
| DC-05 | Surface the proposal to the user before an expensive step (spawning beads, create-beads) | DCS:143-144 | expensive step | block (confirm gate) | prose |
| DC-06 | Plan uses brainstorming; each open fork becomes a `[CLARIFICATION]` marker; Plan never locks | DCS:146-153 | direction unclear | procedure | prose |
| DC-07 | Spawn a research-a-bead per marker needing real research and record its id in STATE HEADER | DCS:155-164 | open marker | procedure | prose |
| DC-08 | Precipitate each locked decision into L1 triples, L2 section + header, optional L3 spec, and remove the marker | DCS:166-184 | decision locks | procedure | prose |
| DC-09 | Tier-0 coherence must be green before handoff. Update soundness-status each pass and loop | DCS:194-218, DCS:280-282, DCC:21-24 (3+) | after Architect | block (nudge per text) | prose: "recipe-STEP (a nudge … not a hard hook)" DCS:216-218 |
| DC-10 | Tier-1 executable spec is optional. Never force a `RED:` on every decision or bead | DCS:209-213, DCS:283-284, CV:250-255, S20:20, CMD:280-288 (3+) | decision locks | invariant | prose |
| DC-11 | Handoff runs create-beads. Every bead gets `Files:`, Tier-1 beads get `RED:`, record epic id, add `emits_bead` triples | DCS:220-238, DCS:285-288, DCC:26-29 (3+) | Tier-0 green | procedure | prose |
| DC-12 | No private state file. The cycle's state is only the drawer header + KG | DCS:22-27, DCS:95-96 | always | invariant | prose |
| CB-01 | Check `bd` is on PATH and STOP if not | CBS:8-9 | create-beads | block | prose |
| CB-02 | Split by independence: independent → sibling beads under an epic, dependent → one bead | CBS:11-24, S20:22-29, CV:268-279, CMD:134-142 (3+) | filing 2+ items | procedure | prose |
| CB-03 | Multi-task → epic + children. Small change → one bead. Spike → nothing | CBS:28-39, CV:444-450, TPL:80-81 (3+) | filing from a design | procedure | prose |
| CB-04 | Tasks are 2-5 minutes, exact paths, specific commands, TDD | CBS:43-46 | filing | procedure | prose |
| CB-05 | Description format Goal / Files / RED / Steps / Acceptance | CBS:50-56 | filing | procedure | prose |
| CB-06 | Every bead declares a one-line comma-separated `Files:`; none means excluded from every wave | CBS:61-67, S20:4-14, CV:216-238, TPL:43-44, CMD:143-158, DCS:226-227 (3+) | filing | invariant | `scripts/loom-fanout-detect` (consumer) |
| CB-07 | A bead from a testable decision carries a verbatim `RED:` line | CBS:69-75, S20:16-20, CV:240-255, TPL:45-46, CMD:272-288 (3+) | filing from a decision | procedure | prose |
| CB-08 | A leading `AUTOFAN-EXCLUDE: <reason>` keeps a bead out of every wave; mid-prose mention doesn't count | CBS:77-80, CV:257-266, TPL:48-49, CMD:290-296 (3+) | filing attended work | procedure | fan-out detector `^\s*AUTOFAN-EXCLUDE:` (CV:264) |
| CB-09 | Any set-consuming `bd list`/`bd ready` passes `--limit 0`; bounded calls exempt | CBS:84-91, S20:31-42, CV:281-304, TPL:51-53 (3+) | consuming bd output | invariant | prose (SS:71 & 84 carry `bd-unbounded-ok` annotations, implying a gate exists) |
| BD-01 | Check your own diff against the `Files:` line before handing work back | S20:12, CV:233-234, DIS:709-715 (3+) | hand-back | procedure | prose |
| WU-01 | Run wrap-up steps in order: verify, preflight, capture, close+push, follow-ups, deploy hint, report | WU:6-8 | /wrap-up | procedure | prose |
| WU-02 | Run discovery; fold every merged-but-open bead into the close-set without asking; announce in one line | WU:12-21, WU:23-57 | /wrap-up | procedure (no gate) | DISCOVERY snippet in WU |
| WU-03 | Close-set = named beads, else every bead worked this session. Name it; `bd show` must be open/in_progress; find commits | WU:59-68 | /wrap-up | procedure | prose |
| WU-04 | `bd preflight`; run tests through `loom_resolve_command test`, never a hardcoded runner; any fail or unresolved command blocks; tree clean | WU:70-97 | preflight | block | `lib/loom-script-resolve.sh` |
| WU-05 | Capture fan-out is default: dispatch drawer-author + kg-relationship-extractor in parallel; central reviews and files, never hand-writes, no second review | WU:99-121, DA:4, DA:102, KGX:4, KGX:8, KGX:72 (3+) | each bead wrapped | procedure | prose |
| WU-06 | `mempalace_check_duplicate` at 0.9; same decision → update, different → new drawer; report which | WU:123-127 | filing drawer | procedure | prose |
| WU-07 | File drawer, kg_add each triple, `mempalace_diary_write` with param `entry` | WU:128-133, ~/.claude/CLAUDE.md:1 | capture | procedure | prose |
| WU-08 | `bd close … --reason` referencing the drawer; guarded `bd dolt push`; `git push`; `git status` up to date | WU:135-147, CMD:Session Completion (≈ lines 470-500), PO:117-135 (3+) | after capture | procedure | prose; guard snippet (loom-hsb) |
| WU-09 | File every follow-up the close surfaced and list each in the report | WU:149-155, CMD Session Completion step 1 | close | procedure | prose |
| WU-10 | Surface `.deploy` hint and STOP. Never auto-run it | WU:157-199 | `.deploy` set | block (no auto-run) | `~/.claude/scripts/loom-print-deploy-hint` (absent here) |
| WU-11 | Print a close report last: Closed, Captured, Triples, Filed, Skipped | WU:201-219 | end of wrap-up | procedure | prose |
| WU-12 | ≤1 changed line skips the fan-out (reported). "No drawer" from user is honoured with a warning | WU:221-230 | diff size / user | procedure | prose |
| RC-01 | /recall: load 3 tools, search unfiltered + wing-filtered, interleave, show ≤5 drawers, mark superseded ones | RC:7-9 | /recall | procedure | prose |
| RC-02 | Treat recalled memory as dated notes and check against code before acting | RC:10, S16:21, S16:25, ~/.claude/CLAUDE.md:58-63 (3+) | acting on memory | procedure | prose |
| RC-03 | MemPalace down is a blocker. Give fix steps, don't work around | RC:11, S16:30-32 (plus REQ-56/57) (3+ counting requirements.md) | memory down | block | `plugin/checks/25-memory-session.py`, `30-memory-claim.py`, `32-memory-close.py` (not named in prose; exist) |
| PL-01 | Don't use plan mode. Plan with superpowers:brainstorming then superpowers:writing-plans | S10:4 | planning | procedure | prose |
| PL-02 | In a `.beads` project run beadpowers:create-beads on the saved plan before executing; claim and close each task's bead | S10:6 | plan saved | procedure | prose |
| IC-01 | Capture rules apply only in an Adopted repo with `.claude/requirements.yaml`; Guest repos never capture | S15:4 | always | invariant | prose |
| IC-02 | Every item anchors on words the owner typed (owner or agreed); a spec/plan/design never anchors | S15:8 | writing an item | block | "The apply gate" = `plugin/checks/10-intent-apply-gate.py` |
| IC-03 | Brainstorm probes at the owner's altitude, never deeper, stops at "implementation detail", raises items as questions first | S15:12-16 | brainstorm | procedure | prose |
| IC-04 | Design doc ends with a Requirements delta; after approval and before writing-plans, take yes/no in chat and apply with Edit | S15:20, .claude/rules/requirements.md REQ-60 | design approved | block | "A spine check refuses writing-plans" = `plugin/checks/15-intent-delta-first.py` |
| IC-05 | Owner intent mid-task: write a `proposed` item now with EARS text and session anchor, say so, yes/no at task end (now if it changes the work) | S15:24-29 | owner states intent | procedure | prose (`20-intent-candidates.py` resurfaces next session, not named) |
| ME-01 | At task end save decisions/lessons/places/preferences in their rooms and tell the owner in one line | S16:8-13 | task end | procedure | "Spine checks … ask for a save when a bead closes" (S16:4) = `32-memory-close.py` |
| ME-02 | Never save raw conversation | S16:15 | save | invariant | prose |
| ME-03 | Project wing = repo base name, lowercased, `-`→`_`, unless mempalace.yaml or constitution names one | S16:15, SS:79-82, EXS:137-140, DCS:114-117, BFR:18, DA:10, RC:8 (3+) | any wing use | invariant | prose |
| ME-04 | Nothing worth keeping → close with `--reason "Memory: nothing to save, <why>"`; brainstorm says the line | S16:15 | close / brainstorm end | procedure | `32-memory-close.py` (code accepts this reason, line 37) |
| ME-05 | A changing single fact lives in the KG and is replaced with `mempalace_kg_supersede` | S16:19 | fact changes | procedure | prose |
| ME-06 | New drawer replacing old → `kg_add <new> supersedes <old>`, leave old drawer | S16:20 | drawer replaced | procedure | prose |
| ME-07 | Owner mentions something unheld → search MemPalace before answering, no wing filter | S16:26 | owner mention | procedure | prose |
| ME-08 | A brainstorm saves what it settled when the owner approves its design doc | S16:28 | design approved | procedure | prose (`31-memory-brainstorm.py` only recalls at open) |
| ME-09 | Task start pulls memory into the session automatically | S16:4, S16:25 | claim / brainstorm open | inject | "Spine checks" = `25-memory-session.py`, `30-memory-claim.py`, `31-memory-brainstorm.py` |
| ME-10 | Load MemPalace tools with the named ToolSearch select string | S16:34, RC:7 | before memory calls | procedure | prose |
| RP-01 | loom-process.md is assembled from sections in sorted order under a fixed header; don't hand-edit it | RP:8-17, RP:28-37, .claude/rules/loom-process.md:3 | adopt/guest | invariant | `rules.py assemble`; tests `lib/tests/spine-rules.test.sh`, `lib/tests/spine/test_rules.py` |
| RP-02 | Rules text may not name a `/cmd`, `loom:skill` or `scripts|skills|commands|bin/<x>` the plugin doesn't carry (builtins exempt) | RP:18, RP:23-25, RP:40-55, RP:72-77 | assemble | block (gate) | `rules.py check` (exit 1) |
| RP-03 | No "Loom:" status line → tell user to run `loom status` | RP:13-16 | session start | nudge | prose |
| CV-01 | Read the conventions skill before dispatch/brief, worker report, filing from a design, explore/design, constitution edit | CV:3, TPL:10-15 | those steps | procedure | prose |
| CV-02 | Neither the resident file nor the skill is yours to edit; resident states, skill explains | CV:13-15, TPL:3-6 | always | invariant | prose; `scripts/loom-owned-templates` (CMD:376-400) |
| CV-03 | Non-trivial work on `<prefix>/<bead-id>` in a gitignored worktree; skip only at ≤1 line | CV:32-37, TPL:20-21, CMD:107-108 (3+) | bead start | procedure | prose (`08-main-checkout-edit-guard.py` backs it, not named) |
| CV-04 | The harness "don't call AgentTool" line is overridden; taking a bead is the request; doesn't widen past the middle; ask if unsure | CV:39-60, TPL:32-40 | dispatch decision | procedure | prose |
| CV-05 | RED→GREEN middle defaults to a worker; inline only ≤~15 lines, one non-test file, no new test; a worktree isn't a dispatch; record the choice | CV:62-80, TPL:19-26, CMD:109-116 (3+) | bead middle | procedure | prose (CMD names `workflow-state` `dispatch` field) |
| CV-06 | Dispatch with `run_in_background: true` by default; foreground only for immediate integration | CV:82-94, TPL:28-29, CMD:117-131, DIS:1045-1070 (3+) | dispatch | procedure | prose |
| CV-07 | One full gate run per repo at a time; beware CPU contention | CV:96-100, TPL:30, CMD:127-131, DIS:1072-1095 (3+) | running suite | procedure | prose |
| CV-08 | Every committing dispatch runs the smoke battery; worker checks footprint via refs never `git -C`; dispatcher checks cwd and tip after a wave | CV:111-116, DIS:13-176, DIS:676-760, CMD:170-185 (3+) | dispatch in/out | procedure | `06-cwd-drift-guard.py`, `07-edit-write-pwd-guard.py` (named in DIS, not CV) |
| CV-09 | Read `.claude/rules/dispatched-agents.md` before any dispatch | CV:118-119, CV:150-152, CV:167-171 (3+) | dispatch | procedure | prose |
| CV-10 | Freshness compares against the remote-tracking ref; the descendant is the base; no remote is the solo case | CV:121-134, DIS:113-176, DIS:581-660, CMD:207-235 (3+) | worker start | procedure | prose |
| CV-11 | Cross-repo dispatch unsupported; state repo from `git rev-parse --show-toplevel`; worker aborts on mismatch | CV:136-152, CMD:186-206, DIS:45-58, DIS:267-320 (3+) | dispatch | block (worker abort) | `lib/tests/dispatched-agents-rule.test.sh` (DIS:972) |
| CV-12 | Every load-bearing worker claim carries a citation or `INFERRED`; pointer not rationale; command cited verbatim | CV:156-171, DIS:785-940, BFR:55-65, DA:80-90, KGX:51-61, PO:351-364 (3+) | worker report | procedure | `scripts/loom-claim-provenance`, `35-claim-provenance.py` (named in DIS only) |
| CV-13 | Take a deliberate compaction near 250K rather than drifting to 800K | CV:190-196, ~/.claude/CLAUDE.md:58-63 | context depth | nudge | prose (see Contradictions: check fires at 400K/700K) |
| CV-14 | When deep, dispatch reading; briefs quote the passages rather than point at files | CV:198-210 | deep context / brief | procedure | prose |
| CV-15 | Decisions go in a drawer; drawer wins on intent; file it BEFORE dispatch, detailed enough to rebuild; close updates it | CV:306-320, CMD:160-164, DIS:1196-1220 (3+) | before dispatch | procedure | prose |
| CV-16 | Correctness checks get a real gate (suite, hook, CI), never an advisory grep; nudge only attended decisions | CV:324-339, TPL:56-61, CMD:404-420 (3+) | building a check | invariant | prose |
| CV-17 | Only priority and user-held facts reach the user; technical decisions don't | CV:349-363, TPL:64-66 | any ask | procedure | prose |
| CV-18 | Cap options at two; a third is a diagnosis | CV:365-378, CV:457-466, TPL:67-68, TPL:85-86 (3+) | any ask / brainstorm approaches | block (AskUserQuestion only) | option-cap hook = `plugin/checks/16-askuserquestion-option-cap.py` |
| CV-19 | An ask carries your call, one alternative with the world where it wins, and one load-bearing uncertainty | CV:380-393, TPL:69-70, EXS:235-254 (3+) | any ask | procedure | prose |
| CV-20 | When the decision turns on priority, ask the priority question first | CV:395-402, TPL:71 | priority decision | procedure | prose |
| CV-21 | A confirm gate names its fact or axis; reversibility, noise, difficulty, caution don't qualify | CV:404-418, TPL:72-73, SS:193 | adding a gate | invariant | prose |
| CV-22 | A dropped gate becomes a one-line announcement of what you did and assumed, unless inert | CV:420-431, TPL:74, SS:143-151, SS:166, WU:19-20 (3+) | removing a gate | procedure | prose |
| CV-23 | In a bead-tracker project the brainstorm's design lands as beads, not a spec file; no spec file + pointer bead | CV:435-455, TPL:76-83 | brainstorm done | procedure | prose |
| CV-24 | Reason in prose, precipitate firm structure (KG, locked sections, `RED:`/`Files:`) | CV:486-491, DCS:26-27, EXS:166-171, CMD:300-312 (3+) | design/explore | procedure | prose |
| CV-25 | Workers read the constitution as battery step 0; evolve it only via `/audit-project --check=constitution`, one field at a time | CV:499-513, CMD:351-375, DIS:40-46, DIS:200-235 (3+) | worker start / edit | procedure | `plugin/checks/12-constitution-enforce.py`, `60-constitution-health.py` (named in CMD) |
| AG-01 | bug-family-researcher: run 5 searches in order, never ask clarifying questions, <400 words, read-only, no code, no tests; on no hits list queries and recommend brainstorming | BFR:14, BFR:16-22, BFR:26, BFR:53, BFR:67-72 | bead claim | procedure | memory-claim check (BFR:4) = `30-memory-claim.py` |
| AG-02 | drawer-author: check guest mode FIRST and prefix `[guest project: <repo_key>] ` when active | DA:12-21 | draft start | procedure | `~/.claude/scripts/workflow-state get guest.active` (absent here) |
| AG-03 | drawer-author: gather from bd/git/mempalace, house-style sections, 300-600 words, lead with decision, quote Frank verbatim, never file, don't propose beads | DA:31-104 | draft | procedure | prose |
| AG-04 | kg-extractor: 3-5 triples max, persistent-id subjects, verb predicates, no transient state, never kg_add itself; supersession as `superseded_by` + invalidate | KGX:8, KGX:16-23, KGX:49, KGX:63-74 | draft | procedure | prose |
| AG-05 | project-onboarder: read-only 25-item scan, PASS/WARN/MISS, AUTOFIX tags only on listed items, never author rules content except the loom-conventions pointer, ≤250 lines | PO:8, PO:22, PO:59, PO:277-285, PO:302-371 | /audit-project | procedure | prose |
| AG-06 | project-onboarder item 20 runs only under `--check=constitution` | PO:193-194 | audit flag | procedure | prose |

Row count: 125 rows, 46 of them marked (3+).

#### Conventions-skill rules: where else they appear

| CV id | TPL (templates/rules/loom-conventions.md) | CMD (CLAUDE.md) | DIS (dispatched-agents.md) |
|---|---|---|---|
| CV-03 one branch/worktree | TPL:20-21 | CMD:107-108 | none |
| CV-04 harness override | TPL:32-40 | none | none |
| CV-05 worker default, 15 lines | TPL:19-26 | CMD:109-116 | none |
| CV-06 background default | TPL:28-29 | CMD:117-131 | DIS:1045-1070 |
| CV-07 one gate per repo | TPL:30 | CMD:127-131 | DIS:1072 |
| CV-08 smoke battery, ref leak check | none | CMD:170-185, CMD:215 | DIS:13, DIS:676 |
| CV-10 remote-tracking freshness | none | CMD:207-235 | DIS:113-176 |
| CV-11 cross-repo | none | CMD:186-206 | DIS:45-58, DIS:267 |
| CV-12 claim provenance | none | none | DIS:785-940 |
| CV-13/14 context depth | none (TPL:12-13 lists it as skill-only) | none (only ~/.claude/CLAUDE.md:58) | none |
| CB-06 Files: | TPL:43-44 | CMD:143-158 | DIS:713 |
| CB-07 RED: | TPL:45-46, TPL:82 | CMD:272-288 | none |
| CB-08 AUTOFAN-EXCLUDE | TPL:48-49 | CMD:290-296 | DIS:820 (mention) |
| CB-02 splitting | none (TPL:13 says skill-only) | CMD:134-142 | none |
| CB-09 --limit 0 | TPL:51-53 | none | none |
| CV-15 drawer before dispatch | none | CMD:160-164 (capture only, not "before") | DIS:1196-1220 |
| CV-16 gate don't advise | TPL:56-61 | CMD:404-420 | DIS:521, DIS:937 |
| CV-17..22 ask contract | TPL:64-74 | none | none |
| CV-23 design lands as beads | TPL:76-86 | none | none |
| EX-02/CV-24 above-bead, prose→structure | none | CMD:298-336 | none |
| EX-04 peer-reviewed default | none | CMD:342-350 | none |
| CV-25 constitution | none | CMD:351-375 | DIS:40-46, DIS:200 |

### 1. Names stale machinery

Checked with `test -e` per path from the repo root, plus `ls ~/.claude/{scripts,lib,agents}` and `ls ~/.claude/plugins/cache/loom/loom/*/`.

Missing or retired:

- **`~/.claude/scripts/*` and `~/.claude/lib/*` don't exist on this machine.** `ls /home/fkberthold/.claude/scripts` → "No such file or directory". Same for `~/.claude/lib` and `~/.claude/agents`. install.sh still links them (install.sh:477-495), so it's install-dependent. But the plugin (the current install path) doesn't carry them: the newest plugin cache `a640bf510bd4` holds only `commands/recall.md` and `skills/conventions`. Affected:
  - SS:17 `~/.claude/scripts/workflow-state mode`
  - SS:69 `~/.claude/scripts/loom-docs-serving-check`
  - SS:141, SS:151 `~/.claude/scripts/loom-fanout-detect`. SS:151 says to "emit nothing and continue" when absent, so parallel waves never happen and nothing says so.
  - WU:84 `source ~/.claude/lib/loom-script-resolve.sh || source lib/loom-script-resolve.sh`. The fallback only works inside the loom repo, so in another project the preflight test step can't resolve.
  - WU:172 `~/.claude/scripts/loom-print-deploy-hint`
  - DA:15, DA:18 `~/.claude/scripts/workflow-state get guest.*`
  - The repo copies all exist (`scripts/workflow-state`, `scripts/loom-fanout-detect`, `scripts/loom-docs-serving-check`, `scripts/loom-print-deploy-hint`, `lib/loom-script-resolve.sh` → OK).
- **The skills, commands and agents these rules live in aren't installed here.** session-startup, explore, design-a-cycle, create-beads, /wrap-up, /explore, /design-a-cycle, and the four agents exist only in the repo. `ls ~/.claude/agents` → missing, `~/.claude/skills` holds only `synced`. WU:112-115 dispatches `drawer-author` and `kg-relationship-extractor`, which aren't available subagent types. CV:476-483 and CV:511 name `/explore`, `/design-a-cycle`, `/audit-project`, which the plugin doesn't carry. `rules.py check` (RP:72-77) only gates `plugin/rules/sections`, so it never sees these names in the conventions skill.
- **SessionStart onboarding hook (SS:34).** `hooks/workflow-mode-onboarding.sh` was deleted. `git log --diff-filter=D --name-only -- 'hooks/*.sh'` → `e337e68 Retire six dark hooks: … workflow-mode-onboarding (loom-ltnw)`. No `plugin/checks/*.py` mentions onboarding (`grep -rn onboarding plugin/ --include=*.py` → nothing). SS-03 can't fire.
- **`beadpowers:brainstorming` (SS:156, DCS:148, also EXS:64).** The installed beadpowers plugin has only `create-beads` and `using-beadpowers` (`ls ~/.claude/plugins/cache/*/beadpowers/*/skills` → `create-beads using-beadpowers`).
- **`hooks/bd-worktree-preseed.sh:12` (KGX:59)** is used as an example `evidence:` citation. `test -e` → MISSING. CMD says the preseed hook was retired (loom-27ft.5).
- **`hooks/loom-drift-nudge.sh` (SS:115)** → MISSING. The text correctly calls it the predecessor of `60-constitution-health.py`, so this is accurate history, not a broken pointer.
- **"coming" recipes and "once the router lands" (SS:168, SS:21 row).** `feature-a-bead`, `refactor-a-bead`, `research-a-bead`, `cleanup-a-bead`, `docs-a-bead` all exist under `skills/`, and `commands/working-a-bead.md` exists. The prose is out of date, not the machinery. CMD:31-35 has the same "in flight" wording.
- **"constitution-enforce hook" (SS:124).** It's now `plugin/checks/12-constitution-enforce.py` (exists). Named by its old kind.
- **`.claude/rules/dispatched-agents.md` "in your project" (CV:118, CV:150, CV:167).** Only loom has this file. `ls templates/rules/` → `loom-conventions.md` only, and `grep -rln dispatched-agents.md templates skills/loom-adopt` → nothing. A downstream project is told to read a file nothing ships to it.
- **"bd-close-capture hook" (WU:26).** Named as retired, accurate.

Exist (verified OK): `plugin/checks/60-constitution-health.py`, `12-constitution-enforce.py`, `16-askuserquestion-option-cap.py` (the "option-cap hook"), `10-intent-apply-gate.py` ("apply gate"), `15-intent-delta-first.py` ("spine check refuses writing-plans"), `30-memory-claim.py` (BFR:4 "memory-claim check", and it does name bug-family-researcher at line 63), `32-memory-close.py`, `scripts/loom-sync-stamp`, `scripts/loom-convention-manifest`, `scripts/find-hook-dups.sh`, `scripts/loom-mine-history`, `scripts/loom-owned-templates`, `scripts/loom-docs-catalogue`, `scripts/loom-docs-gen`, `scripts/loom-claim-provenance`, `templates/exploration/EXPLORATION.md.template`, `templates/design-doc/DESIGN-DOC.md.template`, `templates/scripts`, `lib/workflow-config.sh` (`workflow_resolve_deploy`, `workflow_config_deploy_state`, `workflow_config_deploy_set` at lines 159, 191, 244), `plugin/bin/loom` (has a `status)` case at 652), `docs/reference/loom-plugin.md`, `docs/reference/upstream-loom-label.md`, commands `/check-loom-upstream`, `/loom-upstream-gc`, `/docs-scaffold`, `/loom-mine-history`, `/audit-project` (repo), and bd subcommands `preflight`, `stale`, `memories`, `prime`, `remember` (`bd --help`).

Side note: my existence-check loop was refused once by `intent-apply-gate` because the command text contained the requirements-record filename. The check's `match:` regex (`10-intent-apply-gate.py:5`) fires on any Bash command containing "requirements", so a read-only `test -e` trips it. That looks like a false positive worth a bead.

### 2. Contradictions

1. **Brainstorm output: plan vs beads.** S10:4-6: "Plan with `superpowers:brainstorming`, then `superpowers:writing-plans`. … run `beadpowers:create-beads` on the saved plan". CV:447-448: "**A project** ends at an epic plus child beads, not a spec file and not `writing-plans`." TPL:79-81 says the same as CV. S15:20 also assumes writing-plans runs. Both are in the resident rules every session loads.
2. **Which brainstorming skill.** DCS:148-149: "Invoke `beadpowers:brainstorming` (the design will land as beads) or `superpowers:brainstorming` (it will land as a spec/plan)". CV:439-440 says that in a bead-tracker project it always lands as beads. Also, beadpowers:brainstorming isn't installed.
3. **Supersession vocabulary.** S16:19-20: "replace it with `mempalace_kg_supersede`" and "add the fact `<new drawer id> supersedes <old drawer id>`". KGX:23: "`<old> → superseded_by → <this-bead>` + `mempalace_kg_invalidate`". The predicate direction differs and so does the tool. RC:9 marks drawers by a `supersedes` fact, so KGX's triples won't be picked up.
4. **Drawer at close: update vs new.** CV:313-320: the drawer is written "**before** the dispatch … The capture at close then *updates* it". WU:112-128 has drawer-author draft a new body and file it with `mempalace_add_drawer`, falling back to update only on a 0.9 duplicate hit. DA:4 "Use after a bead is closed … to draft".
5. **Compaction threshold.** CV:192: "Take a deliberate compaction near 250K rather than drifting to 800K." `plugin/checks/50-context-budget.py:6`: "the session hears when it passes 400K and 700K tokens." The only gate fires 150K past the stated target.
6. **Confirm gate before an expensive step.** DCS:143-144: "Surface the proposal to the user before driving an expensive step (spawning beads, running create-beads)." CV:410-418 says a gate justified by the work being "difficult" or "hard to reverse" doesn't qualify. SS:151 drops the same kind of gate for parallel dispatch.
7. **Wing name.** S16:15: "the repo's base name in lowercase, with `-` turned to `_`". PO:49: "short name == filesystem basename without case-folding or `_`↔`-` substitution". The onboarder checks for a wing name the memory rules would never create.
8. **Close reason on a skipped capture.** WU:137: `--reason="<one-line summary referencing the drawer>"`. WU:223-224 skips the drawer at ≤1 line. S16:15 and `32-memory-close.py:37` want `--reason "Memory: nothing to save, <why>"` when nothing is saved. Wrap-up never tells you to use that form on the skip path.
9. **Triple count.** KGX:4 and KGX:8 say "3-5". WU:115 says "up to 5". KGX:49 says "one well-chosen triple beats five", which contradicts the minimum of 3.
10. **"Safe to run in any project" vs constitution-enforce.** WU:26 calls the discovery snippet "safe to run in any project", and it runs `python3 -c` (WU:28, WU:45). SS:124 says constitution-enforce refuses "any bare `python`/`python3` program token" in liza_base. [INFERRED: depends on liza_base's `forbidden:` list. I didn't read it.]
11. **Option cap: gated or not.** CV:376-378: "This one **gates** rather than nudges … it gets checked mechanically". CV:463-466: "The option-cap hook counts the `AskUserQuestion` tool and exits on everything else … Three approaches in prose pass every check". Both are in the same file. The second is accurate.
12. **Smoke battery scope.** CV:111: "every **committing** dispatch runs the pre-flight smoke battery". DIS:15-17: "Run these as the FIRST bash calls of **every** dispatched-worker session".

### 3. Stored state that could be derived

- **Design-cycle STATE HEADER (DCS:87-96, DCS:215, SS:77).** `soundness-status` is a checklist over the body: open markers, grounding cites, options/why-not. `open [CLARIFICATION] markers` can be counted from the body. `spawned research-bead IDs` and `target implementation-epic ID` duplicate the `emits_bead` KG triples DCS:236 already writes, and the bd parent/dep graph. `cycle-number` is the count of Architect passes. Each one can go stale against the source.
- **Exploration STATE HEADER (EXS:173-177).** `open-threads` duplicates `has_open_thread` triples. `promoted-to` duplicates the `informs_design_of`/`grounded_in` edge. `last-touched` and `opened` can come from the drawer's filing and update dates. `tiers-touched` can come from the Findings' tier tags. `status` is the one field that records a user decision (REST/PROMOTE) and can't be derived.
- **Dispatch choice recorded in workflow-state (CV:79-80, CMD:109-116 "`workflow-state` `dispatch` field").** It's derivable from the transcript (Agent tool calls with the bead id) or from whether a `frank/<bead-id>` branch has worker commits.
- **`.claude/.loom-sync` `last_synced` stamp (SS:115).** It's a cached manifest hash. `scripts/loom-owned-templates --check` already compares bytes, stamp-independent (CMD:390-394). The stamp is the store and the byte diff is the derivation.
- **`workflow-state` guest fields (DA:15-18).** `guest.active`/`guest.repo_key` live in a state file. `repo_key` is computable from the main root (`plugin/spine/state.py:66` `repo_key(main_root)`).
- **`workflow-state set stage=…` (CMD testing section).** Stage can be read from bd status plus branch and merge state.
- Derived already (good examples to follow): wrap-up discovery reads merged-but-open from `git log` + `bd show` (WU:12-57) in place of memory. The long-gap digest reads the transcript mtime (SS:61). The memory-close check reads saves "since the bead was claimed" (`32-memory-close.py:12`).
- Legit stored state (decisions, not derivable): `workflow.json` mode and `.deploy` (absent vs empty, PO:212-216), `.claude/loom-audit-state.json` skip memos, requirements items.
