# Hooks

Source: `hooks/*.sh` in this repository. Each `.sh` file is one hook
script. Loom's Claude Code hooks moved into the plugin. The plugin's
`plugin/hooks/hooks.json` registers one command,
`plugin/spine/dispatch.py`, for PreToolUse, PostToolUse and
SessionStart, and the dispatcher runs the checks in `plugin/checks/`.
See [The Loom plugin](../loom-plugin.md#shipped-checks) for that list.
`settings.snippet.json` registers no hooks since loom-ltnw.

What's left here is mostly git-native. `post-rewrite.sh` and
`pre-push-mkdocs-strict.sh` are installed into `.git/hooks/`.
`bd-remember-guest-guard.sh` is a PreToolUse script that no settings
layer registers. Header comments at the top of each script document
the trigger and block strategy.

| Field | Value |
|---|---|
| Source glob | `hooks/*.sh` |
| Install target | `~/.claude/hooks/<name>.sh` (symlink), `.git/hooks/` for the git hooks |
| Registration file | `plugin/hooks/hooks.json` for the spine, `.git/hooks/` for git |
| Catalogue page | [all-hooks.md](all-hooks.md) |

## Inventory

| Hook | Event | Matcher | Block strategy | Bypass |
|---|---|---|---|---|
| `bd-remember-guest-guard.sh` | PreToolUse | `Bash` cmd matches `bd remember` | Blocks (exit 2) when guest mode + host bd. Not registered, so it doesn't run | `loom guest off` |
| `post-rewrite.sh` | git `post-rewrite` (rebase/amend) | n/a (git invokes it, not a tool matcher) | Re-exports `.beads/issues.jsonl` from dolt and auto-commits to align jsonl to dolt (loom-yjo) | `LOOM_BD_POST_REWRITE_SKIP=1` (no-op), `LOOM_BD_POST_REWRITE_NO_COMMIT=1` (re-export, skip commit). Detached HEAD, staged changes or no `.beads/` all skip |
| `pre-push-mkdocs-strict.sh` | git `pre-push` | push range touches `docs/`, `mkdocs.yml`, or `skills/` | WARN-only, never blocks. rc=0 even on strict failure (loom-kbo) | `LOOM_PRE_PUSH_MKDOCS_SKIP=1`, or mkdocs absent (graceful skip) |

## Where the retired hooks went (loom-ltnw)

| Old hook | Now |
|---|---|
| `bd-claim-research.sh` | A bug-bead line in the `memory-claim` check |
| `context-budget-sensor.sh` | The [context-budget](../context-budget-check.md) check |
| `loom-drift-nudge.sh` | The conventions note in the `constitution-health` check. See [the drift detector](../convention-drift-detector.md#sessionstart-nudge) |
| `pytest-tempdir-prune.sh` | The [pytest-tempdir-prune](../pytest-tempdir-prune.md) check |
| `bd-preflight-docs-strict.sh` | Retired. `pre-push-mkdocs-strict.sh` and CI run `mkdocs --strict` |
| `worktree-bg-inventory.sh` | Retired. Run `/cleanup-orphans` by hand |
| `edit-after-failure-guard.sh` | Retired. The TDD branchpoint and worker dispatch cover it |
| `dispatch-nudge.sh` | Retired. The dispatch-default convention carries the rule |
| `skill-redirect.sh` | Retired. It contradicted `loom-process.md` |
| `workflow-mode-onboarding.sh` | Retired. Nothing live wrote the mode it asked for |

> **Not a PreToolUse hook, but related:** `scripts/bd-merge-driver.sh`
> is a git **merge driver** (registered via `.gitattributes`
> `.beads/issues.jsonl merge=bd-export`, wired by `install.sh`), not
> a `hooks/*.sh` script. It regenerates `.beads/issues.jsonl` from
> the authoritative dolt store on every `git merge` (loom-4um). It
> composes with `post-rewrite.sh` (rebase/amend path). Dolt is the
> source of truth for both. See [bd-state integrity](../bd-state-integrity.md).

## Full text

The complete content of every hook script is published verbatim at
[all-hooks.md](all-hooks.md).
