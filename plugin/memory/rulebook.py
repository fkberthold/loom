"""The memory area's rule records, for the text the memory checks print.

Every message a memory check emits comes from plugin/rules/memory.json
through text(). The checks still make every decision (loom-myg3). The
records run in watch mode beside them, and only the wording lives here.

The plugin root is already on the path the checks build, so the loader is a
plain import."""
import os

from rulesys import ruleset

MEMORY_JSON = os.path.join(ruleset.PLUGIN, "rules", "memory.json")
RECORDS = ruleset.load_area(MEMORY_JSON)


def text(rule_id: str, key: str = "main", **kw) -> str:
    """Message KEY of rule RULE_ID, its placeholders filled from KW."""
    return ruleset.render(RECORDS[rule_id], key, **kw)
