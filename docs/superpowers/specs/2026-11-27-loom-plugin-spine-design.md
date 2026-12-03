# Loom as a per-repo plugin

## Bottom line

Loom becomes one Claude Code plugin, off by default. `loom adopt`, a shell command, turns it on for a repo that commits its team process. `loom guest` turns it on for a repo where nothing Loom makes gets checked in. Every other repo never sees Loom.

Hooks run through one dispatcher per event. It runs registered checks in a fixed order and logs every outcome. The plugin starts with no checks and no skills, and each piece returns as its own change with a stated reason. The intent layer's apply gate is the first real check.

## Intent

Frank pulled Loom's hooks because "they'd become cumbersome and were effecting other repos", and agents "kept having to work around them". The transcripts back this up:

- 227 blocks between 10-02 and 11-12, all in repos other than loom. Loom's older transcripts aren't on disk, so loom's own count is unknown.
- 144 came from the worktree path guard. Agents dodged it by switching to the shell 60 times.
- One check is turned off for good in `~/.zshrc.local`.

Full report: `/tmp/claude-1000/-home-fkberthold-repos-loom/d8663304-50ad-4645-851a-5f6b79919365/scratchpad/hook-friction-report.md`.

Success, in Frank's words: "any Loom repo will behave like a software development team, while non Loom repos will be loose interactive systems."

## Goals

- Off repos see nothing from Loom.
- Adopted and Guest repos get the whole process.
- Guest repos commit nothing Loom made.
- Agents ask the owner instead of dodging a gate.
- Every block, exception and error gets logged.
- Pieces return one at a time, each with a reason.

## Non-goals

- Bringing back any old check. Each is its own later change.
- Moving loom's 17 skills, 18 commands and 4 agents now.
- Registering hooks in `settings.json`.
- Syncing logs across machines.

## Anti-goals

The build fails, even if it runs, if any of these happen:

- Loom text or checks show up in an Off repo.
- Agents learn to dodge a gate (shell pivots, blind retries).
- An agent grants itself an exception.
- A Guest repo's history shows Loom (files, bead IDs, branch names).
- A dispatcher failure turns every check off with nobody told.

## Constraints

- A Claude Code plugin with `defaultEnabled: false`, installed from loom's GitHub repo as its marketplace.
- Plugin hooks fire inside subagents. Separately registered hooks on one event run in parallel, in no set order.
- Hook output is capped at 10,000 characters.
- PreToolUse denies with exit 2 and stderr, or JSON `permissionDecision: "deny"`. PostToolUse feeds back through `additionalContext`.
- Project-scope plugins load only after the folder trust check.
- Loom's constitution: bash, `python3 -I` kernels allowed, no package installs.
- Gate, don't advise. Every correctness check runs in `script/test`.
- Frank's prose rules for any text a person reads.

Docs: code.claude.com/docs/en/plugins/loading, /plugins/manifest-reference, /hooks.

## Approaches

Frank picked A.

1. **Loom as one plugin.** Hooks, skills, commands and agents all live in one plugin, turned on per repo. `install.sh` retires.
2. **A hooks-only plugin.** Only the dispatcher and checks live in the plugin. Skills and commands return through `install.sh` links into `~/.claude`. Rejected because those links load in every repo, which breaks the success test, and because it keeps two install paths.

Two more were dropped before the vote:

- **Hooks in `settings.json`.** That's the old way, and it caused the bleed.
- **Hook scripts copied into each repo.** Guest repos can't hold them, and copies drift.

## Decided by Frank, 2026-11-27

1. The spine comes first, before the intent layer's hooks. It starts with zero old checks, and the intent layer's apply gate registers first.
2. Hooks return in a plugin, never `settings.json`. One dispatcher per event. A registry where each check is one file stating its reason.
3. Three repo states: Off, Adopted and Guest. Guest is "stealth" mode: none of Loom's work gets checked in, for example on an open source repo that won't adopt Loom.
4. When an agent hits a gate it thinks is wrong, it asks the user, "at this stage".
5. Superpowers and beadpowers run only in Adopted and Guest repos. The planning rules move from `~/.claude/CLAUDE.md` into Loom's rules template. Personal rules (voice, trailers, MemPalace notes) stay global.
6. Approach A, Loom as one plugin.
7. An Adopted repo travels. It works on another machine, or for someone else who clones it, after one `loom adopt`.

## The design

### Repo states

| | Off | Adopted | Guest |
|---|---|---|---|
| Plugin enabled | nowhere | project scope, committed | local scope, never committed |
| Loom config | none | `.claude/workflow.json`, committed | `.claude/workflow.json` with its `.guest` block, excluded |
| Rules file | none | committed | excluded |
| Beads | whatever the repo has | `.beads/`, committed | `~/.loom/guests/<repo-key>/.beads`, the host's own `.beads/`, or none |
| Git hooks | none | pre-commit | pre-commit, commit-msg, pre-push |

"Excluded" means listed in `.git/info/exclude`, which git never commits. Loom already manages a block there (`lib/info-exclude.sh`).

State resolves through the repo's common git directory (`git rev-parse --git-common-dir`), not the worktree's files. A Guest repo's config is untracked, so it doesn't exist in a new worktree. Without this rule, a worker in a worktree would see the repo as Off.

Superpowers and beadpowers get turned off at user scope once. After that, the state commands turn them on per repo at the same scope as Loom.

### State commands

The commands live in a shell CLI, `loom`, put on the PATH by one link in `~/.local/bin`. A plugin's own commands load only once the plugin is on, so the switch can't live inside the plugin. A user-scope slash command or an always-on starter plugin would put Loom text in every repo. Frank runs `! loom adopt` in a session, or runs it in a terminal.

`loom adopt`, `loom guest`, `loom off` and `loom status`. The first three each:

- turns the Loom plugin, superpowers and beadpowers on or off at the right scope
- writes or removes the Loom config
- copies in the rules file, committed or excluded
- sets up beads (Adopted: in the repo. Guest: personal workspace, the host's own beads, or none, asked each time)
- installs or removes Loom's git hooks, chaining with any hook already there
- reports what it changed

Running one twice is safe. `loom off` asks before removing tracked files an Adopted repo committed. `loom status` reports the repo's state and whether the plugin is installed, enabled at the right scope, and loaded. A plugin that isn't loaded can't report on itself, so this is the only place that failure shows. These replace today's `commands/loom-adopt.md`, `commands/loom-guest.md` and `loom/scripts/loom-guest`. Guest's repo key gets built from the common git directory, not the worktree path (today's `loom/scripts/loom-guest:32-38`), so every worktree of a repo shares one key.

### The dispatcher

`hooks.json` registers one command each for PreToolUse, PostToolUse and SessionStart. On each call the dispatcher:

1. reads the input JSON once
2. resolves the repo state, and exits at once if Off
3. loads the checks registered for the event, in filename order
4. matches each check on tool name plus an optional command or path pattern, before starting it, so a call that matches nothing costs one process
5. runs the matching checks in order. The first deny wins and ends the run. Context text from several checks is combined.
6. logs every outcome

At SessionStart, checks share one budget under 10,000 characters, split by a priority each check declares. Text over budget gets cut, with a pointer to the full text in a file.

Each check declares `fail: open` or `fail: closed` for its own crashes. If the dispatcher itself crashes, it fails open, logs the error, and the next SessionStart status line reports it.

### Check files

Each check is one file in the plugin's `checks/` directory, with a header. The fields are fixed, and the syntax is the builder's call:

```
# check: intent-apply-gate
# event: PreToolUse
# tools: Edit|Write|MultiEdit|Bash
# match: path .claude/requirements.yaml
# fail: closed
# reason: No requirement goes active without the owner's reply on that item.
# added: 2026-11-28, intent layer phase 1
```

A check gets the parsed input on stdin, plus the repo state, repo root, repo key and transcript path. It answers allow, deny with one line naming the next step, or context text. A suite test fails on any check file with a missing header field.

### Owner verification

One shared library function answers a single question: does the live transcript show the owner sent text containing this quote? It counts only real prompts the owner typed or pasted. Tool results, hook output and system reminders don't count, though some of them sit in user-role entries of the transcript.

Two things use it: the intent layer's apply gate and exceptions. The apply gate refuses outright inside a worker (the hook input carries `agent_id`), whatever the transcript says. Exceptions verify against the main session's transcript. The docs say SubagentStop gets the main transcript as `transcript_path` and the worker's own as `agent_transcript_path`. Whether PreToolUse inside a worker does the same needs a test before this is built.

### Exceptions

- A deny tells the agent to ask the owner. The agent names the check and says why it thinks the check is wrong here.
- If the owner agrees, the agent records a request: the check, the exact command or path, and the owner's words. It goes in `~/.loom/state/<repo-key>/exceptions.jsonl`.
- On retry, the dispatcher checks the quote through owner verification, allows the call once, and marks the request used.
- Every exception is logged against its check.
- There's no environment-variable bypass. The old `LOOM_*_SKIP` variables are ignored.
- A blocked worker reports to the main session, which asks the owner and records the request. The worker then retries, and the dispatcher verifies the quote against the main session's transcript.

### Log and report

- One JSONL file per repo, under `~/.loom/logs/<repo-key>/`. Each line records the time, the session, main session or worker, the check and the outcome (allow, deny, context, exception, error). Denies also record the command or path, shortened.
- Logs live outside the repo in every state, so Guest stays clean.
- `loom-hook-report` summarizes each check: fires, denies, exceptions and errors. It also counts dodges, meaning a deny followed within 3 calls by a switch to another tool. That's the pattern the mining found.
- The SessionStart status line names any check whose exceptions or dodges pass a threshold. Whether to fix or drop it is Frank's call, so this is a nudge, not a gate.

### Guest guards

- **pre-commit** refuses staged Loom files: anything on Loom's exclude block, plus `.beads/`, `.claude/workflow.json`, `.claude/rules/loom-*`, `.claude/requirements.yaml` and `docs/superpowers/`. When Guest uses the host's own beads, `.beads/` is allowed.
- **commit-msg** refuses Loom-specific references: the personal beads workspace's ID pattern and Loom's own mentions. It leaves Claude's attribution lines alone. Frank's global trailer rule and the host's own policy govern those.
- **pre-push** refuses a branch whose name carries a personal-workspace bead ID. The host's bead IDs pass.

All three chain with any existing hook of the same name rather than replacing it.

### Rules move

Loom's rules template, `templates/rules/loom-conventions.md`, gains the planning rules from `~/.claude/CLAUDE.md`:

- no plan mode
- brainstorm, then writing-plans
- create-beads in a beads project, then claim and close each bead

The global file keeps the voice, trailer and MemPalace rules. The global edit happens only after the plugin works in at least one repo, so the planning rules never vanish in between.

### Rules file assembly

The rules file gets assembled from sections, each tagged with the piece it belongs to. Only sections for returned pieces ship. The first ship holds the planning rules and the bead conventions. A suite test fails when a shipped rules file names a command, skill or script the plugin doesn't carry. Sessions in a Loom repo never get told about tools that aren't there.

### Adopted repos travel

- The plugin installs from loom's GitHub repo as its marketplace.
- An Adopted repo's committed settings name that marketplace, so a fresh clone can find it. The reviewer found an `extraKnownMarketplaces` setting for this. Confirm it during planning.
- Git never carries hooks, so after a clone one `loom adopt` installs them. It also confirms the plugin is installed and loaded.
- On a machine where someone develops loom itself, a local override points the marketplace at the checkout.
- Loom changes reach other machines only once they're pushed.

### Plugin layout

The plugin lives in the loom repo, which doubles as its marketplace. Only pieces that have returned load. A skill or check that hasn't returned must stay invisible. Returned pieces refer to each other with the `loom:` prefix.

## This project's deliverables

1. Plugin skeleton and marketplace entry, `defaultEnabled: false`.
2. The dispatcher for PreToolUse, PostToolUse and SessionStart.
3. The check header format and its suite test.
4. Owner verification.
5. Exceptions.
6. The log and `loom-hook-report`.
7. The `loom` CLI (adopt, guest, off, status), including plugin scoping, rules assembly and sync, beads setup and git hook chaining.
8. The Guest git guards.
9. The rules move, with Frank's OK before the global `CLAUDE.md` edit.
10. A test-only fixture check that proves the dispatcher. No real check ships in this project.
11. Rollout: loom itself goes Adopted. Frank names the state of every other repo.

The intent layer's phase 1 follows. Its design doc gets updated to register the apply gate as the first check, and its pre-commit regeneration joins the pre-commit hook this project installs.

## Review focus

The failure modes most likely to bite, each needing a test in the task that owns it:

1. **Transcript parsing.** Tool results and hook output appear in user-role entries. Owner verification must reject a quote that only appears there.
2. **Existing git hooks.** A repo with its own pre-commit (bd's, husky's) keeps working after `loom guest` and after `loom off`.
3. **Worktrees in Guest repos.** A worker in a fresh worktree resolves Guest, not Off.
4. **Latency.** Loom repos run the dispatcher on every tool call. The no-match path gets measured and reported.
5. **Plugin not loaded.** An untrusted folder or a disabled plugin leaves a repo with no checks. `loom status` must say so plainly.
6. **Which transcript a worker's hook gets.** Test it before building exceptions and the apply gate.
7. **A fresh clone of an Adopted repo** on a machine without Loom. Until `loom adopt` runs, the repo must not half-work silently. `loom status` and the clone's first session should make the missing step plain.

## Calls Claude made

Check these. None came from Frank.

1. First deny wins. Checks run in filename order.
2. A dispatcher crash fails open, gets logged, and is reported at the next session start.
3. Logs and exceptions live under `~/.loom/`, outside the repo, in every state.
4. No environment-variable bypass of any kind.
5. An exception covers one call, for the exact command or path.
6. State resolves through the common git directory.
7. Guest gets three git guards: pre-commit, commit-msg, pre-push.
8. `loom off` is a third command, and `loom status` a fourth.
9. The global `CLAUDE.md` edit waits until the plugin works in one repo.
10. A deny followed by a tool switch within 3 calls counts as a dodge.
11. SessionStart checks split one output budget by priority.
12. The state commands live in a shell CLI, not slash commands.
13. The apply gate refuses inside workers. Worker exceptions verify against the main session's transcript.
14. Guest keeps the old option of using the host's own beads, and the guards allow it.
15. The commit-msg guard refuses only Loom-specific references, not Claude's attribution lines.
16. The rules file ships only returned pieces' sections, gated by an existence test.

## Left to the builder

- Where the plugin sits in the repo, and how unreturned pieces stay invisible.
- Header syntax and the log's extra fields.
- The report's layout.
- How git hook chaining works.
- The dodge threshold, and the latency target once measured.

## Sources

- Brainstorm state: `~/loom-research/2026-11-27-intent-layer/01-brainstorm-state.md`, spine section S1 to S9
- Hook friction report: path above
- Old hooks: `hooks/` (22 scripts), `settings.snippet.json` (20 entries)
- Guest mode today: `docs/how-to/guest-mode.md`, `lib/info-exclude.sh`, `lib/loom-bd-env.sh`, `docs/reference/workflow-json.md`
- Intent layer design: `docs/superpowers/specs/2026-11-27-intent-layer-design.md`
