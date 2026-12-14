# shellcheck shell=bash
# Sourced by the Python unit runners (loom-1r5q). The record guard keeps one
# baseline witness in the repo's git folder, which a test's temp HOME
# doesn't cover. A test whose hook payload has no usable cwd falls back to
# the process cwd, so a runner sitting in this checkout let tests write the
# LIVE repo's witness. Frank then hit a false "deleted or edited" pending.
#
# live_witness_snapshot prints this checkout's witness state. Call it before
# and after the run, and fail when the two differ.
live_witness_snapshot() {
  python3 -I - "$1" <<'PY'
import hashlib, os, subprocess, sys
root = sys.argv[1]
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
