"""Tests for migrate_upstream.export. Fixtures only, never the real stores."""
import json
import os
import socket
import sqlite3
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pymysql
import pytest

from migrate_upstream.export import (
    count_dolt_drawers,
    dolt_fingerprint,
    export_dolt,
    export_old_palace,
    main,
    read_jsonl_xz,
    write_jsonl_xz,
    write_manifest,
)

MEMSERVER_ROOT = Path(__file__).resolve().parent.parent
START_SERVER = MEMSERVER_ROOT / "scripts" / "start-server.sh"
COLLECTION = "mempalace_drawers"
COLL_ID = "coll-1"


def _meta_rows(rid, meta):
    for k, v in meta.items():
        if isinstance(v, int):
            yield (rid, k, None, v, None, None)
        else:
            yield (rid, k, v, None, None, None)


@pytest.fixture()
def chroma_fixture(tmp_path):
    palace = tmp_path / "palace"
    palace.mkdir()
    c = sqlite3.connect(palace / "chroma.sqlite3")
    c.executescript(
        """
        CREATE TABLE collections (id TEXT, name TEXT);
        CREATE TABLE segments (id TEXT, collection TEXT, scope TEXT);
        CREATE TABLE embeddings (id INTEGER PRIMARY KEY, segment_id TEXT, embedding_id TEXT);
        CREATE TABLE embedding_metadata (id INTEGER, key TEXT, string_value TEXT,
            int_value INTEGER, float_value REAL, bool_value INTEGER);
        CREATE TABLE embeddings_queue (seq_id INTEGER PRIMARY KEY, operation INTEGER,
            topic TEXT, id TEXT, metadata TEXT);
        """
    )
    c.execute("INSERT INTO collections VALUES (?, ?)", (COLL_ID, COLLECTION))
    c.execute("INSERT INTO segments VALUES ('seg-m', ?, 'METADATA')", (COLL_ID,))
    flushed = [
        (1, "d1", {"chroma:document": "alpha", "wing": "loom", "room": "decisions",
                   "tags": ",exploration,", "chunk_index": 0}),
        (2, "d2", {"chroma:document": "beta", "wing": "sessions", "room": "chat"}),
    ]
    for rid, eid, meta in flushed:
        c.execute("INSERT INTO embeddings VALUES (?, 'seg-m', ?)", (rid, eid))
        c.executemany("INSERT INTO embedding_metadata VALUES (?,?,?,?,?,?)",
                      list(_meta_rows(rid, meta)))
    topic = f"persistent://default/default/{COLL_ID}"
    queued = [
        (1, 0, "d3", {"chroma:document": "gamma", "wing": "loom", "room": "notes"}),
        (2, 0, "d1", {"chroma:document": "alpha", "wing": "loom", "room": "decisions"}),
        (3, 3, "d2", None),
    ]
    for seq, op, eid, meta in queued:
        c.execute("INSERT INTO embeddings_queue VALUES (?,?,?,?,?)",
                  (seq, op, topic, eid, json.dumps(meta) if meta else None))
    c.commit()
    c.close()

    kg = tmp_path / "kg.sqlite3"
    k = sqlite3.connect(kg)
    k.executescript(
        """
        CREATE TABLE entities (id TEXT, name TEXT);
        CREATE TABLE triples (id TEXT, subject TEXT, predicate TEXT, object TEXT,
            valid_from TEXT, valid_to TEXT);
        INSERT INTO entities VALUES ('e1', 'Frank'), ('e2', 'Loom');
        INSERT INTO triples VALUES ('t1', 'e1', 'builds', 'e2', '2026-01-01', NULL),
                                   ('t2', 'e2', 'uses', 'e1', '2026-01-02', '2026-02-01');
        """
    )
    k.commit()
    k.close()

    tunnels = tmp_path / "tunnels.json"
    # The real ~/.mempalace/tunnels.json shape, with drawer ids nested.
    tunnels.write_text(json.dumps([
        {"id": "tun1", "source": {"wing": "loom", "room": "decisions",
                                  "drawer_id": "drawer_loom_decisions_1"},
         "target": {"wing": "x", "room": "y"}, "label": "l",
         "created_at": "2026-05-01T10:00:00+00:00"}]))
    return palace, [kg], tunnels


def test_jsonl_xz_round_trip(tmp_path):
    rows = [{"a": 1, "b": "é"}, {"a": 2, "b": None}]
    assert write_jsonl_xz(tmp_path / "x.jsonl.xz", iter(rows)) == 2
    assert list(read_jsonl_xz(tmp_path / "x.jsonl.xz")) == rows


def test_old_palace_export_round_trips(tmp_path, chroma_fixture):
    counts = export_old_palace(tmp_path / "out", *chroma_fixture)
    assert counts == {"old_drawers": 3, "old_kg": 2, "old_tunnels": 1}
    rows = list(read_jsonl_xz(tmp_path / "out" / "old-drawers.jsonl.xz"))
    assert {r["wing"] for r in rows} >= {"sessions"}
    # Tunnels go out as-is, so the builder still finds the nested drawer ids.
    tunnels = list(read_jsonl_xz(tmp_path / "out" / "old-tunnels.jsonl.xz"))
    assert tunnels == json.loads(chroma_fixture[2].read_text())


def test_old_palace_reads_unflushed_queue(tmp_path, chroma_fixture):
    export_old_palace(tmp_path / "out", *chroma_fixture)
    rows = {r["id"]: r for r in read_jsonl_xz(tmp_path / "out" / "old-drawers.jsonl.xz")}
    assert rows["d3"]["text"] == "gamma"
    assert rows["d1"]["tags"] == ["exploration"]
    assert rows["d1"]["chunk_index"] == 0


def test_old_kg_carries_names(tmp_path, chroma_fixture):
    export_old_palace(tmp_path / "out", *chroma_fixture)
    rows = {r["id"]: r for r in read_jsonl_xz(tmp_path / "out" / "old-kg.jsonl.xz")}
    assert rows["t1"]["subject"] == "Frank"
    assert rows["t1"]["current"] is True
    assert rows["t2"]["current"] is False


def test_old_kg_reads_wal_only_rows(tmp_path, chroma_fixture):
    palace, _, tunnels = chroma_fixture
    kg = tmp_path / "wal-kg.sqlite3"
    w = sqlite3.connect(kg)
    w.execute("PRAGMA journal_mode=WAL")
    w.execute("PRAGMA wal_autocheckpoint=0")
    w.executescript(
        """
        CREATE TABLE entities (id TEXT, name TEXT);
        CREATE TABLE triples (id TEXT, subject TEXT, predicate TEXT, object TEXT,
            valid_from TEXT, valid_to TEXT);
        INSERT INTO entities VALUES ('e1', 'Frank'), ('e2', 'Loom');
        INSERT INTO triples VALUES ('w1', 'e1', 'builds', 'e2', '2026-01-01', NULL);
        """
    )
    w.commit()  # the writer stays open, so nothing checkpoints into the main file
    wal, shm = Path(f"{kg}-wal"), Path(f"{kg}-shm")
    assert wal.stat().st_size > 0 and shm.exists()
    before = [p.stat().st_mtime_ns for p in (kg, wal, shm)]
    counts = export_old_palace(tmp_path / "out", palace, [kg], tunnels)
    after = [p.stat().st_mtime_ns for p in (kg, wal, shm)]
    w.close()
    assert counts["old_kg"] == 1
    assert [r["id"] for r in read_jsonl_xz(tmp_path / "out" / "old-kg.jsonl.xz")] == ["w1"]
    assert before == after


@pytest.mark.parametrize("payload", ['{"tunnels": []}', '{"a": 1}', '"x"'])
def test_old_tunnels_rejects_non_list(tmp_path, chroma_fixture, payload):
    palace, kgs, tunnels = chroma_fixture
    tunnels.write_text(payload)
    with pytest.raises(ValueError, match="tunnels.json"):
        export_old_palace(tmp_path / "out", palace, kgs, tunnels)


def test_old_palace_export_never_writes_source(tmp_path, chroma_fixture):
    before = chroma_fixture[0].joinpath("chroma.sqlite3").stat().st_mtime_ns
    export_old_palace(tmp_path / "out", *chroma_fixture)
    assert chroma_fixture[0].joinpath("chroma.sqlite3").stat().st_mtime_ns == before


def test_manifest_hashes_every_file(tmp_path, chroma_fixture):
    out = tmp_path / "out"
    m = json.loads(write_manifest(out, export_old_palace(out, *chroma_fixture)).read_text())
    assert set(m["sha256"]) == {"old-drawers.jsonl.xz", "old-kg.jsonl.xz", "old-tunnels.jsonl.xz"}
    assert m["counts"]["old_drawers"] == 3
    assert m["created_at"]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def dolt_server_seeded(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("export-dolt") / "doltdb"
    sock = tmp_path_factory.mktemp("export-sock") / "t.sock"
    port = _free_port()
    env = os.environ.copy()
    env.update(LOOM_MEMORY_DATA_DIR=str(data_dir), LOOM_MEMORY_HOST="127.0.0.1",
               LOOM_MEMORY_PORT=str(port), LOOM_MEMORY_SOCKET=str(sock))
    proc = subprocess.Popen(["bash", str(START_SERVER)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    conn, last = None, None
    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"start-server.sh exited early:\n{proc.stdout.read()}")
        try:
            conn = pymysql.connect(host="127.0.0.1", port=port, user="root", password="",
                                   database="doltdb", autocommit=True, connect_timeout=2)
            break
        except Exception as e:  # noqa: BLE001 - polling for readiness
            last = e
            time.sleep(0.3)
    if conn is None:
        proc.terminate()
        raise RuntimeError(f"dolt never became ready: {last}")
    vec = "[" + ",".join(["0.1"] * 384) + "]"
    cur = conn.cursor()
    for did, title, text in (("dr1", "One", "first"), ("dr2", "Two", "second")):
        cur.execute(
            "INSERT INTO drawers (id, wing, room, title, text, embedding, filed_at, added_by) "
            "VALUES (%s, 'loom', 'decisions', %s, %s, STRING_TO_VECTOR(%s), "
            "'2026-05-01 10:00:00', 'frank')", (did, title, text, vec))
    cur.execute("INSERT INTO drawer_tags VALUES ('dr1', 'exploration', '2026-05-01 10:00:00')")
    cur.execute(
        "INSERT INTO kg_triples (id, subject, predicate, object, created_at) "
        "VALUES ('k1', 'Loom', 'uses', 'Dolt', '2026-05-01 10:00:00')")
    cur.execute(
        "INSERT INTO tunnels (id, source_wing, source_room, target_wing, target_room, created_at) "
        "VALUES ('tn1', 'loom', 'decisions', 'haw', 'decisions', '2026-05-01 10:00:00')")
    conn.close()
    yield SimpleNamespace(port=port)
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def test_dolt_export(tmp_path, dolt_server_seeded):
    counts = export_dolt(tmp_path, port=dolt_server_seeded.port)
    assert counts == {"dolt_drawers": 2, "dolt_kg": 1, "dolt_tunnels": 1}
    rows = list(read_jsonl_xz(tmp_path / "dolt-drawers.jsonl.xz"))
    tagged = [r for r in rows if r["tags"]]
    assert tagged[0]["tags"] == ["exploration"]
    assert all("embedding" not in r for r in rows)
    assert [r["tags"] for r in rows if r["id"] == "dr2"] == [[]]
    assert rows[0]["filed_at"] == "2026-05-01T10:00:00"


def test_dolt_count(dolt_server_seeded):
    assert count_dolt_drawers(port=dolt_server_seeded.port) == 2


def _dolt_exec(port, sql):
    conn = pymysql.connect(host="127.0.0.1", port=port, user="root", password="",
                           database="doltdb", autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
    finally:
        conn.close()


def test_dolt_fingerprint_sees_an_in_place_rewrite(dolt_server_seeded):
    # update_drawer rewrites a row in place, so a drawer count can't see it.
    port = dolt_server_seeded.port
    before = dolt_fingerprint(port=port)
    assert dolt_fingerprint(port=port) == before
    assert {t: v["rows"] for t, v in before.items() if t != "db_hash"} == {
        "drawers": 2, "kg_triples": 1, "tunnels": 1, "drawer_tags": 1}
    _dolt_exec(port, "UPDATE drawers SET text = 'rewritten' WHERE id = 'dr1'")
    try:
        after = dolt_fingerprint(port=port)
    finally:
        _dolt_exec(port, "UPDATE drawers SET text = 'first' WHERE id = 'dr1'")
    assert after["drawers"]["rows"] == before["drawers"]["rows"]
    assert after["drawers"]["hash"] != before["drawers"]["hash"]
    assert after["db_hash"] != before["db_hash"]
    assert after["kg_triples"] == before["kg_triples"]
    assert dolt_fingerprint(port=port) == before


def test_count_dolt_prints_one_sorted_json_line(dolt_server_seeded, capsys):
    # The runbook compares two of these lines verbatim.
    assert main(["--count-dolt", "--dolt-port", str(dolt_server_seeded.port)]) == 0
    out = capsys.readouterr().out
    fp = dolt_fingerprint(port=dolt_server_seeded.port)
    assert out == json.dumps(fp, sort_keys=True) + "\n"
