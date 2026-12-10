# askuserquestion-option-cap check

> A PreToolUse check that refuses an `AskUserQuestion` call carrying three
> or more authored options in one question, and names the diagnosis a
> third option carries.

`plugin/checks/16-askuserquestion-option-cap.py` replaced `hooks/askuserquestion-option-cap.sh` in loom-27ft.2. It runs on the spine dispatcher. See [The Loom plugin](loom-plugin.md) for the header format and the exit protocol.

It runs only in a repo where Loom is adopted or a guest. The spine dispatcher returns at once in an Off repo (`plugin/spine/dispatch.py`), so the old hook's fire-everywhere behavior is gone.

## Why this exists

Closes loom-42cw.9, the gate half of D7 in the decision-routing design cycle (`drawer_loom_decisions_97b8a01aa8d18d7a32e86c2d`).

D3 of that cycle caps an ask at two authored options. An alternative earns its place only if you can describe someone who would take it, and a third option rarely clears that bar. So when central finds a third, it reads the count as a signal.

The signal means one of two things. Either the problem needs more research, or there is more than one problem. The first is where a dispatched researcher fires. The second is loom's bead-splitting heuristic applied to an option set. The refusal names both branches, since a count only says a rule broke and the diagnosis says which repair to make.

The evidence sits in the drawer. Padding an options table isn't inert. Across the 38 studies surveyed, the attraction effect held in 4 of 5 pure numeric attribute matrices, which is the shape an engineering options table takes. Frederick, Lee and Baskin 2014 measured a repulsion effect on top of that, so a padded option can move the choice away from the right answer.

## Why it gates rather than nudges

[Gate, don't advise](../explanation/gate-dont-advise.md) turns on one question. Is a human supposed to weigh in? Nobody weighs in on whether three exceeds two, so this half of D7 gates. The judgment half (D1, D2, D4, D5 and D6) ships as prose in `templates/rules/loom-conventions.md`.

## Header

```
# check: askuserquestion-option-cap
# event: PreToolUse
# tools: AskUserQuestion
# fail: open
```

## What counts as an authored option

An authored option is an entry in a question's `options` array, which is what the caller wrote:

```json
{"tool_name": "AskUserQuestion",
 "tool_input": {"questions": [
   {"question": "...", "header": "...", "multiSelect": false,
    "options": [{"label": "...", "description": "..."}]}]}}
```

The free-form escape the harness offers the user never reaches `tool_input`. Nobody authored it, so it isn't counted.

## The cap is per question, not per call

The check takes the largest `options` list in the call and compares that to the cap. A call with two questions of two options each passes.

That reading is mine, not the spec's. D7's L3 spec says "a call carrying three or more authored options", which is ambiguous once a call holds more than one question. I read it per question because D3 rests on choice-set evidence, and a choice set is one question's list. For the single-question call, which is almost every call, the two readings agree.

## What the check does

For each `AskUserQuestion` call:

1. A payload that isn't a JSON object passes.
2. A tool name other than `AskUserQuestion` passes.
3. A `questions` value that isn't a list passes, and so does an `options` value that isn't a list.
4. The check counts the largest `options` list across the questions.
5. A largest count of 2 or fewer passes.
6. Otherwise it exits 2 with one stderr line. The line gives the count and both diagnosis branches.

Every failure path exits 0. A gate that blocks on a payload it doesn't understand stops work it was never meant to judge. The old hook looked for jq, then python3, and failed open when neither ran. The check is Python, so that ladder is gone.

## No bypass variable

The old hook read `LOOM_ASKUSERQUESTION_OPTION_CAP_SKIP=1`, plus the test-only `LOOM_JQ_BIN` and `LOOM_PY_BIN`. The spine ignores all of them. If the cap is wrong for a call, ask the owner to type `loom allow askuserquestion-option-cap`, then run `loom exception askuserquestion-option-cap --last-deny` and retry once.

## Deny message example

```
Loom check askuserquestion-option-cap blocked this. This question carries 3 authored options and the cap is 2. A third option means the problem needs research or holds more than one problem, so dispatch a researcher or split the question, then ask again with 2 options at most.
```

## Files

- Check: `plugin/checks/16-askuserquestion-option-cap.py`
- Shared helpers: `plugin/guards/common.py`
- Tests: `lib/tests/askuserquestion-option-cap.test.sh`

## Lineage

- Design source: `drawer_loom_decisions_97b8a01aa8d18d7a32e86c2d`, D3 and D7. Promoted from exploration `drawer_loom_decisions_0f717aebc52d7a069289b39b`.
- Sibling: loom-42cw.10 wrote the nudge half into `templates/rules/loom-conventions.md`.
- Same split one rung down: claim provenance's D4, gate the structure and nudge the claims. See [Claim provenance](../explanation/claim-provenance.md).
- Ported to a spine check in loom-27ft.2
