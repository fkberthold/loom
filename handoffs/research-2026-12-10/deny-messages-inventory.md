# Deny message inventory (loom-1n9g, for loom-REQ-64)

Read-only pass on 2026-12-10. Columns a, b, c are the owner's three tests: (a) right route, (b) rules file or doc, (c) file-a-bead line. Y is yes, P is partial, N is no.

## What the agent actually sees

The spine doesn't show only the check's line. `plugin/spine/dispatch.py:223-225` wraps the first stderr line of the check (kept at `dispatch.py:82-83`) inside `DENY_MAIN` (`dispatch.py:29-33`) or `DENY_WORKER` (`dispatch.py:34-38`). Both templates add lines of their own. Main gets "ask the owner, they type `loom allow {name}`, then run `loom exception {name} --last-deny`". A worker gets "report to the main session and stop". Neither mentions a bead. So the spine already owns a footer, and the 1-line limit applies only to what a check emits.

PostToolUse denies skip the wrapper and send only the bare check line (`dispatch.py:226-227`). I found no check that denies on PostToolUse [INFERRED, not verified against every header].

I hit this live while writing this file. The intent-apply-gate refused one Bash call with "Workers can't change the requirements record." (the first line, then the worker template). It named no route, no rule file and no bead line. That's the flat refusal the owner rule targets. The gate is in rework, so it isn't inventoried below.

## In rework (skipped)

- plugin/checks/05-loom-state-guard.py
- plugin/checks/10-intent-apply-gate.py
- plugin/intent/gate.py
- plugin/guards/record_guard.py

## Inventory

| # | file:line | Text or template | Likely intent | a | b | c | One-line rewrite |
|---|---|---|---|---|---|---|---|
| 1 | plugin/checks/06-cwd-drift-guard.py:57 | `This shell sits in the linked worktree {wt}, so the command would hit the wrong tree. Run cd {main} as its own Bash call, then retry.` | git merge/push or bd close/update from a stale worktree cwd after a worker returned | Y | N | N | Keep. Add: `Rules: .claude/rules/dispatched-agents.md (central-side cwd verification).` Footer adds c. |
| 2 | plugin/checks/07-edit-write-pwd-guard.py:43 | `{tool} target {target} is outside the worktree {root}. Use a path under {root}.` | A worker editing with a main-repo absolute path from its brief | Y | N | N | Keep. Add: `Rules: .claude/rules/dispatched-agents.md (pwd verification).` Footer adds c. |
| 3 | plugin/checks/08-main-checkout-edit-guard.py:118 | `{tool} on {target} edits the main checkout while {bead} is in progress. Run git worktree add {wt} -b frank/{bead}, then edit there, or run /dispatch-middle {bead}.` | Editing source or tests in main mid-bead | Y | N | N | Keep. Add: `Rules: CLAUDE.md "One bead = one branch".` Footer adds c. |
| 4 | plugin/checks/12-constitution-enforce.py:54 | `This {tool} call violates a project invariant ({id}). {message} Source: {path}` | Anything an invariant names. Message text comes from the project's constitution | P | Y (Source path) | N | Footer covers c. Gate that each invariant `message` is non-empty, since an empty one leaves only "violates a project invariant" [INFERRED from the code at :51-54]. |
| 5 | plugin/guards/constitution.py:299 (via 12:60) | `` `{phrase}` is forbidden by this project's constitution. Use `{install_hint}` instead.`` or `Remove it or pick the project's canonical command.` Then ` Source: {path}` | A forbidden command such as pip install | Y with pkg, P without | Y | N | No-pkg branch should read: `Run the project's canonical command from the constitution (see Source).` Footer adds c. |
| 6 | plugin/guards/constitution.py:306 (via 12:60) | `` `{prog} {verb}` uses a package manager other than the project's pinned `{pkg}`. Use `{hint}` (or the matching `{pkg}` subcommand) instead. Source: {path}`` | npm in a pnpm repo and similar | Y | Y | N | Keep. Footer adds c. |
| 7 | plugin/guards/constitution.py:312 (via 12:60) | `` `{prog}` should be run through this project's shell envelope. Use `{run_prefix} {prog} ...` (constitution shell.run_prefix = `{run_prefix}`). Source: {path}`` | Bare python or runtime call | Y | Y | N | Keep. Footer adds c. |
| 8 | plugin/checks/15-intent-delta-first.py:39 | First line of `str(RecordError)`, raw | Invoking writing-plans while the requirements record is unreadable | N | N | N | `The requirements record can't be read: {err}. Fix the file (see docs/reference/intent-record.md) and retry.` Footer adds c. |
| 9 | plugin/checks/15-intent-delta-first.py:57 | `Take the yes/no on {spec}'s Requirements delta before writing the plan. Not in the record yet: {ids}.` | Moving from an approved design to writing-plans | P (says what, not how) | N | N | `Bring {ids} from {spec} to the owner for yes/no in chat, apply the answers to the record with Edit, then retry. Rules: .claude/rules/loom-process.md "The Requirements delta".` |
| 10 | plugin/checks/16-askuserquestion-option-cap.py:38 | `This question carries {n} authored options and the cap is 2. A third option means the problem needs research or holds more than one problem, so dispatch a researcher or split the question, then ask again with 2 options at most.` | Asking the owner a 3+ option question | Y | N | N | Shorten, add `Rules: .claude/rules/loom-conventions.md "The ask contract".` Footer adds c. |
| 11 | plugin/memory/recovery.py:67 (call sites 30:110, 31:57, 32:105) | `MemPalace is down ({detail}), and that blocks tasks until it's fixed. Restart the Claude Code session in {cwd}.` | Claiming, brainstorming or closing a bead while the hub is down | Y | N | N | Add `Rules: .claude/rules/loom-process.md "When memory is down".` Footer adds c. |
| 12 | plugin/memory/recovery.py:68 (same sites, plus 30:136 and 31:84 with detail "the search failed") | `MemPalace is down ({detail}), and that blocks tasks until it's fixed. Try {RESTART_TEXT}, and if it stays down see {RUNBOOK} in the loom repo.` | Same as 11 | Y | Y | N | Keep. Footer adds c. |
| 13 | plugin/checks/32-memory-close.py:35 (emitted :144) | `Save what bead {id} taught before closing it: decisions and why, what went wrong and what fixed it, standing preferences, where things live. Use mempalace_add_drawer or mempalace_kg_add (load them with ToolSearch select:...). If nothing is worth keeping, close it with --reason "Memory: nothing to save, <why>".` | `bd close` with no saved memory | Y | N | N | Over 300 chars. Cut the ToolSearch string, add `Rules: .claude/rules/loom-process.md "What to save"`. Footer adds c. |
| 14 | plugin/spine/dispatch.py:35 (used :201) | `Check {name} crashed. Ask the owner to look at the Loom log.` | Anything. A fail-closed check crashed | P | N | N | `Check {name} crashed, so this call is blocked. Retry once, then report it with the command and the last Loom log lines.` Footer adds c. |
| 15 | hooks/bd-remember-guest-guard.sh:93-101 | Multi-line heredoc: `Guest mode + host bd. Refusing bd remember ... Use a MemPalace drawer instead: mempalace_add_drawer wing=<project> room=notes ... Bypass ...: loom guest off` | `bd remember` in a guest repo | Y | N | N | Legacy bash, outside the spine, so it gets no footer. Add the bead line inline, or fold it into a plugin check. Not registered by the plugin (absent from plugin/hooks/hooks.json, and settings.snippet.json has no hooks stanza at line 2). Guests register it by hand [INFERRED from the header at :1-40]. |

Not a deny: `hooks/pre-push-mkdocs-strict.sh:116-140` prints WARN and exits 0. `hooks/post-rewrite.sh` has no exit 2. Checks 20, 25, 35, 45, 50, 60 and 70 have no exit-2 path.

## Counts

- Deny messages: 15 distinct templates (14 in the spine path, 1 legacy bash). Rows 11 and 12 are one function at five call sites. Row 4 is project-authored text. Plus 4 files in rework.
- Give a route (a = Y): 11 of 15 (rows 1, 2, 3, 5 with pkg, 6, 7, 10, 11, 12, 13, 15). Partial: rows 4, 5 without pkg, 9, 14. None: row 8.
- Point to a rules file or doc (b): 5 (rows 4 to 7 via Source, row 12 via RUNBOOK).
- Carry a file-a-bead line (c): 0 of 15. The spine footer offers `loom allow`, which is a different escape, and the bash guard offers `loom guest off`.

## Mechanism

Pick: the spine appends a standard footer for c, and each check owns its route (a) plus a rules pointer (b).

1. The footer carries the file-a-bead line. It's identical for every check, so repeating it in 15 places invites drift and eats the character budget. `DENY_MAIN` and `DENY_WORKER` already append lines (`dispatch.py:29-38`), so this is one more sentence there. Main's version: `If this is wrong, file a bead titled "loom check {name} blocked: <what you did>" with the command, this text and what you expected.` The worker version tells the worker to put the same report in its return to the main session, because a worker shouldn't run `bd create` itself [INFERRED from the worker template at :34-38].
2. The check owns a and b, because only the check knows what the agent was trying.
3. `CRASH_LINE` goes through the same wrapper, so the crash path gets the footer for free.
4. The legacy bash hook (row 15) is outside the spine. I'd fold it into a plugin check.

The one-line limit. It's the dispatcher's own (`dispatch.py:82-83`), and `common.deny` flattens newlines (`plugin/guards/common.py:37-40`). The footer sits outside that limit, so the agent sees 3 sentences while the check's line stays short. Keep the limit on the check's own line. It keeps the reason scannable and gives a test something to count. Rows 10 and 13 are over 300 chars today, so trim them rather than lifting the limit. If b doesn't fit, let the spine add it from a new `rules:` header field on each check, which also makes b gateable [INFERRED design, not one of the 8 current header keys].

How Claude Code shows stderr. `docs/reference/claude-code-hook-semantics.md` doesn't say. It only states that exit 2 blocks (line 44). The bash guard header says "Claude Code surfaces stderr and aborts the tool call" (hooks/bd-remember-guest-guard.sh:41-42). I think the full stderr reaches the agent as the block reason, and the spine's own multi-line wrapper already relies on that. Confirm against code.claude.com/docs/en/hooks before shipping anything longer.

## Gate test (gate-don't-advise)

Add `lib/tests/deny-guidance.test.sh` to `script/test`. Three parts.

1. Footer test. Feed `dispatch.py` a fixture check that exits 2 with a bare "no". Assert the full stderr contains `file a bead` for a main payload and for a worker payload (with `agent_id`). Assert the same for a crashing fail-closed fixture. This fails if anyone removes the footer. It's the load-bearing test.
2. Guidance test per check. For every `plugin/checks/*.py` and `plugin/guards/*.py` with `common.deny(` or `sys.exit(2)`, extract each literal and fail unless it carries a route marker (a backticked command, or one of `Use `, `Run `, `Fix `, `Save `, `Bring `, `see `) or a `.md` path. Row 8 and any bare `str(e)` fail today, which is the point.
3. Legacy test. Fail on any `hooks/*.sh` with `exit 2` and no `file a bead` text.

Test 2 is a heuristic and can pass a vague line that happens to contain `Use `. That's acceptable because test 1 guarantees c and test 2 only has to catch the two shapes in the inventory, the flat refusal and the raw exception.
