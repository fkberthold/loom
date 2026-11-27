"""Archive export for the upstream MemPalace migration.

Writes the live Dolt store and the retired ChromaDB palace to compressed
JSONL. The files are the permanent archive and the palace builder's input.
Ported from trial/load/export_dolt.py, export_chroma.py and export_chroma_kg.py.
"""
import argparse
import contextlib
import datetime as dt
import hashlib
import json
import lzma
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Iterable, Iterator

DOLT_DB = "doltdb"
CHROMA_COLLECTION = "mempalace_drawers"
DRAWER_COLUMNS = ("id, wing, room, title, text, filed_at, source_file, chunk_index, "
                  "parent_drawer_id, added_by")
# Keys that get their own column in an exported old-palace row. Anything else
# lands in extra_meta so the archive loses nothing.
CORE_KEYS = ("wing", "room", "filed_at", "source_file", "chunk_index",
             "parent_drawer_id", "added_by", "title")
# Every table a memory tool writes to.
FINGERPRINT_TABLES = ("drawers", "kg_triples", "tunnels", "drawer_tags")


def _default(o):
    if isinstance(o, (dt.datetime, dt.date)):
        return o.isoformat()
    if isinstance(o, (bytes, bytearray)):
        return o.decode("utf-8", "replace")
    raise TypeError(type(o))


def write_jsonl_xz(path: Path, rows: Iterable[dict]) -> int:
    """Stream rows to path. Never holds more than one row in memory."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with lzma.open(path, "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, default=_default, ensure_ascii=False) + "\n")
            n += 1
    return n


def read_jsonl_xz(path: Path) -> Iterator[dict]:
    with lzma.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


# --- Dolt -------------------------------------------------------------------

def _connect(host: str, port: int, cursorclass):
    import pymysql  # lazy, so the module imports without it

    return pymysql.connect(host=host, port=port, user="root", password="",
                           database=DOLT_DB, charset="utf8mb4", cursorclass=cursorclass)


def _stream(conn, sql: str) -> Iterator[dict]:
    import pymysql

    with conn.cursor(pymysql.cursors.SSDictCursor) as cur:
        cur.execute(sql)
        yield from cur


def export_dolt(out_dir: Path, host: str = "127.0.0.1", port: int = 3308) -> dict[str, int]:
    import pymysql

    out_dir = Path(out_dir)
    conn = _connect(host, port, pymysql.cursors.DictCursor)
    try:
        tags: dict[str, list[str]] = {}
        with conn.cursor() as cur:
            cur.execute("SELECT drawer_id, tag FROM drawer_tags ORDER BY drawer_id, tag")
            for r in cur.fetchall():
                tags.setdefault(r["drawer_id"], []).append(r["tag"])

        def drawers():
            for r in _stream(conn, f"SELECT {DRAWER_COLUMNS} FROM drawers ORDER BY id"):
                r["tags"] = tags.get(r["id"], [])
                yield r

        counts = {"dolt_drawers": write_jsonl_xz(out_dir / "dolt-drawers.jsonl.xz", drawers())}
        for key, table, fname in (("dolt_kg", "kg_triples", "dolt-kg.jsonl.xz"),
                                  ("dolt_tunnels", "tunnels", "dolt-tunnels.jsonl.xz")):
            counts[key] = write_jsonl_xz(out_dir / fname,
                                         _stream(conn, f"SELECT * FROM {table} ORDER BY id"))
        return counts
    finally:
        conn.close()


def count_dolt_drawers(host: str = "127.0.0.1", port: int = 3308) -> int:
    import pymysql

    conn = _connect(host, port, pymysql.cursors.Cursor)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM drawers")
            return int(cur.fetchone()[0])
    finally:
        conn.close()


def dolt_fingerprint(host: str = "127.0.0.1", port: int = 3308) -> dict:
    """Row counts and content hashes for every table memory tools write.

    A count misses in-place rewrites like update_drawer or kg_invalidate. Dolt
    hashes a table's working set by content, so any changed row moves its hash.
    """
    import pymysql

    conn = _connect(host, port, pymysql.cursors.Cursor)
    try:
        fp: dict = {}
        with conn.cursor() as cur:
            for table in FINGERPRINT_TABLES:
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                rows = int(cur.fetchone()[0])
                cur.execute("SELECT DOLT_HASHOF_TABLE(%s)", (table,))
                fp[table] = {"rows": rows, "hash": cur.fetchone()[0]}
            # Covers schema changes and any table not listed above.
            cur.execute("SELECT DOLT_HASHOF_DB()")
            fp["db_hash"] = cur.fetchone()[0]
        return fp
    finally:
        conn.close()


# --- Old Chroma palace ------------------------------------------------------

@contextlib.contextmanager
def _open_ro(path: Path):
    """Yield a read-only connection that sees the db's WAL content.

    immutable=1 ignores -wal and -shm, so committed rows still in the WAL would
    drop out of the archive. When a non-empty WAL exists we read a temp copy of
    the db and its sidecars instead, so the source files are only ever read.
    Without a WAL we keep the cheap immutable open (the 4GB chroma file).
    """
    path = Path(path)
    wal = path.with_name(path.name + "-wal")
    if wal.exists() and wal.stat().st_size > 0:
        with tempfile.TemporaryDirectory() as tmp:
            for side in ("", "-wal", "-shm"):
                src = path.with_name(path.name + side)
                if src.exists():
                    shutil.copy2(src, Path(tmp) / src.name)
            c = sqlite3.connect(Path(tmp) / path.name)
            try:
                yield c
            finally:
                c.close()
    else:
        c = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        try:
            yield c
        finally:
            c.close()


def _old_row(eid: str, meta: dict) -> dict:
    meta = dict(meta)
    doc = meta.pop("chroma:document", None)
    tags = meta.pop("tags", None)
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    row = {"id": eid, "text": doc if doc is not None else ""}
    for k in CORE_KEYS:
        row[k] = meta.pop(k, None)
    row["tags"] = tags or []
    row["extra_meta"] = meta
    return row


def _old_drawers(db: Path, collection: str = CHROMA_COLLECTION) -> Iterator[dict]:
    with _open_ro(db) as c:
        seg = c.execute(
            "SELECT s.id FROM segments s JOIN collections col ON col.id = s.collection "
            "WHERE col.name = ? AND s.scope = 'METADATA'", (collection,)).fetchone()[0]
        ids = dict(c.execute("SELECT id, embedding_id FROM embeddings WHERE segment_id = ?", (seg,)))
        have = set(ids.values())

        cur_id, meta = None, {}
        q = ("SELECT id, key, string_value, int_value, float_value, bool_value "
             "FROM embedding_metadata ORDER BY id")
        for rid, key, sv, iv, fv, bv in c.execute(q):
            if rid not in ids:
                continue
            if rid != cur_id:
                if cur_id is not None:
                    yield _old_row(ids[cur_id], meta)
                cur_id, meta = rid, {}
            meta[key] = (sv if sv is not None else iv if iv is not None else
                         fv if fv is not None else (bool(bv) if bv is not None else None))
        if cur_id is not None:
            yield _old_row(ids[cur_id], meta)

        # Writes Chroma hadn't flushed yet. Operation 0=ADD, 1=UPDATE, 2=UPSERT, 3=DELETE.
        # Keep adds whose id never reached the embeddings table.
        coll_id = c.execute("SELECT id FROM collections WHERE name = ?", (collection,)).fetchone()[0]
        for op, eid, md in c.execute(
                "SELECT operation, id, metadata FROM embeddings_queue "
                "WHERE topic LIKE ? ORDER BY seq_id", (f"%{coll_id}",)):
            if op not in (0, 1, 2) or not md or eid in have:
                continue
            have.add(eid)
            m = json.loads(md)
            m.setdefault("_from_embeddings_queue", True)
            yield _old_row(eid, m)


def _old_kg(paths: list[Path]) -> Iterator[dict]:
    seen: set[str] = set()
    for p in paths:
        with _open_ro(Path(p)) as c:
            c.row_factory = sqlite3.Row
            names = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM entities")}
            for r in c.execute("SELECT * FROM triples ORDER BY id"):
                if r["id"] in seen:
                    continue
                seen.add(r["id"])
                row = dict(r)
                # triples.subject and .object hold entity ids. Carry the names too.
                row["subject_id"], row["object_id"] = row["subject"], row["object"]
                row["subject"] = names.get(row["subject"], row["subject"])
                row["object"] = names.get(row["object"], row["object"])
                row["current"] = row["valid_to"] is None
                row["kg_file"] = os.path.basename(p)
                yield row


def _old_tunnels(path: Path) -> Iterator[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a JSON list of tunnels, found {type(data).__name__}")
    yield from data


def export_old_palace(out_dir: Path, palace_dir: Path, kg_paths: list[Path],
                      tunnels_json: Path) -> dict[str, int]:
    out_dir = Path(out_dir)
    return {
        "old_drawers": write_jsonl_xz(out_dir / "old-drawers.jsonl.xz",
                                      _old_drawers(Path(palace_dir) / "chroma.sqlite3")),
        "old_kg": write_jsonl_xz(out_dir / "old-kg.jsonl.xz", _old_kg(kg_paths)),
        "old_tunnels": write_jsonl_xz(out_dir / "old-tunnels.jsonl.xz", _old_tunnels(tunnels_json)),
    }


# --- Manifest and CLI -------------------------------------------------------

def write_manifest(out_dir: Path, counts: dict[str, int]) -> Path:
    out_dir = Path(out_dir)
    sha = {}
    for f in sorted(out_dir.glob("*.jsonl.xz")):
        h = hashlib.sha256()
        with open(f, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        sha[f.name] = h.hexdigest()
    path = out_dir / "MANIFEST.json"
    path.write_text(json.dumps({
        "counts": counts,
        "sha256": sha,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }, indent=2) + "\n")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m migrate_upstream.export")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--dolt-port", type=int, default=3308)
    ap.add_argument("--count-dolt", action="store_true")
    ap.add_argument("--old-palace", type=Path)
    ap.add_argument("--old-kg", type=Path, action="append", default=[])
    ap.add_argument("--old-tunnels", type=Path)
    a = ap.parse_args(argv)

    if a.count_dolt:
        # One sorted line, so the runbook can compare two runs verbatim.
        print(json.dumps(dolt_fingerprint(port=a.dolt_port), sort_keys=True))
        return 0
    if not a.out:
        ap.error("--out is required unless --count-dolt is given")
    if a.old_palace and not (a.old_kg and a.old_tunnels):
        ap.error("--old-palace needs --old-kg and --old-tunnels")

    counts = export_dolt(a.out, port=a.dolt_port)
    if a.old_palace:
        counts.update(export_old_palace(a.out, a.old_palace, a.old_kg, a.old_tunnels))
    write_manifest(a.out, counts)
    print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
