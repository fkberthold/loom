#!/usr/bin/env bash
# Tests for memory-server/deploy/mempalace-backup.sh (loom-ypa8).
# Uses temp dirs and small real sqlite files. Never touches ~/.mempalace.

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$LOOM_ROOT/memory-server/deploy/mempalace-backup.sh"

PASS=0
FAIL=0
ok()  { PASS=$((PASS + 1)); echo "PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL: $1"; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

mkdb() {
  python3 -I -c '
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
c.execute("create table t (v text)")
c.execute("insert into t values (?)", (sys.argv[2],))
c.commit()
c.close()
' "$1" "$2"
}

readdb() {
  python3 -I -c '
import sqlite3, sys
print(sqlite3.connect(sys.argv[1]).execute("select v from t").fetchone()[0])
' "$1"
}

PALACE="$TMP/palace"
ARCHIVE="$TMP/archive"
mkdir -p "$PALACE" "$ARCHIVE"
mkdb "$PALACE/knowledge_graph.sqlite3" kg
mkdb "$PALACE/sqlite_exact.sqlite3" exact
echo "wal" > "$PALACE/knowledge_graph.sqlite3-wal"
echo "{}" > "$PALACE/replica.json"

run() {
  PALACE_DIR="$PALACE" ARCHIVE_DIR="$ARCHIVE" BACKUP_DATE="$1" \
    bash "$SCRIPT" </dev/null >/dev/null 2>&1
}

count_snaps() {
  find "$ARCHIVE" -maxdepth 1 -type d \
    -name 'palace-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' | wc -l
}

# 1. Snapshot lands in a dated dir, readable, with the right content.
run 2026-12-01
if [ "$(readdb "$ARCHIVE/palace-2026-12-01/knowledge_graph.sqlite3" 2>/dev/null)" = kg ] &&
   [ "$(readdb "$ARCHIVE/palace-2026-12-01/sqlite_exact.sqlite3" 2>/dev/null)" = exact ]; then
  ok "snapshot copies each sqlite file with its content"
else
  bad "snapshot copies each sqlite file with its content"
fi

# 2. Non-sqlite files are skipped.
if [ ! -e "$ARCHIVE/palace-2026-12-01/knowledge_graph.sqlite3-wal" ] &&
   [ ! -e "$ARCHIVE/palace-2026-12-01/replica.json" ]; then
  ok "wal and other non-sqlite files are skipped"
else
  bad "wal and other non-sqlite files are skipped"
fi

# 3. Rotation keeps 7 and drops the oldest. Unrelated dirs survive.
mkdir -p "$ARCHIVE/2026-11-26" "$ARCHIVE/other" "$ARCHIVE/palace-notes" "$ARCHIVE/palace-9999-99-99x"
for d in 02 03 04 05 06 07 08 09; do run "2026-12-$d"; done
count="$(count_snaps)"
if [ "$count" -eq 7 ]; then ok "keeps 7 snapshots"; else bad "keeps 7 snapshots (got $count)"; fi
if [ ! -d "$ARCHIVE/palace-2026-12-01" ] && [ ! -d "$ARCHIVE/palace-2026-12-02" ] &&
   [ -d "$ARCHIVE/palace-2026-12-03" ] && [ -d "$ARCHIVE/palace-2026-12-09" ]; then
  ok "removes the oldest first"
else
  bad "removes the oldest first"
fi
if [ -d "$ARCHIVE/2026-11-26" ] && [ -d "$ARCHIVE/other" ] &&
   [ -d "$ARCHIVE/palace-notes" ] && [ -d "$ARCHIVE/palace-9999-99-99x" ]; then
  ok "leaves unrelated archive dirs alone"
else
  bad "leaves unrelated archive dirs alone"
fi

# 4. A failing backup exits nonzero, leaves no partial dir, skips rotation.
echo "not a database" > "$PALACE/sqlite_exact.sqlite3"
if run 2026-12-10; then
  bad "failed backup exits nonzero"
else
  ok "failed backup exits nonzero"
fi
if [ ! -d "$ARCHIVE/palace-2026-12-10" ] && [ ! -d "$ARCHIVE/palace-2026-12-10.tmp" ]; then
  ok "no partial dir after failure"
else
  bad "no partial dir after failure"
fi
count="$(count_snaps)"
if [ "$count" -eq 7 ]; then ok "failure skips rotation"; else bad "failure skips rotation (got $count)"; fi

# 5. A failed rerun on the same day keeps the good snapshot.
rm "$PALACE/sqlite_exact.sqlite3"
mkdb "$PALACE/sqlite_exact.sqlite3" exact
run 2026-12-11
echo "not a database" > "$PALACE/sqlite_exact.sqlite3"
if run 2026-12-11; then
  bad "same-day failed rerun exits nonzero"
else
  ok "same-day failed rerun exits nonzero"
fi
if [ "$(readdb "$ARCHIVE/palace-2026-12-11/knowledge_graph.sqlite3" 2>/dev/null)" = kg ] &&
   [ "$(readdb "$ARCHIVE/palace-2026-12-11/sqlite_exact.sqlite3" 2>/dev/null)" = exact ]; then
  ok "same-day failed rerun keeps the good snapshot"
else
  bad "same-day failed rerun keeps the good snapshot"
fi

# 6. Missing palace dir fails.
if PALACE_DIR="$TMP/nope" ARCHIVE_DIR="$ARCHIVE" BACKUP_DATE=2026-12-12 \
   bash "$SCRIPT" </dev/null >/dev/null 2>&1; then
  bad "missing palace dir fails"
else
  ok "missing palace dir fails"
fi

# 7. KEEP must be an integer >= 1. Exit 2, nothing removed or created.
before="$(count_snaps)"
for k in 0 abc -1 ""; do
  PALACE_DIR="$PALACE" ARCHIVE_DIR="$ARCHIVE" BACKUP_DATE=2026-12-13 KEEP="$k" \
    bash "$SCRIPT" </dev/null >/dev/null 2>&1
  rc=$?
  if [ "$rc" -eq 2 ]; then ok "KEEP='$k' exits 2"; else bad "KEEP='$k' exits 2 (got $rc)"; fi
done
if [ "$(count_snaps)" -eq "$before" ] && [ ! -e "$ARCHIVE/palace-2026-12-13" ] &&
   [ ! -e "$ARCHIVE/palace-2026-12-13.tmp" ]; then
  ok "bad KEEP removes and creates nothing"
else
  bad "bad KEEP removes and creates nothing"
fi

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
