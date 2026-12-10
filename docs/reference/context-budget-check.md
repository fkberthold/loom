# context-budget check

> A PreToolUse check that tells the session when its context passes 400K and 700K tokens, so it wraps up before quality drops.

`plugin/checks/50-context-budget.py` replaced `hooks/context-budget-sensor.sh` in loom-ltnw. It runs on the spine dispatcher. See [The Loom plugin](loom-plugin.md) for the header format and the exit protocol.

## Header

```
# check: context-budget
# event: PreToolUse
# tools: Bash
# fail: open
```

## What the check does

The check never denies. It prints one plain-text line on stdout and exits 0, and the dispatcher passes that line on as context.

On each Bash call:

1. It finds the transcript from the payload's `transcript_path`, or `LOOM_TRANSCRIPT` when the payload has none.
2. It reads the transcript's tail and takes the last assistant row with a `usage` block. The context size is `input_tokens` plus `cache_read_input_tokens` plus `cache_creation_input_tokens`.
3. At 400,000 tokens or more it picks the 400K tier. At 700,000 or more it picks the 700K tier.
4. It prints the tier's nudge once per session. A marker file under `~/.loom/state/<repo key>/context-budget/` records the tiers the session has heard. Reaching 700K first marks 400K as heard too.

Any failure (no transcript, unreadable JSON, a marker it can't write) prints nothing.

## What changed from the hook

- The hook wrote a `context_pressure` field into `workflow-state`. The check doesn't. Nothing live read the field.
- The hook took `LOOM_CONTEXT_BUDGET_YELLOW`, `LOOM_CONTEXT_BUDGET_RED` and a `_SKIP` variable. The check takes no env vars. The thresholds match the context-depth bands in Loom's shipped conventions.
- The hook ran `jq` over the whole transcript on every call. The check reads only the tail.

## Files

- Check: `plugin/checks/50-context-budget.py`
- Tests: `lib/tests/spine/test_check_context_budget.py` (run by `lib/tests/spine-unit.test.sh`)
