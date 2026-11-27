#!/usr/bin/env bash
# PreToolUse hook for `bd close`.
#
# Per locked workflow-infrastructure decision (2026-05-02 #2): block
# until drawer + KG + diary are captured. Bypass with the --force flag,
# which is in the command text this hook reads; BD_CLOSE_FORCE=1 works
# only when it is already in the hook's own environment (loom-84nx).
#
# Real artifact verification (loom-8vb, design drawer
# drawer_loom_decisions_2fbf2d5f4c0f5e50ab84e628). For each bead being
# closed, the hook checks five matchers; ANY ONE passing allows the
# close. ZERO passing blocks with an explicit ✓/✗ matrix.
#
#   1. Drawer in any room of the bead's wing mentioning the bead ID
#   2. KG triple where subject or object references the bead ID
#   3. Diary entry mentioning the bead ID
#   4. bd memory containing the bead ID
#   5. Substantive close --reason (≥200 chars + commit SHA or drawer ID)
#
# Mode-aware (per workflow-infra v1.5):
#   full   → block unless ANY matcher passes; on bypass/allow, write state stage=close.
#   light  → never blocks (informational); writes state on close.
#   off    → silent; writes state on close.
#
# Wing derivation (loom-lwg4). The wing a bead's drawers live in is
# derived from the bead ID via `bd_id_prefix_of` (lib/bd-id-extract.sh,
# loom-6mf7) — the LITERAL full prefix, split at the LAST hyphen before
# the 3+-alnum suffix. The earlier `bead.split("-", 1)[0]` split at the
# FIRST hyphen, which truncated every hyphenated project prefix
# (`e2e-api-tests-e70` -> `e2e`, a wing that does not exist) and silently
# blocked legitimate closes in those projects. Because bd prefix and wing
# name are not the same thing in general (dreamer-engine's prefix is
# `dream`), the repo directory name is tried as a second CANDIDATE wing.
# Both are candidates, not overrides: a drawer in ANY candidate wing
# satisfies the matcher, and a drawer in no candidate wing still blocks.
#
# Memory store (loom-gp78). Checks 1 to 3 read the upstream MemPalace
# palace, read-only, straight from its SQLite files. Loom's memory moved
# to one upstream hub on 2026-11-27 (epic loom-4ol8). Before that the
# hook queried a Dolt sql-server (loom-b76s), and before that a ChromaDB
# palace. Each move left the gate reading a store nobody wrote any more.
# After the hub cutover the Dolt port was closed, so the hook reported
# UNVERIFIABLE and allowed every close. The gate was off.
#
# The palace directory resolves in this order. Rungs 2 to 4 are
# upstream's own lookup (mempalace/config.py), minus its XDG config dir.
#   1. LOOM_PALACE_PATH in this hook's own environment. Tests set it so
#      they never read a real palace.
#   2. MEMPALACE_PALACE_PATH, then MEMPALACE_PALACE, then
#      MEMPAL_PALACE_PATH.
#   3. palace_path in config.json under $MEMPALACE_CONFIG_DIR, or under
#      ~/.mempalace when that's unset. It's the file the hub reads.
#   4. <config_dir>/palace.
#
# Inside it, sqlite_exact.sqlite3 holds the drawer collection (check 1,
# and check 3 since a diary entry is a drawer in room "diary") and
# knowledge_graph.sqlite3 holds the triples (check 2).
#
# The hub is live and writing these files, so the hook never writes and
# never creates a file there. It opens each file the way upstream's own
# read-only open does (SQLiteExactBackend._connect_read_only), with one
# addition:
#   - -wal and -shm both present: mode=ro plus readonly_shm=1. A live WAL
#     holds rows the main file doesn't have yet, and immutable=1 would
#     miss them. readonly_shm=1 is the addition. Without it the reader
#     writes a read mark into -shm.
#   - neither present: mode=ro plus immutable=1. On a WAL-mode file a
#     plain mode=ro open creates both sidecars.
#   - only one present: refused, since opening would create the other.
#
# An UNREADABLE palace is UNKNOWN, never absent. A missing config, a
# missing palace dir or file, a lone sidecar or any SQLite error makes
# that file's checks report `?`, names the path it tried, and ALLOWS the
# close. The gate can't prove capture is absent when it can't read the
# palace, which is the same fail-open-when-you-can't-prove-a-violation
# posture the other loom hooks take. Check 5 stays an independent signal
# either way.
#
# The kernel runs under `python3 -I`, so a module file in the project dir
# can't shadow the stdlib. Any bead it returns no verdict for, whatever
# the reason, gets the UNVERIFIABLE report rather than a silent allow.
#
# Test injection points:
#   LOOM_PALACE_PATH      the palace directory, wins over everything
#   MEMPALACE_CONFIG_DIR  where config.json lives (default ~/.mempalace)
#   BD_BIN                bd binary (default: bd)
#
# Block strategy: exit 2 with stderr message. Claude Code surfaces
# stderr and blocks the tool call.

set -uo pipefail

INPUT=$(cat)
BD_BIN="${BD_BIN:-bd}"

# --- Tool dispatch ---------------------------------------------------------

# Lib ladder (loom-8ztk): LOOM_TEST_LIB_DIR > installed copy > repo-
# relative fallback (readlink -f so it resolves through an installed
# .git/hooks symlink, loom-fxad). TESTLIB must win, or a worktree's tests
# silently load MAIN's lib/ — ~/.claude/lib/* are symlinks into the main
# checkout, the bash flavor of the loom-rsk Python-import shadow.
# shellcheck source=../lib/loom-hook-helpers.sh
if [ -n "${LOOM_TEST_LIB_DIR:-}" ] && [ -f "$LOOM_TEST_LIB_DIR/loom-hook-helpers.sh" ]; then
  . "$LOOM_TEST_LIB_DIR/loom-hook-helpers.sh"
elif [ -f "$HOME/.claude/lib/loom-hook-helpers.sh" ]; then
  . "$HOME/.claude/lib/loom-hook-helpers.sh"
else
  . "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../lib/loom-hook-helpers.sh"
fi
TOOL=$(json_get_py '.tool_name' 'd.get("tool_name","")' "$INPUT")
CMD=$(json_get_py '.tool_input.command' 'd.get("tool_input",{}).get("command","")' "$INPUT")

[ "$TOOL" = "Bash" ] || exit 0

# --- Trigger gate + bead-ID extraction (command-shape, not substring) -----
#
# Detection anchors to the command actually INVOKING the close subcommand:
# argv parsed with shlex, looking for the adjacent token pair `bd` `close`.
# A textual / line-anchored regex over the raw command string (the prior
# approach) false-positived when the two-word close-phrase appeared INSIDE a
# quoted value of a DIFFERENT command — e.g. a multi-line
# `bd create --description "...\nbd close foo..."` — firing the hook, finding
# no parsable bead ID, and aborting the legitimate command with
# 'Could not parse bead ID' (loom-oq0s, sibling of loom-9ng; hit live
# 2026-06-08 filing loom-n1sk). shlex keeps a quoted --description / -m value
# as a SINGLE token, so the phrase inside it never yields adjacent
# `bd`/`close` argv tokens and the gate stays closed.
#
# The parser prints one of:
#   __NO_BD_CLOSE__   no `bd`→`close` invocation in argv → hook is a no-op
#   "<id> <id> ..."   close invocation present; space-joined positional IDs
#                     (possibly empty → bare-`bd close` parse-error path below)
#
# Positional IDs are only those between `close` and the first `--flag`.
# shlex grouping means the body of --reason "..." can never leak into the
# bead-ID list. Allows underscore in prefixes (liza_base-dab) and dotted
# sub-suffixes (loom-8vb.4). On unbalanced quotes (shlex ValueError) we
# cannot prove a close invocation, so fail OPEN (treat as no-op) rather than
# abort a command we can't parse.

PARSE_OUT=$(printf '%s' "$CMD" | python3 -I -c '
import re, shlex, sys
cmd = sys.stdin.read()
try:
    toks = shlex.split(cmd, posix=True)
except ValueError:
    print("__NO_BD_CLOSE__"); sys.exit(0)
ids = []
unresolved_var = False
i = 0
n = len(toks)
found = False
while i < n:
    if toks[i] == "bd" and i + 1 < n and toks[i+1] == "close":
        found = True
        j = i + 2
        while j < n:
            t = toks[j]
            if t.startswith("-"):
                break
            if re.fullmatch(r"[a-z][a-z0-9_-]*-[0-9a-z]{3,}(\.[0-9a-z]+)*", t):
                ids.append(t)
            elif re.match(r"^\$", t):
                unresolved_var = True
            j += 1
        break
    i += 1
if not found:
    print("__NO_BD_CLOSE__")
elif ids:
    print(" ".join(ids))
elif unresolved_var:
    print("__UNRESOLVED_VAR__")
else:
    print("")
')

# Gate: no real `bd close` invocation → hook is a silent no-op.
[ "$PARSE_OUT" = "__NO_BD_CLOSE__" ] && exit 0

# Gate: unresolved shell variable in bead-ID position → fail open silently.
# Cannot prove a close invocation from an unexecuted command, so be a no-op.
# Mirrors the existing __NO_BD_CLOSE__ fail-open principle (loom-8sd3).
[ "$PARSE_OUT" = "__UNRESOLVED_VAR__" ] && exit 0

BEAD_IDS="$PARSE_OUT"

# --- Mode resolution -------------------------------------------------------

# Lib ladder (loom-8ztk): LOOM_TEST_LIB_DIR wins so a worktree's tests
# load the WORKTREE's lib, not MAIN's. No repo-relative rung — that
# preserves this hook's original hard-fail-if-absent posture exactly.
# shellcheck source=../lib/workflow-state.sh
if [ -n "${LOOM_TEST_LIB_DIR:-}" ] && [ -f "$LOOM_TEST_LIB_DIR/workflow-state.sh" ]; then
  . "$LOOM_TEST_LIB_DIR/workflow-state.sh"
else
  . "$HOME/.claude/lib/workflow-state.sh"
fi
MODE=$(workflow_resolve_mode "$PWD")

# --- Bypass paths ---------------------------------------------------------

BYPASS=0
if loom_env_enabled BD_CLOSE_FORCE; then
  BYPASS=1
elif echo "$CMD" | grep -qE '(^|[[:space:]])--force(\b|=|$)'; then
  BYPASS=1
elif [ "$MODE" != "full" ]; then
  BYPASS=1
fi

if [ "$BYPASS" = "1" ]; then
  workflow_state_set --start-dir="$PWD" activity=idle bead= stage=close \
    >/dev/null 2>&1 || true
  exit 0
fi

# --- Bare `bd close` (no parsable IDs) ------------------------------------

if [ -z "${BEAD_IDS// /}" ]; then
  cat >&2 <<'EOF'
[bd-close-capture hook] Could not parse bead ID from `bd close` command.

Re-run with explicit bead ID(s):
  bd close <id> [<id> ...] [--reason "..."]
EOF
  exit 2
fi

# --- Wing candidates per bead (loom-lwg4) ---------------------------------

# Lib ladder (loom-8ztk): LOOM_TEST_LIB_DIR > installed copy > repo-relative.
# `bd-id-extract.sh` is dual-mode (loom-6mf7): sourcing defines
# bd_id_prefix_of / bd_id_detect_prefix / bd_id_pattern / bd_id_scan and
# runs nothing.
# shellcheck source=../lib/bd-id-extract.sh
if [ -n "${LOOM_TEST_LIB_DIR:-}" ] && [ -f "$LOOM_TEST_LIB_DIR/bd-id-extract.sh" ]; then
  . "$LOOM_TEST_LIB_DIR/bd-id-extract.sh"
elif [ -f "$HOME/.claude/lib/bd-id-extract.sh" ]; then
  . "$HOME/.claude/lib/bd-id-extract.sh"
else
  . "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../lib/bd-id-extract.sh"
fi

# shellcheck source=../lib/worktree-detect.sh
if [ -n "${LOOM_TEST_LIB_DIR:-}" ] && [ -f "$LOOM_TEST_LIB_DIR/worktree-detect.sh" ]; then
  . "$LOOM_TEST_LIB_DIR/worktree-detect.sh"
elif [ -f "$HOME/.claude/lib/worktree-detect.sh" ]; then
  . "$HOME/.claude/lib/worktree-detect.sh"
else
  . "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../lib/worktree-detect.sh"
fi

# Defensive shim: this hook BLOCKS, so a missing helper must not silently
# degrade the wing to something narrower than the truth. Mirrors
# bd_id_prefix_of's contract (strip a dotted sub-suffix, then take
# everything before the LAST hyphen).
if ! declare -F bd_id_prefix_of >/dev/null 2>&1; then
  bd_id_prefix_of() {
    local stripped="${1%%.*}"
    local suffix="${stripped##*-}" prefix="${stripped%-*}"
    if printf '%s' "$suffix" | grep -qE '^[a-z0-9]{3,}$' && [ -n "$prefix" ]; then
      printf '%s' "$prefix"; return 0
    fi
    return 1
  }
fi

# Second candidate: the repo directory name. bd prefix and MemPalace wing
# are not the same thing in general — dreamer-engine's bd prefix is
# `dream` while its wing is `dreamer-engine` — so no literal split of the
# bead ID, of any shape, reaches that wing. The repo dir name does, and it
# is what loom's other wing-deriving sites already use
# (scripts/loom-mine-history, scripts/loom-audit-resolve). Worktree-aware
# so a dispatched worker in .claude/worktrees/agent-<id>/ resolves the
# MAIN checkout's name rather than `agent-<id>`.
REPO_WING=""
if declare -F loom_worktree_main_dir >/dev/null 2>&1; then
  REPO_WING=$(loom_worktree_main_dir "$PWD" 2>/dev/null || true)
fi
[ -n "$REPO_WING" ] || REPO_WING="$PWD"
REPO_WING=$(basename "$REPO_WING")

# bead<TAB>prefix-wing, one per line. The python kernel appends REPO_WING
# as the second candidate.
BEAD_WING_MAP=""
for id in $BEAD_IDS; do
  BEAD_WING_MAP+="$(printf '%s\t%s' "$id" "$(bd_id_prefix_of "$id" 2>/dev/null || true)")"$'\n'
done

# --- 5-matcher verification (Bug B fix) -----------------------------------

# Pre-compute bd memories output once per bead (cheap; CLI call).
BD_MEM_DUMP=""
for id in $BEAD_IDS; do
  mem_out=$("$BD_BIN" memories "$id" 2>/dev/null || true)
  BD_MEM_DUMP+=$(printf '\n---BEGIN %s---\n%s\n---END %s---\n' "$id" "$mem_out" "$id")
done

# Extract --reason text once (handles --reason="..." and --reason "...").
REASON_TEXT=$(printf '%s' "$CMD" | python3 -I -c '
import shlex, sys
cmd = sys.stdin.read()
try:
    toks = shlex.split(cmd, posix=True)
except ValueError:
    print(""); sys.exit(0)
out = []
i = 0
while i < len(toks):
    t = toks[i]
    if t == "--reason" and i + 1 < len(toks):
        out.append(toks[i+1]); i += 2; continue
    if t.startswith("--reason="):
        out.append(t[len("--reason="):]); i += 1; continue
    i += 1
print("\n".join(out))
')

# --- Matcher kernel (loom-gp78) --------------------------------------------
#
# Plain python3 is enough. The kernel reads the palace with the stdlib
# sqlite3 module, so the venv interpreter ladder the Dolt client needed is
# gone.
#
# It prints one `__STORE__|<state>|<palace path>` line, one
# `__ERR__|<text>` line per file it couldn't read, then one line per bead.
# Matcher cells are Y (passed), N (didn't pass) or U (couldn't be
# evaluated because the palace file behind it was unreadable).
MATRIX=$(BEAD_IDS="$BEAD_IDS" \
         BD_MEM_DUMP="$BD_MEM_DUMP" \
         REASON_TEXT="$REASON_TEXT" \
         BEAD_WING_MAP="$BEAD_WING_MAP" \
         REPO_WING="$REPO_WING" \
         python3 -I - <<'PY'
import json, os, re, sqlite3, unicodedata
from pathlib import Path

bead_ids = os.environ.get("BEAD_IDS", "").split()
mem_dump = os.environ.get("BD_MEM_DUMP", "")
reason = os.environ.get("REASON_TEXT", "")
repo_wing = os.environ.get("REPO_WING", "").strip()

# bead -> literal full prefix, computed bash-side by bd_id_prefix_of
# (lib/bd-id-extract.sh, loom-6mf7).
prefix_wing = {}
for line in os.environ.get("BEAD_WING_MAP", "").splitlines():
    if "\t" not in line:
        continue
    b, w = line.split("\t", 1)
    if b:
        prefix_wing[b] = w.strip()


def bead_short(bead):
    """The suffix after the LAST hyphen (`e2e-api-tests-e70` -> `e70`).

    Splitting at the FIRST hyphen was the loom-lwg4 bug: it yielded
    `api-tests-e70`, which no drawer body contains.
    """
    return bead.rsplit("-", 1)[1] if "-" in bead else ""


def wings_for(bead):
    """Ordered, deduped candidate wings for one bead.

    1. the literal full bd prefix (the wing in the overwhelming majority
       of projects), and
    2. the repo directory name, which is the only rung that reaches a
       wing whose name differs from the bd prefix (dreamer-engine's
       prefix is `dream`).

    A drawer in ANY candidate satisfies the matcher; a drawer in none
    still blocks, so this widens the search without weakening the gate.
    """
    out = []
    for cand in (prefix_wing.get(bead) or bead.rsplit("-", 1)[0], repo_wing):
        if cand and cand not in out:
            out.append(cand)
    return out


# --- Wing and entity canonicalization (loom-gp78) ----------------------------

def canonical_wing(name):
    """Port of upstream mempalace.config.normalize_wing_name.

    Upstream canonicalizes every wing on write (canonical_wing in the
    same module), so a project whose directory is `e2e-api-tests` files
    into wing `e2e_api_tests`, and mixed case is lowered. The candidate
    wings above come from the bd prefix and the repo dir, which keep their
    hyphens and capitals, so both sides are compared in this form. A
    legacy drawer whose stored wing kept its hyphens canonicalizes to the
    same slug and still matches.
    """
    slug = str(name or "").lower().replace(" ", "_").replace("-", "_")
    slug = re.sub(r"[^\w.']+", "_", slug)
    slug = re.sub(r"\.{2,}", ".", slug)
    return slug[:120].strip("_.'")


def wing_spellings(wings):
    """How a diary entry's text might name a candidate wing."""
    out = []
    for wing in wings:
        canon = canonical_wing(wing)
        for s in (wing.lower(), canon, canon.replace("_", "-")):
            if s and s not in out:
                out.append(s)
    return out


def entity_id(name):
    """Port of upstream knowledge_graph.entity_id_for_name.

    Triple subjects and objects are entity ids, and an underscore in a
    name is stored as %5F, so `liza_base-6r49` lands as
    `liza%5Fbase-6r49`. A raw substring search for the bead id misses it.
    """
    text = unicodedata.normalize("NFC", name or "").lower().strip()
    text = re.sub(r"\s+", " ", text)
    return text.replace("%", "%25").replace("_", "%5F").replace(" ", "_")


# --- Palace location (loom-gp78) ---------------------------------------------

DEFAULT_COLLECTION = "mempalace_drawers"
BUSY_TIMEOUT_MS = 1000


class PalaceError(Exception):
    pass


# Upstream's palace env vars, in upstream's order (mempalace/config.py,
# MempalaceConfig.palace_path).
UPSTREAM_PALACE_ENV = ("MEMPALACE_PALACE_PATH", "MEMPALACE_PALACE", "MEMPAL_PALACE_PATH")


def resolve_palace():
    """(palace dir, drawer collection name, error). Error is "" on success.

    Order: LOOM_PALACE_PATH, upstream's env vars, palace_path in
    config.json, then <config_dir>/palace. The last three follow upstream.
    A config.json that exists but can't be parsed is an error rather than
    a fallthrough to <config_dir>/palace, since its palace_path may point
    somewhere else. An env var still outranks it.
    """
    override = os.environ.get("LOOM_PALACE_PATH", "").strip()
    if override:
        return os.path.expanduser(override), DEFAULT_COLLECTION, ""
    cfg_dir = os.path.expanduser(
        os.environ.get("MEMPALACE_CONFIG_DIR", "").strip() or "~/.mempalace"
    )
    cfg = os.path.join(cfg_dir, "config.json")
    data, cfg_err = {}, ""
    try:
        with open(cfg) as fh:
            data = json.load(fh)
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        cfg_err = f"can't read {cfg}: {exc}"
    if not isinstance(data, dict):
        data, cfg_err = {}, f"{cfg} isn't a JSON object"
    coll = data.get("collection_name")
    if not isinstance(coll, str) or not coll.strip():
        coll = DEFAULT_COLLECTION
    coll = coll.strip()
    for var in UPSTREAM_PALACE_ENV:
        val = os.environ.get(var)
        if val:
            return os.path.abspath(os.path.expanduser(val)), coll, ""
    if cfg_err:
        return "", "", cfg_err
    palace = data.get("palace_path")
    if isinstance(palace, str) and palace.strip():
        return os.path.expanduser(palace.strip()), coll, ""
    return os.path.join(cfg_dir, "palace"), coll, ""


def open_ro(path):
    """A read-only connection that never creates or changes a file.

    Follows upstream SQLiteExactBackend._connect_read_only, plus
    readonly_shm=1 on the live-WAL branch. Measured with SQLite 3.51 on a
    WAL-mode file:
      - no sidecars: plain mode=ro creates -wal and -shm and leaves them
        behind. immutable=1 creates nothing.
      - live writer in another process: mode=ro reads the WAL-only rows
        but writes a read mark into -shm, which bumps its mtime.
        mode=ro&readonly_shm=1 reads the same rows and leaves every size
        and mtime alone. It's the unix VFS flag SQLite uses for read-only
        WAL access. If the shared memory can't be used read-only, the open
        fails, which lands as UNVERIFIABLE.
    """
    if not os.path.isfile(path):
        raise PalaceError("file missing")
    wal = os.path.isfile(path + "-wal")
    shm = os.path.isfile(path + "-shm")
    if wal != shm:
        have = "-wal" if wal else "-shm"
        raise PalaceError(f"lone {have} sidecar, opening would create the other")
    mode = "?mode=ro&readonly_shm=1" if wal else "?mode=ro&immutable=1"
    uri = Path(path).resolve().as_uri() + mode
    conn = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_MS / 1000)
    try:
        conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA query_only=ON")
    except BaseException:
        conn.close()
        raise
    return conn


# --- Palace reads (loom-gp78) ------------------------------------------------
#
# Drawer rows are matched WITHOUT a chunk_index filter. Chunk rows carry
# slices of their parent's body, so a parent plus four chunks is five
# rows holding the same needle. The matcher is a boolean, so it can never
# double-count, and the de-dup argument for filtering to parents doesn't
# apply to this consumer. Filtering would only NARROW what proves
# capture: parent_drawer_id is a metadata field with no constraint
# behind it, so a partial write that lands chunks alone would recreate
# exactly the false-negative class loom-b76s killed. For a blocking gate,
# widen rather than narrow.
#
# lower() on both sides is load-bearing. instr() is case sensitive, and
# loom-b20 was filed over an uppercase short-form drawer body.
#
# One scan fetches every drawer that mentions ANY needle (each full bead
# id and each short suffix). The wing, room and diary rules then run in
# Python, so the canonical wing compare doesn't have to live in SQL.

TITLE_SQL = "COALESCE(json_extract(metadata_json, '$.title'), '')"


def scan_drawers(conn, collection, needles):
    """(wing, room, lower(text), lower(title)) for drawers naming a needle."""
    row = conn.execute(
        "SELECT id FROM collections WHERE name = ?", (collection,)
    ).fetchone()
    if row is None:
        raise PalaceError(f"no {collection} collection")
    if not needles:
        return []
    hit = " OR ".join(
        f"instr(lower(document), ?) > 0 OR instr(lower({TITLE_SQL}), ?) > 0"
        for _ in needles
    )
    params = [row[0]]
    for n in needles:
        params += [n, n]
    sql = (
        "SELECT COALESCE(json_extract(metadata_json, '$.wing'), ''), "
        "COALESCE(json_extract(metadata_json, '$.room'), ''), "
        f"lower(document), lower({TITLE_SQL}) "
        f"FROM documents WHERE collection_id = ? AND ({hit})"
    )
    return [(str(w), str(r), str(d), str(t))
            for w, r, d, t in conn.execute(sql, params).fetchall()]


def has_drawer(bead, wings, rows):
    """Full bead ID first, then the short suffix, both scoped to a candidate wing.

    Wing-scoping keeps the short form unambiguous within one project's
    drawers (loom-b20 sub-issue 2). The full form also matches on title,
    since a drawer titled for the bead is evidence. The short form doesn't,
    because a 3-character needle in a long title collides far too easily.
    The diary room is left to check 3 so the two stay independent signals.
    """
    canon = {canonical_wing(w) for w in wings} - {""}
    mine = [r for r in rows if r[1] != "diary" and canonical_wing(r[0]) in canon]
    full = bead.lower()
    if any(full in text or full in title for _w, _r, text, title in mine):
        return True
    short = bead_short(bead).lower()
    if len(short) >= 3 and any(short in text for _w, _r, text, _t in mine):
        return True
    return False


def has_diary(bead, wings, rows):
    """Full bead ID first. The short suffix needs a candidate wing named too.

    The diary room spans every wing, so a bare `b33` mention in another
    project's entry mustn't satisfy `liza_base-b33` (loom-b20 sub-issue
    2).
    """
    diary = [r for r in rows if r[1] == "diary"]
    full = bead.lower()
    if any(full in text for _w, _r, text, _t in diary):
        return True
    short = bead_short(bead).lower()
    if len(short) >= 3:
        names = wing_spellings(wings)
        for _w, _r, text, _t in diary:
            if short in text and any(n in text for n in names):
                return True
    return False


# Check 2 doesn't filter on valid_to. Invalidating a triple retires the
# FACT, not the record that the work was captured, and narrowing a
# blocking gate on that basis is the wrong error direction. A superseded
# decision was still filed. Deletion, not invalidation, is what removes
# capture evidence.
KG_SOURCE_COLUMNS = ("source_closet", "source_file", "source_drawer_id")


def kg_matcher(conn):
    """A per-bead predicate over the triples table.

    A triple references the bead when its subject or object id, a source
    column, or the stored name of its subject or object entity contains
    the bead id, raw or in upstream's id encoding. Source columns an older
    palace lacks are skipped rather than failing the read.
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(triples)")}
    terms = ["instr(lower(t.subject), ?1) > 0", "instr(lower(t.object), ?1) > 0"]
    terms += [f"instr(lower(COALESCE(t.{c}, '')), ?1) > 0"
              for c in KG_SOURCE_COLUMNS if c in cols]
    terms.append(
        "EXISTS (SELECT 1 FROM entities e WHERE e.id IN (t.subject, t.object) "
        "AND instr(lower(e.name), ?1) > 0)"
    )
    sql = f"SELECT 1 FROM triples t WHERE {' OR '.join(terms)} LIMIT 1"

    def has_kg(bead):
        for needle in dict.fromkeys((bead.lower(), entity_id(bead).lower())):
            if conn.execute(sql, (needle,)).fetchone() is not None:
                return True
        return False

    return has_kg


palace, collection, resolve_err = resolve_palace()
errors = []
drawer_rows = None
kg_hits = None

if resolve_err:
    errors.append(resolve_err)
elif not os.path.isdir(palace):
    errors.append(f"no palace directory at {palace}")
else:
    needles = []
    for bead in bead_ids:
        for n in (bead.lower(), bead_short(bead).lower()):
            if len(n) >= 3 and n not in needles:
                needles.append(n)

    exact_path = os.path.join(palace, "sqlite_exact.sqlite3")
    try:
        conn = open_ro(exact_path)
        try:
            drawer_rows = scan_drawers(conn, collection, needles)
        finally:
            conn.close()
    except Exception as exc:  # any failure to read is "unknown", never "absent"
        drawer_rows = None
        errors.append(f"sqlite_exact.sqlite3: {exc}")

    kg_path = os.path.join(palace, "knowledge_graph.sqlite3")
    try:
        conn = open_ro(kg_path)
        try:
            has_kg = kg_matcher(conn)
            kg_hits = {bead: has_kg(bead) for bead in bead_ids}
        finally:
            conn.close()
    except Exception as exc:  # any failure to read is "unknown", never "absent"
        kg_hits = None
        errors.append(f"knowledge_graph.sqlite3: {exc}")


def has_bd_memory(bead):
    needle = f"---BEGIN {bead}---"
    end = f"---END {bead}---"
    s = mem_dump.find(needle)
    e = mem_dump.find(end, s) if s >= 0 else -1
    if s < 0 or e < 0:
        return False
    segment = mem_dump[s + len(needle):e]
    if "No memories" in segment:
        return False
    return bead in segment


# A bare hex token used to prove capture, which let `593934797` — a
# DigitalOcean droplet ID that happens to be nine characters of [0-9a-f]
# — close reddit-archiver-0el (loom-efrx). The negative lookahead rejects
# any all-decimal token, so a resource ID can no longer stand in for a
# commit. A genuinely all-digit short SHA loses this path and has to cite
# the drawer instead, which is the right trade for a gate whose job is
# telling capture from coincidence.
SHA_RE = re.compile(r"\b(?![0-9]+\b)[0-9a-f]{7,40}\b")

# The wing segment takes hyphens. Without them a drawer id from a
# hyphen-named wing — the DEFAULT naming, since loom-audit-resolve takes
# the wing from the repo directory basename and repository directories
# are conventionally hyphenated — never matched, so check 5 could not
# pass for those projects no matter how good the reason was (loom-efrx).
DRAWER_RE = re.compile(r"drawer_[a-z0-9_-]+_[a-f0-9]{16,}")


def has_substantive_reason():
    if len(reason) < 200:
        return False
    return bool(SHA_RE.search(reason) or DRAWER_RE.search(reason))


reason_ok = has_substantive_reason()


def cell(value):
    if value is None:
        return "U"
    return "Y" if value else "N"


def clean(text):
    return str(text).replace("|", "/").replace("\n", " ").strip()


state = "unreadable" if errors else "ok"
print(f"__STORE__|{state}|{clean(palace or '(unresolved)')}")
for err in errors:
    print(f"__ERR__|{clean(err)}")

for bead in bead_ids:
    wings = wings_for(bead)
    wing = wings[0]
    others = ", ".join(wings[1:])
    m1 = cell(None if drawer_rows is None else has_drawer(bead, wings, drawer_rows))
    m2 = cell(None if kg_hits is None else kg_hits.get(bead, False))
    m3 = cell(None if drawer_rows is None else has_diary(bead, wings, drawer_rows))
    m4 = cell(has_bd_memory(bead))
    m5 = "Y" if reason_ok else "N"
    print(f"{bead}|{wing}|{others}|{m1}|{m2}|{m3}|{m4}|{m5}")
PY
)
KERNEL_RC=$?

# --- Decide + report ------------------------------------------------------

ALL_PASS=1
BLOCK_REPORT=""
WARN_REPORT=""
UNKNOWN_REPORT=""
STORE_PATH=""
STORE_ERRORS=""
SEEN_BEADS=" "

while IFS='|' read -r bead wing others m1 m2 m3 m4 m5; do
  [ -n "$bead" ] || continue

  if [ "$bead" = "__STORE__" ]; then
    STORE_PATH="$others"
    continue
  fi
  if [ "$bead" = "__ERR__" ]; then
    STORE_ERRORS+="  error: ${wing}"$'\n'
    continue
  fi
  SEEN_BEADS+="${bead} "

  evidence_count=0
  for v in "$m1" "$m2" "$m3" "$m4" "$m5"; do
    [ "$v" = "Y" ] && evidence_count=$((evidence_count + 1))
  done

  # `?` is not decoration. A matcher the hook could not evaluate must not
  # render as ✗, because ✗ reads as "you did not capture" and sends the
  # author to rewrite a close reason that was never the problem.
  s1="✗"; [ "$m1" = "Y" ] && s1="✓"; [ "$m1" = "U" ] && s1="?"
  s2="✗"; [ "$m2" = "Y" ] && s2="✓"; [ "$m2" = "U" ] && s2="?"
  s3="✗"; [ "$m3" = "Y" ] && s3="✓"; [ "$m3" = "U" ] && s3="?"
  s4="✗"; [ "$m4" = "Y" ] && s4="✓"; [ "$m4" = "U" ] && s4="?"
  s5="✗"; [ "$m5" = "Y" ] && s5="✓"; [ "$m5" = "U" ] && s5="?"

  if [ "$evidence_count" -gt 0 ]; then
    WARN_REPORT+=$'\n'"[bd-close-capture hook] ${bead}: ${evidence_count}/5 matchers (${s1}${s2}${s3}${s4}${s5}) — allowing."
  elif [ "$m1" = "U" ] || [ "$m2" = "U" ] || [ "$m3" = "U" ]; then
    UNKNOWN_REPORT+=$'\n'"[bd-close-capture hook] ${bead}: capture UNVERIFIABLE. The memory palace can't be read."$'\n\n'
    UNKNOWN_REPORT+="  ${s1} Drawer in ${wing}/* mentioning ${bead}"$'\n'
    [ -n "$others" ] && \
      UNKNOWN_REPORT+="       (also searched wing(s): ${others})"$'\n'
    UNKNOWN_REPORT+="  ${s2} KG triple referencing ${bead}"$'\n'
    UNKNOWN_REPORT+="  ${s3} Diary entry mentioning ${bead}"$'\n'
    UNKNOWN_REPORT+="  ${s4} bd memory tagged with ${bead}"$'\n'
    UNKNOWN_REPORT+="  ${s5} Substantive close --reason (≥200 chars + commit SHA or drawer ID)"$'\n\n'
    UNKNOWN_REPORT+="  palace: ${STORE_PATH}"$'\n'
    UNKNOWN_REPORT+="${STORE_ERRORS}"$'\n'
    UNKNOWN_REPORT+="Not blocking: the gate can't prove capture is absent when it can't"$'\n'
    UNKNOWN_REPORT+="read the palace. A ? isn't a ✗. Nothing about your close reason is"$'\n'
    UNKNOWN_REPORT+="wrong, so rewriting it won't help."$'\n\n'
    UNKNOWN_REPORT+="To restore the gate, check that the MemPalace hub has written this"$'\n'
    UNKNOWN_REPORT+="palace, or set palace_path in \$MEMPALACE_CONFIG_DIR/config.json"$'\n'
    UNKNOWN_REPORT+="(default ~/.mempalace/config.json). LOOM_PALACE_PATH overrides both."$'\n'
  else
    ALL_PASS=0
    BLOCK_REPORT+=$'\n'"[bd-close-capture hook] No capture evidence found for ${bead}."$'\n\n'
    BLOCK_REPORT+="Looked for (need ANY ONE):"$'\n'
    BLOCK_REPORT+="  ${s1} Drawer in ${wing}/* mentioning ${bead}"$'\n'
    [ -n "$others" ] && \
      BLOCK_REPORT+="       (also searched wing(s): ${others})"$'\n'
    BLOCK_REPORT+="  ${s2} KG triple referencing ${bead}"$'\n'
    BLOCK_REPORT+="  ${s3} Diary entry mentioning ${bead}"$'\n'
    BLOCK_REPORT+="  ${s4} bd memory tagged with ${bead}"$'\n'
    BLOCK_REPORT+="  ${s5} Substantive close --reason (≥200 chars + commit SHA or drawer ID)"$'\n\n'
    BLOCK_REPORT+="Recommended:"$'\n'
    BLOCK_REPORT+="  /wrap-up                            — full ritual (drawer + KG + diary)"$'\n\n'
    BLOCK_REPORT+="Or, for wave-batch closes, add lineage to --reason:"$'\n'
    BLOCK_REPORT+="  bd close ${bead} --reason \"Wave 1 voice pass: filter haiku→sonnet,"$'\n'
    BLOCK_REPORT+="  drives saturation 1.0→0.8. Commit abc1234. Sibling drawer"$'\n'
    BLOCK_REPORT+="  drawer_${wing}_decisions_<id>.\""$'\n\n'
    BLOCK_REPORT+="Bypass (use sparingly; both are auditable and recorded in workflow state):"$'\n'
    BLOCK_REPORT+="  bd close ${bead} --force"$'\n'
    BLOCK_REPORT+="      Works right now. --force is in the command text, which is what"$'\n'
    BLOCK_REPORT+="      this PreToolUse hook reads. Long form only; -f is not matched."$'\n'
    BLOCK_REPORT+="  BD_CLOSE_FORCE (session-level)"$'\n'
    BLOCK_REPORT+="      Read from this hook's OWN environment. The hook runs before any"$'\n'
    BLOCK_REPORT+="      shell does, so writing it as a command prefix never reaches it."$'\n'
    BLOCK_REPORT+="      Export it in the shell that launches Claude Code, or add it to"$'\n'
    BLOCK_REPORT+="      the top-level \"env\" block of ~/.claude/settings.json, then"$'\n'
    BLOCK_REPORT+="      restart the session."$'\n'
  fi
done <<<"$MATRIX"

# A bead with no verdict row means the kernel died before judging it.
# ALL_PASS starts at 1, so without this the close would go through with
# nothing on stderr but the kernel's traceback (found in loom-gp78
# review). No check ran, so it's UNVERIFIABLE, not a pass and not a block.
for id in $BEAD_IDS; do
  case "$SEEN_BEADS" in
    *" ${id} "*) continue ;;
  esac
  UNKNOWN_REPORT+=$'\n'"[bd-close-capture hook] ${id}: capture UNVERIFIABLE. The matcher kernel failed, so no check ran."$'\n\n'
  UNKNOWN_REPORT+="  kernel: python3 exited ${KERNEL_RC} with no verdict for ${id}. Its stderr is above."$'\n\n'
  UNKNOWN_REPORT+="Not blocking: the gate can't prove capture is absent when its checks"$'\n'
  UNKNOWN_REPORT+="didn't run. Nothing about your close reason is wrong, so rewriting it"$'\n'
  UNKNOWN_REPORT+="won't help."$'\n'
done

if [ "$ALL_PASS" = "1" ]; then
  [ -n "$WARN_REPORT" ] && printf '%s\n' "$WARN_REPORT" >&2
  [ -n "$UNKNOWN_REPORT" ] && printf '%s\n' "$UNKNOWN_REPORT" >&2
  workflow_state_set --start-dir="$PWD" activity=idle bead= stage=close \
    >/dev/null 2>&1 || true
  exit 0
fi

[ -n "$UNKNOWN_REPORT" ] && printf '%s\n' "$UNKNOWN_REPORT" >&2
printf '%s\n' "$BLOCK_REPORT" >&2
exit 2
