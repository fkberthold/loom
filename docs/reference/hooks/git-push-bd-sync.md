# git-push-bd-sync check

> A PreToolUse check that reminds the agent to commit `.beads/` before a `git push`, so the git remote and the Dolt remote stay in step.

`plugin/checks/45-git-push-bd-sync.py` replaced `hooks/git-push-bd-sync.sh` in loom-27ft.2. It runs on the spine dispatcher. See [The Loom plugin](../loom-plugin.md) for the header format and the exit protocol.

It runs only in a repo where Loom is adopted or a guest (and the check itself then needs `LOOM_STATE=adopted`). The spine dispatcher returns at once in an Off repo (`plugin/spine/dispatch.py`), so the old hook's fire-everywhere behavior is gone.

## Header

```
# check: git-push-bd-sync
# event: PreToolUse
# tools: Bash
# match: command (?m)(^|[;&|])\s*git\s+push(\s|$)
# fail: open
```

## What the check does

The check never denies. It prints a plain-text reminder on stdout and exits 0, and the dispatcher passes that text on as context. The beads pre-push git hook (installed by `bd hooks install`) does the real enforcement on the git side.

For each Bash call that matched `git push`:

1. `LOOM_STATE` must be `adopted`. The dispatcher sets it. A guest repo, an off repo and a bare call stay silent.
2. `bd` must be on `PATH`. Without it there's no Dolt remote to keep in step.
3. A `--dry-run` anywhere in the command stays silent.
4. A chain that runs `git commit` before `git push` (joined by `&&`, `;` or a newline) stays silent, since the chain commits the state itself (loom-0r6, loom-phb).
5. The push target is the last `cd <dir>` in the command when one comes before `git push`. Otherwise it's the payload's cwd, with `os.getcwd()` as the fallback. A relative `cd` joins the cwd.
6. A target with no `.beads/` folder stays silent.
7. `git status --porcelain .beads/` in the target must show a change. A clean `.beads/` stays silent.
8. Otherwise the check prints the reminder. It says to commit `.beads/issues.jsonl` and `.beads/interactions.jsonl`, then run `bd dolt push`.

Every failure path exits 0 with no output.

## What changed in the port

The old hook was silent in workflow mode `off` and resolved the mode against the push target's project. The spine has no per-project mode, so the check keys on the repo state instead. It runs in an adopted repo and nowhere else. The old hook emitted a JSON `additionalContext` object. The check prints plain text, and the dispatcher builds the JSON.

## No bypass variable

The check never blocks, so nothing needs a bypass. To silence the reminder, commit `.beads/` first.

## Files

- Check: `plugin/checks/45-git-push-bd-sync.py`
- Shared helpers: `plugin/guards/common.py`
- Tests: `lib/tests/git-push-bd-sync.test.sh`, `lib/tests/bd-hook-guard.test.sh`

## Lineage

- loom-u9v: the target is the `cd` directory, not the cwd
- loom-0r6 and loom-phb: a commit earlier in the chain silences the reminder
- loom-svcj: fail open when `bd` isn't on `PATH`
- Ported to a spine check in loom-27ft.2
