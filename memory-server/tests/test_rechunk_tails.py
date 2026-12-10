"""loom-dbva: fold short tail chunks in a live palace into the chunk before."""
import json
import sqlite3

from migrate_upstream import rechunk
from migrate_upstream.rechunk import apply_plan, plan_tails
from migrate_upstream.shape import MIN_TAIL


def make_palace(tmp_path):
    palace = tmp_path / "palace"
    palace.mkdir()
    con = sqlite3.connect(palace / "sqlite_exact.sqlite3")
    con.execute("create table collections (id integer primary key, name text)")
    con.execute("create table documents (collection_id int, id text, document text,"
                " metadata_json text)")
    con.execute("insert into collections values (1, 'mempalace_drawers')")
    for rid, doc, meta in rows_fixture():
        con.execute("insert into documents values (1, ?, ?, ?)", (rid, doc, json.dumps(meta)))
    con.commit()
    con.close()
    return palace


def test_apply_refuses_while_the_hub_runs(tmp_path, monkeypatch, capsys):
    palace = make_palace(tmp_path)
    monkeypatch.setattr(rechunk, "hub_active", lambda: True)
    snaps = []
    monkeypatch.setattr(rechunk, "snapshot", lambda *a: snaps.append(a))
    rc = rechunk.main(["--palace", str(palace), "--apply",
                       "--snapshot-dir", str(tmp_path / "snap")])
    assert rc == 2 and snaps == []
    assert "mempalace-hub" in capsys.readouterr().err


def test_hub_active_reads_systemctl():
    class Done:
        def __init__(self, out):
            self.stdout = out
    assert rechunk.hub_active(run=lambda *a, **k: Done("active\n")) is True
    assert rechunk.hub_active(run=lambda *a, **k: Done("inactive\n")) is False

    def boom(*a, **k):
        raise OSError("no systemctl")
    # No systemctl means no way to know, so treat the hub as running.
    assert rechunk.hub_active(run=boom) is True


def test_snapshot_copies_each_sqlite_file(tmp_path):
    palace = make_palace(tmp_path)
    (palace / "replica.json").write_text("{}")
    dest = tmp_path / "snap"
    rechunk.snapshot(palace, dest)
    assert sorted(p.name for p in dest.iterdir()) == ["sqlite_exact.sqlite3"]
    con = sqlite3.connect(dest / "sqlite_exact.sqlite3")
    assert con.execute("pragma quick_check").fetchone()[0] == "ok"
    assert con.execute("select count(*) from documents").fetchone()[0] == len(rows_fixture())


def test_snapshot_refuses_an_existing_dir(tmp_path):
    palace = make_palace(tmp_path)
    dest = tmp_path / "snap"
    dest.mkdir()
    try:
        rechunk.snapshot(palace, dest)
    except FileExistsError:
        return
    raise AssertionError("snapshot wrote into an existing dir")


def chunk(pid, idx, text, **meta):
    m = {"parent_drawer_id": pid, "chunk_index": idx, "wing": "loom", "room": "r"}
    m.update(meta)
    return (f"{pid}_chunk_{idx:06d}", text, m)


def rows_fixture():
    return [
        chunk("drawer_a", 0, "a" * 800),
        chunk("drawer_a", 1, "b" * 800),
        chunk("drawer_a", 2, "tail"),
        chunk("drawer_b", 0, "c" * 800),
        chunk("drawer_b", 1, "d" * 150),
        ("drawer_single", "tiny", {"wing": "loom", "room": "r", "chunk_index": 0}),
        chunk("drawer_gap", 0, "e" * 800),
        chunk("drawer_gap", 2, "t"),
        chunk("drawer_lone", 0, "x"),
    ]


def test_plan_folds_only_a_short_last_chunk():
    plan, stats = plan_tails(rows_fixture())
    assert [(p["prev_id"], p["tail_id"]) for p in plan] == [
        ("drawer_a_chunk_000001", "drawer_a_chunk_000002")]
    p = plan[0]
    assert p["prev_new"] + p["tail_new"] == "b" * 800 + "tail"
    assert len(p["tail_new"]) >= MIN_TAIL and len(p["prev_new"]) <= 800
    assert stats["tails"] == 1 and stats["skipped_gap"] == 1


def test_plan_ignores_single_rows_and_one_chunk_groups():
    plan, stats = plan_tails(rows_fixture())
    ids = {p["tail_id"] for p in plan}
    assert "drawer_single" not in ids and "drawer_lone_chunk_000000" not in ids


class FakeCol:
    def __init__(self, rows):
        self.docs = {i: d for i, d, _ in rows}
        self.updates = []

    def get(self, ids, include):
        class R:
            pass
        r = R()
        r.ids = [i for i in ids if i in self.docs]
        r.documents = [self.docs[i] for i in r.ids]
        return r

    def update(self, ids, documents):
        self.updates.append(list(ids))
        for i, d in zip(ids, documents):
            self.docs[i] = d


def test_apply_rewrites_both_chunks_and_keeps_the_text():
    rows = rows_fixture()
    col = FakeCol(rows)
    plan, _ = plan_tails(rows)
    stats = apply_plan(col, plan)
    assert stats["rewritten"] == 1
    assert col.docs["drawer_a_chunk_000001"] + col.docs["drawer_a_chunk_000002"] == "b" * 800 + "tail"
    assert len(col.docs) == len(rows)


def test_apply_skips_a_pair_that_changed_since_the_plan():
    rows = rows_fixture()
    col = FakeCol(rows)
    plan, _ = plan_tails(rows)
    col.docs["drawer_a_chunk_000002"] = "edited"
    stats = apply_plan(col, plan)
    assert stats["rewritten"] == 0 and stats["skipped_changed"] == 1
    assert col.updates == []


def test_dry_run_writes_nothing():
    rows = rows_fixture()
    col = FakeCol(rows)
    plan, _ = plan_tails(rows)
    stats = apply_plan(col, plan, dry_run=True)
    assert col.updates == [] and stats["would_rewrite"] == 1
