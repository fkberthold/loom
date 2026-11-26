# Upstream MemPalace hub: install, check, roll back

The hub is one `mempalace serve` process under systemd. Every Claude Code
session talks to it through the `mempalace-mcp` proxy. Run the cutover
attended. Do not run it from a dispatched worker.

Facts used below:

- Hub: `127.0.0.1:8765`, unit `mempalace-hub.service`.
- Live palace: `/home/fkberthold/.mempalace/loom/palace`.
- Backend `sqlite_exact`, embedding model `minilm`.
- Old Dolt service: `loom-memory-server.service`. It stays running until retired.

## 1. Bottom line: install order

Back up, export, build, verify, then swap the config and the MCP entry.
Do not skip the backups. Rollback depends on them.

Back up the three files first. The live MCP entry is in `~/.claude.json`
under `mcpServers.mempalace` (user scope). `~/.claude/settings.json` holds
a duplicate entry that cutover removes.

1. `cp -p ~/.claude.json ~/.claude.json.pre-hub-2026-11-26`
2. `cp -p ~/.claude/settings.json ~/.claude/settings.json.pre-hub-2026-11-26`
3. `cp -p ~/.mempalace/config.json ~/.mempalace/config.json.pre-hub-2026-11-26`

Record the Dolt drawer count, then export. Writes keep landing in Dolt until
the swap, so count again right before the swap and re-export if the number
changed.

4. `cd /home/fkberthold/repos/loom/memory-server`
5. `.venv/bin/python -m migrate_upstream.export --count-dolt`
6. `.venv/bin/python -m migrate_upstream.export --out /home/fkberthold/memory-archive/2026-11-26 --old-palace /home/fkberthold/.mempalace/palace --old-kg /home/fkberthold/.mempalace/knowledge_graph.sqlite3 --old-kg /home/fkberthold/.mempalace/palace/knowledge_graph.sqlite3 --old-tunnels /home/fkberthold/.mempalace/tunnels.json`

Step 6 passes `--old-kg` once per KG file, and there are two. The old-palace flags are all
three or none. Export writes a manifest the loader and verifier read.

Build and verify the palace. Both run under the uv tool Python with the
nix-ld path, from `memory-server/`. Do not pass `--isolated-home`, that
flag is for rehearsals only.

7. `cd /home/fkberthold/repos/loom/memory-server`
8. `LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib ~/.local/share/uv/tools/mempalace/bin/python -m migrate_upstream.load --exports /home/fkberthold/memory-archive/2026-11-26 --palace /home/fkberthold/.mempalace/loom/palace`
9. `LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib ~/.local/share/uv/tools/mempalace/bin/python -m migrate_upstream.verify --palace /home/fkberthold/.mempalace/loom/palace`

Stop here if verify fails. Do not start the hub on a palace that failed.

The builder pins its backend and model with `MEMPALACE_BACKEND`,
`MEMPALACE_BACKEND_EXPLICIT` and `MEMPALACE_EMBEDDING_MODEL`
(`migrate_upstream/load.py`, `_pin`). Only the build and verify processes
set those variables. `MEMPALACE_BACKEND_EXPLICIT` is internal to upstream,
so recheck it whenever mempalace is upgraded. The hub itself reads backend
and model from `~/.mempalace/config.json` and never from env.

Install the config, link the unit, start the hub.

10. `cp /home/fkberthold/repos/loom/memory-server/deploy/mempalace-config.json ~/.mempalace/config.json`
11. `systemctl --user link /home/fkberthold/repos/loom/memory-server/deploy/mempalace-hub.service`
12. `systemctl --user enable --now mempalace-hub.service`
13. `systemctl --user status mempalace-hub.service`

Swap the MCP entry. Keep the name `mempalace` so tool names do not change.
Edit `~/.claude.json`, set `mcpServers.mempalace` to the contents of
`deploy/claude-mcp-entry.json`, and delete the duplicate `mempalace` entry
from `~/.claude/settings.json`. Then restart Claude Code sessions.

Upstream writes `tunnels.json` and `hallways.sqlite3` beside the palace
directory. That is why the palace lives at
`/home/fkberthold/.mempalace/loom/palace`, in its own parent. Never move it
to `~/.mempalace/palace`, where it would share files with the old palace.

## 2. Bottom line: the four config traps

Each trap sends sessions into local mode or creates the wrong palace.
The spec records them as decision 4.

1. **Backend must be in `config.json`.** Without it, a session with no hub
   creates a Chroma palace. Fix: `deploy/mempalace-config.json` sets
   `"backend": "sqlite_exact"`.
2. **No `MEMPALACE_*` env on the proxy.** Any of `MEMPALACE_BACKEND`,
   `MEMPALACE_EMBEDDING_*` or `MEMPALACE_QDRANT_*` makes the proxy run in
   local mode at about 236MB per session. The MCP entry carries only
   `LD_LIBRARY_PATH`. `deploy/claude-mcp-entry.json` is pinned by a test.
3. **`MEMPALACE_MCP_IDLE_HOURS=0` on the hub.** Without it the hub exits
   after 8 idle hours and every session falls back to local mode. The unit
   sets it, and a test pins it.
4. **A proxy that fell back stays fat.** A proxy that went local during a
   hub outage stays near 230MB until restarted. After any hub outage,
   restart the Claude Code sessions.

## 3. Bottom line: check the hub

A healthy hub has a live `serverinfo.json`, a listening port and thin
proxies.

1. `systemctl --user is-active mempalace-hub.service`
2. `ls ~/.mempalace/server/*/serverinfo.json`
3. `cat ~/.mempalace/server/*/serverinfo.json`
4. `ss -ltn 'sport = :8765'`
5. `ps -o pid,rss,args -C mempalace-mcp`

The `serverinfo.json` files sit under `~/.mempalace/server/<palace key>/`.
The file is JSON with the keys `pid`, `host`, `port`, `scheme`, `read_only`,
`capabilities`, `search_config_fingerprint` and `palace_path`. `pid` must be
the hub's process, `host` must be `127.0.0.1`, `port` must be `8765`, and
`palace_path` must be the live palace.
Each proxy must stay under 60MB RSS (the RSS column is in KB, so under
60000). A proxy near 230MB or more is in local mode. Restart that session
and check that the hub is up.

If the hub log looks wrong:

6. `journalctl --user -u mempalace-hub.service -n 100 --no-pager`

## 4. Bottom line: roll back to Dolt

Restore the three backups, then stop the hub. The Dolt service keeps
running through cutover, so nothing else needs starting.

1. `cp -p ~/.claude.json.pre-hub-2026-11-26 ~/.claude.json`
2. `cp -p ~/.claude/settings.json.pre-hub-2026-11-26 ~/.claude/settings.json`
3. `cp -p ~/.mempalace/config.json.pre-hub-2026-11-26 ~/.mempalace/config.json`
4. `systemctl --user disable --now mempalace-hub.service`
5. `systemctl --user is-active loom-memory-server.service`

Restart Claude Code sessions after step 4. Drawers written to the hub after
cutover are not in Dolt. Export them from the hub before rolling back if
they matter.

Do not delete `~/.mempalace` itself, the old palace data inside it, or
`~/.loom-memory-server` until Frank says so. Do not retire
`loom-memory-server.service` until the hub has run real sessions for a while.
