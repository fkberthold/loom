# pytest-tempdir-prune check

> A SessionStart check that deletes stale pytest temp folders (`<repo>/tmp/pytest-of-*` older than 24 hours) so they stop eating drive space. It prints nothing and never blocks.

`plugin/checks/70-pytest-tempdir-prune.py` replaced `hooks/pytest-tempdir-prune.sh` in loom-ltnw. It runs on the spine dispatcher. See [The Loom plugin](loom-plugin.md) for the header format. It's a check of its own rather than a step in `memory-session`, since pruning has nothing to do with memory.

## Why this exists

Closes loom-skxj. pytest writes each run's temp tree under `<basetemp>/pytest-of-<user>/`. A project that points pytest's basetemp at `./tmp/` ends up with a `tmp/pytest-of-<user>/` folder that nothing reaps. Origin: a project whose `./tmp/pytest-of-frank` had grown huge.

Two pieces work together:

- **PRUNE** (this check) sweeps the stale pile at session start.
- **PREVENT** is pytest's own retention config, [below](#prevent-the-durable-root-cause-fix). Adopt it and keep the prune as a backstop.

## Header

```
# check: pytest-tempdir-prune
# event: SessionStart
# fail: open
# priority: 70
```

## What the check prunes

At session start:

1. `LOOM_PYTEST_TEMPDIR_PRUNE_SKIP=1` (the literal `1`) does nothing.
2. The repo is `LOOM_REPO_ROOT`, or the payload's cwd when the dispatcher didn't set one.
3. No `tmp/` folder in the repo (or a `tmp` that's a symlink) does nothing.
4. Otherwise it deletes every entry that is all of these:
    - a direct child of `<repo>/tmp/`
    - named `pytest-of-*`
    - a real folder, not a symlink
    - last modified more than 24 hours ago

## Scope guard

The check never touches:

| Not touched | Why |
|---|---|
| the system `/tmp` | the base is always `<repo>/tmp` |
| `pytest-of-*` in the repo root | only `tmp/`'s children are scanned |
| any non-`pytest-of-*` sibling in `tmp/` | the name must match |
| `tmp/sub/pytest-of-deep` | only direct children count |
| a `pytest-of-*` symlink, or what it points at | symlinks are skipped |
| a fresh `pytest-of-*` from a run under 24 hours old | the age test skips it |

`lib/tests/spine/test_check_pytest_tempdir_prune.py` asserts each survivor.

## Posture

It never blocks session start and prints nothing. Any error leaves things as they are.

## What changed from the hook

- The hook pruned `./tmp` relative to the cwd. The check uses the repo root.
- The hook used `find -mtime +1`, which only matches past 48 hours. The check uses a true 24 hours.
- The check skips symlinks explicitly.

## PREVENT: the durable root-cause fix

The non-destructive fix is pytest's own retention config. Set this in `pyproject.toml`:

```toml
[tool.pytest.ini_options]
tmp_path_retention_count = 1
tmp_path_retention_policy = "failed"
```

- `tmp_path_retention_count = 1` keeps only the most recent run's temp tree per worker.
- `tmp_path_retention_policy = "failed"` keeps temps only for failed runs, the ones worth inspecting.

Together these stop the pile from growing. The check reaps anything older.

## Files

- Check: `plugin/checks/70-pytest-tempdir-prune.py`
- Tests: `lib/tests/spine/test_check_pytest_tempdir_prune.py` (run by `lib/tests/spine-unit.test.sh`)

## Lineage

- Closes loom-skxj (feature)
- Literal-`1` opt-out convention: loom-b1l, loom-0hi
- Ported to a spine check: loom-ltnw
