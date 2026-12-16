# The intent record

Each Loom project keeps a record of its owner's intent in `.claude/requirements.yaml`. Every item hangs off words the owner typed. A spine check called the apply gate refuses any edit that makes or changes a binding item. It lets one through only when the session transcript shows the owner's reply to that change. It also refuses a new item whose anchor doesn't quote the owner. This page covers the record's fields and lifecycle, then the gate's rules and limits.

The designs behind it are `docs/superpowers/specs/2026-11-27-intent-layer-design.md` and `docs/superpowers/specs/2026-12-02-intent-capture-design.md`. The second one added capture and the anchor rules.

## Files

| Path | What it is |
|---|---|
| `.claude/requirements.yaml` | The record. It holds every item and term in every status, with anchors and history. Claude Code never loads it by itself. |
| `.claude/rules/requirements.md` | Generated from the record. It holds only active terms and active `owner` or `agreed` items. Never edit it by hand. |
| `plugin/intent/` | The loader, the EARS parser, the checker, the generator and the gate's logic. |
| `plugin/checks/10-intent-apply-gate.py` | The apply gate, a spine check. See [The Loom plugin](loom-plugin.md) for how checks run. |

YAML is read only through `yq -o=json` (mikefarah v4). Any repo with a record needs it.

## Fields

### The record

| Field | Meaning |
|---|---|
| `project` | The project name. Item IDs start with it. |
| `budget` | The active item count that triggers a warning. Loom's is 40. Going over doesn't block a commit. |
| `glossary` | A list of terms. |
| `requirements` | A list of items. |

### An item

| Field | Meaning |
|---|---|
| `id` | `<project>-REQ-<n>`. An ID is never reused. |
| `type` | `ears`, `bdd` or `ui`. Only `ears` has a checker so far, so the other two fail the checker. |
| `status` | `proposed`, `active` or `retired`. |
| `source` | `owner` or `agreed`. Set when the item binds. |
| `rev` | An integer from 1. It goes up by one on every binding change. Citations pin it, as in `loom-REQ-1@2`. |
| `text` | The exact text the owner ratified. Glossary terms appear in caps. |
| `anchor` | `quote`, `date` and `where`. For `owner`, the owner's statement. For `agreed`, the owner's reply agreeing to Claude's wording in discussion. Both must be words the owner typed. `where` names the session as `session <id>`. |
| `clarifies` | A `bdd` or `ui` item's parents, each as `ID@rev`. |
| `verify` | The test that checks the item, or `none`. Every item has one. |
| `why` | Optional. A pointer to the reasoning, like a MemPalace drawer. |
| `retired` | On a retired item: `date`, `reason` (`superseded`, `removed` or `rejected`), `why`, and `by` for a supersede. |
| `history` | A list of history entries, oldest first. |

The binding fields are `text`, `type`, `clarifies`, `source` and `anchor`. `verify` and `why` aren't binding, so changing them needs no reply and no new rev.

### A term

| Field | Meaning |
|---|---|
| `term` | The name, in caps. |
| `status` | `proposed`, `active` or `retired`. |
| `definition` | What the term means. It's the term's one binding field. |
| `history` | A list of history entries. Term entries carry no `rev`. |

### A history entry

| Field | Meaning |
|---|---|
| `date` | The date of the change. |
| `change` | `propose`, `activate`, `update`, `retire`, `reinstate` or `revisit`. |
| `reason` | Why it changed. On a retire entry, the retire reason. |
| `rev` | On an item, its rev after the change. |
| `reply` | `text` and `date`. The owner's reply, word for word, and the local date they typed it. Required on `activate`, `update`, `retire` and `reinstate`. |
| `request`, `outcome` | On a `revisit` entry. The outcome is `kept-retired` or `reinstated`. |

An `agreed` item. The owner agreed to Claude's wording in a brainstorm session on 2026-11-26, and gave the yes/no two days later in the session that applied it:

```yaml
- id: demo-REQ-1
  type: ears
  status: active
  source: agreed
  rev: 1
  text: "When a SKILL searches memory, the SKILL shall request twice the drawers it needs."
  anchor: {quote: "Yes, twice the drawers they want sounds right.", date: 2026-11-26, where: "chat, session 3f2a9c4e-7b1d-4e8a-9c6f-2d5b8e1a7c30"}
  verify: lib/tests/search-limit.test.sh
  history:
    - {rev: 1, date: 2026-11-26, change: propose, reason: "brainstorm"}
    - {rev: 1, date: 2026-11-28, change: activate, reason: "requirements delta", reply: {text: "Accept.", date: 2026-11-28}}
```

## Where items come from

Every item hangs off words the owner typed. There are two sources.

- `owner`: the owner stated the intent. The anchor quotes the statement.
- `agreed`: Claude worded it and the owner agreed in discussion. The anchor quotes the owner's reply.

A spec, plan or design doc can explain an item but never anchors one.

The apply gate checks every new item, and every item whose `anchor` or `source` changed. The anchor's `quote` must appear in something the owner typed on the anchor's `date`. Text inside a paste doesn't count, so a quote lifted from a pasted document fails. Typed words on either side of a paste don't join up either. Old items are never checked again.

The anchor's `where` can name the session the quote came from, as `session <id>`. Without one, the gate reads the current session's transcript. A session from an earlier day or an earlier task needs that name, since the current transcript won't hold the words.

On an activation, a reinstatement or an update that moves the anchor, the anchor's owner message must come before the change was last shown. The owner's yes/no reply can't be its own anchor. This order check skips an anchor from another session, with one exception. An anchor equal to the change's `reply.text` is always refused, whatever session it names. The comparison folds case and whitespace and trims punctuation at either end, so `Accept all` matches a reply of `Accept all.`. An anchor whose quote changes only in whitespace or case hasn't moved, so it isn't checked again.

## Capture

The rules for capturing intent live in the rule piece `plugin/rules/sections/15-intent-capture.md`, which `loom adopt` writes into `.claude/rules/loom-process.md`. It covers the brainstorm as the discussion stage, the Requirements delta and capture on the spot. A SessionStart check, `intent-candidates`, tells Claude the session id and lists proposed items and terms still waiting for a yes/no. See [The Loom plugin](loom-plugin.md#intent-candidates).

## Lifecycle

Every move adds one history entry at the end of the item's history. The gate checks the owner's reply on the moves marked yes.

| Move | Status | Rev | New history entry | Gate checks the reply |
|---|---|---|---|---|
| Propose | new item, `proposed` | 1 | `propose` | no |
| Activate | `proposed` to `active` | unchanged | `activate` | yes |
| Update | stays `active`, a binding field changes | up by one | `update` | yes |
| Retire | `active` to `retired` | unchanged | `retire` | yes |
| Reject | `proposed` to `retired`, reason `rejected` | unchanged | `retire` | no |
| Reinstate | `retired` to `active` | up by one | `reinstate` | yes |
| Revisit, kept retired | stays `retired` | unchanged | `revisit` | no |

A supersede retires the old item with reason `superseded` and a `by` list, and the new item gets a fresh ID. A removal retires the item with reason `removed`. Nothing ever leaves the file. Terms move the same way, without a rev.

A rejected proposal never bound, so the gate doesn't check its reply. The checker still wants the reply on its `retire` entry.

## The apply gate

The gate runs on every Edit, Write and MultiEdit of the record, and on every Bash command that names it. Its header matches `path *.claude/requirements.yaml`, so it sees the record at the repo root and inside any worktree under it. It's fail closed, so a crash denies.

### What it refuses

It runs these steps in order, and the first failure denies.

1. **A worker's change.** A worker's read-only Bash still passes.
2. **Bash that could write the record.** See [Bash commands](#bash-commands).
3. **An edit it can't rebuild.** That's an Edit or MultiEdit whose `old_string` is missing, or matches more than once without `replace_all`. An Edit of a file that doesn't exist yet counts too. Use Write to create the record.
4. **An edit that leaves the record unparseable.** A top level that isn't a mapping counts as unparseable. An empty file counts as an empty record.
5. **A broken key.** That's an item or term removed from the file, a key that appears twice, or an entry with no `id` or `term`.
6. **An active item or term that leaves active by any route but retiring.**
7. **A binding update or a reinstatement whose rev doesn't go up by exactly one.**
8. **A missing or mismatched history entry.** The entry is the item's last history entry. It must be new, its `change` must match the move, and on an item its `rev` must equal the item's new rev.
9. **A reply the transcript doesn't back.** See [How it checks a reply](#how-it-checks-a-reply).
10. **An anchor the owner didn't type.** A new item, or one whose `anchor` or `source` changed, needs an anchor quoting the owner. See [Where items come from](#where-items-come-from).
11. **A change whose anchor is its own reply.** That covers an activation, a reinstatement and an update that moves the anchor. The anchor's owner message must come before the change was last shown, and it can't equal the reply. See [Where items come from](#where-items-come-from).

### How it finds binding changes

The gate builds the file as the call would leave it and parses it. It parses the file as it is now too. When the current file doesn't parse, it uses the version at `HEAD` in the edited file's repo instead. When there's no file, or no committed version, it starts from an empty record. So a write of proposed items passes the reply check. Each new item still needs an anchor the owner typed.

It then compares each item and term by key. These are the binding changes:

| Change | What the transcript must show |
|---|---|
| An item or term becomes active | Its new `text`, or a term's new `definition` |
| An active item's `text` changes | Its new `text` |
| An active item's `type`, `clarifies`, `source` or `anchor` changes, and its text doesn't | Its full ID at the new rev, as `loom-REQ-2@3` |
| An active term's `definition` changes | Its new `definition` |
| An active item retires | Its full ID at its rev, as `loom-REQ-2@3` |
| A retired item is reinstated | Its `text`, whether or not it changed |
| A retired term is reinstated | Its `definition` |
| An active term retires | The term's name |

Any move that changes the text, or a term's definition, shows the new text instead. A retired item's text can change with no check, so a reinstatement always shows the text.

### How it checks a reply

For each binding change, the gate reads the main session's transcript.

1. It needs a transcript format it can read. Owner entries must carry `origin` and `promptSource`.
2. It finds the newest assistant message whose text shows the change. Sidechain entries don't count.
3. It needs a later message the owner typed that contains the entry's `reply.text`, on `reply.date` in the machine's local time.

Matching folds case and whitespace and respects word boundaries. Only text the owner typed or queued counts. Tool results, hook output, system reminders and compact summaries never do. One owner message can answer several items, as when the owner answers a batch with "Accept all."

The newest showing counts, so a reply from before the text last changed doesn't. Don't repeat the exact text or the `ID@rev` between the owner's reply and the edit. A repeat moves the newest showing past the reply, and the gate denies.

### Bash commands

A Bash command can read the record or stage it. Anything else that names it is refused, with a line saying to use Edit or Write. The gate reads the command with shell quoting rules (`plugin/spine/shellwords.py`, built on Python's `shlex`). It splits it into simple commands at `;`, `&`, `|`, parentheses, backticks and newlines outside quotes. Any word that holds `requirements.yaml` names the record, so code like `open(".claude/requirements.yaml","w")` in a `python3 -c` string counts. Case doesn't matter, so `.claude/REQUIREMENTS.yaml` counts too.

A glob or brace that could expand to the record names it too. `.claude/req*.yaml`, `.claude/{requirements,x}.yaml` and `.claude/*` all count. The gate judges a relative glob from the call's folder and from every folder a `cd` earlier in the call leads to. So `cd .claude && cat <<EOF > r*.yaml` counts. A `cd` it can't resolve, like `cd $D`, makes any glob whose last part could match count. Special parameters like `$?`, `$#`, `$$`, `$*`, `$@` and `$1`, and their `${...}` forms, are never a path, so the gate takes them out first. That's why `echo rc=$?` passes. A bare `$` that isn't a variable, like the end of the regex `^.*$`, doesn't count either.

The gate runs on any Bash command that holds `requirements` or `.claude` in any case, or a `*`, `?`, `[`, `{`, `$` or backtick, or a quote or backslash inside a word. Other commands never start it.

When the command names the record, it's refused if it also sets `GIT_EXTERNAL_DIFF`, `GIT_PAGER`, `PAGER`, a `LESS` or `GIT_CONFIG` variable or `PATH`, or runs `git config`. A `GIT_PAGER=cat` prefix on `git` still passes.

Simple commands that can feed each other form a chain. A chain ends at `;`, `&`, `&&`, `||` or a newline. These keep a chain together:

- A pipeline is one chain, and a newline after its `|` or `|&` doesn't end it. A backslash at the end of a line joins the next line.
- A `$(...)`, backtick or `<(...)` belongs to the chain of the command that uses it. Everything inside it joins that chain.
- A subshell `( ... )`, a `{ ...; }` group, or an `if`, `while` or `until` block splits into its own chains when it stands alone. Once it's piped, everything in it joins the pipeline.
- A `for`, `select` or `case` block is always one chain, and its opener counts as a command. A loop variable or a case pattern could hide a writer, so any such block that names the record is refused.

Redirects to `/dev/null`, and descriptor copies like `2>&1`, `>&2`, `<&0` or `<&-`, drop out. A command made only of `NAME=value` words is an assignment, and it passes. `printf -v` counts as one too, and so does a `${x:=...}` or `${x=...}` in any word. Once a chain names the record, a `$_` or `${_}` in a later chain names it too, since it holds the last word of the command before. The variable can carry the record's path to a later command. So when a chain that names the record sets one, every command in the whole call must pass, and any word that expands a variable counts as naming the record. A `$((...))` that closes with `))` is arithmetic. One whose first `)` stands alone, like `$((ls .claude/requirements.yaml) | xargs rm)`, is a command substitution to bash, so the gate refuses it, as it does any command nested more than 50 deep. When any command in a chain names the record, every command in that chain must pass both of these:

- It has no `>` except a descriptor copy like `2>&1` or `>&2`, `2>/dev/null` or `>/dev/null`.
- It starts with an allowed command, named bare.

That's what stops a reader from handing the record to a writer. `cat .claude/requirements.yaml | sh`, `echo .claude/requirements.yaml | xargs rm` and `rm $(ls .claude/requirements.yaml)` are all refused. `cat .claude/requirements.yaml | head -5`, `(cd /tmp && cat .claude/requirements.yaml)` and `n="$(grep -c active .claude/requirements.yaml)"` pass. `n=.claude/requirements.yaml; rm $n` is refused.

The allowed commands:

| Command | Condition |
|---|---|
| `cat`, `grep`, `head`, `tail`, `wc`, `ls`, `test`, `stat`, `diff`, `cmp`, `cut`, `tr`, `nl`, `jq` | none |
| `sort` | No `-o`, `--output` or `--compress-program`. They write a file or run a program. |
| `uniq` | One file at most, since a second one is its output. |
| `sed` | The script prints a line or a range, like `1,5p` or `$p`, and the only flags are `-n`, `-E`, `-r`, `--quiet` or `--silent`. sed's `w` and `e` write and run. |
| `echo`, `printf`, `bd` | A word that names the record must also hold whitespace, as prose in a quoted argument does. A bare path word is refused, since it could be a file argument. |
| `bd` | Also, no file flag may take the record as its value. That's `-o`, `--output`, `--db`, `--file`, `--path`, `--mem-profile`, `--agents-file`, and any other flag ending in `-file`, `-path` or `profile`. bd writes the file some of these name. |
| `python3` | The script, after an optional `-I`, is `plugin/intent/check.py` or `plugin/intent/generate.py`, matched by path, and no `--out` names the record. Both only read it. |
| `yq` | No `-i` or `--inplace`, no `-s` or `--split-exp`, no `--security-enable-system-operator`. |
| `git` | After any `--no-pager`, `-P` or `-C <dir>`, the next word is `add`, `diff`, `show`, `status`, `log`, `blame` or `commit`, with no `--output` or an abbreviation of it like `--outp`. A `GIT_PAGER=cat` or `PAGER=cat` prefix may come first. |

So `git checkout`, `git restore`, `git stash`, `sed -i`, `cp`, `rm` and `python3 -c` code on the record are all refused. So are `awk`, which can run a program, and `less`, which runs whatever `LESSOPEN` or a lesskey file set in an earlier call names. `cat` does the same job. A path like `./cat` or a prefix like `FOO=1 cat` is refused too. A note that only mentions the path, like `bd update <id> --notes "landed in .claude/requirements.yaml"`, passes.

Quoted text is one word, so `yq '.requirements | length'` and `grep -nE 'REQ-(1|2)'` pass. A quoted operator is a word too, so `grep ';'` passes. Three more rules keep the scan closed:

- A `$(...)` or backtick inside double quotes still runs, so what's inside it gets the same check. The prose around it is part of the word, so `git commit -m "Record has $(grep -c id .claude/requirements.yaml) items"` passes. In a pipeline that names the record, it reads the pipe, so every command inside it must pass. `ls .claude/requirements.yaml | echo "$(xargs rm)"` is refused.
- A command with an unbalanced quote is refused.
- Heredoc bodies get a stricter scan that reads every quote as a literal. It links commands within a body line the same way, and a line ending in `|`, `|&`, `&&`, `||` or a backslash joins the next.

The heredoc rule lets an apostrophe sit in a commit message body. It also means a body line that names the record counts as a command. A body that names the record feeds it to the command that opened the heredoc. So every command in the call must pass, along with each substitution in the body. `xargs rm` reading a body of `$(ls .claude/requirements.yaml)` is refused. A `<<` inside quotes or a comment doesn't start a heredoc.

### Deny lines

Each deny line names the next step. The dispatcher wraps it with the exception steps below, or with the report-to-main-session steps for a worker.

| Deny line starts with | What to do |
|---|---|
| `Workers can't change the requirements record.` | Report the change to the main session. |
| `Change .claude/requirements.yaml with Edit or Write` | Use Edit or Write. Read the record with Read. |
| `The apply gate couldn't rebuild this edit.` | Read the file again and retry with an exact `old_string`. |
| `This edit leaves .claude/requirements.yaml unparseable` | Fix the YAML the edit would write. |
| `<key> is gone from .claude/requirements.yaml.` | Retire the item or term instead. |
| `<key> appears twice` | Keep one entry per key. |
| `<key> can't leave active except by retiring.` | Retire it with a `retire` entry. |
| `<key> changed a binding field` or `<key> is reinstated`, then `so its rev must go up by one` | Bump `rev` by one and give the new entry that rev. |
| `<key> needs a new '<change>' history entry` | Add that entry at the end of the history. |
| `<key> rev <n> was never shown` | Show the owner the change, then record their reply word for word. |
| `<key> rev <n> has no owner reply` | Same. Check that `reply.date` is the local date they typed it. |
| `<ID> has no anchor quoting the owner.` | Quote the owner's words in `anchor.quote`, with `anchor.date`, or ask the owner to state the intent. |
| `<ID>'s anchor quote "<quote>" isn't in anything the owner typed on <date> in session <session>.` | Quote the owner's words exactly, or ask the owner to state the intent. |
| `<ID>'s anchor names session <session>, and Loom can't find its transcript in this project.` | Name a session from this project, or quote the owner from this one. |
| `<ID>'s anchor comes from a message typed after its text was last shown` | Anchor it to what the owner said before. |
| `<ID>'s anchor matches the owner's reply to this change` | Same. An earlier reply in the same words, like a previous batch's "Accept all.", counts as the reply. |
| `<ID>'s anchor quote isn't in this session's transcript.` | Name the session it came from in `anchor.where`, as `session <id>`. |
| `Loom can't read this transcript's format` | Ask the owner. Loom's transcript reading needs updating. |

### Granting an exception

An owner who wants one change through anyway types `loom allow intent-apply-gate` in the session. The agent records it with `loom exception intent-apply-gate --last-deny` and retries once. One phrase buys one call, and the grant matches the exact path or command. The history entry still needs its `reply`, since the checker requires it at commit. See [Exceptions](loom-plugin.md#exceptions).

### Limits

**Meaning isn't checked.** A generic reply like "Accept." can be recorded on an item it didn't answer, as long as it came after that item was shown. Review and the diff carry meaning.

**Only this session counts.** A batch answered in a session that ended gets shown again.

**It stops accidents, not an adversary.** The gate keeps an agent from editing the record without the owner's reply by mistake. A deliberate bypass can get past it.

**Built paths are caught after the call, not before.** The Bash block reads only the text, so a glob, a variable, an array subscript or code that builds the path passes it. The approved baseline below is what catches those (loom-mqfw).

**A deliberate bypass can still get through.** Wiping both baseline witnesses and the hook log, then committing the change, gets past the baseline, since first sight takes a record that matches the last commit. A call that `cd`s into another repo isn't compared either.

### The approved baseline

Loom keeps the record's approved baseline: its sha256 and bytes as of the last approved change. `loom-state-guard` compares the record with it on every PreToolUse, and `loom-state-restore` and `loom-state-restore-failed` do on every PostToolUse and PostToolUseFailure. So a failed call, a cancelled one and a background writer are all caught by the next event (loom-mqfw). The logic lives in `plugin/guards/record_guard.py`.

**A mismatch writes nothing.** Loom saves a diff under `~/.loom/state/<repo-key>/record-pending/` and denies every tool but Read, Grep and Glob with one line: the record changed outside the Edit tool, don't change it any other way, show the owner the diff and ask them to type "accept record change" or "reject record change". The line names the diff file and this page. Bash is denied, so the line has no exception or `bd create` footer. It tells the agent to put any bead report in its note to the owner (loom-REQ-64).

**Only the owner's typed words settle it.** The prompt must be exactly the phrase, in any case, with an optional trailing period, so "do NOT accept record change yet" settles nothing. `05-record-owner-reply.py` reads the UserPromptSubmit payload, but it settles only when the payload has no `agent_id` and the latest row the owner typed in the session transcript is that phrase, typed after the change. The change's time is the record's mtime, but never earlier than the baseline's last save, so an old mtime from `touch -d`, `cp -p` or `mv` can't reuse an earlier answer. A turn Claude Code starts on its own, like a task notification, writes no typed row. When the hook runs before the transcript holds the prompt, the next PreToolUse settles it. Text in the record, a Bash echo or an agent's message never settles it, and no `loom` command does. One answer settles every pending change in the repo, worktrees included, and the block and the reply list each one. With nothing pending, the reply says so.

- "accept record change" takes the record as it is now as the approved one.
- "reject record change" puts back the approved copy from the baseline, never from git. The displaced bytes go to `.claude/requirements.yaml.loom-displaced`, which the repo's `info/exclude` keeps out of git.
- Anything else in the prompt changes nothing.

So after a pull, a merge, a rebase, a stash, a checkout or an editor save that changed the record, the owner says which way it goes.

**Approved changes need no reply.** An Edit, Write or MultiEdit the apply gate allowed leaves a note with the sha it expects, for that call only. Its own PostToolUse takes the record as the new baseline. Another agent's event that sees the record at that sha leaves it alone, so a hook landing first doesn't flag it. When the same agent moves on to another call first, the noted Edit never ran (a declined permission prompt, say), so the note is dropped and the same bytes written another way stay pending. A denied Edit leaves no note. A record that equals another checkout's current baseline passes, and so does one an approved change made before when a Bash call moved HEAD onto it (a merge, a pull or a rebase). So central merging a worker's approved Edit needs no reply, but `git checkout HEAD~1 -- .claude` or a stash that drops an approved edit goes pending. A denied Bash call the owner granted with `loom allow` keeps what it wrote, through its own PostToolUse only.

**Two witnesses.** The baseline sits in `~/.loom/state/<repo-key>/baseline/` and in the repo's git folder under `loom/baseline/`. They must agree. One missing leaves the other as reject's source. Two that disagree, or both missing once Loom has set a baseline here (the hook log or a pending state remembers), count as tampering, and reject has no source. Then the owner runs `! git checkout <ref> -- .claude/requirements.yaml` and types "accept record change".

**First sight.** With neither witness, nothing in the hook log and no pending state, the first event takes the record when it matches the last commit, or whatever record there is when no commit holds one. That event may be a PostToolUse, since the call that installs the gate ran its PreToolUse under the old plugin (loom-1r5q). A Bash call whose PreToolUse saw a baseline, and whose PostToolUse finds none, counts as tampering. A record that differs from the last commit is pending like any other change. While a change is pending, Read, Grep and Glob get the pending line as context before they run and nothing after.

**A commit message can trip it.** A heredoc message body that names the record path counts as a command naming the record. Leave the path out of the message.

**Its inputs can be forged.** The gate trusts the transcript, which an agent could write. The `loom-state-guard` check stops the plain writes. See [Shipped checks](loom-plugin.md#shipped-checks).

## The delta-first check

The `intent-delta-first` check runs before the `superpowers:writing-plans` skill. It finds the design doc and reads the IDs named under its `## Requirements delta` heading. Then it looks each one up in the record. An item counts as answered when its status is `active` or `retired`. A `proposed` item is still waiting.

The design doc is the one named in the skill's args, as a path under `docs/superpowers/specs/`. With no path, it's the newest spec in that folder that has a delta section. No spec, no section or no IDs means the check passes.

When IDs are waiting, the check refuses. It lists at most 10 IDs, then `and <k> more`. The refusal text is the `delta-answered-before-plan` rule's message, shown on [the generated intent rules page](intent-rules.md#delta-answered-before-plan).

The check never runs for another skill. A record it can't read refuses with the reader's line.

## The pre-commit step

An Adopted repo's pre-commit shim runs `plugin/intent/precommit.py` after any chained hook. Guest repos skip it.

The step does nothing unless the commit stages `.claude/requirements.yaml` or `.claude/rules/requirements.md`. Other commits never start `yq`. When one does apply, the step:

1. Reads the staged record with `git show :.claude/requirements.yaml`, not the working tree copy.
2. Refuses with one line if the record can't be read or the checker reports a problem. Drift isn't checked here, since the step is about to fix it. An active count over `budget` isn't a problem. The step prints `warning: record: <n> active items exceed budget <b>. Check that each still sits at the owner's altitude.` to stderr and commits.
3. Renders the rules file. If it differs from the staged one, it writes `.claude/rules/requirements.md` and stages it.

The checker runs before the render, so a bad record never stages a generated file.

`git commit <path>` commits the fresh rules file but leaves the old one staged, so `git status` shows it as `MM` until the next hooked commit. Stage the record with `git add` and run a plain `git commit` instead.

A commit with a record staged and no `yq` is refused with the install line. `loom status` shows a `yq:` line when a record exists, and the SessionStart status line carries the same install line when `yq` is missing.
