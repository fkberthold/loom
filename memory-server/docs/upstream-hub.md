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

Record the Dolt fingerprint, then export. The fingerprint is one line of
JSON. It holds a row count and a content hash for each table the memory
tools write, plus a hash of the whole database. A drawer rewritten in place,
a KG change, a tunnel or a tag change moves a hash even when no count
changes. Writes keep landing in Dolt until the swap, so steps 9 and 20 take
the fingerprint again and send you back if anything changed.

This session keeps its Dolt connection after the swap until it exits. A
memory write from it after step 20 lands in Dolt, and the new palace never
sees it. One before step 20 sends you back to step 7.

4. `cd /home/fkberthold/repos/loom/memory-server`
5. Frank closes every other Claude Code session now. From this step on, this session writes nothing to memory. Capture the cutover from the fresh session after the swap.
6. `mkdir -p /home/fkberthold/memory-archive/2026-11-26`
7. `.venv/bin/python -m migrate_upstream.export --count-dolt > /home/fkberthold/memory-archive/2026-11-26/dolt-fingerprint.json`
8. `.venv/bin/python -m migrate_upstream.export --out /home/fkberthold/memory-archive/2026-11-26 --old-palace /home/fkberthold/.mempalace/palace --old-kg /home/fkberthold/.mempalace/knowledge_graph.sqlite3 --old-kg /home/fkberthold/.mempalace/palace/knowledge_graph.sqlite3 --old-tunnels /home/fkberthold/.mempalace/tunnels.json`
9. `.venv/bin/python -m migrate_upstream.export --count-dolt | diff /home/fkberthold/memory-archive/2026-11-26/dolt-fingerprint.json -`
10. `python3 -c "import json;d='/home/fkberthold/memory-archive/2026-11-26/';print(json.load(open(d+'MANIFEST.json'))['counts']['dolt_drawers'],json.load(open(d+'dolt-fingerprint.json'))['drawers']['rows'])"`

Step 9 must print nothing. `diff` prints nothing when the two fingerprints
match. Step 10 prints the manifest's `dolt_drawers` and the fingerprint's
drawer row count, and the two numbers must be equal. If either check fails,
writes landed during the export. Return to step 7.

Step 8 passes `--old-kg` once per KG file, and there are two. The old-palace
flags are all three or none. Export writes a manifest the loader and
verifier read.

Build and verify the palace. Both run under the uv tool Python with the
nix-ld path, from `memory-server/`. Do not pass `--isolated-home`, that
flag is for rehearsals only. Steps 12 and 15 list the old palace before and
after, to show the build and verify left it alone.

11. `cd /home/fkberthold/repos/loom/memory-server`
12. `ls -l --time-style=full-iso /home/fkberthold/.mempalace/palace/ /home/fkberthold/.mempalace/knowledge_graph.sqlite3* > /home/fkberthold/memory-archive/2026-11-26/old-palace-before.txt`
13. `LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib ~/.local/share/uv/tools/mempalace/bin/python -m migrate_upstream.load --exports /home/fkberthold/memory-archive/2026-11-26 --palace /home/fkberthold/.mempalace/loom/palace`

If step 13 fails partway, run `rm -r /home/fkberthold/.mempalace/loom` and
rerun step 13. The builder refuses a palace dir that already holds files.
If it stops with `no room-map entry for X/Y`, add an entry like
`"X/Y": {"to": "<wing>/<room>"}` under `pairs` in
`memory-server/migrate_upstream/rooms-map.json` and rerun step 13. That
error fires before the first write, so nothing needs removing.

14. `LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib ~/.local/share/uv/tools/mempalace/bin/python -m migrate_upstream.verify --palace /home/fkberthold/.mempalace/loom/palace`
15. `ls -l --time-style=full-iso /home/fkberthold/.mempalace/palace/ /home/fkberthold/.mempalace/knowledge_graph.sqlite3* | diff /home/fkberthold/memory-archive/2026-11-26/old-palace-before.txt -`

Stop here if verify fails. Do not start the hub on a palace that failed.

The two listings must match. Step 15 must print nothing, since `diff` prints
nothing when they do. Any line means something wrote to the old palace.
Stop and find out what before going on.

The builder pins its backend and model with `MEMPALACE_BACKEND`,
`MEMPALACE_BACKEND_EXPLICIT` and `MEMPALACE_EMBEDDING_MODEL`
(`migrate_upstream/load.py`, `_pin`). Only the build and verify processes
set those variables. `MEMPALACE_BACKEND_EXPLICIT` is internal to upstream,
so recheck it whenever mempalace is upgraded. The hub itself reads backend
and model from `~/.mempalace/config.json` and never from env.

Merge the config into the existing file. The merge keeps every other key
and overwrites only `palace_path`, `backend` and `embedding_model`. Then
link the unit and start the hub.

16. `python3 -c "import json,os;p=os.path.expanduser('~/.mempalace/config.json');c=json.load(open(p));c.update(json.load(open('/home/fkberthold/repos/loom/memory-server/deploy/mempalace-config.json')));json.dump(c,open(p,'w'),indent=2)"`
17. `systemctl --user link /home/fkberthold/repos/loom/memory-server/deploy/mempalace-hub.service`
18. `systemctl --user enable --now mempalace-hub.service`

Check that `systemctl --user is-active mempalace-hub.service` prints
`active` and that a `serverinfo.json` appears under `~/.mempalace/server/`.

Take the fingerprint again before the swap. Writes may have landed since
step 7.

19. `cd /home/fkberthold/repos/loom/memory-server`
20. `.venv/bin/python -m migrate_upstream.export --count-dolt | diff /home/fkberthold/memory-archive/2026-11-26/dolt-fingerprint.json -`

If step 20 prints anything, the fingerprint changed since step 7. Run these
two commands and return to step 7. Do not swap the entry.

21. `systemctl --user disable --now mempalace-hub.service`
22. `rm -r /home/fkberthold/.mempalace/loom`

If step 20 prints nothing, swap the MCP entry. Keep the name `mempalace` so
tool names do not change. A running Claude Code session can write its
cached copy of `~/.claude.json` back over a hand edit, so steps 23 and 24
go through Claude Code's own writer. Step 24 passes the entry from
`deploy/claude-mcp-entry.json` as an argument. Inside a Claude Code session
`add-json` refuses to read JSON from stdin. Step 25 deletes the duplicate from
`~/.claude/settings.json` and leaves every other key alone.

23. `claude mcp remove -s user mempalace`
24. `claude mcp add-json -s user mempalace "$(cat /home/fkberthold/repos/loom/memory-server/deploy/claude-mcp-entry.json)"`
25. `python3 -c "import json,os;p=os.path.expanduser('~/.claude/settings.json');c=json.load(open(p));c.get('mcpServers',{}).pop('mempalace',None);json.dump(c,open(p,'w'),indent=2)"`
26. `python3 -c "import json;print(json.load(open('/home/fkberthold/.claude.json'))['mcpServers']['mempalace'])"`

Step 26 must print the new entry.

Check from a fresh Claude Code session. Open a new session, then confirm:

27. The `mempalace_search` schema lists `candidate_strategy`, which only upstream has.
28. A search for "loom decisions" returns hits.
29. The `mempalace_diary_write` schema takes `entry`.
30. `ps -o pid,rss,args -C mempalace-mcp`

Every proxy line in step 30 must show an RSS under 60000. The RSS column
is in KB.

If any of steps 27 to 30 fails, go to section 4 and roll back.

Uninstall the old plugin, since the hub is wired by hand.

31. `claude plugin uninstall mempalace@mempalace`
32. `claude plugin list`

Step 32 must not show `mempalace@mempalace`.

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
the hub process, `host` must be `127.0.0.1`, `port` must be `8765`, and
`palace_path` must be the live palace.
Each proxy must stay under 60MB RSS (the RSS column is in KB, so under
60000). A proxy near 230MB or more is in local mode. Restart that session
and check that the hub is up.

If the hub log looks wrong:

6. `journalctl --user -u mempalace-hub.service -n 100 --no-pager`

## 4. Bottom line: roll back to Dolt

Close every session, restore the three backups, then stop the hub. The
Dolt service keeps running through cutover, so nothing else needs starting.
A running Claude Code session can write its cached copy of `~/.claude.json`
back over the restored file. Run steps 2 to 6 from a plain terminal.

1. Close every Claude Code session.
2. `cp -p ~/.claude.json.pre-hub-2026-11-26 ~/.claude.json`
3. `cp -p ~/.claude/settings.json.pre-hub-2026-11-26 ~/.claude/settings.json`
4. `cp -p ~/.mempalace/config.json.pre-hub-2026-11-26 ~/.mempalace/config.json`
5. `systemctl --user disable --now mempalace-hub.service`
6. `systemctl --user is-active loom-memory-server.service`

Start Claude Code sessions again after step 5. Drawers written to the hub
after cutover are not in Dolt. Export them from the hub before rolling back
if they matter.

Do not delete `~/.mempalace` itself, the old palace data inside it, or
`~/.loom-memory-server` until Frank says so. Do not retire
`loom-memory-server.service` until the hub has run real sessions for a while.

## 5. Bottom line: daily palace backup

A systemd user timer snapshots the live palace once a day and keeps 7
copies. Frank installs it. A worker never does.

The script `memory-server/deploy/mempalace-backup.sh` uses python3's
stdlib `sqlite3` backup call on each `*.sqlite3` and `*.sqlite` file in
`~/.mempalace/loom/palace`. It opens each source read-only with a 10
second timeout. The sqlite3 CLI isn't needed. It writes to
`~/memory-archive/palace-<date>.tmp`, then renames that to
`palace-<date>` on success. It then removes the oldest
`palace-YYYY-MM-DD` dirs past 7. Set `KEEP` to change the count. It must
be an integer of 1 or more, or the script exits 2 before doing anything.
Other dirs in `~/memory-archive` stay alone, including the 2026-11-26
archive. A failed run removes its `.tmp` dir, exits nonzero and skips
rotation. A same-day rerun that fails leaves the good snapshot in place.

The script doesn't copy non-sqlite files in the palace, such as
`replica.json`, `-wal` and `-shm` files and other sidecars. Copying them
beside a live database would give an inconsistent set.

Install:

1. `systemctl --user link /home/fkberthold/repos/loom/memory-server/deploy/mempalace-backup.service`
2. `systemctl --user link /home/fkberthold/repos/loom/memory-server/deploy/mempalace-backup.timer`
3. `systemctl --user enable --now mempalace-backup.timer`
4. `systemctl --user start mempalace-backup.service`
5. `ls ~/memory-archive/palace-*`

Check the next run with `systemctl --user list-timers mempalace-backup.timer`.
The test is `bash lib/tests/mempalace-backup.test.sh`.
