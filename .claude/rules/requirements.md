<!-- Loom generates this file from `.claude/requirements.yaml`. Edits get lost, change the record instead. -->

# Requirements

Plan tasks cite requirements as `ID@rev` and carry the text inline.

Retired and rejected items are in `.claude/requirements.yaml`, to read when asked why something changed.

## Glossary

- **SESSION**: A Claude Code session.
- **LIVE PALACE**: The MemPalace palace the hub serves after the move.
- **LIZA CONTENT**: Anything from the Liza project: its wings, its drawers and the knowledge-graph facts about it.
- **ARCHIVE**: The compressed exports and tarball that keep everything outside the live palace recoverable.
- **MEMORY STORE**: Any store that holds or held loom's memory: the live palace, the old palace, the Dolt store and the archive.
- **LOOM WORKFLOW**: Loom's skills, hooks, checks and processes, in any project that uses Loom.

## Active requirements

- loom-REQ-41@1 (ears, agreed): The SESSION shall pull up relevant memory at least as well as sessions did before the move to Dolt.
- loom-REQ-42@1 (ears, agreed): The LIVE PALACE shall be one shared store, free of the corruption, hangs and bloat that drove Frank off the original MemPalace.
- loom-REQ-43@1 (ears, agreed): The LIVE PALACE shall not hold LIZA CONTENT.
- loom-REQ-44@1 (ears, agreed): The ARCHIVE shall keep recoverable everything left out of the LIVE PALACE.
- loom-REQ-45@1 (ears, agreed): The SESSION shall not delete a MEMORY STORE or its data without Frank's say-so.
- loom-REQ-46@1 (ears, owner): The LOOM WORKFLOW shall naturally read from and write to the LIVE PALACE at every appropriate step.
- loom-REQ-60@1 (ears, owner): When a brainstorm's design doc is approved, the LOOM WORKFLOW shall bring its Requirements delta to the owner for the yes/no before any plan is written.
