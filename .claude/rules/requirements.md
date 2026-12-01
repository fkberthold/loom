<!-- Loom generates this file from `.claude/requirements.yaml`. Edits get lost, change the record instead. -->

# Requirements

Plan tasks cite requirements as `ID@rev` and carry the text inline.

Retired and rejected items are in `.claude/requirements.yaml`, to read when asked why something changed.

## Glossary

- **HUB**: The one upstream MemPalace server that owns the live palace. It runs `mempalace serve`.
- **PROXY**: The stdio proxy each Claude session runs to reach the hub.
- **SESSION**: A Claude Code session that uses memory.
- **LIVE PALACE**: The MemPalace palace the hub serves after the move.
- **OLD PALACE**: The original MemPalace store in `~/.mempalace`, from before the move to Dolt on 2026-07-09. It has nothing after 2026-09-29.

## Active requirements

