# Move loom's memory to upstream MemPalace

Status: DRAFT. Trial running 2026-11-26. Sections marked PENDING TRIAL get filled from the trial results.

## Intent

Replace loom's home-built Dolt memory server with upstream MemPalace v3.12.0, run as one shared hub. Frank's sessions should get back the recall he saw from May to early July 2026, without the corruption, hangs and bloat that drove him off the original.

Frank never queries memory by hand. He judges it by watching Claude code. After the move to Dolt on 2026-07-09, Claude "got noticeably dumber, remembered fewer things, didn't pull up important relevant information." Loom's surfacing (session start, bead claim, bead close) didn't change across that move, so I think the drop came from the store: search quality, and maybe data lost in migration.

## Goals

- One MemPalace process owns the palace. Every Claude session connects through the thin stdio proxy.
- Search quality at or above the old upstream palace on queries that loom's workflow actually issued.
- All 35,431 Dolt drawers and 2,464 KG triples carried over, plus any old-palace drawers Dolt lost.
- Per-session memory cost near the proxy's ~17MB, down from ~800MB per Dolt MCP process after a search.

## Non-goals

- Reviving Loom. That's a later plan, one piece at a time, after the store has run well for a while.
- MemPalace's own auto-save and wake-up hooks. Loom's original design surfaced memory through its own workflow, not per-turn hooks.
- `compress` (AAAK). It's lossy and wrong for decision records.

## Anti-goals

- A second writer process touching the palace. That's how the old store corrupted.
- Losing decision drawers to a dedup or merge pass.
- Deleting `~/.mempalace` or `~/.loom-memory-server` without Frank's say-so.

## Constraints

- Install with `uv tool install`. The old pipx install (3.10.0) is gone as of 2026-11-26.
- Only official sources: the GitHub repo, PyPI, mempalaceofficial.com.
- No edits to `~/.claude/settings.json` until cutover.
- No memory surfacing between cutover and the Loom revival. Frank accepted that on 2026-11-26.
- The pgvector backend needs `psycopg`, which the PyPI package doesn't pull in. Install it as `uv tool install mempalace --with 'psycopg[binary]'`.

## Approaches

**A. Upstream MemPalace hub, backend and model picked by trial (chosen).** It keeps upstream's search, which is what worked, and the hub plus single-writer lease fixes the concurrency that broke the old store. The cost is a migration and a trial.

**B. Fix the Dolt server's search.** Its baseline is about Recall@10 0.50, and every fix is home-built and maintained by us. Rejected because it rebuilds what upstream already does well.

## Trial method

The trial is a throwaway spike. It answers backend, embedding model and data source.

- **Corpora.** The full Dolt export, and the old Chroma palace read from a copy.
- **Queries.** Real `mempalace_search` calls pulled from Claude Code transcripts, tagged by moment (session start, bead claim) and era (upstream before 2026-07-09, Dolt after). Plus the 36 labeled bug-family queries in `memory-server/eval/bug-family-ground-truth.jsonl`.
- **Judging.** Pool the top 10 from every system per query, have a judge rate each pooled drawer's relevance blind to which system returned it, and score each system on that pool. The labeled set also gets Recall@10 against its own ground truth.
- **Configurations.** Dolt as the baseline. Upstream `sqlite_exact` with `minilm` and with `embeddinggemma`. Then Qdrant and pgvector with the winning model.

## Decisions

PENDING TRIAL:

1. Backend.
2. Embedding model.
3. Data source and how gaps from the old palace get filled.
4. Room cleanup during the load.
5. Hub lifecycle: the plugin or a systemd user unit.

Settled:

6. **Tags.** Upstream has no `mempalace_tag_drawer`. Tags carry over as drawer metadata. Whether loom's skills need the tool is a question for the Loom revival.
7. **Cutover.** Swap `mcpServers.mempalace` in `~/.claude/settings.json` to the hub proxy. Run real sessions for a while. Then stop and disable `loom-memory-server.service` and archive `~/.loom-memory-server`. Delete `~/.mempalace` only after Frank confirms.

## Findings for the Loom revival

These came out of the trial's transcript scan (`~/mempalace-trial/investigate/`). They don't change this plan, but the Loom revival should start from them.

- Across 120 Oct to Nov sessions, `bd update --claim` fired the claim nudge 73 times. Claude dispatched `bug-family-researcher` twice. A nudge alone doesn't get the search run.
- `session-startup` ran in 2 of 16 interactive sessions. Nothing invokes it automatically.
- The memory tools were deferred in all 18 sessions that listed them, so Claude had to load them with ToolSearch before any search. I suspect that cuts down unprompted searches, but the data can't show it.
- Raw transcripts before 2026-10 are gone, so the upstream era survives only through MemPalace's own conversation ingest. Most of it is liza-base.

## Left to the builder

- Script names and layout under `memory-server/trial/` and the migration scripts.
- Batch sizes and threading for the load.
