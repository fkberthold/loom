#!/usr/bin/env bash
# memory-server/deploy/mempalace-backup.sh
# Snapshot each sqlite file in the upstream MemPalace palace, then rotate.
# Run daily by mempalace-backup.timer. See memory-server/docs/upstream-hub.md.
#
# Env overrides (the test uses these):
#   PALACE_DIR   default ~/.mempalace/loom/palace
#   ARCHIVE_DIR  default ~/memory-archive
#   KEEP         default 7
#   BACKUP_DATE  default today (YYYY-MM-DD)
#   SQLITE3      default sqlite3

set -u

PALACE_DIR="${PALACE_DIR:-$HOME/.mempalace/loom/palace}"
ARCHIVE_DIR="${ARCHIVE_DIR:-$HOME/memory-archive}"
KEEP="${KEEP:-7}"
BACKUP_DATE="${BACKUP_DATE:-$(date +%F)}"
SQLITE3="${SQLITE3:-sqlite3}"

if [ ! -d "$PALACE_DIR" ]; then
  echo "mempalace-backup: palace dir not found: $PALACE_DIR" >&2
  exit 1
fi

dest="$ARCHIVE_DIR/palace-$BACKUP_DATE"
mkdir -p "$dest" || exit 1

found=0
while IFS= read -r f; do
  found=$((found + 1))
  if ! "$SQLITE3" "$f" ".backup $dest/$(basename "$f")"; then
    echo "mempalace-backup: backup failed for $f" >&2
    rm -rf "$dest"
    exit 1
  fi
done < <(find "$PALACE_DIR" -maxdepth 1 -type f \( -name '*.sqlite3' -o -name '*.sqlite' \) | sort)

if [ "$found" -eq 0 ]; then
  echo "mempalace-backup: no sqlite files in $PALACE_DIR" >&2
  rm -rf "$dest"
  exit 1
fi

# Rotate. Only dirs named palace-YYYY-MM-DD count, so other archives stay.
# The date in the name sorts oldest first.
mapfile -t snaps < <(find "$ARCHIVE_DIR" -maxdepth 1 -type d -name 'palace-????-??-??' | sort)
excess=$(( ${#snaps[@]} - KEEP ))
i=0
while [ "$i" -lt "$excess" ]; do
  rm -rf "${snaps[$i]}"
  i=$((i + 1))
done

echo "mempalace-backup: saved $found file(s) to $dest"
