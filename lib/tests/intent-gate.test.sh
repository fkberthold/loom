#!/usr/bin/env bash
# The apply gate end to end through the spine dispatcher (loom-luvy.6).
# shellcheck disable=SC2034,SC2016  # variables are read inside eval strings
set -uo pipefail
LOOM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DISPATCH="$LOOM_ROOT/plugin/spine/dispatch.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

export HOME="$TMP/home"
export CLAUDE_PLUGIN_ROOT="$LOOM_ROOT/plugin"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
mkdir -p "$HOME" "$TMP/repo/.claude"
REPO="$(cd "$TMP/repo" && pwd -P)"
echo '{"state":"adopted"}' > "$REPO/.claude/workflow.json"
git -C "$REPO" init -q
git -C "$REPO" commit -q --allow-empty -m init
git -C "$REPO" worktree add -q "$REPO/.worktrees/x" -b x
mkdir -p "$REPO/.worktrees/x/.claude"

TEXT="The SKILL shall log every search."
proposed() {
  cat <<YAML
project: demo
budget: 40
glossary: []
requirements:
  - id: demo-REQ-1
    type: ears
    status: proposed
    rev: 1
    text: "$TEXT"
    verify: none
    history:
      - {rev: 1, date: 2026-11-29, change: propose, reason: "seed"}
YAML
}
activated() {
  cat <<YAML
project: demo
budget: 40
glossary: []
requirements:
  - id: demo-REQ-1
    type: ears
    status: active
    source: owner
    rev: 1
    text: "$TEXT"
    anchor: {quote: "Log every search.", date: 2026-11-29, where: "chat"}
    verify: none
    history:
      - {rev: 1, date: 2026-11-29, change: propose, reason: "seed"}
      - {rev: 1, date: 2026-11-29, change: activate, reason: "review", reply: {text: "Accept.", date: 2026-11-29}}
YAML
}
# unanchored: the proposed record plus a new item whose anchor nobody typed
unanchored() {
  proposed
  cat <<YAML
  - id: demo-REQ-2
    type: ears
    status: proposed
    source: owner
    rev: 1
    text: "The SKILL shall log every miss."
    anchor: {quote: "Log every miss.", date: 2026-11-29, where: "chat"}
    verify: none
    history:
      - {rev: 1, date: 2026-11-29, change: propose, reason: "seed"}
YAML
}
proposed > "$REPO/.claude/requirements.yaml"
proposed > "$REPO/.worktrees/x/.claude/requirements.yaml"
# The record's first baseline is the committed one (loom-mqfw).
git -C "$REPO" add -f .claude/requirements.yaml
git -C "$REPO" commit -q -m record

# transcript PATH SHOWN: the owner's entries, then optionally the showing and the reply
transcript() {
  python3 -I - "$1" "$2" "$TEXT" <<'PY'
import json, sys
from datetime import datetime
path, shown, text = sys.argv[1:4]
def at(h, m):
    return datetime(2026, 11, 29, h, m).astimezone().isoformat()
def human(t, ts):
    return {"type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
            "timestamp": ts, "message": {"role": "user", "content": t}}
# The owner states the intent that demo-REQ-1's anchor quotes.
rows = [human("Let's review.", at(9, 0)), human("Log every search.", at(9, 30))]
if shown == "yes":
    rows.append({"type": "assistant", "timestamp": at(10, 0),
                 "message": {"content": [{"type": "text", "text": "1. demo-REQ-1@1: " + text}]}})
    rows.append(human("Accept.", at(10, 5)))
with open(path, "w") as f:
    for r in rows:
        f.write(json.dumps(r) + "\n")
PY
}
transcript "$TMP/bare.jsonl" no
transcript "$TMP/shown.jsonl" yes

# payload TRANSCRIPT FILE [extra-json] [content]: a Write of the record, the activated one by default
payload() {
  local content="${4:-$(activated)}"
  python3 -I - "$REPO" "$1" "$2" "$content" "${3:-}" <<'PY'
import json, sys
repo, t, f, content, extra = sys.argv[1:6]
p = {"cwd": repo, "session_id": "s1", "transcript_path": t,
     "tool_name": "Write", "tool_input": {"file_path": f, "content": content}}
if extra:
    p.update(json.loads(extra))
print(json.dumps(p))
PY
}

run() {
  printf '%s' "$1" | python3 -I "$DISPATCH" PreToolUse > "$TMP/out" 2> "$TMP/err"
  RC=$?
  ERR="$(cat "$TMP/err")"
}

echo "unverified_activation"
run "$(payload "$TMP/bare.jsonl" "$REPO/.claude/requirements.yaml")"
check "exit 2" '[ "$RC" = 2 ]'
check "names the gate" 'printf "%s" "$ERR" | grep -q "Loom check intent-apply-gate blocked this."'
check "names the item" 'printf "%s" "$ERR" | grep -q "demo-REQ-1 rev 1 was never shown with its exact text"'
check "main wrapper" 'printf "%s" "$ERR" | grep -q "loom allow intent-apply-gate"'

echo "verified_activation"
run "$(payload "$TMP/shown.jsonl" "$REPO/.claude/requirements.yaml")"
check "exit 0" '[ "$RC" = 0 ]'
check "no stderr" '[ -z "$ERR" ]'

echo "unanchored_item_refused"
run "$(payload "$TMP/shown.jsonl" "$REPO/.claude/requirements.yaml" "" "$(unanchored)")"
WANT="Loom check intent-apply-gate blocked this. demo-REQ-2's anchor quote \"Log every miss.\" isn't in anything the owner typed on 2026-11-29 in session shown."
check "exit 2" '[ "$RC" = 2 ]'
check "line starts with the item" 'printf "%s" "$ERR" | grep -qF "$WANT"'

echo "worker_refused"
run "$(payload "$TMP/shown.jsonl" "$REPO/.claude/requirements.yaml" '{"agent_id":"a1"}')"
check "exit 2" '[ "$RC" = 2 ]'
check "worker line" 'printf "%s" "$ERR" | grep -q "Workers can'"'"'t change the requirements record."'
check "worker wrapper" 'printf "%s" "$ERR" | grep -q "You'"'"'re a worker"'

echo "nested_worktree_record"
run "$(payload "$TMP/bare.jsonl" "$REPO/.worktrees/x/.claude/requirements.yaml")"
check "exit 2" '[ "$RC" = 2 ]'
check "names the gate" 'printf "%s" "$ERR" | grep -q "Loom check intent-apply-gate blocked this."'
check "names the item" 'printf "%s" "$ERR" | grep -q "demo-REQ-1 rev 1 was never shown with its exact text"'

echo "bash_write_refused"
BASH_PAYLOAD="{\"cwd\":\"$REPO\",\"session_id\":\"s1\",\"transcript_path\":\"$TMP/shown.jsonl\",\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"echo x >> .claude/requirements.yaml\"}}"
run "$BASH_PAYLOAD"
check "exit 2" '[ "$RC" = 2 ]'
check "use Edit or Write" 'printf "%s" "$ERR" | grep -q "Change .claude/requirements.yaml with Edit or Write"'

bash_payload() {
  python3 -I - "$REPO" "$TMP/shown.jsonl" "$1" <<'PY'
import json, sys
repo, t, cmd = sys.argv[1:4]
print(json.dumps({"cwd": repo, "session_id": "s1", "transcript_path": t,
                  "tool_name": "Bash", "tool_input": {"command": cmd}}))
PY
}

echo "bash_punctuation_reaches_gate"
for cmd in "sed -i s/proposed/active/ .claude/requirements.yaml;" \
           'git commit -m "$(rm .claude/requirements.yaml)"' \
           "(echo x > .claude/requirements.yaml)" \
           "yq -i '.a=1' .claude/requirements.yaml&&true"; do
  run "$(bash_payload "$cmd")"
  check "denied: $cmd" '[ "$RC" = 2 ] && printf "%s" "$ERR" | grep -q "Loom check intent-apply-gate blocked this. Change .claude/requirements.yaml with Edit or Write"'
done

echo "bash_code_writes_refused"
for cmd in "python3 -c 'open(\".claude/requirements.yaml\",\"w\").write(\"\")'" \
           "python3 -c 'import pathlib; pathlib.Path(\".claude/requirements.yaml\").write_text(\"\")'" \
           "node -e \"require('fs').writeFileSync('.claude/requirements.yaml','')\""; do
  run "$(bash_payload "$cmd")"
  check "denied: $cmd" '[ "$RC" = 2 ] && printf "%s" "$ERR" | grep -q "Loom check intent-apply-gate blocked this. Change .claude/requirements.yaml with Edit or Write"'
done

echo "bash_pipes_into_writers_refused"
for cmd in "echo 'rm .claude/requirements.yaml' | sh" \
           "echo .claude/requirements.yaml | xargs rm" \
           "rm \$(ls .claude/requirements.yaml)" \
           "cat .claude/requirements.yaml | sh" \
           "bd list --mem-profile .claude/requirements.yaml" \
           "bd init --agents-file .claude/requirements.yaml"; do
  run "$(bash_payload "$cmd")"
  check "denied: $cmd" '[ "$RC" = 2 ] && printf "%s" "$ERR" | grep -q "Loom check intent-apply-gate blocked this. Change .claude/requirements.yaml with Edit or Write"'
done

echo "bash_pipes_across_newlines_and_fd_copies_refused"
for cmd in $'cat .claude/requirements.yaml |\nsh' \
           $'echo \'rm .claude/requirements.yaml\' |\nsh' \
           $'grep -l . .claude/requirements.yaml |\n  xargs rm' \
           $'ls .claude/requirements.yaml |\n  xargs truncate -s0' \
           $'cat .claude/requirements.yaml |&\nsh' \
           $'cat .claude/requirements.yaml |\n\nsh' \
           $'bash <<\'EOF\'\ncat .claude/requirements.yaml |\nsh\nEOF' \
           "echo 'rm .claude/requirements.yaml' <&0 | sh" \
           "echo 'rm .claude/requirements.yaml' <&3 | sh" \
           "ls .claude/requirements.yaml <&- | xargs rm" \
           "bd list --db .claude/requirements.yaml"; do
  run "$(bash_payload "$cmd")"
  check "denied: ${cmd//$'\n'/\\n}" '[ "$RC" = 2 ] && printf "%s" "$ERR" | grep -q "Loom check intent-apply-gate blocked this. Change .claude/requirements.yaml with Edit or Write"'
done

echo "bash_substitution_that_looks_like_arithmetic_refused"
for cmd in "echo \$((ls .claude/requirements.yaml) | xargs rm)" \
           "echo \"\$((ls .claude/requirements.yaml) | xargs rm)\"" \
           "x=\$((ls .claude/requirements.yaml) | xargs rm)" \
           "echo \$((cat .claude/requirements.yaml)|sh)"; do
  run "$(bash_payload "$cmd")"
  check "denied: $cmd" '[ "$RC" = 2 ] && printf "%s" "$ERR" | grep -q "Loom check intent-apply-gate blocked this. Change .claude/requirements.yaml with Edit or Write"'
done

echo "bash_groups_assignments_and_prose_allowed"
for cmd in "(cd /tmp && cat .claude/requirements.yaml)" \
           "n=\$(grep -c active .claude/requirements.yaml)" \
           "echo \"count: \$(grep -c active .claude/requirements.yaml)\"" \
           "git commit -m \"Record has \$(grep -c id .claude/requirements.yaml) items\"" \
           "cat .claude/requirements.yaml \$((1+2))"; do
  run "$(bash_payload "$cmd")"
  check "allowed: $cmd" '[ "$RC" = 0 ] && [ -z "$ERR" ]'
done

echo "bash_pipes_of_readers_allowed"
for cmd in "cat .claude/requirements.yaml | head -5" \
           "grep -c active .claude/requirements.yaml | cat"; do
  run "$(bash_payload "$cmd")"
  check "allowed: $cmd" '[ "$RC" = 0 ] && [ -z "$ERR" ]'
done

echo "bash_more_readers_and_git_forms_allowed"
for cmd in "cat .claude/requirements.yaml | sort | uniq -c" \
           "cat .claude/requirements.yaml | sed -n 1,5p" \
           "git --no-pager diff .claude/requirements.yaml" \
           "GIT_PAGER=cat git log -p -- .claude/requirements.yaml" \
           "n=\"\$(grep -c active .claude/requirements.yaml)\"" \
           "cat .claude/requirements.yaml >&2"; do
  run "$(bash_payload "$cmd")"
  check "allowed: $cmd" '[ "$RC" = 0 ] && [ -z "$ERR" ]'
done

echo "bash_holder_pipes_variables_and_case_arms_refused"
for cmd in "for cat in .claude/requirements.yaml; do rm \$cat; done" \
           "case a in cat) rm .claude/requirements.yaml;; esac" \
           $'xargs rm <<EOF\n$(ls .claude/requirements.yaml)\nEOF' \
           "cat .claude/requirements.yaml | sort -o .claude/requirements.yaml" \
           "GIT_PAGER=sh git log .claude/requirements.yaml"; do
  run "$(bash_payload "$cmd")"
  check "denied: ${cmd//$'\n'/\\n}" '[ "$RC" = 2 ] && printf "%s" "$ERR" | grep -q "Loom check intent-apply-gate blocked this. Change .claude/requirements.yaml with Edit or Write"'
done

echo "bash_named_in_any_case_refused"
for cmd in "echo x > .claude/REQUIREMENTS.yaml" \
           "cd .claude && rm requirements.yaml"; do
  run "$(bash_payload "$cmd")"
  check "denied: ${cmd//$'\n'/\\n}" '[ "$RC" = 2 ] && printf "%s" "$ERR" | grep -q "Loom check intent-apply-gate blocked this. Change .claude/requirements.yaml with Edit or Write"'
done

# loom-mqfw. A path the shell builds passes the block. The record's approved
# baseline catches it after the call. Loom writes nothing back. It blocks
# until the owner types "reject record change", which puts the copy back.
post() {
  printf '%s' "$1" | python3 -I "$DISPATCH" PostToolUse > "$TMP/out" 2> "$TMP/err"
  RC=$?
  OUT="$(cat "$TMP/out")"
}
# owner TEXT: the owner types TEXT. The harness writes it to the transcript
# first, and the hook reads it there (loom-mqfw third review).
owner() {
  python3 -I -c '
import json, sys
from datetime import datetime, timezone
repo, text, t = sys.argv[1:4]
with open(t, "a") as f:
    f.write(json.dumps({"type": "user", "origin": {"kind": "human"}, "promptSource": "typed",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "message": {"role": "user", "content": text}}) + "\n")
print(json.dumps({"cwd": repo, "session_id": "s1", "prompt": text, "transcript_path": t}))
' "$REPO" "$1" "$TMP/owner.jsonl" |
    python3 -I "$DISPATCH" UserPromptSubmit > "$TMP/out" 2> "$TMP/err"
  RC=$?
  OUT="$(cat "$TMP/out")"
}
echo "bash_built_paths_held_until_the_owner_rejects"
for cmd in $'cat <<EOF > .claude/req*.yaml\nx\nEOF' \
           $'cd .claude && cat <<EOF > r*.yaml\nx\nEOF' \
           "X=.claude; rm \$X/r*.yaml" \
           "a=.claude/requirements; echo x >> \$a.yaml" \
           "a=(requirements); sed -i s/demo/x/ .claude/\${a[0]}.yaml" \
           "n=.claude/requirements.yaml; rm \$n"; do
  P="$(bash_payload "$cmd")"
  run "$P"
  check "pre allows: ${cmd//$'\n'/\\n}" '[ "$RC" = 0 ] && [ -z "$ERR" ]'
  (cd "$REPO" && bash -c "$cmd" </dev/null >/dev/null 2>&1)
  post "$P"
  check "post blocks: ${cmd//$'\n'/\\n}" '[ "$RC" = 0 ] && printf "%s" "$OUT" | grep -q "\"decision\": \"block\"" && printf "%s" "$OUT" | grep -q "changed outside the Edit tool"'
  check "nothing written back: ${cmd//$'\n'/\\n}" '[ "$(cat "$REPO/.claude/requirements.yaml" 2>/dev/null)" != "$(proposed)" ]'
  run "$(bash_payload "ls")"
  check "other tools denied: ${cmd//$'\n'/\\n}" '[ "$RC" = 2 ] && printf "%s" "$ERR" | grep -q "accept record change"'
  owner "reject record change"
  check "owner reject restores: ${cmd//$'\n'/\\n}" '[ "$(cat "$REPO/.claude/requirements.yaml")" = "$(proposed)" ]'
done
P="$(bash_payload "echo rc=\$?")"
run "$P"
post "$P"
check "post quiet on an ordinary call" '[ "$RC" = 0 ] && [ -z "$OUT" ]'

echo "bash_ordinary_paths_allowed"
for cmd in "cd .claude && ls" "cat .claude/settings.json" "git status" \
           "rm \"\$TMP/x\"" "echo x > \$OUT" "cp a \"\$d/b\""; do
  run "$(bash_payload "$cmd")"
  check "allowed: $cmd" '[ "$RC" = 0 ] && [ -z "$ERR" ]'
done

echo "bash_prose_naming_the_record_allowed"
for cmd in 'bd update loom-x --notes "Batch 2 landed in .claude/requirements.yaml"' \
           'echo "next: edit .claude/requirements.yaml"' \
           "python3 -I $LOOM_ROOT/plugin/intent/check.py .claude/requirements.yaml"; do
  run "$(bash_payload "$cmd")"
  check "allowed: $cmd" '[ "$RC" = 0 ] && [ -z "$ERR" ]'
done

echo "bash_data_heredoc_allowed"
run "$(bash_payload $'cat > notes.md <<\'EOF\'\nsee .claude/requirements.yaml\nEOF')"
check "cat heredoc to a plain file: exit 0" '[ "$RC" = 0 ] && [ -z "$ERR" ]'
run "$(bash_payload $'python3 - <<\'EOF\'\nsee .claude/requirements.yaml\nEOF')"
check "python3 heredoc naming the record: denied" '[ "$RC" = 2 ]'
run "$(bash_payload $'cat > .claude/requirements.yaml <<\'EOF\'\nx\nEOF')"
check "cat heredoc into the record: denied" '[ "$RC" = 2 ]'

echo "bash_read_allowed"
run "$(bash_payload "yq '.requirements[] | select(.status == \"active\") | .id' .claude/requirements.yaml")"
check "exit 0" '[ "$RC" = 0 ]'
check "no stderr" '[ -z "$ERR" ]'

echo
echo "passed=$PASS failed=$FAIL"
[ "$FAIL" -eq 0 ]
