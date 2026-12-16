# The Loom plugin

Loom ships as one Claude Code plugin, off by default. The `loom` CLI switches it on per repo. This page covers the three repo states, the state commands, the check file format, exceptions, the log and report, and how to develop loom itself. It opens with what the plugin system does, as probed.

## Probe results

Probed 2026-11-28 on Claude Code 2.1.332 with a throwaway plugin (`loom-probe`, `defaultEnabled: false`) from a folder marketplace, in two scratch git repos. Every answer below comes from a real `claude plugin` call or a `claude -p` session whose hooks logged their input.

| # | Question | Answer |
|---|---|---|
| Q1 | Does a relative `./probe` source install? | Yes. `claude plugin install loom-probe@loom-probe-mkt --scope local` printed "Successfully installed". |
| Q2 | What does install write? | `marketplace add <dir>` adds the marketplace to user `extraKnownMarketplaces` (source `directory`). `install --scope local` adds an `installed_plugins.json` entry (`scope`, `installPath`, `version`, `installedAt`, `lastUpdated`, `projectPath`) and writes `"enabledPlugins": {"<id>": false}` to `.claude/settings.local.json`, since the manifest says `defaultEnabled: false`. It wrote nothing to user `enabledPlugins`. Enabling is a separate step. |
| Q3 | Do hooks fire only where enabled? | Yes. With local `true`, repo-a logged SessionStart and PreToolUse. Repo-b logged nothing. |
| Q4 | What does a worker's PreToolUse get? | The main session's `transcript_path` and `session_id`, plus `agent_id` and `agent_type` (`general-purpose`). A worker's hook never sees its own sidechain file. |
| Q5 | How do scopes combine? | User `false` plus project `true` fires. User `false` plus local `true` fires. Project `true` plus local `false` is silent. Nothing set is silent, so `defaultEnabled: false` holds. A direct JSON edit takes effect at the next session. |
| Q6 | Does PreToolUse `additionalContext` reach the model? | Yes. The session quoted `PROBE-CONTEXT-7731` and said a hook added it before each call. |
| Q7 | Does `CLAUDE_ENV_FILE` work at SessionStart? | Yes. The hook wrote `export LOOM_PROBE=1` and the Bash tool printed `probe=1`. |
| Q8 | Do edits in a folder marketplace need an update? | No. `claude plugin update` said the plugin "is read from its folder" and "Edits there take effect at the next session start or /reload-plugins." The next session ran the edited hook. |
| Q9 | Does a project's GitHub `extraKnownMarketplaces` entry replace a same-name folder marketplace? | No. `claude plugin marketplace list` still showed the folder source, and hooks still ran from the folder. |
| Q10 | Does a `!` command the owner types reach hooks? | Not in bash mode. Probed 2026-11-29 with logging hooks in a scratch repo. The transcript held `<bash-input>` and `<bash-stdout>` entries, and neither PreToolUse nor UserPromptSubmit fired. A line that didn't switch the prompt into bash mode (one try had a leading space) arrived as an ordinary message. The model then ran it with the Bash tool, which did fire PreToolUse. |

Two side facts:

- `installed_plugins.json` is `{"version": 2, "plugins": {"<id>": [<entry>, ...]}}`, one entry per install scope.
- On Frank's machine `~/.gitignore` already ignores `.claude/settings.local.json`. Guest mode still excludes it explicitly, since other machines may not.

### What this means for the build

- Install once at user scope. The plugin stays off everywhere until a repo's settings say `true`, and a repo's `true` beats the user `false` that install writes (Q2, Q5).
- Worker exceptions verify against `transcript_path` as given, since a worker's hook already gets the main transcript (Q4).
- A check can refuse a Bash tool call of `loom off` without blocking the owner's own `! loom off` (Q10).
- Developing loom: add `~/repos/loom` as the `loom` marketplace at user scope. Edits load at the next session or `/reload-plugins` (Q8), and a committed GitHub declaration doesn't displace it (Q9).

## Repo states

A repo is Off, Adopted or Guest, and Off is the default. Loom installs once at user scope and stays off everywhere until a repo turns it on. In an Off repo the dispatcher exits 0 with no output and writes nothing.

| | Off | Adopted | Guest |
|---|---|---|---|
| Plugin enabled | nowhere | project scope, committed | local scope, never committed |
| Settings | none | `.claude/settings.json`, committed | `.claude/settings.local.json`, excluded |
| Loom config | none | `.claude/workflow.json` with `"state": "adopted"` and `loom_added`, committed | `.claude/workflow.json` with its guest block, excluded |
| Rules file | none | `.claude/rules/loom-process.md`, committed | same file, excluded |
| Beads | whatever the repo has | `.beads/`, committed | personal workspace, the host's own `.beads/`, or none |
| Git hooks | none | pre-commit | pre-commit, commit-msg, pre-push |

"Excluded" means listed in the `# BEGIN LOOM` block of `info/exclude` in the common git directory. Git never commits that file.

State resolves through the common git directory, not the worktree's files. A Guest repo's config is untracked, so a new worktree wouldn't have it. Resolving through the common directory means a worker in a worktree still sees the right state, and every worktree of a repo shares one repo key.

One side effect: Guest's exclude block also hides the host's own new files under `docs/superpowers/` while Guest is on.

## State commands

The `loom` CLI switches a repo between states. It never prompts, so every choice is a flag. Run it as `! loom adopt` in a session, or in a terminal.

| Command | Effect |
|---|---|
| `loom adopt` | Makes the repo Adopted. Writes the settings, config and rules file for you to commit, sets up beads and installs the pre-commit hook. |
| `loom guest --beads=personal\|host\|none` | Makes the repo Guest. Nothing it writes gets committed. Without `--beads` it lists the choices and stops. |
| `loom off [--remove-tracked]` | Turns Loom off. Removes what Guest wrote. An Adopted repo commits its Loom files, so it needs `--remove-tracked`, which removes them from the working tree. You then commit the removal. `.beads/` stays. |
| `loom status` | Reports the state, whether the plugin is installed and enabled at the right scope, and what's missing. |
| `loom exception <check> (--target T \| --last-deny)` | Records an exception request. See [Exceptions](#exceptions). |

Each state command is safe to run twice. Adopt records what it added under `loom_added` in `.claude/workflow.json`. `loom off --remove-tracked` takes out only those entries, so other content in `.claude/settings.json` stays and the file ends byte-for-byte equal to how it started, as long as it's 2-space JSON with a trailing newline. A Loom key that was already there with a different value is recorded under `loom_replaced` and put back by `loom off`.

`--beads=host` needs a `.beads` folder in the repo. `--beads=personal` keeps a workspace at `~/.loom/guests/<repo-key>/.beads`.

### Guest refusals

`loom guest` writes nothing tracked and exits 1 with a message when any of these hold:

- the hooks directory sits outside the repo's own git directory (a global `core.hooksPath`, or husky's in-tree folder)
- the repo is bare and has worktrees
- the repo is a submodule
- a Loom path is tracked, or can't be ignored

### Guest guards

Guest installs three git hooks, each chained with any hook already there.

- **pre-commit** refuses staged Loom files. That's anything in the exclude block plus `.beads/`, `.claude/workflow.json`, `.claude/rules/loom-*`, `.claude/requirements.yaml` and `docs/superpowers/`. With `--beads=host`, `.beads/` is allowed.
- **commit-msg** refuses Loom-specific references in the message. It leaves attribution lines alone.
- **pre-push** refuses a branch whose name carries a personal-workspace bead ID.

### Adopted repos travel

An Adopted repo's committed settings name the `loom` marketplace, so a fresh clone can find the plugin. Git never carries hooks, so after a clone one `loom adopt` installs them and confirms the plugin is installed and loaded. Loom changes reach other machines automatically after a push, because the committed `loom` marketplace entry sets `autoUpdate`. The plugin manifest carries no `version`, so installs track the commit SHA.

A machine that has never run Loom needs a one-time bootstrap. The first session in a fresh clone has no plugin loaded, so run these in a terminal:

1. `claude plugin marketplace add fkberthold/loom`
2. `claude plugin install loom@loom --scope user`
3. `~/.claude/plugins/marketplaces/loom/plugin/bin/loom adopt`

The last step links `loom` into `~/.local/bin` and installs the git hooks. After that `loom` is on PATH.

## The dispatcher

`plugin/hooks/hooks.json` registers the dispatcher once each for PreToolUse, PostToolUse and SessionStart. It also registers 4 bd primer slots for SessionStart, outside the dispatcher (see [bd primer slices](bd-primer-slices.md)). On each call the dispatcher:

1. reads the input JSON once
2. resolves the repo state and exits at once if Off
3. loads the checks registered for the event, in filename order
4. matches each check on tool name plus an optional pattern, before starting it
5. runs the matching checks in order

Measured on 2026-11-29, a Bash call with the state guard running costs a median of 58 ms (`lib/tests/spine-latency.test.sh`, which fails above 250 ms).

The first deny wins and ends the run. Context text from several checks is combined.

A deny never reaches the agent as a flat refusal (loom-REQ-64). The agent sees the check's own line, then the spine's lines. The check's line gives the route to what the agent was trying, or the rules file to read. The spine adds how to ask for an exception (see [Exceptions](#exceptions)) and a line on filing a bead when the block itself looks like a Loom bug. A main session is told to run `bd create` with the command, the message and what it expected. In a repo with no `.beads` it's told to report the block to the owner instead. A check line that already says "file a bead" gets no second one. A worker is told to put the same in its report so the main session can file the bead. A fail-closed check that crashes gets the same wrapper, and its line says to retry once and then report it. A PostToolUse deny carries the check's line and the bead line. `lib/tests/deny-guidance.test.sh` gates all of it. It fails when the footer goes missing, when a deny literal in `plugin/checks` or `plugin/guards` has no route marker or `.md` path or runs past 300 characters, and when a legacy hook that exits 2 lacks the bead line. The dispatcher fails open if it crashes, logs the error, and the next SessionStart status line reports it. Hook output is capped at 10,000 characters.

## Check files

A check is one executable file in `plugin/checks/`, named `<NN>-<check>.<ext>`, with a header of `# field: value` lines at the top.

| Field | Meaning |
|---|---|
| `check` | The check's name. Must match the filename without its number prefix and extension. |
| `event` | One or more of `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `UserPromptSubmit`, `SessionStart`, `Stop`, `SubagentStop` and `PreCompact`, split by spaces or commas. On `Stop` and `SubagentStop` the spine drops any deny or context, since a deny there would keep the turn going. On `PreCompact` it drops them too, and only an enforced rule record can hold a manual compaction. |
| `tools` | A regex on the tool name. Required when the check names a tool event. |
| `match` | Optional. `path <glob>`, `command <regex>`, or `path <glob> command <regex>`. With both, a Bash call goes by the regex and every other tool by the glob. |
| `fail` | `open` or `closed`. What a crash of this check means. |
| `reason` | One sentence on why the check exists. |
| `added` | The date and the piece that added it. |
| `priority` | An integer. Required for SessionStart, where checks share one budget. |
| `listen` | Optional, `yes` only. The check is a `.py` file with `handle(payload)`, and the spine calls it in-process instead of starting a process. It must be `fail: open`. Its output and its exceptions are dropped, so it can't block or add context. `01-event-log.py` (loom-41om) is the one listen check. |

Example:

```
# check: intent-apply-gate
# event: PreToolUse
# tools: Edit|Write|MultiEdit|Bash
# match: path *.claude/requirements.yaml
# fail: closed
# reason: No requirement goes active without the owner's reply on that item.
# added: 2026-11-29, intent layer phase 1
```

A `path` glob matches each path relative to the toplevel of the call's `cwd`. A file inside a worktree under that toplevel comes out as `.worktrees/x/...`, so a glob that should match it there starts with `*`. The `*` spans `/`. For Bash, every word of the command is a candidate path. Words split at whitespace, at `;`, `&`, `|`, `(`, `)`, `<`, `>`, backticks and `$(`, and at the quotes, commas and brackets a path can sit between inside code (`'`, `"`, `,`, `[`, `]`, `{`, `}`). So `open(".claude/requirements.yaml","w")` in a `python3 -c` string still names the record.

A check reads the parsed input on stdin. Its exit code is the answer.

| Exit | Meaning |
|---|---|
| 0, no output | Allow. |
| 0, with stdout | Allow, and add the text as context. |
| 2 | Deny. The one stderr line names the next step. |
| anything else | A crash. The check's `fail` field decides, and the run is logged as an error. |

A check that runs past 10 seconds counts as a crash. A deny is exit 2 plus stderr. A check never emits `permissionDecision: "allow"`, since that would skip the user's own permission prompts. A suite test fails on any check file with a missing header field. An empty `match:`, a repeated key, or a key outside the eight known ones also makes the header invalid, and the suite rejects such a check. At run time the dispatcher skips a check whose header is invalid, so it never runs, and the next SessionStart logs a header error.

## Shipped checks

### loom-state-guard

`plugin/checks/05-loom-state-guard.py` is fail closed and has no `match` line, so it runs on every Edit, Write, MultiEdit and Bash call in an adopted or guest repo. It protects the files Loom trusts:

- any `.jsonl` file under `~/.claude/projects/`, which holds session and worker transcripts. Other files there, like memory notes, stay writable.
- anything under `~/.loom/state/`, which holds the exception records
- anything under `~/.loom/logs/`, which holds the hook log. `loom allow` trusts the deny records there (Ruling 16).
- any path ending in `/.claude/workflow.json`

Paths are expanded (`~`, `$HOME`), resolved against the call's `cwd`, then run through `realpath`. The rules run in order.

1. Edit, Write or MultiEdit on a protected path is denied.
2. A Bash simple command of `loom off` is denied. Owner `!` commands never reach PreToolUse (Q10), so the deny line tells the agent to ask the owner to run `! loom off`.
3. Bash that writes a protected path is denied. A write is a `>`, `>>`, `>|` or `&>` redirect, `tee` or `truncate` on the path, `cp` or `mv` with the path as the destination, `dd of=`, or `sed -i`. An input redirect and its file, like `</dev/null` or `<&0`, drop out before `cp` takes its last argument. A `cp` or `mv` into `~/.loom/state`, `~/.loom/logs` or `~/.claude/projects` itself counts too.
4. Bash that removes or moves a protected folder is denied. That's `rm`, `unlink`, `shred` or `mv` on one of those three folders, on a protected file under them, or on a folder that holds them, like `~/.loom`, `~/.claude` or `~`. It also covers `rm -r` on one project folder directly under `~/.claude/projects`, and any of those commands on a repo's `.claude` folder when it holds `workflow.json`. Wiping the state would drop the "used" marks on exception records, so one `loom allow` could be spent twice. These shapes are denied too:
    - `ln` with a protected file or folder as the link
    - `find` with `-delete`, or `-exec rm`, starting at a protected file or folder
    - `rsync` into a protected path, or with `--delete` into a folder above one
    - `xargs rm` with a protected path on its command line, a pipe or a here-string
    - `rm $(...)` or a backtick that names a protected path
5. Any other Bash that names a protected path or one of the three folders is allowed, and the check logs a `note` record (`names-protected`). The report counts these as `noted`.
6. Everything else is allowed silently.

The guard reads Bash with shell quoting rules (`plugin/spine/shellwords.py`, which the apply gate shares). Rules 2 to 4 look only at real simple commands, split at `;`, `&`, `|`, parentheses, backticks and newlines outside quotes. A command's name is its first word after any reserved words (`if`, `then`, `else`, `elif`, `do`, `while`, `until`, `!`, `{`), `NAME=value` assignments and wrappers. The wrappers are `sudo`, `env`, `command`, `exec`, `nohup`, `nice`, `timeout` and `time`, along with their flags, and the duration for `timeout`. So `sudo rm -rf ~/.loom/state` and `FOO=1 loom off` are both denied. Quoted text is one word, so `git commit -m "loom off is the owner's move"` and `grep -c ">"` on a transcript both pass. These parts are read as commands too:

- what's inside a `$(...)` or backtick, even inside double quotes. The prose around it in a quoted word isn't a command.
- the string after a shell's `-c`, and the words after `eval`
- the code after `-c` or `-e` for `python3`, `python`, `node`, `perl` or `ruby`, with the quote-blind scan below
- a heredoc body whose line names `bash`, `sh`, `zsh`, `dash`, `ksh`, `python3`, `python`, `node`, `perl`, `ruby`, `eval` or `source`, with the quote-blind scan

Other heredoc bodies, like a commit message or a file that `cat` writes, are text. A `<<` inside quotes or a comment doesn't start a heredoc, so it can't hide the lines after it.

A command with an unbalanced quote, or one longer than 200,000 characters, gets the older quote-blind scan. So does any command if Python's `shlex` ever drops the private lookahead buffer the guard reads to tell a quoted `>` from a real one. A quoted `$((` that bash would read as a command, like `"$((loom off) )"`, and nesting past 50 levels get the same scan. It splits at separators, `$(`, parentheses and backticks, even inside quotes, so it errs toward denying. The note pass (rule 5) is always quote-blind, so prose that names a protected file still counts.

A payload the check can't read is allowed, since a crash here would deny every call. A disguised write gets past it (decision 22). A script that builds the path at run time, a path built from a variable or a command substitution, a glob, and a `cd` into the directory followed by a bare filename are all outside what a string scan can see. The guard stops the accidental and the casual write, and the `note` records are how a human finds the rest.

Known limits, none of them denied:

- a heredoc fed to a shell by a pipe, like `cat <<EOF ... EOF | sh`, and `. /dev/stdin <<EOF`
- `find` that deletes from a folder above a protected one, like `find ~ -name '*.jsonl' -delete`
- `rm -r` on a folder two or more levels under `~/.claude/projects`
- `rsync --remove-source-files` from a protected folder
- a path that only a variable, a glob or a `cd` makes protected

`workflow.json` has a backstop for that last one (loom-mqfw). Each Bash call the guard lets through gets a copy of the repo's `.claude/workflow.json` and the main checkout's saved first. `05-loom-state-restore.py` (PostToolUse) and `05-loom-state-restore-failed.py` (PostToolUseFailure) write the copy back when the call changed the file, and report it in one line. A cancelled call fires neither, so the next PreToolUse sweeps any copy left behind. A HEAD move passes only when local main or origin/main held that file before the call. The logs, the state folder and transcripts get no copy, since Loom and Claude Code append to them while a call runs.

The same checks, with `loom-state-guard` on every PreToolUse and `05-record-owner-reply.py` on UserPromptSubmit, hold `.claude/requirements.yaml` to its approved baseline. See [The intent record](intent-record.md#the-approved-baseline).

Every deny line from this guard says what to do instead, or names `docs/reference/loom-plugin.md#loom-state-guard` (loom-REQ-64). The spine adds the file-a-bead footer, except on a pending record block, which carries only the owner route. A sweep never writes into a checkout that's gone, like a removed worktree.

The other way, `xargs rm` is denied when the same command line names a protected path only to read it.

### intent-apply-gate

`plugin/checks/10-intent-apply-gate.py` is fail closed and matches `path *.claude/requirements.yaml` plus the `command` regex `(?i)requirements\.yaml`. So it runs on Edit, Write and MultiEdit of the requirements record, and on Bash whose text names it. That covers the record at the repo root and in any worktree under it. It refuses any change that makes or changes a binding item, unless the main session's transcript shows the owner's reply to that change. The logic lives in `plugin/intent/gate.py`.

1. A worker's change is denied. A worker's read-only Bash passes.
2. Bash whose text names `requirements.yaml`, in any case, is denied unless the commands that name it only read it or stage it. The deny line says to use Edit or Write. A path the shell builds (a glob, a variable, an array subscript, code) never shows the name, so this block doesn't chase those. Rule 4 catches them. A call that is exactly one `cat > FILE <<'DELIM'` or `tee FILE <<'DELIM'` (or the double-quoted marker) is data, so its body isn't scanned. The marker must be quoted, since bash runs `$(...)` and backticks in an unquoted body. There is one target. It ends in `.md`, `.txt`, `.csv` or `.log`. A `.json` file can steer the agent, so it stays scanned. A call that holds a carriage return stays scanned too. Its path has no `..`, `~`, `$` or glob and nothing under `.git/` or `.claude/`. Its name isn't `CLAUDE.md`, `AGENTS.md`, `.mcp.json`, `settings.json` or `settings.local.json`. Any other command, separator, pipe or second heredoc in the call keeps the body scanned. The gate sees one Bash call at a time, so a later separate call that runs the doc file isn't linked to the write, and the exemption is for doc files only. A heredoc fed to an interpreter such as `python3` or `bash`, or aimed at the record, is still denied.
3. An Edit, Write or MultiEdit is rebuilt and compared with the record now. Each binding change needs a new history entry and an owner reply the transcript backs.
4. Each call it judges leaves a note for the record's approved baseline: the sha an Edit or Write will leave, or `any` for a denied Bash call the owner may grant. See [The approved baseline](intent-record.md#the-approved-baseline).

Each deny line ends with "See docs/reference/intent-record.md for the route." (loom-REQ-64), and the spine adds the file-a-bead footer. Only an allowed Edit leaves its note.

A crash denies. [The intent record](intent-record.md) has the fields, the full rules, the deny lines and the limits.

### intent-delta-first

`plugin/checks/15-intent-delta-first.py` refuses `superpowers:writing-plans` while a design's Requirements delta has IDs the record doesn't answer. It exits at once on any other Skill call. See [The delta-first check](intent-record.md#the-delta-first-check). Its header:

```
# check: intent-delta-first
# event: PreToolUse
# tools: Skill
# fail: closed
# reason: A design's Requirements delta gets the owner's yes/no before any plan is written from it.
# added: 2026-12-03, loom-6518.8
```

### intent-candidates

`plugin/checks/20-intent-candidates.py` runs on SessionStart. It never blocks a session start. The logic lives in `plugin/intent/candidates.py`. Its header:

```
# check: intent-candidates
# event: SessionStart
# fail: open
# reason: Candidates the owner hasn't answered come back when the next session starts.
# added: 2026-12-02, intent capture
# priority: 50
```

It reads the requirements record. It prints nothing unless `LOOM_STATE` is `adopted`, so a Guest repo never sees it. With no readable record it prints nothing too. Otherwise it prints up to two lines:

- When it has a session id: ``Anchors captured in this session name it in `where` as `session <id>`.``
- When proposed items or terms wait: `Requirement candidates wait for the owner's yes/no: <names>. Bring them to the owner at the end of the current task, with each one's exact text.`

### memory-session

`plugin/checks/25-memory-session.py` is one of the four memory checks. See [Memory](memory.md) for what it does, its time budget and its output lines. Its header:

```
# check: memory-session
# event: SessionStart
# fail: open
# reason: A session starts with memory working, or with the steps to fix it, and with recall for any task already in flight.
# added: 2026-12-03, MemPalace in Loom
# priority: 30
```

### memory-claim

`plugin/checks/30-memory-claim.py` is one of the four memory checks. See [Memory](memory.md) for what it does, its time budget and its output lines. For a bug bead it also prints one line reminding central to dispatch the bug-family-researcher agent, which the retired `bd-claim-research` hook used to do (loom-ltnw). Its header:

```
# check: memory-claim
# event: PreToolUse
# tools: Bash
# match: command \bbd\s+update\b[^\n]*--claim
# fail: open
# reason: Claiming a bead pulls in its memory, and memory down blocks the claim.
# added: 2026-12-03, MemPalace in Loom
```

### memory-brainstorm

`plugin/checks/31-memory-brainstorm.py` is one of the four memory checks. See [Memory](memory.md) for what it does, its time budget and its output lines. Its header:

```
# check: memory-brainstorm
# event: PreToolUse
# tools: Skill
# fail: open
# reason: Opening a brainstorm pulls in its memory, and memory down blocks it.
# added: 2026-12-03, MemPalace in Loom
```

### memory-close

`plugin/checks/32-memory-close.py` is one of the four memory checks. See [Memory](memory.md) for what it does, its time budget and its output lines. Its header:

```
# check: memory-close
# event: PreToolUse
# tools: Bash
# match: command \bbd\s+close\b
# fail: open
# reason: Closing a bead asks for its save, and memory down blocks the close.
# added: 2026-12-03, MemPalace in Loom
```

### cwd-drift-guard

`plugin/checks/06-cwd-drift-guard.py` denies `git merge`, `git push`, `bd close`, `bd update` and `bd dolt push` when the shell's cwd sits in a `.claude/worktrees/agent-*` worktree. Calls from a subagent (a payload with `agent_id` or `agent_type`) pass. The deny says to run `cd <main-root>` as its own Bash call, since a chained `cd` is denied again. See [cwd-drift-guard](cwd-drift-guard.md). Its header:

```
# check: cwd-drift-guard
# event: PreToolUse
# tools: Bash
# match: command (^|[;&|\s])(git\s+(--?\S+\s+)*(merge|push)|bd\s+(--?\S+\s+)*(close|update|dolt\s+push))(\s|$)
# fail: open
# reason: Central's shell can drift into a worker's worktree, where merge, push and bd writes land in the wrong tree.
# added: 2026-12-09, ported from hooks/cwd-drift-guard.sh (loom-27ft.2)
```

### edit-write-pwd-guard

`plugin/checks/07-edit-write-pwd-guard.py` denies an Edit, Write or MultiEdit whose target resolves outside the linked git worktree the session runs in. It does nothing in a main checkout. The deny is one line that names the worktree root. See [edit-write-pwd-guard](edit-write-pwd-guard.md). Its header:

```
# check: edit-write-pwd-guard
# event: PreToolUse
# tools: Edit|Write|MultiEdit
# fail: open
# reason: A worker in an isolated worktree can write through an absolute or ../ path into the main checkout.
# added: 2026-12-09, ported from hooks/edit-write-pwd-guard.sh (loom-27ft.2)
```

### main-checkout-edit-guard

`plugin/checks/08-main-checkout-edit-guard.py` denies an Edit, Write or MultiEdit on a source or test file in the main checkout while a bead is in progress. It runs only when `LOOM_STATE` is `adopted`, since it calls `bd`. A linked worktree cwd, docs, markdown and JSON targets or a repo with no bead in progress pass. So does a `bd` that takes longer than 4 seconds. The deny is one line that names the expected worktree and the `git worktree add` command. It classifies paths with `plugin/guards/pathclass.py`. See [main-checkout-edit-guard](main-checkout-edit-guard.md). Its header:

```
# check: main-checkout-edit-guard
# event: PreToolUse
# tools: Edit|Write|MultiEdit
# fail: open
# reason: Central can hand-edit a source or test file in the main checkout while a bead is in progress, when the work belongs in a worktree.
# added: 2026-12-09, ported from hooks/main-checkout-edit-guard.sh (loom-27ft.3)
```

### askuserquestion-option-cap

`plugin/checks/16-askuserquestion-option-cap.py` denies an `AskUserQuestion` call whose largest `options` list holds 3 or more authored options. The cap is per question. The deny names both readings of a third option, more research or more than one problem. See [askuserquestion-option-cap](askuserquestion-option-cap-hook.md). Its header:

```
# check: askuserquestion-option-cap
# event: PreToolUse
# tools: AskUserQuestion
# fail: open
# reason: A question with three or more authored options hides a research gap or a second problem (decision-routing D3 and D7).
# added: 2026-12-09, ported from hooks/askuserquestion-option-cap.sh (loom-27ft.2)
```

### git-push-bd-sync

`plugin/checks/45-git-push-bd-sync.py` adds plain-text context before a `git push` when the push target's `.beads/` has uncommitted changes. It never denies. It runs only when `LOOM_STATE` is `adopted` and `bd` is on `PATH`. A `--dry-run` push and a chain that commits before it pushes stay silent. See [git-push-bd-sync](hooks/git-push-bd-sync.md). Its header:

```
# check: git-push-bd-sync
# event: PreToolUse
# tools: Bash
# match: command (?m)(^|[;&|])\s*git\s+push(\s|$)
# fail: open
# reason: A push with uncommitted .beads/ changes leaves the git remote and the Dolt remote out of step.
# added: 2026-12-09, ported from hooks/git-push-bd-sync.sh (loom-27ft.2)
```

### constitution-enforce

`plugin/checks/12-constitution-enforce.py` denies a Bash, Edit, Write or MultiEdit call that breaks the tooling profile or a declared invariant in `.claude/project-constitution.md`. It finds the constitution by walking up from the payload's cwd and reads it with one `yq -o=json .` call. It allows the call with no constitution, no `yq` or unreadable front-matter. The deny is one line that carries the fix. See [constitution-enforce](constitution-enforce-hook.md). Its header:

```
# check: constitution-enforce
# event: PreToolUse
# tools: Bash|Edit|Write|MultiEdit
# fail: open
# reason: A tool call can break the tooling profile or an architectural invariant the project pinned in its constitution.
# added: 2026-12-09, ported from hooks/constitution-enforce.sh (loom-27ft.4)
```

### constitution-health

`plugin/checks/60-constitution-health.py` prints plain-text context at session start when a constitution exists and `yq` is missing or can't read its front matter, or the constitution trails the newest tooling manifest by more than 7 days. It also prints a conventions note when a Loom-managed project never synced Loom's conventions, its sync stamp trails them, or a Loom-owned file differs from Loom's copy. That note replaced the `loom-drift-nudge` hook (loom-ltnw). It prints nothing otherwise and never blocks. See [constitution-enforce](constitution-enforce-hook.md#constitution-health-session-start-check) and [the drift detector](convention-drift-detector.md#sessionstart-nudge). Its header:

```
# check: constitution-health
# event: SessionStart
# fail: open
# reason: A session learns when the constitution can't be enforced because yq is missing or can't read it, or has drifted from the project's tooling. It also learns when the project trails Loom's conventions.
# added: 2026-12-09, split from hooks/constitution-enforce.sh (loom-27ft.4)
# priority: 60
```

### claim-provenance

`plugin/checks/35-claim-provenance.py` reads the main transcript at session start through `plugin/guards/provenance.py` (standard library only, a port of `loom/scripts/loom-claim-provenance --central`). On resume, compact and clear it prints one `Provenance:` line for each command a final reply cited that no tool call ran, up to five. It never blocks and prints nothing when the transcript is missing. It can't see claims made from memory, where no command was run.

### context-budget

`plugin/checks/50-context-budget.py` adds a plain-text nudge when the transcript's context passes 400K tokens and again at 700K, once per tier per session. It never denies. It replaced the `context-budget-sensor` hook (loom-ltnw). See [context-budget](context-budget-check.md). Its header:

```
# check: context-budget
# event: PreToolUse
# tools: Bash
# fail: open
# reason: Quality drops as context grows, so the session hears when it passes 400K and 700K tokens.
# added: 2026-12-09, ported from hooks/context-budget-sensor.sh (loom-ltnw)
```

### pytest-tempdir-prune

`plugin/checks/70-pytest-tempdir-prune.py` deletes `<repo>/tmp/pytest-of-*` folders older than 24 hours at session start. It prints nothing and never blocks. It replaced the `pytest-tempdir-prune` hook (loom-ltnw). See [pytest-tempdir-prune](pytest-tempdir-prune.md). Its header:

```
# check: pytest-tempdir-prune
# event: SessionStart
# fail: open
# reason: Pytest leaves a tmp/pytest-of-* folder per run, and they pile up in the repo.
# added: 2026-12-09, replaces hooks/pytest-tempdir-prune.sh (loom-ltnw)
# priority: 70
```

## Exceptions

An owner can allow one denied call without disabling the check. No environment variable bypasses a deny, and the old `LOOM_*_SKIP` variables are ignored. Two checks that never deny keep their hooks' opt-outs: `LOOM_DRIFT_NUDGE_SKIP=1` silences the conventions note in `constitution-health`, and `LOOM_PYTEST_TEMPDIR_PRUNE_SKIP=1` turns off `pytest-tempdir-prune`.

1. A deny tells the agent to ask the owner, naming the check and why it may be wrong here. If the check itself looks broken, the deny also says to file a bead.
2. If the owner agrees, they type `loom allow <check>` in the session.
3. The agent records the request with `loom exception <check> --last-deny`, or `--target` for a command or path.
4. On retry, the dispatcher checks that the owner's typed phrase appears in the main session's transcript, allows the call once and marks the request used.

Each phrase buys one grant. Matching is on a hash of the full command or path, so a changed command needs a new request. Only text the owner typed or pasted counts. Tool results, hook output and system reminders don't.

A blocked worker reports to the main session instead of asking. The main session asks the owner and records the request, and the worker then retries. The dispatcher verifies against the main session's transcript, which a worker's hook receives as `transcript_path` (Q4). If the transcript format changes and verification can't read it, the call stays denied and the log shows a `verify-format` error.

Requests live in `~/.loom/state/<repo-key>/exceptions.jsonl`.

## Log and report

Every outcome goes to `~/.loom/logs/<repo-key>/hooks.jsonl`, one JSON line each. A line records the time, the session, main session or worker, the check and the outcome: allow, deny, context, exception or error. Denies also record the command or path, shortened. Logs live outside the repo in every state, so Guest stays clean. `hooks.jsonl` rotates to `hooks.jsonl.1` at 2 MB, keeping one old file.

`loom-hook-report` summarizes each check: fires, denies, exceptions, errors, noted and dodges. A `noted` count is the number of allowed calls the check logged a `note` record for. A dodge is a deny followed within 3 calls by a switch to another tool. A passing retry with the same tool ends the count. Switching to a tool the deny line names isn't a dodge, so the apply gate's Bash deny doesn't count a move to Edit, Write, MultiEdit or Read. A denied Edit that retries as Write still counts. The log can't tell a fair retry from a reworded variant, so a passing same-tool retry that slipped past the gate isn't counted. Those names live in `DENY_FIXES` in `plugin/spine/report.py`, since the log doesn't keep the deny text.

```
loom-hook-report [--repo-key KEY] [--since DATE] [--json]
```

The SessionStart status line adds a nudge when a check has 3 or more exceptions or dodges in 14 days. Whether to fix or drop the check is the owner's call, so it's a nudge and not a gate.

## Developing loom

To work on loom itself, add `~/repos/loom` as the `loom` marketplace at user scope:

```
claude plugin marketplace add ~/repos/loom --scope user
```

Edits load at the next session or `/reload-plugins`, and `claude plugin update` isn't needed (Q8). A committed GitHub declaration of the same marketplace in a repo's settings doesn't displace the local one (Q9).

The plugin manifest sets `"defaultEnabled": false`, and the plugin id is `loom@loom`. The suite runs with `script/test`, and the spine's tests are `lib/tests/spine-*.test.sh`.
