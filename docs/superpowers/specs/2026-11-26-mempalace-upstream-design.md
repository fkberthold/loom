# Move loom's memory to upstream MemPalace

Status: DRAFT for Frank's review, 2026-11-26. Built on an overnight trial. Evidence is in `~/mempalace-trial/results/FINDINGS.md`, and trial code is on branch `frank/mempalace-trial` under `memory-server/trial/`.

## Bottom line

Move to an upstream MemPalace 3.12 hub on `sqlite_exact` with `minilm`, loaded from Dolt in upstream's native shape. The case rests on speed, memory and upkeep, not on better search. Dolt's search is slightly better, and the trial didn't find the July quality drop in the curated data.

- **Search:** Dolt edges upstream by 0.028 nDCG@10 (CI +0.013 to +0.043). They reach nearly the same share of the drawers an agent needed (0.421 vs 0.417 at 10).
- **Speed:** upstream answers in about 0.2s. Dolt takes 2 to 4s, and 22s for a session's first search.
- **Memory:** the hub is about 350MB plus 26MB per session. Dolt is about 1.4GB per session that searches.
- **Robustness:** the upstream hub survived an 8-way write storm, stray servers and a `kill -9` with no lost or phantom writes.
- **Content:** restoring the 12,579 curated drawers Dolt left out moved scores by +0.008. A 25% sample of the 766,713 mined conversation chunks Dolt also left out lifted May to July queries by +0.045 when unfiltered, and slightly hurt newer ones.
- **Embedding:** `embeddinggemma` scored lower than `minilm` (-0.025, CI -0.047 to -0.004) and loads 9 times slower.

## Intent

Frank never queries memory by hand. He judges it by watching Claude code. After the move to Dolt on 2026-07-09, Claude "got noticeably dumber, remembered fewer things, didn't pull up important relevant information." The goal is one shared store that brings that recall back without the corruption, hangs and bloat that drove him off the original.

The trial found one measurable part of the July drop. Search engines are close, and the old palace's curated content ties Dolt's data under the same engine. But the mined conversations Dolt left out lift May to July queries by +0.045 nDCG (CI +0.011 to +0.078) with only a 25% sample, when the search isn't wing-filtered. That work was mostly liza-base, which is where those conversations came from. How often the workflow searched at all may be the rest of it (see "Findings for the Loom revival").

## Goals

- One MemPalace hub owns the palace. Every Claude session connects through the stdio proxy.
- Search at least as good as the old palace on the queries loom's workflow issued.
- Every Dolt drawer and KG triple carried over, plus whatever left-out content Frank chooses to restore.
- Per-session memory near the proxy's 26MB.

## Non-goals

- Reviving Loom. That's a later plan, one piece at a time, after the store has run well for a while.
- MemPalace's auto-save and wake-up hooks.
- `compress` (AAAK). It's lossy and wrong for decision records.

## Anti-goals

- A second writer touching the palace.
- Losing decision drawers to a dedup or merge pass.
- Deleting `~/.mempalace` or `~/.loom-memory-server` without Frank's say-so.

## Constraints

- Install with `uv tool install mempalace`. The old pipx install (3.10.0) is gone.
- Only official sources: the GitHub repo, PyPI, mempalaceofficial.com.
- The live MCP entry is in `~/.claude.json` (user scope, stdio), not `~/.claude/settings.json`. Cutover edits that file.
- No memory surfacing between cutover and the Loom revival. Frank accepted that on 2026-11-26.

## Approaches

**A. Upstream MemPalace hub (recommended).** It's 10 times faster per search and about 1GB lighter per session. It's maintained upstream, and its concurrency held up under every test. It gives up 0.028 nDCG of ordering to Dolt.

**B. Keep Dolt, run its MCP server as one shared process.** About a day of work: HTTP transport, tools in threads, a BM25 cache keyed on the table hash, and locks. It keeps Dolt's ranking edge and fixes a real bug, where each session's keyword index goes stale when another session writes. It stays home-built, and searches still take 2 to 4s because Dolt's vector query is slow. B wins if ordering quality matters more than speed and upkeep.

Either way, the content decisions below apply.

## What the trial found

186 queries: 150 real `mempalace_search` calls from transcripts, tagged by moment and era, plus 36 labeled bug-family queries. The top results from every system were pooled and graded 0, 1 or 2 by blind judges: 12,806 pairs for the table below, 13,381 with the conversation test. A re-judge of 729 pairs agreed at weighted kappa 0.83, and the system ranking held.

nDCG@10 on the 150 real queries, with the agent's own wing filters:

| System | All | May to July queries | Oct to Nov queries |
|---|---|---|---|
| Dolt | 0.627 | 0.613 | 0.660 |
| Upstream, native shape, minilm, k20 | 0.599 | 0.585 | 0.633 |
| Upstream, native plus left-out curated drawers | 0.605 | 0.593 | 0.633 |
| Upstream, native shape, embeddinggemma, k20 | 0.574 | 0.573 | 0.578 |
| Old palace curated content, healthy index | 0.460 | 0.575 | 0.182 |

The old palace has nothing after 2026-09-29, which is why it fails the Oct to Nov queries. On May to July queries, the same upstream engine scores Dolt's data and the old content level (+0.010, CI -0.020 to +0.040).

- **Upstream's defaults are its best setting.** Union candidates and other hybrid weights scored lower.
- **Repeated chunk hits:** upstream returns separate chunks of one drawer as separate results, so a caller needs about twice the limit to see 10 distinct drawers. At limit 10 upstream scores 0.526.
- **Graph expansion didn't help on this data.** Following tunnels, hallways, KG and traverse from the top hits added 5 to 13 grade-2 drawers across 150 queries, on top of the 288 to 377 that plain search at 15 found. Per slot it was less productive than plain search's ranks 6 to 15. Hallways only form on mined content, and curated drawers get none. Frank's experience of connected recall may have come from the old palace's mined conversations, which this test excluded.
- **Mined conversations mattered for liza-base.** In the old palace, 262 grade-2 hits across 66 queries came from `sessions` chunks, all liza-base or loom. Only 5 of those contain the original search, so it isn't leakage.
- **The left-out curated drawers aren't duplicates.** `memory-server/docs/sessions-wing-migration-policy.md` dropped `liza` (6,358) and `liza_current` (5,806) as "stale naming variants", but none of them match Dolt by id or exact text.
- **Wing filters hurt on older queries.** Dolt scores 0.613 with the agent's own wing filter and 0.676 without it on May to July queries.
- **Embedding model: `minilm`.** `embeddinggemma` scored 0.025 lower (CI -0.047 to -0.004) and took 6,800s to load against 728s.

## Decisions

Settled by the trial:

1. **Backend: `sqlite_exact`.** It's exact search over about 43k drawers, needs no extra service, has no Chroma bugs, and the hub's lease covers it. Qdrant returned the same top 10 for 184 of 186 queries at 0.034s against 0.19s, and passed the stress test. It's an option if conversations come back at 800k drawers (`sqlite_exact` held 0.18s at 234k), run with a raised file limit (`--ulimit nofile=65536`), because the default limit broke a load.
2. **Load shape: native.** Keep chunk rows only, joined to the parent by `parent_drawer_id`. Closets go in their own collection. The loader in `memory-server/trial/load/load_palace.py --shape native` does this, and every one of Dolt's 4,045 chunk sets joins back to its parent exactly.
3. **Hub lifecycle: a systemd user unit running `mempalace serve`.** Nothing auto-spawns the hub, and the plugin route wasn't tested. The unit matches how the Dolt server runs today.
4. **Hub config, to avoid four traps the stress test found:**
   - `backend` set in `config.json`, or a session with no hub creates a Chroma palace.
   - No `MEMPALACE_BACKEND`, `MEMPALACE_EMBEDDING_*` or `MEMPALACE_QDRANT_*` in the proxy's env, or searches run locally at 236MB per proxy.
   - `MEMPALACE_MCP_IDLE_HOURS=0` on the hub, or it exits after 8 idle hours.
   - Proxies that fall back to local mode during a hub outage stay at about 230MB until restarted.
5. **Callers ask for about twice the drawers they want.** That goes in the Loom revival's skills.
6. **Tags carry over as metadata.** 71 Dolt drawers carry 12 distinct tags, stored as a `,a,b,` string so a later substring match is exact. Upstream can store them but has no tool to set or filter on them. Only `exploration` has a reader in loom (`skills/session-startup/SKILL.md:81`), and the revival should move explorations to an `explorations` room. That reverses loom-ld1q, and `lib/tests/loom-exploration-tag-discovery.test.sh` has to change in the same commit.
7. **Diary rows need an `agent` field.** Upstream's `diary_read` filters on `agent`, and Dolt's diary rows have none, so a straight load reads back empty. The room map carries an `agent_if_missing` value for each diary wing.
8. **Room cleanup during the load.** `~/mempalace-trial/migration/rooms-map.json` takes Dolt from 80 wings to 37 and from 114 tiny rooms to 47, with the drawer total unchanged. Most of the cut folds 40 tiny per-agent diary wings into 8 agent wings. No `decisions` room moves. Details in `rooms.md`.
9. **KG:** upstream lowercases entities, so 394 of 2,464 Dolt triples merge with a case twin (2,070 rows).
10. **Cutover:** rewrite `~/.mempalace/config.json` to the new palace and backend, and swap the `mempalace` entry in `~/.claude.json` to the hub proxy, keeping the name so tool names don't change. Run real sessions for a while. Then stop and disable `loom-memory-server.service` and archive `~/.loom-memory-server`, once decision 16 allows it.
11. **Old-store cleanup:** never delete `~/.mempalace` itself. After cutover it holds the hub's config and state (`mempalace/paths.py:153-175`). After Frank confirms, delete only the old data inside it: the `palace*` copies, the old KG files and `palace_export.json`.

Frank's to decide:

12. **Approach A or B.** This is a priority call: speed, memory and upkeep against 0.03 of ordering.
13. **Restore `liza` and `liza_current`?** They're unique content that the migration policy treated as duplicates. Frank knows whether they were dropped on purpose. They moved the eval by only +0.008, so this is about keeping the record, not about search.
14. **Restore the old palace's KG triples?** 5,606 of its 6,716 triples aren't in Dolt, extracted April to July. About 1,500 of them cite drawers in project wings: liza_base 520, dreamer-engine 265, loom 243, mforth 165, hundred_acre_woods 95. No policy covers them, so July's migration may have dropped them by accident. I'd restore them, merged against Dolt's triples on lowercase (subject, predicate, object). The gap-fill trial palace already does this (7,676 triples). The old palace's 53 tunnels are the same question at small scale, and only 42 of their 106 endpoints still exist.
15. **Restore mined conversations?** A 25% sample lifted May to July queries by +0.045 nDCG (CI +0.011 to +0.078) when unfiltered, putting upstream level with Dolt there. They slightly hurt Oct to Nov queries (-0.022, not significant) and do nothing when the agent filters by wing. They add depth, not coverage: Dolt already had a grade-2 drawer for every query they helped. The full set is about 766k drawers. `sqlite_exact` still answered in 0.18s at 234k, so Qdrant is optional, not required. I'd restore them if liza-base work is coming back, and skip them if it isn't.
16. **Does the Liza app still use either store?** It wrote 591 drawers (`added_by=liza-v2`) to the old palace from 2026-07-10 to 07-29, after loom moved to Dolt. liza_base's installer packs `~/.loom-memory-server/data/doltdb` and starts `loom-memory-server.service` (`liza_base/scripts/install_liza.sh:429-436`). If a Liza writer is live, it would land in the new palace once `~/.mempalace/config.json` points there, and KG writes skip the hub's lock. If the installer still matters, Dolt can't retire until liza_base changes.
17. **Are `sir`, `relationships`, `jen`, `people`, `world`, `technical`, `preferences`, `temporal` and `pataphysics` all the Liza project?** I think yes, since 974 of their 1,339 drawers came from Liza's backfill or fact extraction. A yes applies 5 more cross-wing moves and takes Dolt to 34 wings.

## Findings for the Loom revival

- Across 120 Oct to Nov sessions, the claim nudge fired 73 times and Claude dispatched `bug-family-researcher` twice. A nudge alone doesn't get the search run.
- `session-startup` ran in 2 of 16 interactive sessions. Nothing invokes it automatically.
- The memory tools were deferred in all 18 sessions that listed them. I suspect that cuts unprompted searches.
- Agents' wing filters often point at the wrong wing for older content, and they hide mined conversations completely, since those live in their own wing. Skills should search without a wing filter, or with canonical names.
- Dolt's per-session keyword index goes stale when another session writes. That applies only while Dolt stays live.

## Left to the builder

- Migration script layout and batch sizes.
- How the room-merge map gets applied during the load.
