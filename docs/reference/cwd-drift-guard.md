# cwd-drift-guard check

> A PreToolUse check that denies central-context Bash operations
> (`git merge`, `git push`, `bd close`, `bd update`, `bd dolt push`)
> when the main session's working directory sits inside a linked worktree of a normal checkout.

`plugin/checks/06-cwd-drift-guard.py` replaced `hooks/cwd-drift-guard.sh` in loom-27ft.2. It runs on the spine dispatcher like every other check. See [The Loom plugin](loom-plugin.md) for the header format and the exit protocol.

It runs only in a repo where Loom is adopted or a guest. The spine dispatcher returns at once in an Off repo (`plugin/spine/dispatch.py`), so the old hook's fire-everywhere behavior is gone.

## Why this exists

Closes loom-d2o. During the loom-7p6 and loom-cuk parallel dispatch on 2026-05-27, central's persistent-bash cwd resolved into a returned worker's `.claude/worktrees/agent-a36b96c117ccefeda/` with no explicit `cd`. Two operations then went to the wrong tree:

1. `bd close loom-7p6.7` ran from the worktree's bd context and wrote to the worktree's local dolt.
2. `git merge --no-ff frank/loom-7p6.7` reported "Already up to date", because the worktree's HEAD is the branch tip. Central thought it merged into main.

A reminder to check `pwd` isn't enough under dispatch pressure, since the drift is silent. The check catches it at the PreToolUse boundary.

## Header

```
# check: cwd-drift-guard
# event: PreToolUse
# tools: Bash
# match: command (^|[;&|\s])(git\s+(--?\S+\s+)*(merge|push)|bd\s+(--?\S+\s+)*(close|update|dolt\s+push))(\s|$)
# fail: open
```

The dispatcher applies the `match` regex before it starts the check. The check applies the same regex again, so a direct call behaves the same.

## What the check does

For each Bash call that matched:

1. A payload with an `agent_id` or `agent_type` of any value but null or an empty string passes. That marks a subagent, and a worker is meant to run from its own worktree (loom-ehv).
2. The check takes the cwd from the payload and falls back to `os.getcwd()`. It resolves the path with `realpath`.
3. The check finds the linked worktree holding the cwd with `common.linked_worktree_root`. That covers `<repo>/.worktrees/<slug>`, `.claude/worktrees/agent-<id>`, a subdirectory of either and a worktree outside the repo folder (loom-27ft.6). A linked worktree of a bare repo isn't caught, since its gitdir has no `/.git/worktrees/` and the main root can't be found. A clone made with `--separate-git-dir` also passes. A main checkout and a submodule of one pass, since neither has a `.git` file that points under `/worktrees/`.
4. Otherwise it exits 2 with one stderr line. The line names the worktree root and the main root, and says to run `cd <main-root>` as its own Bash call. The main root comes from the worktree's `.git` file (`gitdir: <main>/.git/worktrees/<name>`), not from the path. A worktree with no readable `.git` file falls back to the `.claude/worktrees/agent-<id>` path pattern.

Read-only operations (`git status`, `git log`, `git diff`, `git merge-base`, `bd list`, `bd show`) don't match and pass from any cwd. A `-` suffix doesn't match either, so `git merge-base`, `git push-cache`, `bd update-config` and `bd close-all` pass.

Every failure path exits 0. An unreadable payload or any exception allows the call. A payload with no cwd falls back to `os.getcwd()` and can still deny.

## Why the fix is a separate Bash call

PreToolUse reports the cwd from before the command runs. A command like `cd <main> && git merge ...` still reports the worktree, so the check would deny it again. The deny line says to run the `cd` alone, then retry. The shell keeps its cwd between Bash calls, so the retry runs from main.

## No bypass variable

The old hook read `LOOM_CWD_DRIFT_GUARD_SKIP=1`. The spine ignores every `LOOM_*_SKIP` variable. If the check is wrong for a call, ask the owner to type `loom allow cwd-drift-guard`, then run `loom exception cwd-drift-guard --last-deny` and retry once.

## Deny message example

```
Loom check cwd-drift-guard blocked this. This shell sits in the linked worktree /home/frank/repos/loom/.claude/worktrees/agent-a36b96c117ccefeda, so the command would hit the wrong tree. Run `cd /home/frank/repos/loom` as its own Bash call, then retry.
```

## Files

- Check: `plugin/checks/06-cwd-drift-guard.py`
- Shared helpers: `plugin/guards/common.py`
- Tests: `lib/tests/cwd-drift-guard.test.sh`
- Worker-side companion convention: the "Central-side cwd verification" section of `.claude/rules/dispatched-agents.md`

## Lineage

- Closes loom-d2o (P3 bug, 2026-05-27)
- Ported to a spine check in loom-27ft.2
- Widened to any linked worktree in loom-27ft.6
- Worker-side sibling: [edit-write-pwd-guard](edit-write-pwd-guard.md)
- Worker-side smoke-battery companion: loom-g5k
