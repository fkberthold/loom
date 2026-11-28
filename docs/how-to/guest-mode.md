# Use guest mode

Run `loom guest` in a repo you don't own, and nothing Loom writes gets committed. Loom's files stay in your working tree, hidden from the host's git.

## When to use guest mode

- **You're a contributor, not the owner.** The host repo belongs to another team. Loom's config, rules file and beads would be noise in its history.
- **You're visiting for a short job.** A spike, a PR-sized change or a one-off bug hunt. You want Loom's recipes locally, and the host should look unchanged when you leave.

In your own repos, use `loom adopt` instead. There the Loom files are meant to be committed. For the full reference, see [The Loom plugin](../reference/loom-plugin.md).

## Turn guest mode on

1. **From the repo, run the command.** The CLI never prompts, so you pick the beads setup with a flag.

   ```bash
   loom guest --beads=personal
   ```

   | Flag | Meaning |
   |---|---|
   | `--beads=personal` | Your own workspace at `~/.loom/guests/<repo-key>/.beads`. The host never sees it. |
   | `--beads=host` | The host's own `.beads/`. Needs the repo to have one. |
   | `--beads=none` | No beads. Recipes that need a bead won't have one. |

   Run it without `--beads` and it lists the choices and stops.

2. **Check the result.**

   ```bash
   loom status
   ```

   Status reports the state as Guest, the beads choice and the repo key. It also tells you whether the plugin is installed and enabled here.

Run `! loom guest --beads=personal` to do the same from inside a Claude Code session.

## What changes in guest mode

Guest keeps every Loom file out of the host's commits. It lists them in the `# BEGIN LOOM` block of `info/exclude` in the common git directory. That file is per-clone and never committed.

| File | Holds | Visible to the host's git |
|---|---|---|
| `.claude/workflow.json` | The guest block | No |
| `.claude/settings.local.json` | Plugin switches for this repo | No |
| `.claude/rules/loom-process.md` | Loom's rules file | No |
| `info/exclude` | The `# BEGIN LOOM` block | Never part of a commit |

The repo key comes from the common git directory, so every worktree of the repo shares one key and one personal workspace.

Guest also installs three git hooks, chained with any hook already there:

- **pre-commit** refuses staged Loom files.
- **commit-msg** refuses Loom-specific references in the message.
- **pre-push** refuses a branch named with a personal bead ID.

One side effect to know: the exclude block also hides the host's own new files under `docs/superpowers/` while Guest is on. Those files won't show in `git status`, and the pre-commit guard refuses them. To commit one for the host, turn Guest off first.

## When guest mode refuses

`loom guest` writes nothing tracked and exits 1 when:

- the hooks directory is outside the repo's own git directory. That covers a global `core.hooksPath` and husky's in-tree folder.
- the repo is bare and has worktrees.
- the repo is a submodule.
- a Loom path is tracked, or can't be ignored.

An Adopted repo commits its Loom state, so Guest can't hide it. Run `loom off --remove-tracked` there first.

## Turn guest mode off

```bash
loom off
```

This removes the guest block, the exclude block, the settings and the git hooks. Running it twice is safe. Your personal beads stay in `~/.loom/guests/<repo-key>/.beads`. Run `loom status` afterward to confirm the repo is Off.

## Troubleshooting

**`loom guest` says a hooks directory is outside the repo.** Loom won't install guards where it might edit a shared folder. Unset the global `core.hooksPath` for this repo, or pick a repo where hooks live in `.git/hooks`.

**`--beads=host` fails.** The repo has no `.beads/` folder. Pick `--beads=personal` or `--beads=none`.

**A Loom file shows in `git status`.** Run `git check-ignore -v .claude/workflow.json`. The output should name `info/exclude`. If it doesn't, run `loom guest` again and read what it reports.

**A check denied something you need.** Tell the agent to ask you, then type `loom allow <check>`. Each phrase allows one call. See [Exceptions](../reference/loom-plugin.md#exceptions).

## Critical

- Guest mode keeps Loom's files out of commits. It doesn't sandbox the agent.
- Don't use guest mode in repos you own.
- `loom off` returns the host repo to how it started.

## Related

- [The Loom plugin](../reference/loom-plugin.md) for repo states, check files, exceptions and the log.
- [Workflow modes](../explanation/workflow-modes.md) for why each guardrail blocks what it does.
- [Bypass workflow ceremony](./bypass-workflow-ceremony.md) for escape hatches.
- The old design lives in MemPalace as drawer `drawer_loom_decisions_12d7f8163e8855be037a007c` in the `loom/decisions` wing.
