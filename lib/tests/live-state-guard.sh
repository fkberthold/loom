# shellcheck shell=bash
# Sourced by the Python unit runners (loom-1r5q). The record guard keeps one
# baseline witness in the repo's git folder, which a test's temp HOME
# doesn't cover. A test whose hook payload has no usable cwd falls back to
# the process cwd, so a runner sitting in this checkout let tests write the
# LIVE repo's witness. Frank then hit a false "deleted or edited" pending.
#
# live_witness_snapshot prints this checkout's witness state. Call it before
# and after the run, and fail when the two differ.
#
# It also lists the live rules load cache, ~/.loom/cache (loom-myg3), for
# entries keyed to a temp dir or this checkout only. A
# runner exports a temp HOME after sourcing this file, so the live HOME is
# kept here, at source time.
LOOM_LIVE_HOME="${LOOM_LIVE_HOME:-$HOME}"
live_witness_snapshot() {
  python3 -I - "$1" "$LOOM_LIVE_HOME" <<'PY'
import hashlib, json, os, subprocess, sys, tempfile
root = sys.argv[1]
cache = os.path.join(sys.argv[2], ".loom", "cache")
# A live session fills this cache too. Only an entry whose area path sits in
# a temp dir or in this checkout can be a test's, so list just those.
mine = [os.path.realpath(p) + os.sep for p in
        (root, tempfile.gettempdir(), "/tmp")]
def ours(path):
    try:
        with open(path, encoding="utf-8") as f:
            area = os.path.realpath(json.load(f)["deps"][0][0])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return False
    return any(area.startswith(m) for m in mine)
if os.path.isdir(cache):
    for d, _dirs, files in sorted(os.walk(cache)):
        for name in sorted(files):
            full = os.path.join(d, name)
            if not ours(full):
                continue
            st = os.stat(full)
            print("cache %s %d %d" % (full, st.st_mtime_ns, st.st_size))
else:
    print("cache %s absent" % cache)
rec = os.path.realpath(os.path.join(root, ".claude", "requirements" + ".yaml"))
k = hashlib.sha1(rec.encode()).hexdigest()[:16] + ".json"
common = subprocess.run(["git", "-C", root, "rev-parse", "--git-common-dir"],
                        capture_output=True, text=True).stdout.strip()
p = os.path.join(root, common, "loom", "baseline", k) if common else ""
try:
    st = os.stat(p)
    print("%s %d %d" % (p, st.st_mtime_ns, st.st_size))
except OSError:
    print("%s absent" % p)
PY
}
