# edit-write-pwd-guard check

> A PreToolUse check that denies Edit, Write and MultiEdit calls from a
> linked git worktree when the target path resolves outside the worktree.

`plugin/checks/07-edit-write-pwd-guard.py` replaced `hooks/edit-write-pwd-guard.sh` in loom-27ft.2. It runs on the spine dispatcher. See [The Loom plugin](loom-plugin.md) for the header format and the exit protocol.

It runs only in a repo where Loom is adopted or a guest. The spine dispatcher returns at once in an Off repo (`plugin/spine/dispatch.py`), so the old hook's fire-everywhere behavior is gone.

## Why this exists

Closes loom-ymc. An agent dispatched with `Agent({isolation: "worktree"})` writes to a path that resolves to the parent repo (MAIN) instead of the worktree. Its commits then land in MAIN's working tree, or on a worktree branch with none of the changes. Recovery means a stash, a patch, an apply in the worktree and a check that MAIN is clean. The leak hit 5 times in the 2026-05-13 PM session. Relative paths and a `pwd` check aren't enough, because the tool layer's path resolution can surprise a careful worker.

## Header

```
# check: edit-write-pwd-guard
# event: PreToolUse
# tools: Edit|Write|MultiEdit
# fail: open
```

## Failure modes covered

- **Mode 1, absolute path in the brief.** The dispatcher's brief holds `/home/frank/repos/<project>/path/...`. The agent uses it and the edit lands in MAIN.
- **Mode 2, cwd drift.** The agent operates on MAIN on purpose while its cwd is still the worktree. The check catches the absolute target.
- **Mode 4, relative path surprise.** A relative path resolves outside the worktree through a symlink or `../`. The check resolves it with `realpath` first.

Mode 3 (bd state loss on auto-merge) is out of scope. bd 1.3.0 shares the main database with every worktree, so the mode no longer arises.

## What the check does

For each Edit, Write or MultiEdit call:

1. An empty or missing `file_path` passes. The tool rejects it.
2. The check takes the cwd from the payload and falls back to `os.getcwd()`.
3. It walks up from the cwd to the first `.git`. A `.git` folder means a main checkout and the call passes. A `.git` file naming a gitdir under `worktrees/` means a linked worktree. A submodule of a main checkout doesn't count. A submodule inside a linked worktree names `worktrees/` in its gitdir, so it counts and becomes the root.
4. It resolves the target with `realpath`. An absolute path stays as is, and a relative path joins the cwd. `realpath` handles a file that doesn't exist yet, and it folds `..` after it, so `newdir/../../../x` through a folder that doesn't exist resolves outside the root and denies. The old hook allowed that path.
5. A target equal to the worktree root or under it passes.
6. Otherwise it exits 2 with one stderr line naming the tool, the resolved target and the worktree root, and telling the agent to use a path under the root.

Every failure path exits 0. An unreadable payload or any exception allows the call.

Not matched on purpose: `Read` (it only informs), `NotebookEdit` (a different input shape) and Bash, Glob and Grep (a different layer). A worker leaking in the other direction, from main into a worktree, isn't this check's job. See [main-checkout-edit-guard](main-checkout-edit-guard.md).

## No bypass variable

The old hook read `LOOM_EDIT_WRITE_GUARD_SKIP=1`. The spine ignores every `LOOM_*_SKIP` variable. If the check is wrong for a write, a worker reports the block to the main session. The main session asks the owner, who types `loom allow edit-write-pwd-guard`. Then `loom exception edit-write-pwd-guard --last-deny` records the grant and the write retries once. To touch both trees on purpose, `cd` into the other tree first. The check then has nothing to guard.

## Deny message example

```
Loom check edit-write-pwd-guard blocked this. Edit target /home/frank/repos/liza_base/tests/foo.py is outside the worktree /home/frank/repos/liza_base/.claude/worktrees/agent-abc123. Use a path under /home/frank/repos/liza_base/.claude/worktrees/agent-abc123.
```

## Files

- Check: `plugin/checks/07-edit-write-pwd-guard.py`
- Shared helpers: `plugin/guards/common.py`
- Tests: `lib/tests/edit-write-pwd-guard.test.sh`

## Lineage

- Closes loom-ymc (P1 bug, 2026-05-13)
- First surfaced in `drawer_loom_decisions_df73c725b47dd67832935e3a` (loom-tag, 2026-05-04)
- Cluster: loom-x4m, loom-8vc and loom-azt (the worktree-isolation bd-state cluster, closed 2026-05-13)
- Ported to a spine check in loom-27ft.2
- Central-side sibling: [cwd-drift-guard](cwd-drift-guard.md)
