# Bypass workflow ceremony

To skip a hook, recipe step, or mode-gated discipline when the
default ceremony does not fit the work, pick the narrowest bypass
that lets you proceed.

## Precondition

- You have a concrete reason to bypass (trivial fix, batch close of
  already-captured work, exploratory spike, project that does not
  warrant the recipe).
- You understand which guard you are skipping and accept the loss
  of its enforcement.

## Decline the memory save on `bd close`

The memory-close spine check refuses `bd close` unless the task saved
to MemPalace or declined. It ignores the workflow mode. To close with
nothing to save, give the reason:

```bash
bd close <id> --reason "Memory: nothing to save, <why>"
```

A line starting `Memory: nothing to save` in an earlier message works
too. There is no force flag or env-var bypass. If memory is down, the
close stays blocked until it's fixed.

## Lower the project's workflow mode

Change the project's mode to disable hooks at the source instead of
bypassing per-call.

```bash
# Disable everything for this project
echo '{"v":1, "mode":"off"}' > .claude/workflow.json

# Informational only: recipe still runs, mode-aware hooks never block
echo '{"v":1, "mode":"light"}' > .claude/workflow.json

# Session-scoped, no file change
CLAUDE_WORKFLOW_OFF=1 claude
```

The env var beats the file (resolution priority: env var → file →
default `full`).

## Skip dispatch for a mechanical inline fix

The variable middle defaults to `/dispatch-middle <bead>` (central
writes nothing; a test-author then a separate implementer run the
RED→GREEN split). Going inline — central edits directly, no dispatch
— is the explicit exception, waved through without justification only
when **ALL** of these hold:

- the change is **≤ ~15 lines**, AND
- it touches a **single non-test file**, AND
- it adds **no new test**.

Pure docs/config/prose edits qualify. Anything with a RED→GREEN cycle
defaults to dispatch regardless of size. For a qualifying inline fix:

1. Skip phase A2 (worktree creation). Work directly on the active
   branch.
2. Skip phase C3 (the `--no-ff` branch merge). There's no branch to
   merge, so commit on `main` directly.
3. Record the exception in the state file:
   ```bash
   ~/.claude/scripts/workflow-state set dispatch=inline:<reason>
   ```
   No hook checks the field, so the record is the only trace of the
   call.

Going inline on a bead that fails any clause above is a deliberate
override, not a freebie — record the reason and own it.

## Bypass a guard hook

The guards are spine checks now, and none takes an env-var skip. When
one blocks a call you mean to make, ask the owner. If they agree, they
type `loom allow <check>`. See [The Loom plugin](../reference/loom-plugin.md).
loom-ltnw retired the two hooks this section used to list,
dispatch-nudge and edit-after-failure-guard.

## Skip the recipe for a spike

For pure exploratory work with no concrete bead yet:

1. Use `superpowers:brainstorming` (or `beadpowers:brainstorming`
   if the output will be beads).
2. Iterate through dialogue until a concrete bead emerges.
3. File the bead via `create-beads`, then engage the
   matching recipe via [Claim a bead](./claim-a-bead.md).

## Outcome

The blocking primitive (hook, recipe step, ceremony) is bypassed
for the narrowest scope that solves the problem. The ceremony you
did keep still ran.

## Related

- For the full mode-resolution logic, see
  [reference: hooks](../reference/hooks/index.md).
- For why each hook blocks by default, see
  [explanation: workflow modes](../explanation/workflow-modes.md).
- For the decline reason and other escape hatches in the bd CLI,
  see [reference: bd CLI](../reference/bd-cli.md).
