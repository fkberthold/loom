#!/usr/bin/env bash
# Tests for memory-server/deploy/mempalace-backup.sh (loom-ypa8).
# Uses temp dirs and a fake sqlite3 on PATH. Never touches ~/.mempalace.

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="$LOOM_ROOT/memory-server/deploy/mempalace-backup.sh"

PASS=0
FAIL=0
ok()  { PASS=$((PASS + 1)); echo "PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL: $1"; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Fake sqlite3: handles `sqlite3 <file> ".backup <dest>"` by copying.
mkdir -p "$TMP/bin"
cat > "$TMP/bin/sqlite3" <<'EOF'
#!/usr/bin/env bash
src="$1"
cmd="$2"
dest="${cmd#.backup }"
[ -f "$src" ] || exit 1
grep -q BROKEN "$src" && exit 1
cp "$src" "$dest"
EOF
chmod +x "$TMP/bin/sqlite3"

PALACE="$TMP/palace"
ARCHIVE="$TMP/archive"
mkdir -p "$PALACE" "$ARCHIVE"
echo "kg" > "$PALACE/knowledge_graph.sqlite3"
echo "exact" > "$PALACE/sqlite_exact.sqlite3"
echo "wal" > "$PALACE/knowledge_graph.sqlite3-wal"

run() {
  PATH="$TMP/bin:$PATH" PALACE_DIR="$PALACE" ARCHIVE_DIR="$ARCHIVE" \
    BACKUP_DATE="$1" bash "$SCRIPT" </dev/null >/dev/null 2>&1
}

# 1. Snapshot lands in a dated dir with both sqlite files.
run 2026-12-01
if [ -f "$ARCHIVE/palace-2026-12-01/knowledge_graph.sqlite3" ] &&
   [ -f "$ARCHIVE/palace-2026-12-01/sqlite_exact.sqlite3" ]; then
  ok "snapshot copies each sqlite file"
else
  bad "snapshot copies each sqlite file"
fi

# 2. WAL sidecars are not copied as snapshots.
if [ ! -e "$ARCHIVE/palace-2026-12-01/knowledge_graph.sqlite3-wal" ]; then
  ok "wal file is skipped"
else
  bad "wal file is skipped"
fi

# 3. Rotation keeps 7 and drops the oldest. Unrelated dirs survive.
mkdir -p "$ARCHIVE/2026-11-26" "$ARCHIVE/other"
for d in 02 03 04 05 06 07 08 09; do run "2026-12-$d"; done
count="$(find "$ARCHIVE" -maxdepth 1 -type d -name 'palace-????-??-??' | wc -l)"
if [ "$count" -eq 7 ]; then ok "keeps 7 snapshots"; else bad "keeps 7 snapshots (got $count)"; fi
if [ ! -d "$ARCHIVE/palace-2026-12-01" ] && [ ! -d "$ARCHIVE/palace-2026-12-02" ] &&
   [ -d "$ARCHIVE/palace-2026-12-03" ] && [ -d "$ARCHIVE/palace-2026-12-09" ]; then
  ok "removes the oldest first"
else
  bad "removes the oldest first"
fi
if [ -d "$ARCHIVE/2026-11-26" ] && [ -d "$ARCHIVE/other" ]; then
  ok "leaves unrelated archive dirs alone"
else
  bad "leaves unrelated archive dirs alone"
fi

# 4. A failing backup exits nonzero, leaves no partial dir, and skips rotation.
echo BROKEN > "$PALACE/sqlite_exact.sqlite3"
if run 2026-12-10; then
  bad "failed backup exits nonzero"
else
  ok "failed backup exits nonzero"
fi
if [ ! -d "$ARCHIVE/palace-2026-12-10" ]; then ok "no partial dir after failure"; else bad "no partial dir after failure"; fi
count="$(find "$ARCHIVE" -maxdepth 1 -type d -name 'palace-????-??-??' | wc -l)"
if [ "$count" -eq 7 ]; then ok "failure skips rotation"; else bad "failure skips rotation (got $count)"; fi

# 5. Missing palace dir fails.
if PATH="$TMP/bin:$PATH" PALACE_DIR="$TMP/nope" ARCHIVE_DIR="$ARCHIVE" BACKUP_DATE=2026-12-11 \
   bash "$SCRIPT" </dev/null >/dev/null 2>&1; then
  bad "missing palace dir fails"
else
  ok "missing palace dir fails"
fi

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
