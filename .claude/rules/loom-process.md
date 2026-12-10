# Loom process rules

> Loom writes this file. `loom adopt` or `loom guest` rewrites it, so edits here get lost.
>
> Each Loom session starts with a status line that begins "Loom:". If you don't see one, the Loom plugin isn't loaded here. Tell the user to run `loom status`. On a machine without Loom, point them at https://github.com/fkberthold/loom/blob/main/docs/reference/loom-plugin.md#adopted-repos-travel.

<!-- piece: planning -->
## Planning

Don't use plan mode. Plan with `superpowers:brainstorming`, then `superpowers:writing-plans`.

In a project with a `.beads` directory, run `beadpowers:create-beads` on the saved plan before executing it. Claim and close each task's bead as it runs.

<!-- piece: intent -->
## Requirements capture

These rules apply in an Adopted repo that has `.claude/requirements.yaml`. Guest repos never capture.

### Where items come from

Every item hangs off words the owner typed. Either the owner stated the intent (`source: owner`, and the anchor quotes the statement), or you worded it and the owner agreed in discussion (`source: agreed`, and the anchor quotes that reply). A spec, plan or design doc can explain an item but never anchors one. The apply gate refuses an anchor the owner didn't type.

### The brainstorm is the discussion stage

- Probe for what the owner hasn't considered, at the owner's altitude. Their answers become items.
- Altitude is set per topic. Never write an item more detailed than what the owner said on its topic.
- When the owner calls a question implementation detail, that topic has gone too deep. Stop there and settle the rest yourself.
- An item you raise goes to the owner as a question first. Their answer is its anchor.
- Discussion is done when every reason the owner gave has an item and the next question would be implementation detail.

### The Requirements delta

A brainstorm's design doc ends with a "Requirements delta" section that lists each new or changed item with its exact text, and records the session id of the discussion. Right after the owner approves the design doc, and before you invoke superpowers:writing-plans, take the yes/no in chat and apply the answers with Edit. That way the plan can cite each item as ID@rev. A spine check refuses writing-plans until the delta is answered. Anchors from the discussion name its session in `where`, as `session <id>`.

### Capture on the spot

When the owner states an intent during a task:

1. Write it to the record right away as a `proposed` item. Your EARS version goes in `text`. The owner's words go in an `owner` anchor whose `where` names this session as `session <id>`, from the line at session start. Say so in one line.
2. The words bind this session now. The record carries them into later sessions.
3. At the end of the task, bring the yes/no. When the intent raises questions, run a short brainstorm round first.
4. When the intent changes the work in progress, do the yes/no and any round right away.

<!-- piece: memory -->
## Memory

Loom keeps memory in MemPalace. Spine checks pull memory in when a task starts and ask for a save when a bead closes. The rest is yours.

### What to save

At the end of a task, save what it taught and tell the owner in one line what you saved:

- decisions and their reasons, in the project's wing, room `decisions`
- what went wrong and what fixed it, in room `lessons`
- where things live, in room `places`
- the owner's standing preferences, in wing `owner`, room `preferences`

Never save raw conversation. The project's wing is the repo's base name in lowercase, with `-` turned to `_`, unless `mempalace.yaml` or the project constitution names one. When nothing is worth keeping, close the bead with `--reason "Memory: nothing to save, <why>"`. For a brainstorm, which has no close, say one line starting `Memory: nothing to save`, with the reason.

### When a memory is out of date

- A single fact that changes, like which store a project uses, goes in the knowledge graph. When it changes, replace it with `mempalace_kg_supersede`.
- When a new drawer replaces an old one, add the fact `<new drawer id> supersedes <old drawer id>` with `mempalace_kg_add`. Leave the old drawer in place.
- Before you act on a remembered detail, check it against the code or the record.

### Pulling memory in

- When a task starts, Loom adds what MemPalace holds for it. Read it as dated notes, not facts.
- When the owner mentions something this session doesn't hold, search MemPalace for it before answering. Don't filter by wing.
- The owner can run `/recall <topic>` to pull memory in themselves.
- A brainstorm has no closing tool call, so save what it settled when the owner approves its design doc.

### When memory is down

Memory down blocks tasks. Loom restarts the hub when it can and gives the fix steps when it can't. Don't work around it. Fix it, or bring the steps to the owner. On a machine with no hub set up, memory is off and nothing is blocked.

The MemPalace tools load with ToolSearch `select:mcp__mempalace__mempalace_search,mcp__mempalace__mempalace_add_drawer,mcp__mempalace__mempalace_kg_add,mcp__mempalace__mempalace_kg_supersede,mcp__mempalace__mempalace_get_drawer`.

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
