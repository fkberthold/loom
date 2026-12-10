"""loom-dbva: fold short tail chunks in a live palace into the chunk before."""
from migrate_upstream.rechunk import apply_plan, plan_tails
from migrate_upstream.shape import MIN_TAIL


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
