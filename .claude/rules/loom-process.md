# Loom process rules

> Loom writes this file. `loom adopt` or `loom guest` rewrites it, so edits here get lost.
>
> Each Loom session starts with a status line that begins "Loom:". If you don't see one, the Loom plugin isn't loaded here. Tell the user to run `loom status`. On a machine without Loom, point them at https://github.com/fkberthold/loom/blob/main/docs/reference/loom-plugin.md#adopted-repos-travel.

<!-- piece: planning -->
## Planning

Don't use plan mode. Plan with `superpowers:brainstorming`, then `superpowers:writing-plans`.

In a project with a `.beads` directory, run `beadpowers:create-beads` on the saved plan before executing it. Claim and close each task's bead as it runs.

<!-- piece: beads -->
## Bead descriptions

### Declare `Files:` in every bead description

Add one line of repo-relative paths the bead expects to touch:

```
Files: src/thing/operations.ext, tests/thing/test_operations.ext
```

The line records the bead's footprint, so anyone can tell whether two beads would collide. A bead with no `Files:` line has an unknown footprint, so assume it collides with everything. Check your own diff against the line before you hand work back.

Write the paths comma-separated on a single line that begins `Files:`. A trailing parenthetical or bracketed note and a leading `optional` marker are fine.

### Carry the spec in a `RED:` line

When a bead comes from a design decision that can be tested, add a single line beginning `RED:`. It holds the decision's executable spec word for word. That's either a Given-When-Then scenario or a structural `INVARIANT: ...`.

The implementer starts from that text and doesn't re-derive the acceptance criterion. The line is optional. A decision with nothing testable to say leaves it out, and that's expected. Forcing one onto every bead brings back the mismatch between design and build that the line exists to remove.

### Split beads by independence

When you file two or more candidate items, ask whether they're independent, meaning no shared files and no sequential dependency.

- Independent: file sibling beads under one umbrella epic.
- Dependent (shared files, or one needs the other's outcome): file one bead.

Deciding at filing time is cheaper than discovering the overlap mid-work.

### Pass `--limit 0` when you consume a `bd list` or `bd ready` as a set

Both commands truncate by default. The notice about it goes to stdout in text mode, where a `| grep` filters it away. In JSON mode it goes to stderr, where `2>/dev/null` or a bare `| jq` drops it. You get an answer from a partial set, and the command reports success. The truncation isn't ordered by recency, so a "what closed since a date" filter can miss the rows it exists to report.

So any invocation whose output you parse, count, grep, filter or diff passes an explicit `--limit 0`, the unbounded form.

```bash
bd list --status=closed --json --limit 0
bd ready --json --limit 0
```

An invocation bounded by construction is exempt. That means an explicit `--limit N`, a `| head -1` or a deliberate display cap. The defaults are small and vary by version. Check `bd list --help` and never depend on them.
