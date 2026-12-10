# main-checkout-edit-guard check

> A PreToolUse check that denies Edit, Write and MultiEdit calls on a source or test file in the main checkout while a bead is `in_progress`. The work belongs in a worktree.

`plugin/checks/08-main-checkout-edit-guard.py` replaced `hooks/main-checkout-edit-guard.sh` in loom-27ft.3. It runs on the spine dispatcher. See [The Loom plugin](loom-plugin.md) for the header format and the exit protocol.

It runs only in an adopted repo, because it calls `bd`. The check returns at once unless `LOOM_STATE` is `adopted`. A guest repo or an Off repo never sees it.

## Why this exists

Closes loom-vr6k.

The [edit-write-pwd-guard](edit-write-pwd-guard.md) check is inert from the main checkout by design. It models the worker to MAIN leak, where cwd sits inside a worktree and the target path escapes it. The inverse had no cover. Central sits in the main checkout and edits main, when the one-bead, one-branch, one-worktree convention says the edit belongs in a worktree.

On 2026-07-24 in liza_base, central wrote a P0 bug's RED test straight into the main checkout. It caught itself after the fact, and the user had to say "put it on a working tree" on the very next bead. Typing `Write tests/test_foo.py` feels the same as the worktree version, so the mistake stays invisible until merge time or until a human notices.

## Sibling checks

The three worktree-hygiene guards split the failure space by where cwd is and what is being issued.

| Check | cwd | Catches |
|---|---|---|
| `plugin/checks/07-edit-write-pwd-guard.py` (loom-ymc) | worktree | Edit or Write target escapes out of the worktree into MAIN |
| `plugin/checks/08-main-checkout-edit-guard.py` (this check) | main checkout | Edit or Write target stays in MAIN when it belongs in a worktree |
| `plugin/checks/06-cwd-drift-guard.py` (loom-d2o) | worktree | central-context Bash op (`git merge`, `bd close`) issued from a worktree |

The first two never overlap. When cwd is a linked worktree this check returns at once, so a worker leak is denied once by edit-write-pwd-guard and never twice.

## Header

```
# check: main-checkout-edit-guard
# event: PreToolUse
# tools: Edit|Write|MultiEdit
# fail: open
```

## Posture: deny, not nudge

This is a gate under gate-don't-advise (loom-wj26.1). The work either belongs in a worktree or it doesn't. That's a correctness invariant, so no human weighs in on it per call. See [gate-dont-advise](../explanation/gate-dont-advise.md).

The `dispatch=inline:<reason>` field in `workflow-state` doesn't suppress this check. That field records the dispatch-versus-inline call, which is `dispatch-nudge.sh`'s job. It says nothing about which tree the inline work happens in.

## What the check does

For each Edit, Write or MultiEdit call, in order. Every step fails open.

1. `LOOM_STATE` isn't `adopted`: pass.
2. The tool isn't Edit, Write or MultiEdit: pass.
3. `tool_input.file_path` is empty: pass. The tool rejects it.
4. The check takes the cwd from the payload and falls back to `os.getcwd()`.
5. The cwd is inside a linked worktree: pass. That's edit-write-pwd-guard's side.
6. The cwd isn't inside a git repo: pass.
7. The path isn't source or test eligible: pass. See below.
8. The target, resolved with `realpath`, is outside the main checkout: pass.
9. The resolved target is under `.worktrees/` or `.claude/worktrees/`: pass. That edit is worktree work issued with a main-rooted path.
10. `bd` isn't on `PATH`: pass. The check runs `bd list --status=in_progress --json --limit 0` with a 4 second timeout. A timeout, output that isn't a JSON list or an empty list passes. With no claimed bead there's no worktree to ask for. A non-zero exit from `bd` doesn't pass on its own. If stdout still parses and lists a bead, the check goes on, as the old hook did.
11. Otherwise the check exits 2 with one stderr line.

The old hook ran `bd list --status=in_progress` as text. Real bd prints `No issues found.` with exit 0 for an empty result, so the text form can't tell "none" from "some". The JSON form can.

`realpath` folds `..` even after a folder that doesn't exist yet. The old hook compared the unfolded text, so `newdir/../../x` could look inside main when it sat outside. The check follows the real path.

### Source and test eligibility

Step 7 uses `plugin/guards/pathclass.py`, the Python copy of `loom_path_class` in `lib/loom-hook-helpers.sh` (loom-p5ee). A marketplace install carries only `plugin/`, so the check can't source the bash one. `lib/tests/pathclass-parity.test.sh` runs both classifiers over the rows of `lib/tests/fixtures/pathclass.tsv`. It fails when a row's bash or Python class differs from the fixture, and when the two differ on a row that doesn't name an intended divergence. It covers those rows only, not every possible path. The bash copy stays until `dispatch-nudge.sh` is ported or retired (loom-ltnw).

The class comes from the constitution's `language.runtime` when one is readable, else from a widened built-in list for py, sh, go, js, ts, rb and rs. Python reads the front matter itself and doesn't need `yq`. It models plain block mappings only. Where `yq` can't parse a file cleanly the bash version falls back, and the Python reader falls back on more shapes than that: flow style, block scalars, multi-line scalars, anchors, aliases, tags, tabs, duplicate keys, an odd quote count on a line, a `runtime:` deeper than the first child of `language:` and `runtime:` with no space. `yq` reads some of those fine, so on them the two copies differ on purpose. The fixture rows for them name the Python class. Markdown, JSON and anything under `docs/` classify as `other` whatever the runtime, so docs and config edits in main are never gated. Test files are eligible next to sources, since central hand-writing the RED test in main is the liza_base incident.

### Which bead gets named

The deny names the bead from `.claude/workflow-state.json` when its `bead` field is set and that bead is in the in-progress list. That's the bead central is working. Nothing clears the field when a bead closes, so a bead that isn't in progress is stale and the check ignores it. Otherwise the first bead in the list is named. The ids come straight from the JSON, so `liza_base-` and `tla-puzzles-` prefixes survive whole (loom-p5ee D2 and D3).

## Deny message example

```
Loom check main-checkout-edit-guard blocked this. Write on /home/frank/repos/liza_base/tests/test_alarm_ack.py edits the main checkout while liza_base-9f2 is in progress. Run `git worktree add /home/frank/repos/liza_base/.worktrees/liza_base-9f2 -b frank/liza_base-9f2`, then edit there, or run /dispatch-middle liza_base-9f2.
```

## No bypass variable

The old hook read `LOOM_MAIN_CHECKOUT_GUARD_SKIP=1`. The spine ignores every `LOOM_*_SKIP` variable. Legitimate inline work, meaning a change of about 15 lines or fewer to a single non-test file with no new test, still has an escape. The main session asks the owner, who types `loom allow main-checkout-edit-guard`. Then `loom exception main-checkout-edit-guard --last-deny` records the grant and the edit retries once. A worker reports the block to the main session instead.

## Changes from the old hook

- `LOOM_MAIN_CHECKOUT_GUARD_SKIP` is ignored.
- It runs only when `LOOM_STATE` is `adopted`.
- The cwd comes from the payload.
- A `bd` that takes longer than 4 seconds allows the edit. The old hook waited for it.
- A stale state bead with nothing in progress allows the edit. The old hook named the stale bead.
- `..` after a missing folder is folded before the check against main.

## Tools matched

- `Edit`
- `Write`
- `MultiEdit`

Not matched on purpose: `Read` (read-only), `NotebookEdit` (a different `tool_input` shape) and Bash, Glob and Grep (a different layer). The [cwd-drift-guard](cwd-drift-guard.md) check covers the Bash side.

## Files

- Check: `plugin/checks/08-main-checkout-edit-guard.py`
- Path classifier: `plugin/guards/pathclass.py`
- Shared helpers: `plugin/guards/common.py`
- Bash classifier, kept for `dispatch-nudge.sh`: `lib/loom-hook-helpers.sh` (`loom_is_source_or_test`, `loom_path_class`)
- Tests: `lib/tests/main-checkout-edit-guard.test.sh`, `lib/tests/pathclass-parity.test.sh`

## Lineage

- Closes loom-vr6k (2026-07-25)
- Inverse of loom-ymc
- Ported to a spine check in loom-27ft.3
