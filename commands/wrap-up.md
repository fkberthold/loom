---
description: "Close-time ritual for a finished bead (or batch of beads). Runs preflight + drafts decision drawer via subagent + drafts KG triples via subagent + closes bead + pushes to remote. The session-end superpower."
disable-model-invocation: true
---

End-of-bead ritual. The user invoked `/wrap-up` after finishing
implementation work on one or more beads. Take them through close +
capture + push, in order:

## 1. Verify ready to close

**Discovery sub-step (runs first)**: scan main for beads
that were merged but never closed. Surfaces stranded work from prior
parallel-dispatch sessions where the user's memory was the only
binding between "merged" and "closed" (loom-6p6, 2026-05-27 — after
loom-7p6.2–.6 were merged 2026-05-26 but never closed). Run the
snippet below. An ID it surfaces is merged to main and still open,
which is the whole condition for closing it, so fold every ID it
returns into the close-set. Say so in one line: `Adding N
merged-but-open bead(s) to the close-set: <ids>.` If the snippet
returns nothing, fall through silently.

```bash
# DISCOVERY:START — find beads merged to main but still open/in_progress.
# Prefix-agnostic; reuses the canonical bead-ID regex the
# retired bd-close-capture hook used. Idempotent + safe to run in any project.
since=$(bd list --status=closed --json --limit 0 2>/dev/null \
  | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: d=[]
print(max((x.get("closed_at","") for x in d if x.get("closed_at")), default=""))' 2>/dev/null)
[ -z "$since" ] && since='7 days ago'
# A mention is not a merge (loom-3bkd). Count an id only when the subject
# is a merge ("Merge frank/<id>: ...") or ends with the id in parentheses
# ("... (<id>)"). Skip bd:/beads: bookkeeping subjects, which name beads
# they filed, closed or re-exported.
idre='[a-z][a-z0-9_-]*-[0-9a-z]{3,}(\.[0-9a-z]+)*'
ids=$(git log --since="$since" --format='%s' main 2>/dev/null \
  | grep -vE '^(bd|beads):' \
  | sed -nE "s/^Merge ([a-z]+\/)?($idre)([^a-z0-9._-].*)?$/\2/p;s/^.*\(($idre)\)$/\1/p" \
  | sort -u)
open_ids=""
for id in $ids; do
  bd_status=$(bd show "$id" --json 2>/dev/null \
    | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: d=[]
print(d[0].get("status","") if isinstance(d,list) and d else "")' 2>/dev/null)
  case "$bd_status" in open|in_progress) open_ids="$open_ids $id" ;; esac
done
open_ids=$(printf '%s\n' $open_ids | grep -v '^$' | sort -u)
if [ -n "$open_ids" ]; then
  echo "Found bead(s) merged-to-main but still open:"
  printf '  %s\n' $open_ids
fi
# DISCOVERY:END
```

Then settle the close-set:

- Take the bead(s) named in the invocation. With none named, wrap
  every bead this session worked, plus whatever discovery added.
- Name the close-set in one line before going on. If it holds more
  than one bead, treat it as a batch and process each in turn.
- Run `bd show <id>` for each bead to get the title + status (must be
  open or in_progress).
- Identify the commits that landed each bead's fix (via
  `git log --grep=<id>` if not already known).

## 2. Preflight checks

- `bd preflight` for PR-readiness gates (lint, stale, orphans).
- Run the project's full test suite via the **script/ convention
  resolver** — do NOT hardcode a single project's test runner. Source
  `lib/loom-script-resolve.sh` and call `loom_resolve_command test`,
  which resolves `script/test` → `canonical_commands.test`
  (`.claude/project-constitution.md`) → warn, running whatever it
  resolves and propagating that command's exit code:

  ```bash
  # Resolve + run the project's test command (script/test ->
  # canonical_commands.test -> warn). The resolver RUNS the resolved
  # command and surfaces its exit code verbatim.
  source ~/.claude/lib/loom-script-resolve.sh 2>/dev/null \
    || source lib/loom-script-resolve.sh
  loom_resolve_command test
  ```

  Report exact pass/skip/fail counts from the resolved command and
  **block the wrap-up if any test fails**. Rung 3 of the resolver is
  the no-false-green guard: when NO test command resolves (no
  `script/test`, no `canonical_commands.test`), `loom_resolve_command`
  **warns and returns non-zero — it never reports green**. Treat that
  warn as a block too: a missing test command is a refusal, not a pass.
  Do not substitute a hardcoded `pytest`/`go test`/etc. invocation —
  the resolved command IS the project's canonical test command.
- `git status` to confirm working tree is clean.

## 3. Draft decision drawer + KG triples (DEFAULT capture fan-out)

The two-agent capture fan-out is the **DEFAULT** capture path
(loom-0ahj.5, grounding design-doc 14f08e6d D6 + the exploration
capture-tax finding) — `/wrap-up` triggers it automatically. Central
**does NOT hand-write** the drawer or the KG triples: it dispatches the
drafting to two subagents in parallel, then **reviews + files** what
they return. This mirrors the variable-middle posture — just as central
writes no code in the middle, it writes no drawer/KG body at capture.

For each bead being wrapped, dispatch IN PARALLEL (this is the default,
not an opt-in):

- `drawer-author` subagent with `bead-id` + commit SHAs. Returns a
  drafted decision drawer body in the project's house style.
- `kg-relationship-extractor` subagent with `bead-id` + commit SHAs.
  Returns up to 5 proposed KG triples.

Central is the **reviewer-and-filer, not the author**: it reads each
subagent's draft, edits at the margins, and files. It does not
hand-write the capture, and it does not route the review onward. This
file already gave central the reviewer role, so there is no second
review to ask for. Then:

- `mempalace_check_duplicate` on the proposed drawer (similarity
  threshold 0.9). On a near-duplicate, read both bodies and decide:
  `update_drawer` when the new body carries the same decision
  forward, a new drawer when it carries a different one. Report which
  way it went, and name the drawer either way.
- `mempalace_add_drawer` with the reviewed drawer body.
- `mempalace_kg_add` for each reviewed triple.
- `mempalace_diary_write` (params: `agent_name`, `entry`, optional
  `topic`) with an AAAK-compressed one-line session summary in the
  `entry` field. Note: the plugin returns an opaque `-32000 Internal
  tool error` when `entry` is missing or misnamed (e.g., as `content`).

## 4. Close bead(s) + push

- `bd close <id1> <id2> ... --reason="<one-line summary referencing the drawer>"`.
- `bd dolt push` — but guard for solo workspaces (loom-hsb):
  ```bash
  if bd dolt remote list --json 2>/dev/null | grep -q '"name"'; then
    bd dolt push
  else
    echo "(solo bd workspace; no Dolt remote — skipping bd dolt push)"
  fi
  ```
- `git push`.
- Final `git status` to confirm "up to date with origin".

## 5. File follow-ups

If the closing surfaced anything worth a follow-up (deferred polish, a
related bug, work this bead implies), file it. A filed bead is not a
prioritized bead, so a row nobody wants costs one `bd close`, while
not filing loses the observation for good. List every bead you filed
in the close report, so Frank can drop or reprioritize it there.

## 6. Surface project deploy hint (if configured)

Some projects need a follow-up command run after the bead lands —
loom needs `./install.sh` to symlink primitives into `~/.claude/`;
a service repo might need a build step; most projects need
nothing.

Read the project's `.claude/workflow.json` `.deploy` field. If it
resolves to a non-empty string, surface it as a hint AND STOP —
do not auto-run it. The user decides when (and whether) to
execute the command.

```bash
# Print "Next step (project deploy): <cmd>" if .deploy is set;
# silent no-op otherwise. Always exits 0; safe in any project.
~/.claude/scripts/loom-print-deploy-hint
```

The script wraps `workflow_resolve_deploy` in a bash-shebanged
executable so it works regardless of the invoking shell (the lib
itself uses `BASH_SOURCE` for path detection and is bash-only;
the wrapper isolates that constraint).

**Configuring a project:** add a `.deploy` string to
`<project>/.claude/workflow.json`:

```json
{ "v": 1, "mode": "full", "deploy": "./install.sh" }
```

Loom itself ships this set to `./install.sh`. Any other project
that wants a hint adds its own command — `./scripts/build`,
`make deploy`, `kubectl apply -k ...`, whatever.

History: this section used to detect-and-run loom's `install.sh`
by literal-match on the file header, which leaked loom-specific
guidance into unrelated projects when Claude elided the literal
check (loom-0k0, 2026-05-26). The current shape is generic +
surface-only — projects opt in via workflow.json, and `/wrap-up`
never auto-runs a command. See
`drawer_loom_decisions_5c6dbbce59f5373cf7b67935`
("install.sh — TWO RENAME-DEPLOY GAPS FOUND") for the earlier
install.sh-gap lineage that lived in this section.

## 7. Report the close

Sections 1 through 6 run without stopping to ask, so this report is
where Frank finds out what the ritual did. Print it as the last thing
in the turn, one line per fact:

- **Closed**: the bead IDs, marking which came from discovery rather
  than from the invocation.
- **Captured**: the drawer ID, and whether it was filed new or an
  existing drawer extended. Name the drawer that got extended.
- **Triples**: how many KG triples went in.
- **Filed**: each follow-up bead, ID and title, one per line.
- **Skipped**: whatever the ritual chose not to do, with its reason.

Every line is somewhere Frank can push back. He reopens a bead that
shouldn't have closed, drops a follow-up he doesn't want, or reads the
drawer that got extended. None of that has to happen before the work
does, and a report he can scan and object to costs him less than five
prompts he has to answer in order.

## What to skip

- Measure the bead's diff. At ≤ 1 changed line, skip the fan-out and
  report the skip.
- If the user explicitly says "no drawer", honour that but warn that
  future-Claude won't have lineage to find on the next sibling bug.

The one-line threshold reads straight off the diff, so the ritual
reads it instead of asking. A drawer and five triples cost more than
a one-line fix carries forward.
