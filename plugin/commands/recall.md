---
description: Pull memories on a topic from MemPalace into this session
argument-hint: <topic>
---
Search MemPalace for: $ARGUMENTS

1. Load the tools with ToolSearch `select:mcp__mempalace__mempalace_search,mcp__mempalace__mempalace_get_drawer,mcp__mempalace__mempalace_kg_query`.
2. Call mempalace_search with the topic as the query, limit 10 and no wing or room filter. Then call it again with the same query, limit 10 and `wing` set to this repo's wing. Read it in the main checkout: the top-level `wing:` in `mempalace.yaml`, else the `wing:` in the front matter of `.claude/project-constitution.md`, else the checkout's base name, lowercased, with `-` turned to `_`. Skip the second call outside a git repo.
3. Merge the two lists by taking one hit from the first, then one from the second, and so on, skipping a drawer already shown. Chunks of one drawer count as that drawer. Show up to 5 distinct drawers: the id, the wing and room, the filing date and a short excerpt. Mark any drawer that a `supersedes` fact has replaced.
4. Treat what you found as dated notes. Check a detail against the code or the record before acting on it.
5. If MemPalace is down, say so and give the fix steps. Memory down is a blocker.
