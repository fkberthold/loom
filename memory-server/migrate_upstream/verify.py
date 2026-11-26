"""Check a freshly built upstream palace against the builder's manifest.

Runs before the palace goes live. In production that's with the real HOME,
before the hub starts and before config.json moves to the new palace, so it
only reads: collections open read-only and the KG opens without a writer.

mempalace is only imported inside functions. It and chromadb read HOME at
import time, so the CLI's isolate_home has to run before the first import.
"""
import argparse
import contextlib
import json
import os
import sqlite3
import sys
from pathlib import Path

from .export import _open_ro
from .liza import classify_triple, is_archived_wing
from .load import MANIFEST_NAME, _pin, isolate_home

BACKEND = "sqlite_exact"
MODEL = "minilm"
PAGE = 1000
# Per check, so a wholesale leak doesn't print one line per row.
CAP = 20
_PINNED_ENV = ("MEMPALACE_PALACE_PATH", "MEMPALACE_BACKEND",
               "MEMPALACE_BACKEND_EXPLICIT", "MEMPALACE_EMBEDDING_MODEL")


@contextlib.contextmanager
def _reads_pinned_to(palace: Path):
    # diary_read and get_drawer take no palace argument. They resolve it from
    # MEMPALACE_PALACE_PATH, which beats config.json's palace_path. Without it
    # a production verify would read the old palace config.json still names.
    saved = {k: os.environ.get(k) for k in _PINNED_ENV}
    os.environ["MEMPALACE_PALACE_PATH"] = str(palace)
    _pin(BACKEND, MODEL)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _capped(found: list[str], what: str) -> list[str]:
    if len(found) <= CAP:
        return found
    return found[:CAP] + [f"... and {len(found) - CAP} more {what}"]


def _metadata_failures(col, label: str, check_diaries: bool) -> list[str]:
    archived, agentless = [], []
    offset = 0
    while True:
        # Metadata only, a page at a time. The live palace holds about 23k rows.
        page = col.get(limit=PAGE, offset=offset, include=["metadatas"])
        for rid, meta in zip(page.ids, page.metadatas):
            meta = meta or {}
            wing = meta.get("wing", "")
            if is_archived_wing(wing):
                archived.append(f"{label} {rid} has archived wing {wing!r}")
            # diary_read filters on agent, so this row would read back as
            # nothing. The manifest's agents come from the same rows, so the
            # diary_read check below can't see it.
            if check_diaries and meta.get("room") == "diary" and not meta.get("agent"):
                agentless.append(f"diary drawer {rid} has no agent")
        if len(page.ids) < PAGE:
            break
        offset += PAGE
    return (_capped(archived, f"{label}s with an archived wing")
            + _capped(agentless, "diary drawers with no agent"))


def _stored_triples(palace: Path) -> list[dict]:
    db = palace / "knowledge_graph.sqlite3"
    if not db.is_file():
        return []
    # _open_ro reads a WAL through a temp copy, so the palace's files are only read.
    with _open_ro(db) as c:
        c.row_factory = sqlite3.Row
        names = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM entities")}
        rows = [dict(r) for r in c.execute(
            "SELECT id, subject, predicate, object, source_closet, source_drawer_id"
            " FROM triples ORDER BY id")]
    # triples hold entity ids, which escape underscores (liza_base is
    # liza%5Fbase), so classify on the names the entity rule was written for.
    for t in rows:
        t["subject"] = names.get(t["subject"], t["subject"])
        t["object"] = names.get(t["object"], t["object"])
    return rows


def _kg_failures(palace: Path, kg_live: int) -> list[str]:
    triples = _stored_triples(palace)
    failures = []
    if len(triples) != kg_live:
        failures.append(f"KG triples: {len(triples)} stored, manifest kg_live says {kg_live}")
    liza = []
    for t in triples:
        kind = classify_triple(t, {})
        if kind:
            liza.append(f"Liza triple ({kind}): {t['subject']} {t['predicate']} "
                        f"{t['object']} [{t['id']}]")
    return failures + _capped(liza, "Liza triples")


def _tunnel_failures(palace: Path, tunnels_live: int) -> list[str]:
    # Upstream keeps tunnels in a file beside the palace dir.
    path = palace.parent / "tunnels.json"
    tunnels = json.loads(path.read_text()) if path.is_file() else []
    failures = []
    if len(tunnels) != tunnels_live:
        failures.append(f"tunnels: {len(tunnels)} stored, manifest tunnels_live says "
                        f"{tunnels_live}")
    # create_tunnel only checks rooms for kind "explicit" and stores drawer ids
    # as given, so the drawer scan can't vouch for an endpoint.
    archived, liza = [], []
    for t in tunnels:
        for side in ("source", "target"):
            end = t.get(side) or {}
            wing = end.get("wing") or ""
            if is_archived_wing(wing):
                archived.append(f"tunnel {t.get('id')} {side} has archived wing {wing!r}")
            # classify_triple's drawer rule is liza.py's drawer_<liza wing>_ prefix check.
            ref = end.get("drawer_id")
            if ref and classify_triple({"source_drawer_id": ref}, {}):
                liza.append(f"tunnel {t.get('id')} {side} cites Liza drawer {ref}")
    return (failures + _capped(archived, "tunnel endpoints with an archived wing")
            + _capped(liza, "tunnel endpoints citing a Liza drawer"))


def _error_suffix(result: dict) -> str:
    return f": {result['error']}" if result.get("error") else ""


def verify_palace(palace: Path, manifest: dict) -> list[str]:
    """Return a failure message per problem found. An empty list means pass."""
    palace = Path(palace).absolute()
    failures = []
    with _reads_pinned_to(palace):
        import mempalace.mcp_server as mcp
        from mempalace.palace import get_closets_collection, get_collection
        from mempalace.searcher import search_memories

        cols = {
            "drawers": get_collection(str(palace), create=False, backend=BACKEND,
                                      read_only=True),
            "closets": get_closets_collection(str(palace), create=False, backend=BACKEND,
                                              read_only=True),
        }
        for label, col in cols.items():
            stored = col.count()
            if stored != manifest[label]:
                failures.append(f"{label}: {stored} stored, manifest says {manifest[label]}")
            failures += _metadata_failures(col, label.removesuffix("s"),
                                           check_diaries=label == "drawers")
        failures += _kg_failures(palace, manifest["kg_live"])
        failures += _tunnel_failures(palace, manifest["tunnels_live"])

        unresolved = []
        for lid in manifest["logical_ids"]:
            result = mcp.tool_get_drawer(lid)
            if "error" in result:
                unresolved.append(f"get_drawer can't resolve {lid}{_error_suffix(result)}")
        failures += _capped(unresolved, "ids get_drawer can't resolve")
        unread = []
        for agent in manifest["agents"]:
            result = mcp.tool_diary_read(agent, last_n=1)
            if not result.get("entries"):
                unread.append(f"diary_read found no entries for agent {agent!r}"
                              f"{_error_suffix(result)}")
        failures += _capped(unread, "agents diary_read finds nothing for")
        result = search_memories("decision", str(palace), n_results=5)
        if not result.get("results"):
            failures.append(f"search_memories found no hits for 'decision'{_error_suffix(result)}")
    return failures


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m migrate_upstream.verify")
    ap.add_argument("--palace", type=Path, required=True)
    ap.add_argument("--isolated-home", type=Path,
                    help="fake HOME for a rehearsal. Leave it off for the production verify")
    a = ap.parse_args(argv)
    if a.isolated_home:
        isolate_home(a.isolated_home)
    palace = a.palace.absolute()
    manifest = json.loads((palace.parent / MANIFEST_NAME).read_text())
    failures = verify_palace(palace, manifest)
    # Importing mempalace.mcp_server points stdout at stderr for MCP's sake,
    # so say where the report goes rather than lean on that.
    for f in failures:
        print(f"FAIL {f}", file=sys.stderr)
    print(f"{len(failures)} failures" if failures else "palace matches the manifest",
          file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
