"""The intent area's rule records, for the text the intent checks print.

Every message checks 15, 16 and 20 emit comes from plugin/rules/intent.json
through text(). The checks still make every decision (loom-vpne). The
records run in watch mode beside them, and only the wording lives here.

Check 15 and check 20 put plugin/intent on the path, not the plugin root, so
this module appends the root when it's absent, as dispatch._rules does.
"""
import os
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if _PLUGIN not in sys.path:
    sys.path.append(_PLUGIN)

from rulesys import ruleset  # noqa: E402

INTENT_JSON = os.path.join(ruleset.PLUGIN, "rules", "intent.json")
RECORDS = ruleset.load_area(INTENT_JSON)


def text(rule_id: str, key: str = "main", **kw) -> str:
    """Message KEY of rule RULE_ID, its placeholders filled from KW."""
    return ruleset.render(RECORDS[rule_id], key, **kw)
