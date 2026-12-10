# Project architectural invariants

> The `invariants:` section of `.claude/project-constitution.md` lets a
> project enforce its own ARCHITECTURAL rules — "only touch the world
> through MCP, never direct file I/O", "no raw network egress outside the
> gateway" — across `Bash` **and** the write-class tools (`Edit`,
> `Write`, `MultiEdit`). The [constitution-enforce](constitution-enforce-hook.md)
> spine check reads them and denies (`exit 2`) a tool call that violates
> one. It allows the call on any uncertainty.

## Why this is separate from the tooling rules

The constitution's original enforcement arm — `forbidden`,
`package_manager`, `shell.run_prefix` — guards **tooling** choices
(pip-on-uv, npm-on-pnpm, bare-`python` on a `devbox` project). Those
rules are **argv-shaped** (they match parsed command tokens) and so apply
to `Bash` only; a file write has no argv.

Architectural invariants are a different shape. They are **regex-shaped**
project rules, and the thing they most often need to constrain is what
gets *written into source files* — which is an `Edit`/`Write`/`MultiEdit`
event, not a `Bash` one. So the `invariants:` section:

- extends the **same** check (`plugin/checks/12-constitution-enforce.py`)
  rather than introducing a new mechanism, and
- fires across **all four** tools (`Bash`, `Edit`, `Write`, `MultiEdit`),
  with each invariant declaring which of them it applies to.

Tooling rules stay Bash-only; invariants opt in per-tool.

## Shape

`invariants:` is a YAML sequence of maps in the constitution's
front-matter. Each entry has four keys:

```yaml
invariants:
  - id: no-direct-file-io
    applies_to:
      - Write
      - Edit
      - MultiEdit
    deny_pattern: "\\bopen\\("
    message: "Touch the world only through MCP — direct file I/O (open(...)) is forbidden. Use the mcp_fs client instead."
  - id: no-curl-egress
    applies_to:
      - Bash
    deny_pattern: "\\bcurl\\b"
    message: "Network egress must go through the MCP gateway — raw curl is forbidden."
```

| Key | Type | Meaning |
|---|---|---|
| `id` | string | Short stable identifier, shown in the block message so the operator can find the rule. |
| `applies_to` | array of `Bash` / `Edit` / `Write` / `MultiEdit` | Which tool calls this invariant is checked against. An invariant only fires for a tool listed here. |
| `deny_pattern` | string (regex) | A Python-flavored regex (`re.search`). A search hit blocks the call. |
| `message` | string | Human-readable explanation shown on a block. State the rule **and** the sanctioned alternative. |

The section is **optional** — a constitution with no `invariants:` key
enforces nothing new (the tooling rules behave exactly as before). The
JSON Schema (`references/project-constitution.schema.json`) defines the
shape with `additionalProperties: false` per entry and all four keys
`required`.

## What each tool's input is matched against

`deny_pattern` is matched (with `re.search`) against the **relevant
input** for the tool that fired:

| Tool | Input the deny_pattern sees |
|---|---|
| `Bash` | `.command` (the shell command string) |
| `Write` | `.file_path` + `.content` (newline-joined) |
| `Edit` | `.file_path` + `.new_string` |
| `MultiEdit` | `.file_path` + every `.edits[].new_string` |

So a `deny_pattern` of `\bopen\(` on a `Write`-scoped invariant fires when
the file body being written contains `open(` — and the path is part of
the scanned text too, so a pattern can also key off the target file.

Note this is a **regex `re.search`**, not the argv-token matching the
tooling rules use. Invariants are project-authored and may legitimately
need to match substrings of a file body, so they intentionally do not
inherit the anchored-argv discipline of the `forbidden:` rules.

## Behavior

On each `PreToolUse(Bash | Edit | Write | MultiEdit)`, in a repo where Loom
is adopted or a guest:

1. A tool outside the four passes.
2. The check walks up from the payload's cwd (the process cwd when the
   payload has none) for `.claude/project-constitution.md`. With none, the
   call passes and nothing prints.
3. With `yq` missing or the front-matter unreadable, the call passes. The
   invariant check can't run, so it fails open.
4. For each invariant whose `applies_to` includes the current tool, the
   check tests its `deny_pattern` against the tool's input. The first match
   denies with exit 2. No match falls through.
5. For `Edit`, `Write` and `MultiEdit` the invariant check is the only arm,
   so the call then passes. For `Bash` the check goes on to the tooling
   rules (`forbidden`, `package_manager`, `run_prefix`).

### Example deny

The dispatcher keeps only the first stderr line, so the deny is one line.

```
Loom check constitution-enforce blocked this. This Write call violates a project invariant (no-direct-file-io). Touch the world only through MCP. Direct file I/O (open(...)) is forbidden. Use the mcp_fs client instead. Source: /home/frank/repos/myproj/.claude/project-constitution.md
```

## Fails open

Like the rest of the constitution-enforce check, the invariant arm only
ever denies on a positive regex match against a declared invariant. Every
uncertainty resolves to allow:

| Condition | Result |
|---|---|
| tool not in `Bash`/`Edit`/`Write`/`MultiEdit` | exit 0 |
| no constitution file up-tree | exit 0 **silent** |
| no `invariants:` section | exit 0 (nothing to enforce) |
| `yq` not in PATH / malformed front-matter | exit 0, silent |
| an invariant's `deny_pattern` is not a compilable regex | that invariant is skipped (no match) |

## Caching

The parsed invariants ride the **same** mtime-keyed cache as the tooling
profile. The first call after a constitution change runs `yq` to read
them. Later calls against the unchanged file read the cache and skip `yq`.
Cache failures are non-fatal. The check just re-parses.

## No bypass variable

`LOOM_CONSTITUTION_SKIP` is ignored, for both the invariant arm and the
tooling-rules arm. If an invariant is wrong for a call, a worker reports
the block to the main session. The owner types `loom allow
constitution-enforce`, then `loom exception constitution-enforce
--last-deny` records the grant and the call retries once.

## Authoring

Add or evolve the `invariants:` section by hand in
`.claude/project-constitution.md`, or via
`/audit-project --check=constitution`. Leave the section commented out
(as loom's own dogfooded constitution does) when the project has no
architectural invariant to enforce — loom itself is a markdown + bash +
JSON package with no application runtime to constrain, so it ships the
section as a commented shape example.

## Files

- Check: `plugin/checks/12-constitution-enforce.py` (the same check that
  enforces the tooling rules), with shared code in
  `plugin/guards/constitution.py`
- Tests: `lib/tests/constitution-invariants.test.sh`
- Schema: `references/project-constitution.schema.json` (`invariants`
  property)
- Field reference for the rest of the file:
  [`project-constitution.md`](project-constitution.md)
- Sibling check reference:
  [`constitution-enforce-hook.md`](constitution-enforce-hook.md)

## Lineage

- loom-z3m.14 — extends the constitution (loom-6f8 / loom-8jz) with the
  `invariants:` arm rather than building a standalone mechanism.
