<!-- Loom generates this file from `.claude/requirements.yaml`. Edits get lost, change the record instead. -->

# Requirements

Plan tasks cite requirements as `ID@rev` and carry the text inline.

Retired and rejected items are in `.claude/requirements.yaml`, to read when asked why something changed.

## Glossary

- **SESSION**: A Claude Code session.
- **LIVE PALACE**: The MemPalace palace the hub serves after the move.
- **LIZA CONTENT**: The Liza app's own personal memories, such as its fact wings and the knowledge-graph facts about the people in them. Work on the Liza project isn't LIZA CONTENT.
- **ARCHIVE**: The compressed exports and tarball that keep everything outside the live palace recoverable.
- **MEMORY STORE**: Any store that holds or held loom's memory: the live palace, the old palace, the Dolt store and the archive.
- **LOOM WORKFLOW**: Loom's skills, hooks, checks and processes, in any project that uses Loom.
- **TASK**: A unit of Loom work with a start and an end: a bead from claim to close, or a brainstorm.

## Active requirements

- loom-REQ-41@1 (ears, agreed): The SESSION shall pull up relevant memory at least as well as sessions did before the move to Dolt.
- loom-REQ-42@1 (ears, agreed): The LIVE PALACE shall be one shared store, free of the corruption, hangs and bloat that drove Frank off the original MemPalace.
- loom-REQ-43@1 (ears, agreed): The LIVE PALACE shall not hold LIZA CONTENT.
- loom-REQ-44@1 (ears, agreed): The ARCHIVE shall keep recoverable everything left out of the LIVE PALACE.
- loom-REQ-45@1 (ears, agreed): The SESSION shall not delete a MEMORY STORE or its data without Frank's say-so.
- loom-REQ-46@1 (ears, owner): The LOOM WORKFLOW shall naturally read from and write to the LIVE PALACE at every appropriate step.
- loom-REQ-60@1 (ears, owner): When a brainstorm's design doc is approved, the LOOM WORKFLOW shall bring its Requirements delta to the owner for the yes/no before any plan is written.
- loom-REQ-47@1 (ears, owner): When a TASK starts, the LOOM WORKFLOW shall pull the memory relevant to that TASK from the LIVE PALACE into the SESSION.
- loom-REQ-48@1 (ears, owner): When a TASK ends, the LOOM WORKFLOW shall save the TASK's important details to the LIVE PALACE so they carry across sessions and tasks.
- loom-REQ-49@1 (ears, agreed): When the LOOM WORKFLOW saves a TASK's important details, the LOOM WORKFLOW shall save decisions with their reasons, failures with their fixes, standing preferences and where things live.
- loom-REQ-50@1 (ears, agreed): The LOOM WORKFLOW shall not save raw conversation to the LIVE PALACE.
- loom-REQ-51@1 (ears, owner): When Frank mentions something the SESSION does not hold, the SESSION shall pull up the memory from the LIVE PALACE on the fly.
- loom-REQ-52@1 (ears, owner): The LOOM WORKFLOW shall give Frank a slash command that pulls memory on a topic into the SESSION.
- loom-REQ-53@1 (ears, agreed): When the LOOM WORKFLOW saves memory at the end of a TASK, the SESSION shall tell Frank in one line what it saved.
- loom-REQ-54@1 (ears, agreed): When a newer decision or fact replaces a remembered one, the LOOM WORKFLOW shall mark the older one as replaced in the LIVE PALACE.
- loom-REQ-55@1 (ears, agreed): When the SESSION acts on a remembered detail, the SESSION shall first check it against the code or the record.
- loom-REQ-56@1 (ears, owner): If the LIVE PALACE is down, then the LOOM WORKFLOW shall treat it as a blocker until it is fixed.
- loom-REQ-57@1 (ears, owner): If the LIVE PALACE is down, then the LOOM WORKFLOW shall run its stock recovery routines and give Frank instructions to fix it when they fail.
- loom-REQ-58@1 (ears, owner): The LOOM WORKFLOW shall bring its memory behavior to every repo that runs the current Loom.
- loom-REQ-59@1 (ears, agreed): If the machine has no LIVE PALACE configured, then the LOOM WORKFLOW shall report memory as not set up and let tasks proceed.
- loom-REQ-61@1 (ears, owner): If a tool that Loom's test suite needs is missing, then the LOOM WORKFLOW shall install it or refuse to proceed until it is installed.
- loom-REQ-62@1 (ears, owner): When a SESSION starts or compacts, the LOOM WORKFLOW shall deliver the tracker's whole primer to the SESSION, whatever its size.
- loom-REQ-64@1 (ears, owner): When a LOOM WORKFLOW check blocks an action, the LOOM WORKFLOW shall tell the agent how to do what it was trying to do or where to read the rules, and how to file a bead if it believes the block is wrong.
- loom-REQ-65@1 (ears, agreed): The LOOM WORKFLOW shall generate every statement of a rule from that rule's single record.
- loom-REQ-66@1 (ears, owner): When an action reaches a hook boundary that a rule forbids, the LOOM WORKFLOW shall block the action.
- loom-REQ-67@1 (ears, owner): When a SESSION reaches a hook boundary with a required action still undone, the LOOM WORKFLOW shall hold the boundary until the action is done.
- loom-REQ-68@1 (ears, agreed): When a rule moves into the rules system, the LOOM WORKFLOW shall log what the rule would decide without blocking, until its decisions match the check it replaces.
- loom-REQ-69@1 (ears, owner): While work is set aside, the LOOM WORKFLOW shall keep that work's recorded history, however long it is set aside.
- loom-REQ-70@1 (ears, owner): If a rule neither enforces an action nor generates needed text, then the LOOM WORKFLOW shall keep an open bead against the rule until the rule is removed or made to act.
