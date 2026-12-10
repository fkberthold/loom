"""Fold short tail chunks in a live upstream palace (loom-dbva).

A chunked drawer whose last chunk is under MIN_TAIL characters gets its last
two chunks rewritten: the tail folds into the chunk before it and the join
splits again into two halves (shape.rebalance_tail). Both chunk ids, the
parent id, every metadata field and the drawer's joined text stay the same.
No row is added or deleted. The two rewritten chunks are re-embedded by the
palace's own write path, which also keeps the FTS index in step.

Writes go through MemPalace's collection API, so embedding, FTS and the
write generation all follow upstream's own path. The hub holds the palace's
writer lock for as long as it runs, so --apply needs the hub stopped. A dry
run reads sqlite read-only and works with the hub up.

Usage (uv tool Python, same as load.py):

    python -m migrate_upstream.rechunk --palace <dir>            # dry run
    python -m migrate_upstream.rechunk --palace <dir> --apply
"""
import argparse
import collections
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from .shape import MIN_TAIL, rebalance_tail

BATCH = 25


def plan_tails(rows, min_tail=MIN_TAIL):
    """rows: iterable of (id, document, metadata). Returns (plan, stats)."""
    stats = collections.Counter()
    groups = collections.defaultdict(list)
    for rid, doc, meta in rows:
        pid = (meta or {}).get("parent_drawer_id")
        if pid:
            groups[pid].append((meta.get("chunk_index"), rid, doc or ""))
    plan = []
    for pid, chunks in sorted(groups.items()):
        if len(chunks) < 2:
            continue
        chunks.sort(key=lambda c: (c[0] is None, c[0]))
        tail_idx, tail_id, tail_doc = chunks[-1]
        if len(tail_doc) >= min_tail:
            continue
        expected = [(i, f"{pid}_chunk_{i:06d}") for i in range(len(chunks))]
        if [(c[0], c[1]) for c in chunks] != expected:
            # A gap or an odd id. Leave it alone and count it.
            stats["skipped_gap"] += 1
            continue
        _, prev_id, prev_doc = chunks[-2]
        prev_new, tail_new = rebalance_tail(prev_doc, tail_doc, min_tail)
        stats["tails"] += 1
        plan.append({"parent": pid, "prev_id": prev_id, "tail_id": tail_id,
                     "prev_old": prev_doc, "tail_old": tail_doc,
                     "prev_new": prev_new, "tail_new": tail_new})
    return plan, stats


def apply_plan(col, plan, dry_run=False, batch=BATCH, log=None):
    """Rewrite each planned pair whose stored text still matches the plan."""
    stats = collections.Counter()
    for start in range(0, len(plan), batch):
        part = plan[start:start + batch]
        ids = [i for p in part for i in (p["prev_id"], p["tail_id"])]
        got = col.get(ids=ids, include=["documents"])
        now = dict(zip(got.ids, got.documents))
        todo = []
        for p in part:
            if (now.get(p["prev_id"]) != p["prev_old"]
                    or now.get(p["tail_id"]) != p["tail_old"]):
                stats["skipped_changed"] += 1
                continue
            todo.append(p)
        if dry_run:
            stats["would_rewrite"] += len(todo)
            continue
        if todo:
            col.update(ids=[i for p in todo for i in (p["prev_id"], p["tail_id"])],
                       documents=[d for p in todo for d in (p["prev_new"], p["tail_new"])])
            stats["rewritten"] += len(todo)
        if log:
            log(f"{start + len(part)}/{len(plan)} pairs checked, {stats['rewritten']} rewritten")
    return stats


def read_rows(palace: Path):
    """Read the drawer collection read-only, straight from sqlite."""
    db = palace / "sqlite_exact.sqlite3"
    con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=10)
    try:
        cid = con.execute(
            "select id from collections where name = 'mempalace_drawers'").fetchone()[0]
        for rid, doc, meta in con.execute(
                "select id, document, metadata_json from documents where collection_id = ?",
                (cid,)):
            yield rid, doc, json.loads(meta)
    finally:
        con.close()


class ReadOnlyDrawers:
    """Just enough of a collection for a dry run, without the palace lock.

    The hub holds the palace's writer lock for as long as it runs, so a dry
    run can't open the collection the normal way while the hub is up.
    """

    def __init__(self, palace: Path):
        db = palace / "sqlite_exact.sqlite3"
        self.con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=10)
        self.cid = self.con.execute(
            "select id from collections where name = 'mempalace_drawers'").fetchone()[0]

    def get(self, ids, include):
        marks = ",".join("?" for _ in ids)
        rows = self.con.execute(
            f"select id, document from documents where collection_id = ? and id in ({marks})",
            (self.cid, *ids)).fetchall()
        return type("Got", (), {"ids": [r[0] for r in rows],
                                "documents": [r[1] for r in rows]})()


HUB_UNIT = "mempalace-hub.service"


def hub_active(run=subprocess.run) -> bool:
    """True when systemd reports the hub active, or when we can't tell."""
    try:
        out = run(["systemctl", "--user", "is-active", HUB_UNIT],
                  capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return True
    return out.stdout.strip() not in ("inactive", "failed")


def snapshot(palace: Path, dest: Path) -> None:
    """Copy each sqlite file in ``palace`` to a new ``dest`` with sqlite's backup API.

    The same method as deploy/mempalace-backup.sh. Sidecars like -wal files
    and replica.json are left out, since a copy beside a live database would
    give an inconsistent set.
    """
    dest.mkdir(parents=True)
    for src in sorted(list(palace.glob("*.sqlite3")) + list(palace.glob("*.sqlite"))):
        s = sqlite3.connect(src.as_uri() + "?mode=ro", uri=True, timeout=10)
        d = sqlite3.connect(dest / src.name)
        try:
            s.backup(d)
        finally:
            d.close()
            s.close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--palace", required=True, type=Path)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--min-tail", type=int, default=MIN_TAIL)
    p.add_argument("--snapshot-dir", type=Path,
                   help="where --apply copies the sqlite files first "
                        "(default ~/memory-archive/pre-rechunk-<UTC time>)")
    a = p.parse_args(argv)
    plan, stats = plan_tails(read_rows(a.palace), a.min_tail)
    print(f"plan: {stats['tails']} tails to fold, {stats['skipped_gap']} groups skipped for gaps")
    if not plan:
        return 0
    if a.apply:
        # The hub holds the palace's writer lock while it runs, and a write
        # under a running hub is the case this guard exists to stop.
        if hub_active():
            print(f"refusing --apply: {HUB_UNIT} is running or its state is unknown. "
                  f"Stop it with `systemctl --user stop {HUB_UNIT}` and retry.",
                  file=sys.stderr)
            return 2
        dest = a.snapshot_dir or Path.home() / "memory-archive" / (
            "pre-rechunk-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
        snapshot(a.palace, dest)
        print(f"snapshot: {dest}")
        from .load import _pin
        _pin("sqlite_exact", "minilm")
        from mempalace.palace import get_collection
        col = get_collection(str(a.palace), create=False, backend="sqlite_exact")
    else:
        col = ReadOnlyDrawers(a.palace)
    t0 = time.time()
    out = apply_plan(col, plan, dry_run=not a.apply,
                     log=lambda m: print(f"[{time.time() - t0:.0f}s] {m}", flush=True))
    print("result:", dict(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
