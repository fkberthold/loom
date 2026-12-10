# constitution-enforce check

> A PreToolUse check that denies a Bash, Edit, Write or MultiEdit call
> when it breaks the tooling profile or a declared `invariants:` entry in
> `.claude/project-constitution.md`. It allows the call on every
> condition where it can't prove a violation.

`plugin/checks/12-constitution-enforce.py` replaced `hooks/constitution-enforce.sh` in loom-27ft.4. It runs on the spine dispatcher. See [The Loom plugin](loom-plugin.md) for the header format and the exit protocol.

It runs only in a repo where Loom is adopted or a guest. The spine dispatcher returns at once in an Off repo (`plugin/spine/dispatch.py`), so the old hook's fire-everywhere behavior is gone. It reads only the repo's own constitution, so it behaves the same in adopted and guest repos.

## Why this exists

Closes loom-8jz, the hard-enforcement arm of the project-constitution epic (loom-6f8). The epic has three arms:

1. **Surface** (INFO). Session startup reads the constitution and shows a one-line fingerprint. Step 0 of the dispatched-agent smoke battery `cat`s it into the worker's context. Neither blocks.
2. **Author and audit.** `/audit-project` writes the file. The schema in `references/project-constitution.schema.json` shapes it.
3. **Enforce** (BLOCK). This check. The other two arms tell the agent the conventions. This one is the backstop for when it slips anyway (pip on a uv project, npm on a pnpm project, bare `python` on a `devbox` project).

It is the only constitution arm that denies a call. Every other constitution touchpoint is a nudge.

## Header

```
# check: constitution-enforce
# event: PreToolUse
# tools: Bash|Edit|Write|MultiEdit
# fail: open
```

## What the check does

For each Bash, Edit, Write or MultiEdit call:

1. It takes the cwd from the payload and falls back to `os.getcwd()`. It walks up from there for `.claude/project-constitution.md`. With none, the call passes and nothing prints.
2. With no `yq` on PATH, the call passes. The [constitution-health](#constitution-health-session-start-check) check says so at session start.
3. It reads the YAML front-matter (the lines between the first two `---` fences) with one `yq -o=json .` call. A parse error, an empty block or a non-map document passes the call. A `yq` that isn't mikefarah v4 fails the same way, and the health check says so.
4. It tests each invariant whose `applies_to` names the tool. The first `deny_pattern` that matches denies. See [project invariants](project-invariants.md).
5. For Edit, Write and MultiEdit it stops there. For Bash it goes on to the tooling rules.
6. A match denies with exit 2 and one stderr line. No match passes.

### Rule order for Bash

The command splits on `;`, `&&`, `||`, `|` and `&` into sub-commands. Each one gets the rules in this order:

1. **`bypass_patterns`** (allow-list). If a pattern's words appear as a contiguous run of argv tokens, the sub-command is cleared. This is how `python --version` passes on a project that otherwise forces `devbox run python`.
2. **`forbidden`**. A phrase whose words appear as adjacent argv tokens denies. The line points at the project's package manager when one is pinned.
3. **`package_manager`**. A competing manager (one not named in `package_manager`, which takes a string or a list. `npm` on a `pnpm` project, `pip` on a `uv` project) invoked with a mutating verb (`install`, `add`, `remove`, `ci`, `run` and so on) denies. The line names the canonical manager's install form.
4. **`shell.run_prefix`**. A bare language runtime (`python`, `python3`, `node` and so on, keyed off `language.runtime`) run without the `run_prefix` denies. The line gives the prefixed form, such as `devbox run python ...`.

## Anchored-regex discipline

The check doesn't substring-match the raw command. That is the loom-9ng and loom-oq0s bug class. A textual scan for `python` fires on `tipping.py`, and a scan for `npm install` fires on a quoted commit message that mentions it.

Instead it tokenizes the command with Python's `shlex` and matches argv tokens:

- A single-word runtime rule matches only a token that is the runtime, after stripping a leading path (`/usr/bin/python` becomes `python`). A token that ends in `.py` or contains the word doesn't match.
- A multi-word rule matches only when its words are adjacent argv tokens. `shlex` keeps a quoted argument as one token, so a phrase inside `git commit -m "... npm install ..."` never forms the `npm` and `install` pair the rule needs.
- A command with unbalanced quotes can't be tokenized, so it passes.

## Fails open

The check denies only on a positive match against an explicit rule. Every uncertainty allows the call.

| Condition | Result |
|---|---|
| tool outside Bash, Edit, Write, MultiEdit | exit 0 |
| empty Bash command | exit 0 |
| no constitution file up-tree | exit 0, silent |
| `yq` not in PATH | exit 0, silent |
| malformed or absent front-matter | exit 0, silent |
| an invariant's `deny_pattern` isn't a regex | that invariant is skipped |
| unbalanced quotes in the command | exit 0 |
| any exception, or an unreadable payload | exit 0 |

Stderr is dropped on exit 0, so the old hook's per-call warnings have no place to go. The yq and malformed-front-matter warnings moved to the health check.

## Cache

The check keeps the parsed profile in `$XDG_RUNTIME_DIR/loom-constitution-profile-<sha256-of-path>.json`, with `$TMPDIR` or `/tmp` as the fallback. The cache key is the constitution's mtime in nanoseconds, its size and its inode. The first call after a change runs `yq`. Later calls against the unchanged file read the cache and skip `yq`. A cache that can't be read or written is ignored.

## No bypass variable

The old hook read `LOOM_CONSTITUTION_SKIP=1`. The spine ignores every `LOOM_*_SKIP` variable. If the check is wrong for a call, a worker reports the block to the main session. The main session asks the owner, who types `loom allow constitution-enforce`. Then `loom exception constitution-enforce --last-deny` records the grant and the call retries once.

## Deny message example

The dispatcher keeps only the first stderr line, so the whole deny is one line with the fix in it.

```
Loom check constitution-enforce blocked this. `npm install` uses a package manager other than the project's pinned `pnpm`. Use `pnpm install` (or the matching `pnpm` subcommand) instead. Source: /home/frank/repos/myproj/.claude/project-constitution.md
```

An invariant deny names the tool, the invariant id and its message:

```
Loom check constitution-enforce blocked this. This Write call violates a project invariant (no-direct-file-io). Direct file I/O is forbidden here. Use the mcp_fs client instead. Source: /home/frank/repos/myproj/.claude/project-constitution.md
```

## constitution-health (session start check)

`plugin/checks/60-constitution-health.py` is a SessionStart check with priority 60. It takes over the two notes the old hook printed to stderr. With no constitution above the cwd it prints nothing. Otherwise it prints plain text into the session context for each note that applies:

- **Age skew (loom-1lj).** The constitution's mtime trails the newest tooling manifest (`devbox.json`, a `*.lock` file, `.tool-versions` or `flake.nix`) by more than 7 days. The note names the manifest and suggests `/audit-project --check=constitution`.
- **yq missing.** `yq` isn't on PATH, so the constitution can't be read and the enforce check allows every call.
- **yq can't read it.** `yq` exists but fails on the front matter. The cause is a `yq` that isn't mikefarah v4 (python-yq rejects `-o=json`) or malformed YAML. The note says enforcement is off.

SessionStart fires once per start, so the check keeps no sentinel file. The old hook wrote one under `$XDG_RUNTIME_DIR` to nudge once per session (loom-5sfb). That mechanism is gone.

```
# check: constitution-health
# event: SessionStart
# fail: open
# priority: 60
```

## Files

- Checks: `plugin/checks/12-constitution-enforce.py` and `plugin/checks/60-constitution-health.py`
- Shared code: `plugin/guards/constitution.py` and `plugin/guards/common.py`
- Tests: `lib/tests/constitution-enforce.test.sh` and `lib/tests/constitution-invariants.test.sh`. Both run against a real `yq` and fall back to `lib/tests/fixtures/yq-json-stub.py` when none is installed.
- Schema it reads: `references/project-constitution.schema.json`
- Field reference: [`project-constitution.md`](project-constitution.md)

## Lineage

- Closes loom-8jz (feature). Parent epic loom-6f8.
- Depends on loom-vin (schema, dogfooded sample and reference doc).
- Design drawer: `drawer_loom_decisions_76ec9140c47ff768735358c0`.
- Anchored-regex discipline inherited from the loom-9ng and loom-oq0s substring-false-positive bug class.
- Ported to spine checks in loom-27ft.4.
