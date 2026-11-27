#!/usr/bin/env bash
# Fixture tests for hooks/bd-close-capture.sh.
#
# Covers loom-8vb (Bug A: regex captures --reason content, Bug B: hook
# performs no real verification at all), loom-b20, loom-2t7, loom-8sd3,
# loom-oq0s, loom-lwg4, loom-b76s, loom-efrx, loom-84nx and loom-gp78.
#
# Locked design: drawer_loom_decisions_2fbf2d5f4c0f5e50ab84e628.
#
# STORE FIXTURE (loom-gp78). The hook reads the upstream MemPalace palace:
# sqlite_exact.sqlite3 for drawers and diary entries, knowledge_graph.sqlite3
# for triples. This file builds a FIXTURE PALACE under a temp dir with the
# same schema as the live files (copied from their .schema, see the DDL in
# the fixture script below), seeds it per case, and points the hook at it
# with LOOM_PALACE_PATH. It needs no Dolt, no pymysql, no mempalace package
# and no network, so nothing skips.
#
# MEMPALACE_CONFIG_DIR is exported to an empty temp dir for the whole run,
# so a hook call that forgets LOOM_PALACE_PATH reports UNVERIFIABLE instead
# of reading the real palace.
#
# The previous fixture was an ephemeral database on the live Dolt
# sql-server (loom-b76s), and before that a ChromaDB sqlite. Both stores
# are retired.
#
# Injection points used by the tests:
#   LOOM_PALACE_PATH      the palace directory the hook reads
#   MEMPALACE_CONFIG_DIR  where the hook looks for config.json
#   BD_BIN                bd binary (default: bd)
#
# Run:  bash lib/tests/bd-close-capture.test.sh

set -uo pipefail

LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HOOK="$LOOM_ROOT/hooks/bd-close-capture.sh"

# Lib ladder (loom-8ztk): make the hook under test load THIS checkout's
# lib/, not the installed symlinks into MAIN. Without it a worktree run
# silently verifies MAIN's helpers.
export LOOM_TEST_LIB_DIR="$LOOM_ROOT/lib"

passed=0
failed=0

pass() { echo "  PASS: $1"; passed=$((passed + 1)); }
fail() { echo "  FAIL: $1"; failed=$((failed + 1)); [ -n "${2:-}" ] && echo "$2" | sed 's/^/    /'; }

TMP_ROOT=$(mktemp -d)
PALACE="$TMP_ROOT/palace"
MISSING_PALACE="$TMP_ROOT/no-such-palace"
FIX="$TMP_ROOT/palace_fixture.py"
HOLD_PID=""

# No hook call in this file may fall through to the real config, or to a
# palace named in the caller's environment.
export MEMPALACE_CONFIG_DIR="$TMP_ROOT/no-config"
unset LOOM_PALACE_PATH MEMPALACE_PALACE_PATH MEMPALACE_PALACE MEMPAL_PALACE_PATH

# ---------------------------------------------------------------------------
# Fixture palace
# ---------------------------------------------------------------------------
#
# The DDL below is the live schema as `.schema` printed it on 2026-11-27,
# read once with mode=ro from /home/fkberthold/.mempalace/loom/palace. It
# matches upstream's own CREATE statements in
# mempalace/backends/sqlite_exact.py (_init_schema, _ensure_locus_columns)
# and mempalace/knowledge_graph.py (_init_db). Both files are WAL mode, as
# the live ones are, so a clean close leaves no -wal or -shm behind. That
# is the state that makes a plain mode=ro open create files, which section
# 18 pins.

cat > "$FIX" <<'PY'
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata

EXACT_DDL = """
PRAGMA journal_mode=WAL;
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    dimension INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE documents (
    collection_id INTEGER NOT NULL,
    id TEXT NOT NULL,
    document TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    embedding BLOB NOT NULL,
    dim INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    wing TEXT GENERATED ALWAYS AS (json_extract(metadata_json, '$.wing')) VIRTUAL,
    room TEXT GENERATED ALWAYS AS (json_extract(metadata_json, '$.room')) VIRTUAL,
    hall TEXT GENERATED ALWAYS AS (json_extract(metadata_json, '$.hall')) VIRTUAL,
    PRIMARY KEY (collection_id, id),
    FOREIGN KEY(collection_id) REFERENCES collections(id) ON DELETE CASCADE
);
CREATE INDEX idx_documents_collection
    ON documents(collection_id);
CREATE INDEX idx_documents_coll_wing_room_hall
    ON documents(collection_id, wing, room, hall);
CREATE INDEX idx_documents_coll_source_file
    ON documents(collection_id, (json_extract(metadata_json, '$.source_file')));
CREATE INDEX idx_documents_coll_filed_at
    ON documents(collection_id, (json_extract(metadata_json, '$.filed_at')), id);
CREATE INDEX idx_documents_coll_wing_filed_at
    ON documents(collection_id, wing, (json_extract(metadata_json, '$.filed_at')), id);
"""

FTS_DDL = (
    "CREATE VIRTUAL TABLE docs_fts "
    "USING fts5(collection_id UNINDEXED, doc_id UNINDEXED, document)"
)

KG_DDL = """
PRAGMA journal_mode=WAL;
CREATE TABLE entities (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT DEFAULT 'unknown',
    properties TEXT DEFAULT '{}',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE triples (
    id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object TEXT NOT NULL,
    valid_from TEXT,
    valid_to TEXT,
    confidence REAL DEFAULT 1.0,
    source_closet TEXT,
    source_file TEXT,
    source_drawer_id TEXT,
    adapter_name TEXT,
    extracted_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (subject) REFERENCES entities(id),
    FOREIGN KEY (object) REFERENCES entities(id)
);
CREATE INDEX idx_triples_subject ON triples(subject);
CREATE INDEX idx_triples_object ON triples(object);
CREATE INDEX idx_triples_predicate ON triples(predicate);
CREATE INDEX idx_triples_valid ON triples(valid_from, valid_to);
"""

NOW = "2026-11-27T00:00:00.000000+00:00"


def exact(palace):
    return os.path.join(palace, "sqlite_exact.sqlite3")


def kg(palace):
    return os.path.join(palace, "knowledge_graph.sqlite3")


def entity_id_for_name(name):
    # Upstream mempalace/knowledge_graph.py entity_id_for_name: an
    # underscore in a name is stored as %5F in the id.
    text = unicodedata.normalize("NFC", name or "").lower().strip()
    text = re.sub(r"\s+", " ", text)
    return text.replace("%", "%25").replace("_", "%5F").replace(" ", "_")


def cmd_init(palace):
    os.makedirs(palace, exist_ok=True)
    con = sqlite3.connect(exact(palace))
    con.executescript(EXACT_DDL)
    try:
        con.execute(FTS_DDL)
    except sqlite3.OperationalError:
        pass
    con.executemany(
        "INSERT INTO collections (name, dimension, created_at) VALUES (?, 384, ?)",
        [("mempalace_drawers", NOW), ("mempalace_closets", NOW)],
    )
    con.commit()
    con.close()
    con = sqlite3.connect(kg(palace))
    con.executescript(KG_DDL)
    con.commit()
    con.close()


def insert_drawer(con, did, wing, room, title, text, collection="mempalace_drawers"):
    cid = con.execute("SELECT id FROM collections WHERE name = ?", (collection,)).fetchone()[0]
    meta = {
        "added_by": "fixture", "agent": "fixture", "chunk_index": 0,
        "filed_at": NOW, "last_modified": NOW, "room": room,
        "source_file": "", "title": title, "wing": wing,
    }
    con.execute(
        "INSERT INTO documents (collection_id, id, document, metadata_json, "
        "embedding, dim, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 384, ?, ?)",
        (cid, did, text, json.dumps(meta), bytes(384 * 4), NOW, NOW),
    )


def cmd_drawer(palace, did, wing, room, title, text, collection="mempalace_drawers"):
    con = sqlite3.connect(exact(palace))
    insert_drawer(con, did, wing, room, title, text, collection)
    con.commit()
    con.close()


def cmd_triple(palace, subject, predicate, obj, source_closet="", source_drawer_id=""):
    # Upstream-shaped: subject and object are entity ids, names live in
    # entities, the same way KnowledgeGraph.add_triple writes them.
    con = sqlite3.connect(kg(palace))
    sid, oid = entity_id_for_name(subject), entity_id_for_name(obj)
    con.execute("INSERT OR IGNORE INTO entities (id, name) VALUES (?, ?)", (sid, subject))
    con.execute("INSERT OR IGNORE INTO entities (id, name) VALUES (?, ?)", (oid, obj))
    con.execute(
        "INSERT INTO triples (id, subject, predicate, object, source_closet, "
        "source_drawer_id) VALUES (?, ?, ?, ?, ?, ?)",
        ("t_%d" % time.time_ns(), sid, predicate, oid,
         source_closet or None, source_drawer_id or None),
    )
    con.commit()
    con.close()


def cmd_triple_raw(palace, sid, predicate, oid):
    # Legacy-shaped: ids stored verbatim, an underscore kept as it was.
    con = sqlite3.connect(kg(palace))
    con.execute("INSERT OR IGNORE INTO entities (id, name) VALUES (?, ?)", (sid, sid))
    con.execute("INSERT OR IGNORE INTO entities (id, name) VALUES (?, ?)", (oid, oid))
    con.execute(
        "INSERT INTO triples (id, subject, predicate, object) VALUES (?, ?, ?, ?)",
        ("t_%d" % time.time_ns(), sid, predicate, oid),
    )
    con.commit()
    con.close()


def cmd_snap(palace):
    # Name, size and nanosecond mtime of the palace dir and every entry.
    st = os.stat(palace)
    print(f". {st.st_mtime_ns}")
    for name in sorted(os.listdir(palace)):
        st = os.stat(os.path.join(palace, name))
        print(f"{name} {st.st_size} {st.st_mtime_ns}")


def cmd_hold(palace, ready, stop, did, wing, room, title, text):
    # A live writer: commit a drawer into the WAL, never checkpoint, and
    # keep the connection open until the test drops the stop file. While
    # it runs, -wal and -shm both exist and the row lives ONLY in the WAL.
    con = sqlite3.connect(exact(palace))
    con.execute("PRAGMA wal_autocheckpoint=0")
    insert_drawer(con, did, wing, room, title, text)
    con.commit()
    with open(ready, "w") as fh:
        fh.write("ready\n")
    deadline = time.time() + 60
    while not os.path.exists(stop) and time.time() < deadline:
        time.sleep(0.05)
    con.close()


cmd, args = sys.argv[1], sys.argv[2:]
{
    "init": cmd_init,
    "drawer": cmd_drawer,
    "triple": cmd_triple,
    "triple-raw": cmd_triple_raw,
    "snap": cmd_snap,
    "hold": cmd_hold,
}[cmd](*args)
PY

palace_reset() {
  rm -rf "$PALACE"
  python3 -I "$FIX" init "$PALACE"
}
# A second fixture palace at any path, holding one loom-8vb drawer.
palace_at_with_evidence() {
  rm -rf "$1"
  python3 -I "$FIX" init "$1"
  python3 -I "$FIX" drawer "$1" "drawer_loom_decisions_9090909090909090abcd9090" \
    loom decisions "gate" "loom-8vb captured."
}
palace_add_drawer() { python3 -I "$FIX" drawer "$PALACE" "$@"; }      # id wing room title text [collection]
palace_add_triple() { python3 -I "$FIX" triple "$PALACE" "$@"; }      # subject predicate object [source_closet] [source_drawer_id]
palace_add_triple_raw() { python3 -I "$FIX" triple-raw "$PALACE" "$@"; }  # subject_id predicate object_id
palace_snap() { python3 -I "$FIX" snap "$PALACE"; }

# ---------------------------------------------------------------------------
# Non-store fixtures
# ---------------------------------------------------------------------------

mk_proj_full() {
  local dir; dir=$(mktemp -d)
  mkdir -p "$dir/.claude"
  echo '{"v":1,"mode":"full"}' > "$dir/.claude/workflow.json"
  echo "$dir"
}

# Make a project dir with a CONTROLLED directory basename (loom-lwg4).
# The repo-directory name is the second rung of the wing-candidate chain,
# so a fixture that exercises it needs to own its own basename, which
# `mktemp -d` doesn't give. `git init` makes the repo-root resolution
# deterministic rather than depending on whether /tmp happens to sit
# inside someone's checkout.
mk_proj_named() {
  local name="$1"
  local base; base=$(mktemp -d)
  local dir="$base/$name"
  mkdir -p "$dir/.claude"
  echo '{"v":1,"mode":"full"}' > "$dir/.claude/workflow.json"
  git -C "$dir" init -q >/dev/null 2>&1 || true
  echo "$dir"
}

# Fixture bd binary that emits canned `bd memories` output.
mk_bd_stub() {
  local memories_text="$1"
  local f; f=$(mktemp)
  cat > "$f" <<EOF
#!/usr/bin/env bash
if [ "\$1" = "memories" ]; then
  printf '%s\n' "$memories_text"
  exit 0
fi
exit 0
EOF
  chmod +x "$f"
  echo "$f"
}

NULL_BD=$(mk_bd_stub "No memories matching")
PROJ=$(mk_proj_full)

cleanup() {
  if [ -n "$HOLD_PID" ]; then
    kill "$HOLD_PID" 2>/dev/null || true
    wait "$HOLD_PID" 2>/dev/null || true
  fi
  rm -rf "$TMP_ROOT" "$PROJ" "$NULL_BD"
}
trap cleanup EXIT

# ---------------------------------------------------------------------------
# Hook drivers
# ---------------------------------------------------------------------------

_payload() {
  printf '{"tool_name":"Bash","tool_input":{"command":%s}}' \
    "$(printf '%s' "$1" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')"
}

# Run against a palace dir (default: the fixture palace).
run_hook_at() {
  local palace="$1" proj="$2" cmd="$3"
  local bdb="${4:-$NULL_BD}"
  local force="${5:-}"
  local payload; payload=$(_payload "$cmd")
  if [ -n "$force" ]; then
    (cd "$proj" && BD_CLOSE_FORCE="$force" BD_BIN="$bdb" LOOM_PALACE_PATH="$palace" \
      bash "$HOOK" <<<"$payload" 2>&1)
  else
    (cd "$proj" && BD_BIN="$bdb" LOOM_PALACE_PATH="$palace" \
      bash "$HOOK" <<<"$payload" 2>&1)
  fi
}

run_hook() {  # proj cmd [bd] [force]
  run_hook_at "$PALACE" "$@"
}

# Run against a palace dir that doesn't exist, which is the UNVERIFIABLE
# path. Needs no fixture, so every caller runs unconditionally.
run_hook_missing() {  # proj cmd [bd] [force]
  run_hook_at "$MISSING_PALACE" "$@"
}

# Run with NO LOOM_PALACE_PATH, so the hook resolves the palace from
# config.json under the given MEMPALACE_CONFIG_DIR.
run_hook_cfg() {  # cfgdir proj cmd
  local cfg="$1" proj="$2" cmd="$3"
  local payload; payload=$(_payload "$cmd")
  (cd "$proj" && MEMPALACE_CONFIG_DIR="$cfg" BD_BIN="$NULL_BD" \
    bash "$HOOK" <<<"$payload" 2>&1)
}

# Run with arbitrary VAR=value assignments, for the palace-lookup rungs.
run_hook_env() {  # proj cmd VAR=value...
  local proj="$1" cmd="$2"; shift 2
  local payload; payload=$(_payload "$cmd")
  (cd "$proj" && env BD_BIN="$NULL_BD" "$@" bash "$HOOK" <<<"$payload" 2>&1)
}

# ===========================================================================
# PALACE-INDEPENDENT SECTIONS
# ===========================================================================
#
# The bead-ID parser, the bypass paths and the trigger guard all sit
# UPSTREAM of the palace, so they're exercised through the missing-palace
# path. The UNVERIFIABLE report names each bead it couldn't verify, which
# is the observation channel these sections grep.

# ---------------------------------------------------------------------------
# 1. Bug A — regex parses ONLY `bd close <ids...>`, ignores --reason
# ---------------------------------------------------------------------------

echo "==> 1. Bead-ID regex scope (Bug A fix)"

out=$(run_hook_missing "$PROJ" 'bd close liza_base-dab --reason "Wave 1: re-dispatch and rule-based follow-up landed"')
if echo "$out" | grep -qE 'liza_base-dab' && \
   ! echo "$out" | grep -qE 're-dispatch' && \
   ! echo "$out" | grep -qE 'rule-based' && \
   ! echo "$out" | grep -qE 'follow-up'; then
  pass "regex extracts only liza_base-dab, --reason content ignored"
else
  fail "regex still leaks --reason words" "$out"
fi

if echo "$out" | grep -qE 'liza_base-dab' && ! echo "$out" | grep -qE '\bbase-dab\b'; then
  pass "underscore-prefix bead ID preserved (liza_base-dab, not base-dab)"
else
  fail "underscore prefix dropped" "$out"
fi

out=$(run_hook_missing "$PROJ" 'bd close loom-8vb loom-2xh --reason "...real-issue and side-quest..."')
if echo "$out" | grep -qE 'loom-8vb' && echo "$out" | grep -qE 'loom-2xh' && \
   ! echo "$out" | grep -qE '\breal-issue\b' && ! echo "$out" | grep -qE '\bside-quest\b'; then
  pass "multi-bead close: both args extracted, --reason content ignored"
else
  fail "multi-bead extraction broken" "$out"
fi

out=$(run_hook_missing "$PROJ" 'bd close loom-8vb.4 --reason "..."')
if echo "$out" | grep -qE 'loom-8vb\.4'; then
  pass "sub-suffix bead ID (loom-8vb.4) extracted intact"
else
  fail "sub-suffix bead ID lost" "$out"
fi

out=$(run_hook_missing "$PROJ" 'bd close liza_base-abcd --reason "..."')
if echo "$out" | grep -qE 'liza_base-abcd'; then
  pass "4-char hash suffix (liza_base-abcd) extracted (loom-gcb)"
else
  fail "4-char hash suffix dropped, regex still {3} not {3,}" "$out"
fi

out=$(run_hook_missing "$PROJ" 'bd close hundred-acre-woods-bng --reason "..."')
if echo "$out" | grep -qE 'hundred-acre-woods-bng'; then
  pass "multi-hyphen prefix (hundred-acre-woods-bng) extracted (loom-2t7)"
else
  fail "multi-hyphen prefix dropped, regex still rejects hyphens" "$out"
fi

# ---------------------------------------------------------------------------
# 2. Bypass paths preserved (regression)
# ---------------------------------------------------------------------------

echo "==> 2. Bypass paths"

out=$(run_hook_missing "$PROJ" 'bd close loom-8vb --force'); rc=$?
if [ "$rc" -eq 0 ]; then pass "--force bypasses verification"; else fail "--force did not bypass (exit=$rc)" "$out"; fi

out=$(run_hook_missing "$PROJ" 'bd close loom-8vb' "$NULL_BD" "1"); rc=$?
if [ "$rc" -eq 0 ]; then pass "BD_CLOSE_FORCE=1 in the ENVIRONMENT bypasses"; else fail "BD_CLOSE_FORCE=1 did not bypass (exit=$rc)" "$out"; fi

LIGHT=$(mktemp -d); mkdir -p "$LIGHT/.claude"; echo '{"v":1,"mode":"light"}' > "$LIGHT/.claude/workflow.json"
out=$(run_hook_missing "$LIGHT" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then pass "mode=light bypasses verification"; else fail "mode=light did not bypass (exit=$rc)" "$out"; fi
rm -rf "$LIGHT"

out=$(echo '{"tool_name":"Edit","tool_input":{"command":"bd close loom-8vb"}}' | bash "$HOOK" 2>&1); rc=$?
if [ "$rc" -eq 0 ]; then pass "non-Bash tools ignored"; else fail "non-Bash tool blocked (exit=$rc)" "$out"; fi

# ---------------------------------------------------------------------------
# 9. Edge cases — bare `bd close`, --suggest-next flag
# ---------------------------------------------------------------------------

echo "==> 9. Edge cases"

# bd-close with no positional ID → distinct error, exit 2.
# IMPORTANT: keep backticks out of test-name strings. An earlier draft
# used `pass "bare \`bd close\` ..."` which bash command-substituted,
# inadvertently firing `bd close` against the live workspace and closing
# the most-recently-touched bead. Caught live during loom-8vb self-test.
out=$(run_hook_missing "$PROJ" 'bd close --reason "no positional"'); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'Could not parse bead ID'; then
  pass 'bd-close with no positional id -> distinct parse-error block'
else
  fail 'bd-close no-positional did not give parse-error' "$out"
fi

out=$(run_hook_missing "$PROJ" 'bd close loom-8vb --suggest-next --reason "..."'); rc=$?
if echo "$out" | grep -q 'loom-8vb' && ! echo "$out" | grep -qE '\bsuggest-next\b'; then
  pass "trailing flags (--suggest-next) excluded from bead-ID list"
else
  fail "trailing flags leaked into bead-ID list" "$out"
fi

# ---------------------------------------------------------------------------
# 10. Trigger-guard command-shape (loom-oq0s, sibling of loom-9ng)
# ---------------------------------------------------------------------------
#
# Bug: the trigger guard matched the two-word close-phrase as a substring /
# line-anchored pattern of the whole command string, so a `bd create`
# whose --description (or -m / any quoted string arg) CONTAINED the phrase
# fired the hook. The hook then found no parsable bead ID and ABORTED the
# legitimate create with 'Could not parse bead ID'. HIT LIVE 2026-06-08
# filing loom-n1sk. Fix: anchor detection to the command actually INVOKING
# the close subcommand (argv: token `bd` adjacent to token `close`), not a
# textual match anywhere in the string, including inside a quoted value.

echo "==> 10. Trigger-guard command-shape (loom-oq0s)"

out=$(run_hook_missing "$PROJ" 'bd create --type bug --description "Hook fires when bd close phrase appears in a description" -t title'); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -q 'Could not parse bead ID'; then
  pass "bd create with close-phrase in --description (single line) → not intercepted"
else
  fail "bd create with close-phrase in --description wrongly intercepted (exit=$rc)" "$out"
fi

ML_DESC=$'Hook false-positives.\nExample of the buggy invocation:\nbd close foo aborts the legitimate command.'
out=$(run_hook_missing "$PROJ" "$(printf 'bd create --type bug --description %q -t title' "$ML_DESC")"); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -q 'Could not parse bead ID'; then
  pass "bd create with multi-line --description (line begins 'bd close') → not intercepted"
else
  fail "bd create with multi-line close-phrase description wrongly intercepted (exit=$rc)" "$out"
fi

out=$(run_hook_missing "$PROJ" 'git commit -m "note: bd close was blocked earlier"'); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -q 'Could not parse bead ID'; then
  pass "git commit -m with close-phrase in message → not intercepted"
else
  fail "git commit -m with close-phrase wrongly intercepted (exit=$rc)" "$out"
fi

# ---------------------------------------------------------------------------
# 11. Unresolved shell-variable in bead-ID position (loom-8sd3)
# ---------------------------------------------------------------------------
#
# Bug: the shlex-based parser correctly isolates the positional token in
# bead-ID position, but when that token is an UNRESOLVED shell-variable
# reference ($name / ${name} shape) rather than a literal bead-ID-shaped
# string, the token fails the bead-ID regex, BEAD_IDS ends up empty, and
# the hook falls into the "Could not parse bead ID" hard-block (exit 2),
# aborting a multi-line script whose `bd close` line may never even
# execute at runtime (e.g. an untaken `case` branch). Fix: detect the
# $var / ${var} shape in bead-ID position and FAIL OPEN (exit 0, silent
# no-op).

echo "==> 11. Unresolved shell-variable bead-ID position (loom-8sd3)"

CASE_CMD='case "$state" in
  MERGED) bd close "$id" --reason="Auto-merged, closing bead" ;;
  *) echo "not merged" ;;
esac'
out=$(run_hook_missing "$PROJ" "$CASE_CMD"); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass 'case-branch bd close "$id" (MERGED branch untaken) -> fails open silently'
else
  fail 'case-branch bd close "$id" wrongly hard-blocked' "$out ... (exit=$rc)"
fi

out=$(run_hook_missing "$PROJ" 'id=xyz-123; bd close "$id"'); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass 'one-liner id=xyz-123; bd close "$id" -> fails open silently'
else
  fail 'one-liner bd close "$id" wrongly hard-blocked' "$out ... (exit=$rc)"
fi

out=$(run_hook_missing "$PROJ" 'id=xyz-123; bd close "${id}"'); rc=$?
if [ "$rc" -eq 0 ] && [ -z "$out" ]; then
  pass 'brace-expansion id=xyz-123; bd close "${id}" -> fails open silently'
else
  fail 'brace-expansion bd close "${id}" wrongly hard-blocked' "$out ... (exit=$rc)"
fi

# ---------------------------------------------------------------------------
# 13. UNREADABLE palace is UNKNOWN, not absent (loom-b76s, loom-gp78)
# ---------------------------------------------------------------------------
#
# THE DEFECT (loom-b76s). A missing store made every matcher return
# False, so "the gate can't see the store" was indistinguishable from
# "you didn't capture". The block message said "No capture evidence
# found", which reads as a content problem, so the author rewrote the
# reason four times in the live case, and that never helped.
#
# THE CONTRACT. An unreadable palace makes checks 1-3 UNKNOWN. The hook
# reports that distinctly, names the palace path it tried, and doesn't
# block. It can't prove capture is absent when it can't read the palace.

echo "==> 13. Unreadable palace → UNKNOWN, not absent (loom-b76s, loom-gp78)"

out=$(run_hook_missing "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "missing palace does NOT block (exit 0)"
else
  fail "missing palace blocked the close (exit=$rc)" "$out"
fi

if echo "$out" | grep -qF 'UNVERIFIABLE'; then
  pass "missing palace reports UNVERIFIABLE"
else
  fail "missing palace did not report UNVERIFIABLE" "$out"
fi

if ! echo "$out" | grep -qF 'No capture evidence found'; then
  pass "unreadable diagnostic is DISTINCT from the no-evidence block message"
else
  fail "missing palace reused the 'No capture evidence found' wording" "$out"
fi

if echo "$out" | grep -qF "$MISSING_PALACE"; then
  pass "unreadable diagnostic names the palace path it tried"
else
  fail "unreadable diagnostic does not name the palace path" "$out"
fi

# Anchored on the matrix ROW, not on a bare question mark. The
# explanatory prose below the matrix also contains one, so a loose grep
# would pass even if every row had rendered as ✗.
if echo "$out" | grep -qE '^  \? Drawer in ' \
   && echo "$out" | grep -qE '^  \? KG triple referencing ' \
   && echo "$out" | grep -qE '^  \? Diary entry mentioning '; then
  pass "missing palace marks palace-backed checks with a distinct marker (not ✗)"
else
  fail "missing palace used ✗ for checks it could not evaluate" "$out"
fi

# The two matchers that need no palace must still report a real verdict.
if echo "$out" | grep -qE '^  ✗ bd memory tagged with ' \
   && echo "$out" | grep -qE '^  ✗ Substantive close --reason'; then
  pass "palace-independent checks 4 and 5 still report ✓/✗, never ?"
else
  fail "checks 4 and 5 went UNKNOWN on a missing palace" "$out"
fi

if echo "$out" | grep -qF 'loom-8vb'; then
  pass "unreadable diagnostic names the bead"
else
  fail "unreadable diagnostic does not name the bead" "$out"
fi

if ! echo "$out" | grep -qE 'LOOM_MEMORY_|memory-server|Dolt'; then
  pass "unreadable diagnostic no longer points at the retired Dolt store"
else
  fail "unreadable diagnostic still names LOOM_MEMORY_*, memory-server or Dolt" "$out"
fi

# A reason that DOES satisfy check 5 must pass quietly through the
# unreadable path. Check 5 is an independent signal that needs no palace.
UNREACH_OK_REASON="Landed the palace-backed matcher kernel and reworked the fixture onto a temp-dir palace, so the gate now reads the store the hub writes. Lineage in commit a1b2c3d plus drawer drawer_loom_decisions_2fbf2d5f4c0f5e50ab84e628. Suite green."
out=$(run_hook_missing "$PROJ" "bd close loom-8vb --reason \"$UNREACH_OK_REASON\""); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -qF 'UNVERIFIABLE'; then
  pass "substantive --reason still passes independently of the palace"
else
  fail "check 5 did not stand alone under a missing palace (exit=$rc)" "$out"
fi

# No config.json and no <config_dir>/palace: UNVERIFIABLE, naming the
# fallback palace path it tried.
EMPTY_CFG="$TMP_ROOT/cfg-empty"; mkdir -p "$EMPTY_CFG"
out=$(run_hook_cfg "$EMPTY_CFG" "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF 'UNVERIFIABLE' \
   && echo "$out" | grep -qF "$EMPTY_CFG/palace"; then
  pass "no config.json and no fallback palace → UNVERIFIABLE, names <config_dir>/palace"
else
  fail "missing config and palace was not UNVERIFIABLE with the fallback path (exit=$rc)" "$out"
fi

# A config.json with no palace_path and no fallback palace: same verdict.
NOPATH_CFG="$TMP_ROOT/cfg-nopath"; mkdir -p "$NOPATH_CFG"
echo '{"backend": "sqlite_exact"}' > "$NOPATH_CFG/config.json"
out=$(run_hook_cfg "$NOPATH_CFG" "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF 'UNVERIFIABLE' \
   && echo "$out" | grep -qF "$NOPATH_CFG/palace"; then
  pass "config.json without palace_path and no fallback palace → UNVERIFIABLE"
else
  fail "config.json without palace_path was not UNVERIFIABLE (exit=$rc)" "$out"
fi

# ---------------------------------------------------------------------------
# 14. Static pins (loom-84nx, loom-gp78)
# ---------------------------------------------------------------------------
#
# loom-84nx INVARIANT: the escape route the block message names is one an
# agent can actually take mid-turn. The hook is PreToolUse. It fires
# BEFORE any shell runs, so a command-prefix assignment
# (`BD_CLOSE_FORCE=1 bd close <id>`) is still just text at hook time and
# never reaches loom_env_enabled.
#
# loom-gp78 INVARIANT: the retired Dolt client is gone. No LOOM_MEMORY_*
# connection field and no pymysql import survive in the hook.

echo "==> 14. Static pins (loom-84nx, loom-gp78)"

if ! grep -qF 'BD_CLOSE_FORCE=1 bd close' "$HOOK"; then
  pass "hook no longer advertises the unreachable command-prefix form"
else
  fail "hook still advertises 'BD_CLOSE_FORCE=1 bd close' as a bypass" \
    "$(grep -nF 'BD_CLOSE_FORCE=1 bd close' "$HOOK")"
fi

if ! grep -qE 'LOOM_MEMORY_|pymysql' "$HOOK"; then
  pass "hook carries no LOOM_MEMORY_* field and no pymysql (loom-gp78)"
else
  fail "hook still references the retired Dolt client" \
    "$(grep -nE 'LOOM_MEMORY_|pymysql' "$HOOK")"
fi

# ===========================================================================
# PALACE-BACKED SECTIONS
# ===========================================================================

# ---------------------------------------------------------------------------
# 3. Full mode + zero artifacts → blocks
# ---------------------------------------------------------------------------
echo "==> 3. Full mode + zero capture evidence → blocks with explicit message"

palace_reset
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 2 ]; then pass "blocks (exit 2) when no evidence"; else fail "expected exit 2, got $rc" "$out"; fi

for needle in \
  "No capture evidence found for" \
  "Drawer in loom" \
  "KG triple referencing loom-8vb" \
  "Diary entry" \
  "bd memory" \
  "Substantive close --reason" \
  "/wrap-up"
do
  if echo "$out" | grep -qF "$needle"; then
    pass "block message contains: $needle"
  else
    fail "block message missing: $needle" "$out"
  fi
done

# loom-84nx: the block message must name a route an agent can take
# mid-turn. --force is in the command text, so the hook reads it.
if echo "$out" | grep -qF -- "--force"; then
  pass "block message advertises the --force flag (reachable mid-turn)"
else
  fail "block message does not advertise the --force flag" "$out"
fi

if ! echo "$out" | grep -qF 'BD_CLOSE_FORCE=1 bd close'; then
  pass "block message does NOT advertise the unreachable command-prefix form"
else
  fail "block message still advertises 'BD_CLOSE_FORCE=1 bd close'" "$out"
fi

# And the prefix form really does NOT bypass. Pin the behavior the
# message used to mis-describe.
out=$(run_hook "$PROJ" 'BD_CLOSE_FORCE=1 bd close loom-8vb'); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "command-prefix BD_CLOSE_FORCE=1 does NOT bypass (loom-84nx)"
else
  fail "command-prefix BD_CLOSE_FORCE=1 unexpectedly bypassed (exit=$rc)" "$out"
fi

# The --force flag DOES reach the hook.
out=$(run_hook "$PROJ" 'bd close loom-8vb --force'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "--force flag reaches the hook and bypasses (loom-84nx)"
else
  fail "--force flag did not bypass against a readable palace (exit=$rc)" "$out"
fi

# ---------------------------------------------------------------------------
# 4. Matcher 1 — drawer in any room of the project's wing → allows
# ---------------------------------------------------------------------------
echo "==> 4. Drawer matcher (any room of wing)"

palace_reset
palace_add_drawer "drawer_loom_decisions_1111111111111111aaaa1111" loom decisions \
  "loom-8vb verification" "loom-8vb shipped real artifact verification on 2026-05-06."
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then pass "drawer in decisions room → allows"; else fail "drawer-room match did not allow (exit=$rc)" "$out"; fi

palace_reset
palace_add_drawer "drawer_loom_findings_2222222222222222bbbb2222" loom findings \
  "regex finding" "Diagnostic finding: loom-8vb regex confused parser."
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then pass "drawer in non-decisions room (findings) → allows"; else fail "non-decisions room did not allow (exit=$rc)" "$out"; fi

palace_reset
palace_add_drawer "drawer_loom_decisions_1212121212121212abab1212" loom decisions \
  "loom-8vb landed" "Body names nothing, the title carries the id."
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then pass "full bead id in the drawer TITLE → allows"; else fail "title match did not allow (exit=$rc)" "$out"; fi

palace_reset
palace_add_drawer "drawer_liza_base_decisions_3333333333333333cccc3333" liza_base decisions \
  "wrong wing" "loom-8vb mentioned but in wrong wing"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 2 ]; then pass "drawer in OTHER wing → blocks (wing scoping works)"; else fail "wrong-wing drawer leaked (exit=$rc)" "$out"; fi

# The closets collection indexes drawers. It isn't a drawer, so a mention
# there alone doesn't prove capture.
palace_reset
palace_add_drawer "closet_loom_0000000000000001" loom decisions \
  "closet" "loom-8vb appears only in a closet entry." mempalace_closets
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 2 ]; then pass "closet-collection row alone → blocks (drawers collection only)"; else fail "closet row satisfied check 1 (exit=$rc)" "$out"; fi

# THE loom-b76s REGRESSION, in the upstream shape. A drawer filed through
# the MCP for bead X satisfies check 1 for X. Upstream stores the wing
# canonical (reddit_archiver), while the bead prefix is hyphenated.
palace_reset
palace_add_drawer "drawer_reddit_archiver_decisions_08b2f2d538e5a1cf0da15836" \
  reddit_archiver decisions "Spaces bucket created" \
  "Closes reddit-archiver-5co. Spaces bucket created, public-read objects."
out=$(run_hook "$PROJ" 'bd close reddit-archiver-5co'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "MCP-shaped drawer in the canonical wing satisfies check 1 (loom-b76s, loom-gp78)"
else
  fail "MCP-shaped drawer did not satisfy check 1 (exit=$rc)" "$out"
fi

# Chunk rows sit alongside the parent. Matching either proves capture.
# The matcher is a boolean, so a parent plus four chunks is still one
# passing check, never five.
palace_reset
palace_add_drawer "drawer_reddit_archiver_decisions_08b2f2d538e5a1cf0da15836_chunk_000000" \
  reddit_archiver decisions "Spaces bucket created" \
  "Closes reddit-archiver-5co. Spaces bucket created, public-read objects."
out=$(run_hook "$PROJ" 'bd close reddit-archiver-5co'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "a chunk row alone satisfies check 1 (loom-b76s)"
else
  fail "chunk row did not satisfy check 1 (exit=$rc)" "$out"
fi

# Short-form drawer body (loom-b20 sub-issue 2).
palace_reset
palace_add_drawer "drawer_liza_base_decisions_4444444444444444dddd4444" liza_base decisions \
  "b33-architecture" "B33 ARCHITECTURE LOCKED. The b33 design names three tracks."
out=$(run_hook "$PROJ" 'bd close liza_base-b33'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "short-form drawer body (b33 within liza_base wing) → allows (loom-b20)"
else
  fail "short-form drawer match did not allow (exit=$rc)" "$out"
fi

# Bug-class: body uses ONLY the uppercase short form. SQLite's instr() is
# case sensitive, so the match has to lower both sides.
palace_reset
palace_add_drawer "drawer_liza_base_decisions_5555555555555555eeee5555" liza_base decisions \
  "B33-arch" "B33 ARCHITECTURE LOCKED. Three tracks committed."
out=$(run_hook "$PROJ" 'bd close liza_base-b33'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "uppercase-only short-form drawer (B33) → allows (loom-b20 verbatim)"
else
  fail "uppercase short-form drawer did not allow (exit=$rc)" "$out"
fi

palace_reset
palace_add_drawer "drawer_loom_decisions_6666666666666666ffff6666" loom decisions \
  "b33-note" "Note: b33 mentioned but this drawer is in the loom wing."
out=$(run_hook "$PROJ" 'bd close liza_base-b33'); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "short-form match is wing-scoped (b33 in loom wing rejected for liza_base-b33) (loom-b20)"
else
  fail "short-form leaked across wings (exit=$rc)" "$out"
fi

# Short-form must be ≥3 chars. The bead-ID regex requires {3,}, so
# `liza_base-ab` doesn't even parse as a bead ID.
palace_reset
palace_add_drawer "drawer_liza_base_decisions_7777777777777777aaaa7777" liza_base decisions \
  "ab-trivial" "Unrelated drawer mentioning 'ab' twice: ab and ab."
out=$(run_hook "$PROJ" 'bd close liza_base-ab'); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -q 'Could not parse bead ID'; then
  pass "2-char suffix not accepted as bead ID (regex {3,} guard) (loom-b20)"
else
  fail "2-char suffix passed bead-ID regex (suffix length guard regressed)" "$out"
fi

# ---------------------------------------------------------------------------
# 5. Matcher 2 — KG triple referencing the bead → allows
# ---------------------------------------------------------------------------
echo "==> 5. KG triple matcher"

palace_reset
palace_add_triple "loom-8vb" "ships" "real-verification"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then pass "KG triple subject=loom-8vb → allows"; else fail "KG subject match did not allow (exit=$rc)" "$out"; fi

palace_reset
palace_add_triple "real-verification" "implements" "loom-8vb"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then pass "KG triple object=loom-8vb → allows"; else fail "KG object match did not allow (exit=$rc)" "$out"; fi

# The live shape from the loom-efrx symptom history: subject
# reddit-archiver-5co, object a sentence (stored as an underscored id).
palace_reset
palace_add_triple "reddit-archiver-5co" "provisioned" \
  "Spaces bucket reddit-folklore-archive in nyc3"
out=$(run_hook "$PROJ" 'bd close reddit-archiver-5co'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "MCP-filed KG triple satisfies check 2 (loom-b76s)"
else
  fail "MCP-filed KG triple did not satisfy check 2 (exit=$rc)" "$out"
fi

# Upstream stores an underscore in an entity name as %5F in the id, so
# liza_base-6r49 lands as liza%5Fbase-6r49. The match has to see it.
palace_reset
palace_add_triple "liza_base-6r49" "locked" "complaint notebook shape"
out=$(run_hook "$PROJ" 'bd close liza_base-6r49'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "KG subject stored as an encoded id (liza%5Fbase-6r49) → allows (loom-gp78)"
else
  fail "encoded-underscore KG id did not satisfy check 2 (exit=$rc)" "$out"
fi

# Legacy ids kept the underscore verbatim. Those still match.
palace_reset
palace_add_triple_raw "liza_base-6r49" "locked" "complaint_notebook"
out=$(run_hook "$PROJ" 'bd close liza_base-6r49'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "legacy KG id with a literal underscore → allows"
else
  fail "legacy-id KG triple did not satisfy check 2 (exit=$rc)" "$out"
fi

# Source provenance naming the bead counts as a reference too.
palace_reset
palace_add_triple "gate kernel" "reads" "upstream palace" "" "drawer_loom_decisions_for_loom-8vb"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "KG triple whose source_drawer_id names the bead → allows (loom-gp78)"
else
  fail "source-column match did not satisfy check 2 (exit=$rc)" "$out"
fi

# A triple about something else doesn't count.
palace_reset
palace_add_triple "loom-9zz" "ships" "something else"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "KG triple about another bead → blocks"
else
  fail "unrelated KG triple satisfied check 2 (exit=$rc)" "$out"
fi

# ---------------------------------------------------------------------------
# 6. Matcher 3 — diary entry referencing the bead → allows
# ---------------------------------------------------------------------------
echo "==> 6. Diary matcher"

palace_reset
palace_add_drawer "diary_wing_claude_opus_20260506_8888888888888888bbbb8888" \
  wing_claude_opus diary "session" "SESSION:2026-05-06|loom-8vb shipped|stage:wrap-up"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then pass "diary entry mentioning bead → allows"; else fail "diary match did not allow (exit=$rc)" "$out"; fi

palace_reset
palace_add_drawer "diary_wing_claude_opus_20260508_9999999999999999cccc9999" \
  wing_claude_opus diary "b33-session" \
  "SESSION:2026-05-08|liza_base: b33 architecture locked|stage:wrap-up"
out=$(run_hook "$PROJ" 'bd close liza_base-b33'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "short-form diary body with wing-name nearby → allows (loom-b20)"
else
  fail "short-form diary did not allow (exit=$rc)" "$out"
fi

palace_reset
palace_add_drawer "diary_wing_claude_opus_20260508_aaaaaaaaaaaaaaaadddda111" \
  wing_claude_opus diary "b33-only" "SESSION:2026-05-08|b33 mentioned in passing|stage:debug"
out=$(run_hook "$PROJ" 'bd close liza_base-b33'); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "short-form diary WITHOUT wing-name → blocks (loom-b20 wing guard)"
else
  fail "short-form diary leaked without wing-name (exit=$rc)" "$out"
fi

# A drawer in the diary room must NOT satisfy the DRAWER matcher. That
# matcher excludes the diary room so the two checks stay independent.
palace_reset
palace_add_drawer "diary_loom_20260506_bbbbbbbbbbbbbbbbeeee2222" loom diary \
  "loom-8vb note" "loom-8vb touched today"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF '(✗✗✓✗✗)'; then
  pass "diary-room drawer satisfies check 3 only, not check 1"
else
  fail "diary-room drawer matrix wrong or blocked (exit=$rc)" "$out"
fi

# ---------------------------------------------------------------------------
# 7. Matcher 4 — bd memory referencing the bead → allows
# ---------------------------------------------------------------------------
echo "==> 7. bd memory matcher"

palace_reset
BD_WITH_MEM=$(mk_bd_stub "loom-8vb-shipped-real-verification — captured 2026-05-06")
out=$(run_hook "$PROJ" 'bd close loom-8vb' "$BD_WITH_MEM"); rc=$?
if [ "$rc" -eq 0 ]; then pass "bd memory mentioning bead → allows"; else fail "bd memory match did not allow (exit=$rc)" "$out"; fi
rm -f "$BD_WITH_MEM"

# ---------------------------------------------------------------------------
# 8. Matcher 5 — substantive --reason → allows
# ---------------------------------------------------------------------------
echo "==> 8. Substantive --reason matcher"

palace_reset
LONG_REASON_OK="Wave 1 voice pass: filter haiku→sonnet, drives saturation 1.0→0.8 across the bank pool. Lineage in commit abc1234 plus sibling drawer drawer_liza_base_decisions_aabbccdd11223344. Audit clean, 1101/1101 pass."
out=$(run_hook "$PROJ" "bd close loom-8vb --reason \"$LONG_REASON_OK\""); rc=$?
if [ "$rc" -eq 0 ]; then pass "≥200 char --reason with commit SHA + drawer ID → allows"; else fail "substantive --reason did not allow (exit=$rc)" "$out"; fi

LONG_REASON_NOREF=$(printf 'placeholder %.0s' {1..50})
out=$(run_hook "$PROJ" "bd close loom-8vb --reason \"$LONG_REASON_NOREF\""); rc=$?
if [ "$rc" -eq 2 ]; then pass "long --reason without commit/drawer ID → blocks"; else fail "no-ref long --reason allowed (exit=$rc)" "$out"; fi

SHORT_REASON_REF="Fixed in abc1234"
out=$(run_hook "$PROJ" "bd close loom-8vb --reason \"$SHORT_REASON_REF\""); rc=$?
if [ "$rc" -eq 2 ]; then pass "short --reason with SHA but <200 chars → blocks"; else fail "short --reason allowed (exit=$rc)" "$out"; fi

out=$(run_hook "$PROJ" "bd close loom-8vb --reason=\"$LONG_REASON_OK\""); rc=$?
if [ "$rc" -eq 0 ]; then pass "--reason=\"…\" form (= sign) accepted"; else fail "--reason=\"…\" form not parsed (exit=$rc)" "$out"; fi

# loom-efrx: DRAWER_RE must accept a hyphenated wing segment. Measured
# 2026-08-20 against the shipped regex: reddit-archiver False,
# golden-path False, loom True, tla_puzzles True. This reason carries a
# real hyphenated drawer id and NO SHA, so it passes only if DRAWER_RE
# was widened.
HYPHEN_DRAWER_REASON="Bucket provisioning finished and the public-read refinement is captured end to end. The decision, the alternatives weighed, and the verification are all in drawer drawer_reddit-archiver_decisions_08b2f2d538e5a1cf0da15836 which names this bead in its opening line."
out=$(run_hook "$PROJ" "bd close reddit-archiver-5co --reason \"$HYPHEN_DRAWER_REASON\""); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "DRAWER_RE accepts a hyphenated wing segment (loom-efrx)"
else
  fail "DRAWER_RE still rejects hyphenated wing names (exit=$rc)" "$out"
fi

# Regression: a non-hyphenated drawer id must keep matching.
PLAIN_DRAWER_REASON="Landed the matcher kernel rework and reworked the fixture onto a temp-dir palace, so the gate reads the store the hub actually writes. The decision, alternatives and verification are in drawer drawer_loom_decisions_2fbf2d5f4c0f5e50ab84e628 which names this bead."
out=$(run_hook "$PROJ" "bd close loom-8vb --reason \"$PLAIN_DRAWER_REASON\""); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "DRAWER_RE still accepts a plain wing segment (regression)"
else
  fail "DRAWER_RE regressed on plain wing names (exit=$rc)" "$out"
fi

# loom-efrx: SHA_RE must not accept a decimal resource ID. The live
# false pass was reddit-archiver-0el closing on 593934797, a
# DigitalOcean droplet ID that is nine characters of [0-9a-f].
DROPLET_REASON="Droplet provisioning finished and the archiver now runs on its own host. The droplet is 593934797 in nyc3, sized s-1vcpu-1gb, and the systemd unit is enabled. Nothing else in this reason points at a commit or a drawer, so the gate should not treat the resource ID as capture evidence."
out=$(run_hook "$PROJ" "bd close reddit-archiver-0el --reason \"$DROPLET_REASON\""); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "SHA_RE rejects an all-digit resource ID (loom-efrx)"
else
  fail "all-digit resource ID still proves capture (exit=$rc)" "$out"
fi

# Regression: a real short SHA must keep passing.
REAL_SHA_REASON="Reworked the matcher kernel onto the palace the MemPalace hub writes, so the four artifact checks can pass again for anything filed through the MCP. The change landed in commit a1b2c3d and the fixture now builds a temp-dir palace per run rather than a database on a server."
out=$(run_hook "$PROJ" "bd close loom-8vb --reason \"$REAL_SHA_REASON\""); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "SHA_RE still accepts a real short SHA (regression)"
else
  fail "SHA_RE rejected a legitimate short SHA (exit=$rc)" "$out"
fi

# ---------------------------------------------------------------------------
# 12. Wing derivation for HYPHENATED project prefixes (loom-lwg4)
# ---------------------------------------------------------------------------
#
# INVARIANT: for a bead id whose project prefix contains hyphens
# (`e2e-api-tests-e70`) the derived MemPalace wing is the FULL prefix
# (`e2e-api-tests`), not the first hyphen-delimited token. Underscore
# prefixes (`liza_base-6r49` -> `liza_base`) keep working.
echo "==> 12. Hyphenated-prefix wing derivation (loom-lwg4)"

# A legacy drawer whose wing kept the hyphens still matches.
palace_reset
palace_add_drawer "drawer_e2e-api-tests_decisions_cccccccccccccccc1111e222" \
  e2e-api-tests decisions "smoke suite" "e2e-api-tests-e70 landed the first API smoke suite."
out=$(run_hook "$PROJ" 'bd close e2e-api-tests-e70'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "hyphenated prefix: drawer in legacy e2e-api-tests wing → allows"
else
  fail "hyphenated prefix: full-prefix wing not derived (exit=$rc)" "$out"
fi

palace_reset
out=$(run_hook "$PROJ" 'bd close e2e-api-tests-e70'); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qF 'Drawer in e2e-api-tests/*' \
   && ! echo "$out" | grep -qF 'Drawer in e2e/*'; then
  pass "block message names the FULL wing (e2e-api-tests, not e2e)"
else
  fail "block message names a truncated wing" "$out"
fi

palace_reset
palace_add_drawer "drawer_liza_base_decisions_dddddddddddddddd2222f333" liza_base decisions \
  "complaint notebook" "liza_base-6r49 locked the complaint-notebook shape."
out=$(run_hook "$PROJ" 'bd close liza_base-6r49'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "underscore prefix (liza_base-6r49 → liza_base) still allows"
else
  fail "underscore prefix regressed (exit=$rc)" "$out"
fi

palace_reset
palace_add_drawer "drawer_golden_path_decisions_eeeeeeeeeeeeeeee3333a444" golden_path decisions \
  "abc1-note" "ABC1 shipped the Hugo pipeline rewrite."
out=$(run_hook "$PROJ" 'bd close golden-path-abc1'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "hyphenated prefix: short-form drawer (abc1 in golden_path) → allows"
else
  fail "hyphenated prefix: short suffix mis-split (exit=$rc)" "$out"
fi

palace_reset
palace_add_drawer "diary_wing_claude_opus_20260725_ffffffffffffffff4444b555" \
  wing_claude_opus diary "abc1-session" \
  "SESSION:2026-07-25|golden-path: abc1 docs rebuild landed|stage:wrap-up"
out=$(run_hook "$PROJ" 'bd close golden-path-abc1'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "hyphenated prefix: short-form diary naming golden-path → allows"
else
  fail "hyphenated prefix: diary wing-scope guard mis-split (exit=$rc)" "$out"
fi

palace_reset
palace_add_drawer "drawer_some_other_project_decisions_11111111111111115555c666" \
  some_other_project decisions "abc1-note" \
  "Note: abc1 mentioned but this drawer belongs to another project."
out=$(run_hook "$PROJ" 'bd close golden-path-abc1'); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "hyphenated prefix: short-form in a foreign wing still blocks"
else
  fail "wing scoping leaked after widening (exit=$rc)" "$out"
fi

# prefix != wing. dreamer-engine's bd prefix is `dream` while its
# MemPalace wing is dreamer_engine, so no literal split of the bead ID
# yields the wing. Second rung of the candidate chain: the repo dir name,
# compared in its canonical form.
DREAM_PROJ=$(mk_proj_named dreamer-engine)
palace_reset
palace_add_drawer "drawer_dreamer_engine_decisions_222222222222222266667777" \
  dreamer_engine decisions "narrative loop" "dream-xyz1 locked the narrative-loop contract."
out=$(run_hook "$DREAM_PROJ" 'bd close dream-xyz1'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "prefix != wing: repo-dir fallback (dream-* → dreamer_engine) → allows"
else
  fail "prefix != wing: repo-dir fallback missing (exit=$rc)" "$out"
fi

palace_reset
palace_add_drawer "drawer_some_other_project_decisions_3333333333333333777788" \
  some_other_project decisions "unrelated" \
  "dream-xyz1 mentioned in an unrelated project's wing."
out=$(run_hook "$DREAM_PROJ" 'bd close dream-xyz1'); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "repo-dir fallback stays wing-scoped (foreign wing still blocks)"
else
  fail "repo-dir fallback became a blanket pass (exit=$rc)" "$out"
fi
rm -rf "$(dirname "$DREAM_PROJ")"

# ---------------------------------------------------------------------------
# 15. Canonical wing names (loom-gp78)
# ---------------------------------------------------------------------------
#
# INVARIANT: upstream canonicalizes a wing on write (lower-cased, spaces
# and hyphens to underscores, mempalace.config.normalize_wing_name), so
# the hook compares candidate and stored wings in that canonical form. A
# project whose resolved wing has a hyphen or capitals still matches.
echo "==> 15. Canonical wing names (loom-gp78)"

palace_reset
palace_add_drawer "drawer_e2e_api_tests_decisions_cccccccccccccccc1111e999" \
  e2e_api_tests decisions "smoke suite" "e2e-api-tests-e70 landed the first API smoke suite."
out=$(run_hook "$PROJ" 'bd close e2e-api-tests-e70'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "hyphenated prefix e2e-api-tests matches the canonical stored wing e2e_api_tests"
else
  fail "hyphenated prefix missed its canonical stored wing (exit=$rc)" "$out"
fi

palace_reset
palace_add_drawer "drawer_e2e_api_tests_decisions_cccccccccccccccc1111e998" \
  e2e_api_tests decisions "short form" "E70 smoke suite landed."
out=$(run_hook "$PROJ" 'bd close e2e-api-tests-e70'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "short-form match also scopes by canonical wing (e70 in e2e_api_tests)"
else
  fail "short-form match missed the canonical wing (exit=$rc)" "$out"
fi

MIXED_PROJ=$(mk_proj_named "Shared-Voice")
palace_reset
palace_add_drawer "drawer_shared_voice_decisions_4444444444444444aaaa9999" \
  shared_voice decisions "mixer" "sv-q1w2 locked the mixer contract."
out=$(run_hook "$MIXED_PROJ" 'bd close sv-q1w2'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "mixed-case hyphenated repo dir (Shared-Voice) matches canonical shared_voice"
else
  fail "mixed-case repo dir missed its canonical stored wing (exit=$rc)" "$out"
fi

palace_reset
palace_add_drawer "drawer_shared_voice_extra_decisions_4444444444444444aaaa8888" \
  shared_voice_extra decisions "mixer" "sv-q1w2 named in a different project's wing."
out=$(run_hook "$MIXED_PROJ" 'bd close sv-q1w2'); rc=$?
if [ "$rc" -eq 2 ]; then
  pass "canonical compare is equality, not a prefix match (shared_voice_extra blocks)"
else
  fail "canonical compare leaked into a longer wing (exit=$rc)" "$out"
fi
rm -rf "$(dirname "$MIXED_PROJ")"

# ---------------------------------------------------------------------------
# 16. Palace from config.json (loom-gp78)
# ---------------------------------------------------------------------------
echo "==> 16. Palace resolved from config.json (loom-gp78)"

CFG="$TMP_ROOT/cfg-good"; mkdir -p "$CFG"
printf '{"palace_path": "%s", "backend": "sqlite_exact"}\n' "$PALACE" > "$CFG/config.json"

palace_reset
out=$(run_hook_cfg "$CFG" "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 2 ] && echo "$out" | grep -qF 'No capture evidence found for loom-8vb'; then
  pass "palace_path from config.json is read (empty palace blocks)"
else
  fail "config.json palace was not read (exit=$rc)" "$out"
fi

palace_add_drawer "drawer_loom_decisions_abababababababab1111cdcd" loom decisions \
  "gate" "loom-8vb captured."
out=$(run_hook_cfg "$CFG" "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ]; then
  pass "palace_path from config.json is read (drawer allows)"
else
  fail "config.json palace drawer did not allow (exit=$rc)" "$out"
fi

# LOOM_PALACE_PATH wins over the config file.
out=$(cd "$PROJ" && MEMPALACE_CONFIG_DIR="$CFG" LOOM_PALACE_PATH="$MISSING_PALACE" BD_BIN="$NULL_BD" \
  bash "$HOOK" <<<"$(_payload 'bd close loom-8vb')" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF "$MISSING_PALACE"; then
  pass "LOOM_PALACE_PATH wins over config.json"
else
  fail "LOOM_PALACE_PATH did not override config.json (exit=$rc)" "$out"
fi

# The full lookup order: LOOM_PALACE_PATH, then upstream's env vars in
# upstream's order (mempalace/config.py palace_path), then config.json
# palace_path, then <config_dir>/palace. Each case points the rung under
# test at a palace holding evidence and every rung below it at a palace
# that doesn't exist, so a pass proves the rung is read AND outranks the
# rest.
RUNG_CFG="$TMP_ROOT/cfg-rung"; mkdir -p "$RUNG_CFG"
printf '{"palace_path": "%s"}\n' "$MISSING_PALACE" > "$RUNG_CFG/config.json"
palace_reset
palace_add_drawer "drawer_loom_decisions_8181818181818181abcd8181" loom decisions \
  "gate" "loom-8vb captured."

out=$(run_hook_env "$PROJ" 'bd close loom-8vb' MEMPALACE_CONFIG_DIR="$RUNG_CFG" \
  LOOM_PALACE_PATH="$MISSING_PALACE" MEMPALACE_PALACE_PATH="$PALACE"); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF "palace: $MISSING_PALACE"; then
  pass "rung 1: LOOM_PALACE_PATH outranks MEMPALACE_PALACE_PATH"
else
  fail "LOOM_PALACE_PATH did not outrank MEMPALACE_PALACE_PATH (exit=$rc)" "$out"
fi

out=$(run_hook_env "$PROJ" 'bd close loom-8vb' MEMPALACE_CONFIG_DIR="$RUNG_CFG" \
  MEMPALACE_PALACE_PATH="$PALACE" MEMPALACE_PALACE="$MISSING_PALACE" \
  MEMPAL_PALACE_PATH="$MISSING_PALACE"); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -qF 'UNVERIFIABLE'; then
  pass "rung 2: MEMPALACE_PALACE_PATH is read and outranks the rungs below"
else
  fail "MEMPALACE_PALACE_PATH rung wrong (exit=$rc)" "$out"
fi

out=$(run_hook_env "$PROJ" 'bd close loom-8vb' MEMPALACE_CONFIG_DIR="$RUNG_CFG" \
  MEMPALACE_PALACE="$PALACE" MEMPAL_PALACE_PATH="$MISSING_PALACE"); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -qF 'UNVERIFIABLE'; then
  pass "rung 3: MEMPALACE_PALACE is read and outranks the rungs below"
else
  fail "MEMPALACE_PALACE rung wrong (exit=$rc)" "$out"
fi

out=$(run_hook_env "$PROJ" 'bd close loom-8vb' MEMPALACE_CONFIG_DIR="$RUNG_CFG" \
  MEMPAL_PALACE_PATH="$PALACE"); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -qF 'UNVERIFIABLE'; then
  pass "rung 4: MEMPAL_PALACE_PATH is read and outranks config.json"
else
  fail "MEMPAL_PALACE_PATH rung wrong (exit=$rc)" "$out"
fi

# Rung 5 (config.json palace_path) outranks rung 6 (<config_dir>/palace).
palace_at_with_evidence "$RUNG_CFG/palace"
out=$(run_hook_env "$PROJ" 'bd close loom-8vb' MEMPALACE_CONFIG_DIR="$RUNG_CFG"); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF "palace: $MISSING_PALACE"; then
  pass "rung 5: config.json palace_path outranks <config_dir>/palace"
else
  fail "config.json palace_path did not outrank the fallback (exit=$rc)" "$out"
fi

# Rung 6: <config_dir>/palace, with no palace_path in the config and with
# no config.json at all.
FALLBACK_CFG="$TMP_ROOT/cfg-fallback"; mkdir -p "$FALLBACK_CFG"
echo '{"backend": "sqlite_exact"}' > "$FALLBACK_CFG/config.json"
palace_at_with_evidence "$FALLBACK_CFG/palace"
out=$(run_hook_env "$PROJ" 'bd close loom-8vb' MEMPALACE_CONFIG_DIR="$FALLBACK_CFG"); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -qF 'UNVERIFIABLE'; then
  pass "rung 6: <config_dir>/palace is read when config.json has no palace_path"
else
  fail "fallback palace not read with a palace_path-less config (exit=$rc)" "$out"
fi

rm -f "$FALLBACK_CFG/config.json"
out=$(run_hook_env "$PROJ" 'bd close loom-8vb' MEMPALACE_CONFIG_DIR="$FALLBACK_CFG"); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -qF 'UNVERIFIABLE'; then
  pass "rung 6: <config_dir>/palace is read when there's no config.json"
else
  fail "fallback palace not read without a config.json (exit=$rc)" "$out"
fi

# ---------------------------------------------------------------------------
# 17. Partly unreadable palace (loom-gp78)
# ---------------------------------------------------------------------------
#
# Each file stands alone. One that can't be read makes ITS checks
# UNKNOWN, and with no evidence anywhere else the close is allowed with
# the UNVERIFIABLE report. Evidence in the readable file still allows.
echo "==> 17. Partly unreadable palace (loom-gp78)"

palace_reset
rm -f "$PALACE/knowledge_graph.sqlite3"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF 'UNVERIFIABLE' \
   && echo "$out" | grep -qE '^  \? KG triple referencing ' \
   && echo "$out" | grep -qE '^  ✗ Drawer in ' \
   && echo "$out" | grep -qF 'knowledge_graph.sqlite3'; then
  pass "missing KG file → S2 is ?, S1 still ✗, UNVERIFIABLE names the file"
else
  fail "missing KG file did not degrade to UNVERIFIABLE (exit=$rc)" "$out"
fi

palace_add_drawer "drawer_loom_decisions_cdcdcdcdcdcdcdcd2222efef" loom decisions \
  "gate" "loom-8vb captured."
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ] && ! echo "$out" | grep -qF 'UNVERIFIABLE'; then
  pass "missing KG file but a drawer in sqlite_exact → allows on evidence"
else
  fail "drawer evidence did not carry past a missing KG file (exit=$rc)" "$out"
fi

palace_reset
printf 'this is not a sqlite database at all, just bytes\n' > "$PALACE/sqlite_exact.sqlite3"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF 'UNVERIFIABLE' \
   && echo "$out" | grep -qE '^  \? Drawer in '; then
  pass "corrupt sqlite_exact.sqlite3 → UNVERIFIABLE, allows"
else
  fail "corrupt drawer file did not degrade to UNVERIFIABLE (exit=$rc)" "$out"
fi

palace_reset
python3 -I -c 'import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); c.execute("DELETE FROM collections"); c.commit(); c.close()' \
  "$PALACE/sqlite_exact.sqlite3"
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF 'UNVERIFIABLE' \
   && echo "$out" | grep -qF 'mempalace_drawers'; then
  pass "no mempalace_drawers collection → UNVERIFIABLE naming it"
else
  fail "missing drawers collection did not degrade to UNVERIFIABLE (exit=$rc)" "$out"
fi

# ---------------------------------------------------------------------------
# 18. The hook never writes the palace (loom-gp78)
# ---------------------------------------------------------------------------
#
# INVARIANT: no hook run creates, removes or modifies anything in the
# palace dir. The live hub is writing these files.
#
# The hard case is a WAL-mode file with no -wal or -shm beside it, which
# is how SQLite leaves one after a clean close (the live
# knowledge_graph.sqlite3 sat like that on 2026-11-27). A plain mode=ro
# open of that file creates both sidecars. The hook has to read it with
# immutable=1 instead, the way upstream's own read-only open does.
#
# The other case is a live writer: -wal and -shm exist and the newest row
# lives only in the WAL. immutable=1 would miss it, so the hook has to use
# mode=ro there. A plain mode=ro reader in another process writes a read
# mark into -shm and bumps its mtime, so the hook adds readonly_shm=1,
# and this case checks -shm along with everything else.
echo "==> 18. The hook never writes the palace (loom-gp78)"

palace_reset
before=$(palace_snap)
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
after=$(palace_snap)
if [ "$rc" -eq 2 ] && [ "$before" = "$after" ]; then
  pass "clean WAL-mode palace: blocking run leaves listing, sizes and mtimes unchanged"
else
  fail "clean WAL-mode palace changed under a blocking run (exit=$rc)" \
    "$(diff <(echo "$before") <(echo "$after"))"$'\n'"$out"
fi

if [ ! -e "$PALACE/sqlite_exact.sqlite3-wal" ] && [ ! -e "$PALACE/sqlite_exact.sqlite3-shm" ] \
   && [ ! -e "$PALACE/knowledge_graph.sqlite3-wal" ] && [ ! -e "$PALACE/knowledge_graph.sqlite3-shm" ]; then
  pass "no -wal or -shm sidecar created by a read"
else
  fail "a read created WAL sidecars in the palace dir" "$(ls -la "$PALACE")"
fi

palace_add_drawer "drawer_loom_decisions_efefefefefefefef3333abab" loom decisions \
  "gate" "loom-8vb captured."
palace_add_triple "loom-8vb" "ships" "palace reader"
before=$(palace_snap)
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
after=$(palace_snap)
if [ "$rc" -eq 0 ] && [ "$before" = "$after" ]; then
  pass "clean WAL-mode palace: allowing run leaves listing, sizes and mtimes unchanged"
else
  fail "clean WAL-mode palace changed under an allowing run (exit=$rc)" \
    "$(diff <(echo "$before") <(echo "$after"))"$'\n'"$out"
fi

# A lone sidecar is refused, not repaired. Opening would create the
# missing one.
palace_reset
: > "$PALACE/sqlite_exact.sqlite3-wal"
before=$(palace_snap)
out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
after=$(palace_snap)
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF 'UNVERIFIABLE' && [ "$before" = "$after" ]; then
  pass "lone -wal sidecar → UNVERIFIABLE and nothing created"
else
  fail "lone -wal sidecar was opened or the palace changed (exit=$rc)" \
    "$(diff <(echo "$before") <(echo "$after"))"$'\n'"$out"
fi

# Live writer. The drawer exists ONLY in the WAL while the writer holds
# its connection open.
palace_reset
READY="$TMP_ROOT/hold.ready"; STOP="$TMP_ROOT/hold.stop"
rm -f "$READY" "$STOP"
python3 -I "$FIX" hold "$PALACE" "$READY" "$STOP" \
  "drawer_loom_decisions_0101010101010101cafe0101" loom decisions \
  "live" "loom-8vb captured while the hub held the file open." &
HOLD_PID=$!
for _ in $(seq 1 100); do
  [ -e "$READY" ] && break
  sleep 0.1
done

if [ -e "$READY" ] && [ -e "$PALACE/sqlite_exact.sqlite3-wal" ] \
   && [ -e "$PALACE/sqlite_exact.sqlite3-shm" ]; then
  before=$(palace_snap)
  out=$(run_hook "$PROJ" 'bd close loom-8vb'); rc=$?
  after=$(palace_snap)
  if [ "$rc" -eq 0 ] && ! echo "$out" | grep -qF 'UNVERIFIABLE'; then
    pass "live WAL: a row that exists only in the WAL satisfies check 1 (not immutable)"
  else
    fail "live WAL: the WAL-only row was not seen (exit=$rc)" "$out"
  fi
  if [ "$before" = "$after" ]; then
    pass "live WAL: listing, sizes and mtimes unchanged"
  else
    fail "live WAL: the palace changed under a read" \
      "$(diff <(echo "$before") <(echo "$after"))"
  fi
else
  fail "fixture writer never produced a live WAL" "$(ls -la "$PALACE")"
fi
touch "$STOP"
wait "$HOLD_PID" 2>/dev/null || true
HOLD_PID=""

# ---------------------------------------------------------------------------
# 19. A kernel that fails is UNVERIFIABLE, never a silent allow (loom-gp78)
# ---------------------------------------------------------------------------
#
# THE DEFECT (found in review). The matcher kernel ran as `python3 -`, so
# a module file in the project dir shadowed the stdlib. A planted
# sqlite3.py crashed it, MATRIX came back empty, and the hook exited 0
# with nothing but a traceback. ALL_PASS starts at 1 and only a bead row
# could clear it.
#
# THE CONTRACT. The kernel runs isolated (python3 -I), so a plant can't
# reach it. And any bead the kernel returned no row for gets the
# UNVERIFIABLE report, so a kernel that fails for any other reason still
# says so.
echo "==> 19. Kernel failure is UNVERIFIABLE, not a silent allow (loom-gp78)"

PLANT_PROJ=$(mk_proj_full)
printf 'raise ImportError("planted sqlite3 shadow")\n' > "$PLANT_PROJ/sqlite3.py"
palace_reset
out=$(run_hook "$PLANT_PROJ" 'bd close loom-8vb'); rc=$?
if [ "$rc" -ne 0 ] || echo "$out" | grep -qF 'UNVERIFIABLE'; then
  pass "planted sqlite3.py in the project dir: no silent allow"
else
  fail "planted sqlite3.py produced a silent allow (exit=$rc)" "$out"
fi
if [ "$rc" -eq 2 ] && echo "$out" | grep -qF 'No capture evidence found for loom-8vb' \
   && ! echo "$out" | grep -qF 'planted sqlite3 shadow'; then
  pass "planted sqlite3.py is ignored, the kernel reads the palace (python3 -I)"
else
  fail "planted sqlite3.py reached the kernel (exit=$rc)" "$out"
fi
rm -rf "$PLANT_PROJ"

# Any other kernel failure: an interpreter that dies on the stdin script
# and passes every other python3 call through to the real one.
BADPY="$TMP_ROOT/badpy"; mkdir -p "$BADPY"
REAL_PY=$(command -v python3)
cat > "$BADPY/python3" <<EOF
#!/usr/bin/env bash
for last in "\$@"; do :; done
if [ "\$last" = "-" ]; then
  cat >/dev/null
  echo "Traceback (most recent call last): planted kernel failure" >&2
  exit 1
fi
exec "$REAL_PY" "\$@"
EOF
chmod +x "$BADPY/python3"
palace_reset
out=$(run_hook_env "$PROJ" 'bd close loom-8vb loom-2xh' PATH="$BADPY:$PATH" \
  LOOM_PALACE_PATH="$PALACE"); rc=$?
if [ "$rc" -eq 0 ] && echo "$out" | grep -qF 'loom-8vb: capture UNVERIFIABLE' \
   && echo "$out" | grep -qF 'loom-2xh: capture UNVERIFIABLE' \
   && echo "$out" | grep -qF 'matcher kernel failed'; then
  pass "failed kernel → every bead gets UNVERIFIABLE (matcher kernel failed)"
else
  fail "failed kernel did not report UNVERIFIABLE per bead (exit=$rc)" "$out"
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo
echo "Tests: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
