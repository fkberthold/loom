"""The fn escape hatch for rule conditions (loom-myg3).

A condition names a function here as {"fn": "plugin/rules/fns.py:<name>"}
when the condition grammar can't say what the rule needs. The engine loads
this file by path, never by package name, and calls

    fn(fb, bindings, ctx) -> bool | None

FB is the FactBase for the hook call. BINDINGS is a dict of the variables the
rule's now patterns bound, such as {"B": "loom-1"}. CTX is the engine's Ctx.
Return True or False, or None for unknown. A function that raises reads as
unknown too. Keep each function free of side effects.

Every use is listed in the generated docs, so the hatch stays visible and
rare. This step ships no functions.
"""
