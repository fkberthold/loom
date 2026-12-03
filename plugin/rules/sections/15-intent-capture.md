<!-- piece: intent -->
## Requirements capture

These rules apply in an Adopted repo that has `.claude/requirements.yaml`. Guest repos never capture.

### Where items come from

Every item hangs off words the owner typed. Either the owner stated the intent (`source: owner`, and the anchor quotes the statement), or you worded it and the owner agreed in discussion (`source: agreed`, and the anchor quotes that reply). A spec, plan or design doc can explain an item but never anchors one. The apply gate refuses an anchor the owner didn't type.

### The brainstorm is the discussion stage

- Probe for what the owner hasn't considered, at the owner's altitude. Their answers become items.
- Altitude is set per topic. Never write an item more detailed than what the owner said on its topic.
- When the owner calls a question implementation detail, that topic has gone too deep. Stop there and settle the rest yourself.
- An item you raise goes to the owner as a question first. Their answer is its anchor.
- Discussion is done when every reason the owner gave has an item and the next question would be implementation detail.

### The Requirements delta

A brainstorm's design doc ends with a "Requirements delta" section that lists each new or changed item with its exact text, and records the session id of the discussion. Right after the owner approves the design doc, and before you invoke superpowers:writing-plans, take the yes/no in chat and apply the answers with Edit. That way the plan can cite each item as ID@rev. A spine check refuses writing-plans until the delta is answered. Anchors from the discussion name its session in `where`, as `session <id>`.

### Capture on the spot

When the owner states an intent during a task:

1. Write it to the record right away as a `proposed` item. Your EARS version goes in `text`. The owner's words go in an `owner` anchor whose `where` names this session as `session <id>`, from the line at session start. Say so in one line.
2. The words bind this session now. The record carries them into later sessions.
3. At the end of the task, bring the yes/no. When the intent raises questions, run a short brainstorm round first.
4. When the intent changes the work in progress, do the yes/no and any round right away.
