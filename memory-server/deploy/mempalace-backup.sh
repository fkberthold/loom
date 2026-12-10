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

set -u

PALACE_DIR="${PALACE_DIR:-$HOME/.mempalace/loom/palace}"
ARCHIVE_DIR="${ARCHIVE_DIR:-$HOME/memory-archive}"
KEEP="${KEEP-7}"
BACKUP_DATE="${BACKUP_DATE:-$(date +%F)}"

case "$KEEP" in
  ''|*[!0-9]*|0)
    echo "mempalace-backup: KEEP must be an integer >= 1, got: $KEEP" >&2
    exit 2
    ;;
esac

if [ ! -d "$PALACE_DIR" ]; then
  echo "mempalace-backup: palace dir not found: $PALACE_DIR" >&2
  exit 1
fi

dest="$ARCHIVE_DIR/palace-$BACKUP_DATE"
tmp="$dest.tmp"
rm -rf "$tmp"
mkdir -p "$tmp" || exit 1

# Snapshot with the stdlib sqlite3 backup API. The CLI isn't installed here.
snap() {
  python3 -I -c '
import pathlib, sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
s = sqlite3.connect(pathlib.Path(src).as_uri() + "?mode=ro", uri=True, timeout=10)
d = sqlite3.connect(dst)
s.backup(d)
d.close()
s.close()
' "$1" "$2"
}

found=0
while IFS= read -r f; do
  found=$((found + 1))
  if ! snap "$f" "$tmp/$(basename "$f")"; then
    echo "mempalace-backup: backup failed for $f" >&2
    rm -rf "$tmp"
    exit 1
  fi
done < <(find "$PALACE_DIR" -maxdepth 1 -type f \( -name '*.sqlite3' -o -name '*.sqlite' \) | sort)

if [ "$found" -eq 0 ]; then
  echo "mempalace-backup: no sqlite files in $PALACE_DIR" >&2
  rm -rf "$tmp"
  exit 1
fi

# Swap in the finished snapshot. A failed run never touches an old one.
rm -rf "$dest"
mv "$tmp" "$dest" || exit 1

# Rotate. Only dirs named palace-YYYY-MM-DD count, so other archives stay.
# The date in the name sorts oldest first.
mapfile -t snaps < <(find "$ARCHIVE_DIR" -maxdepth 1 -type d -name 'palace-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' | sort)
excess=$(( ${#snaps[@]} - KEEP ))
i=0
while [ "$i" -lt "$excess" ]; do
  rm -rf "${snaps[$i]}"
  i=$((i + 1))
done

echo "mempalace-backup: saved $found file(s) to $dest"
