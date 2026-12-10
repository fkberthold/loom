# bd primer slices

Loom delivers the whole `bd prime` output at SessionStart by splitting it across 4 hook commands. Each command prints one part under Claude Code's 10,000-character cap. This is loom-sd0d, for loom-REQ-62.

## Why it's split

Claude Code caps a hook's plain stdout at 10,000 characters. Past that it saves the output to a file and shows the model a preview of the first 2,000. The cap has no setting to raise it. In loom, `bd prime` printed about 17,900 characters on 2026-12-09, so most of it never reached the model.

The cap is measured per hook command. The hooks reference says Claude Code "measures each string on its own, even when several hooks run for the same event". So 4 commands can carry about 36,000 characters between them.

## How it works

`plugin/hooks/hooks.json` registers `plugin/primer/prime_slice.py <slot> 4` four times for SessionStart, whose matcher covers startup, resume, clear and compact. Each slot:

1. resolves the repo state and prints nothing when Loom is Off
2. runs `bd prime --max-memories 0 --max-memory-chars 0` itself, so a configured memory cap doesn't shrink it
3. splits the output into parts of at most 9,000 characters
4. prints its own part, headed `[bd primer, part i of k ...]`

Matching hooks for one event run in parallel, so no slot reads another's output or a shared cache. Each slot renders the primer and splits it the same way. `bd prime` gives the same bytes for the same repo state, and the split is a pure function of those bytes. The hooks reference doesn't say what order the outputs reach the model, so each part names its number.

A slot with no part prints nothing. A repo with no beads workspace prints nothing, since `bd prime` prints nothing there. Any error exits 0 with no output.

## Where it splits

A part boundary falls at a markdown heading outside a code fence. Each bd memory is one `###` heading, so a memory stays whole when it fits in a part. A `# comment` line inside a fenced block isn't a boundary. A block bigger than 9,000 characters splits at line boundaries, and a single line bigger than that splits at 9,000 characters. The parts rejoin to the exact primer.

## When it needs more than 4 parts

Slot 4 still prints part 4, then adds a notice. The notice names the parts that didn't arrive, their size, and the first line to read from in `bd prime`. Nothing drops without a word. Raise the slot count in `hooks.json` if this fires often.

## Why the slices sit outside the spine

The spine dispatcher is one hook command, so its whole output shares one 10,000-character cap with every SessionStart check. It also trims SessionStart context to a 9,000-character budget. A primer routed through it would be cut again. Separate hook commands each get their own cap.

## Why there are no PreCompact slots

PreCompact stdout doesn't go into the session. Claude Code uses it as instructions for the compaction summary. About 18 KB of primer there would steer the summarizer, not inform the session. The SessionStart slots, whose matcher includes `compact`, deliver the primer to the session after compaction.

## The beads plugin prints it too

The beads marketplace plugin registers a bare `bd prime` for SessionStart and PreCompact. Where both plugins are on, the session gets the primer twice, once whole from Loom and once cut from beads. Loom can't turn that off from inside its own plugin. A project can disable the beads plugin in its `.claude/settings.json` (`"beads@beads-marketplace": false`), which also drops the beads skills there.

## Tests

`lib/tests/prime-slice.test.sh` pins the registration, the boundaries, an oversize memory, the overflow notice, determinism across runs and across parallel slots, and fail-open.
