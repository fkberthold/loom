<!-- Loom generates this file from `.claude/requirements.yaml`. Edits get lost, change the record instead. -->

# Requirements

Plan tasks cite requirements as `ID@rev` and carry the text inline.

Retired and rejected items are in `.claude/requirements.yaml`, to read when asked why something changed.

## Glossary

- **HUB**: The one upstream MemPalace server that owns the live palace. It runs `mempalace serve`.
- **PROXY**: The stdio proxy each Claude session runs to reach the hub.
- **SESSION**: A Claude Code session.
- **LIVE PALACE**: The MemPalace palace the hub serves after the move.
- **OLD PALACE**: The original MemPalace store in `~/.mempalace`, from before the move to Dolt on 2026-07-09. It has nothing after 2026-09-29.
- **DOLT STORE**: The Dolt-backed memory server loom moved to on 2026-07-09. It runs as `loom-memory-server.service` and keeps its data in `~/.loom-memory-server`.
- **LOADER**: The migration step that fills the live palace from the Dolt store and the old palace, in upstream's native shape.
- **ROOM MAP**: The file `~/mempalace-trial/migration/rooms-map.json`. It maps the Dolt store's wings and rooms onto fewer wings and rooms for the live palace.
- **LIZA CONTENT**: Anything from the Liza project: its wings, its drawers and the knowledge-graph facts about it.
- **ARCHIVE**: The compressed exports and tarball that keep everything outside the live palace recoverable.
- **CUTOVER**: The step that points config and every session at the hub. It ends by retiring the Dolt store after a burn-in on real sessions.
- **CLEANUP**: The old-store cleanup after cutover. It removes old data from `~/.mempalace` once Frank confirms.
- **MIGRATION**: The whole move of loom's memory from the Dolt store to the hub, from install through cleanup.
- **SKILL**: A Loom revival skill that searches memory.
- **REVIVAL**: The later plan that brings Loom's workflow back one piece at a time, after the store has run well for a while.
- **MEMORY STORE**: Any store that holds or held loom's memory: the live palace, the old palace, the Dolt store and the archive.
- **LOOM WORKFLOW**: Loom's skills, hooks, checks and processes, in any project that uses Loom.

## Active requirements

- loom-REQ-1@1 (ears, agreed): While the HUB serves the LIVE PALACE, the HUB shall be the only writer to the LIVE PALACE.
- loom-REQ-2@1 (ears, agreed): The SESSION shall connect to the HUB through the stdio PROXY.
- loom-REQ-3@1 (ears, agreed): The HUB shall search at least as well as the OLD PALACE on the queries loom's workflow issued.
- loom-REQ-4@1 (ears, agreed): The HUB shall run upstream MemPalace `3.12`.
- loom-REQ-5@1 (ears, agreed): The HUB shall use the `sqlite_exact` backend.
- loom-REQ-6@1 (ears, agreed): The HUB shall use the `minilm` embedding model.
- loom-REQ-7@1 (ears, agreed): The HUB shall start only from a systemd user unit that runs `mempalace serve`.
- loom-REQ-8@1 (ears, agreed): The PROXY shall not carry `MEMPALACE_BACKEND` or any `MEMPALACE_EMBEDDING_*` or `MEMPALACE_QDRANT_*` variable in its environment.
- loom-REQ-9@1 (ears, agreed): The HUB shall run with `MEMPALACE_MCP_IDLE_HOURS=0`.
- loom-REQ-10@1 (ears, agreed): When a SKILL searches the LIVE PALACE, the SKILL shall ask for twice the drawers it wants.
- loom-REQ-11@1 (ears, agreed): The LOADER shall load each drawer as chunk rows only, joined to the parent drawer by `parent_drawer_id`.
- loom-REQ-12@1 (ears, agreed): The LOADER shall put closets in their own collection.
- loom-REQ-13@1 (ears, agreed): The LOADER shall carry each drawer's tags over as metadata in a `,a,b,` string.
- loom-REQ-14@1 (ears, agreed): If a diary row has no `agent` field, then the LOADER shall set `agent` from the ROOM MAP's `agent_if_missing` value for its wing.
- loom-REQ-15@1 (ears, agreed): The LOADER shall apply the ROOM MAP at `~/mempalace-trial/migration/rooms-map.json` during the load.
- loom-REQ-16@1 (ears, agreed): When the LOADER applies the ROOM MAP, the LOADER shall leave the drawer total unchanged.
- loom-REQ-17@1 (ears, agreed): When the LOADER applies the ROOM MAP, the LOADER shall not move a `decisions` room.
- loom-REQ-18@1 (ears, agreed): The LOADER shall not load LIZA CONTENT into the LIVE PALACE.
- loom-REQ-19@1 (ears, agreed): If a `KG` triple cites a drawer in LIZA CONTENT or has a `source_closet` like `<timestamp>:liza:<n>`, then the LOADER shall leave the triple out of the LIVE PALACE.
- loom-REQ-20@1 (ears, agreed): If a `KG` triple has `sir` or `liza` or `jen` or a `liza_…` or `liza-…` name as subject or object, then the LOADER shall leave the triple out of the LIVE PALACE.
- loom-REQ-21@1 (ears, agreed): If a `KG` triple matches none of the Liza rules, then the LOADER shall load the triple into the LIVE PALACE.
- loom-REQ-22@1 (ears, agreed): The LOADER shall carry every non-Liza DOLT STORE drawer and `KG` triple into the LIVE PALACE.
- loom-REQ-23@1 (ears, agreed): The LOADER shall restore the OLD PALACE's non-Liza `KG` triples into the LIVE PALACE.
- loom-REQ-24@1 (ears, agreed): If both endpoints of an OLD PALACE tunnel between non-Liza rooms still exist, then the LOADER shall carry the tunnel into the LIVE PALACE.
- loom-REQ-25@1 (ears, agreed): The LOADER shall not load the OLD PALACE's mined conversation chunks into the LIVE PALACE.
- loom-REQ-26@1 (ears, agreed): The ARCHIVE shall keep recoverable everything the LOADER leaves out of the LIVE PALACE.
- loom-REQ-27@1 (ears, agreed): The ARCHIVE shall hold full compressed `JSONL` exports of the DOLT STORE and the OLD PALACE taken at the CUTOVER.
- loom-REQ-28@1 (ears, agreed): The ARCHIVE shall hold a tarball of `~/.loom-memory-server/data/doltdb` taken after `loom-memory-server.service` stops.
- loom-REQ-29@1 (ears, agreed): The CUTOVER shall rewrite `~/.mempalace/config.json` to the LIVE PALACE and its `backend`.
- loom-REQ-30@1 (ears, agreed): The CUTOVER shall swap the `mempalace` entry in `~/.claude.json` to the hub PROXY under the same name.
- loom-REQ-31@1 (ears, agreed): The CUTOVER shall stop and disable `loom-memory-server.service` only after the burn-in on real sessions.
- loom-REQ-32@1 (ears, agreed): The MIGRATION shall install MemPalace with `uv tool install mempalace`.
- loom-REQ-33@1 (ears, agreed): The MIGRATION shall take MemPalace only from its GitHub repo or `PyPI` or `mempalaceofficial.com`.
- loom-REQ-34@1 (ears, agreed): The MIGRATION shall not add memory surfacing between the CUTOVER and the REVIVAL.
- loom-REQ-35@1 (ears, agreed): The CLEANUP shall not delete `~/.mempalace` itself.
- loom-REQ-36@1 (ears, agreed): When Frank confirms the CLEANUP, the CLEANUP shall delete only the `palace*` copies, the old `KG` files and `palace_export.json` inside `~/.mempalace`.
- loom-REQ-37@1 (ears, agreed): The CLEANUP shall uninstall the disabled `mempalace@mempalace` plugin `3.5.0`.
- loom-REQ-38@1 (ears, agreed): The MIGRATION shall not delete `~/.mempalace` or `~/.loom-memory-server` without Frank's say-so.
- loom-REQ-39@1 (ears, agreed): The MIGRATION shall not lose a decision drawer to a dedup or merge pass.
- loom-REQ-40@1 (ears, agreed): The REVIVAL shall move explorations to an `explorations` room in the same commit that changes `lib/tests/loom-exploration-tag-discovery.test.sh`.
- loom-REQ-41@1 (ears, agreed): The SESSION shall pull up relevant memory at least as well as sessions did before the move to Dolt.
- loom-REQ-42@1 (ears, agreed): The LIVE PALACE shall be one shared store, free of the corruption, hangs and bloat that drove Frank off the original MemPalace.
