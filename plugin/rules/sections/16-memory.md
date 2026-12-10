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
