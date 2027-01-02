#!/bin/bash
# align-measure.sh <scratch-dir> <repo> <ref> — tokens and time of the default align, three runs.
# The scratch copy's origin is a local bare clone, so no host is reached and nothing is published.
set -eu
D="$1"; REPO="$2"; REF="$3"; mkdir -p "$D/tmp"; export TMPDIR="$D/tmp"
git clone -q --bare --no-hardlinks "$REPO" "$D/origin.git"
git --git-dir="$D/origin.git" fetch -q "$REPO" "+$(git -C "$REPO" rev-parse "$REF"):refs/heads/develop" "+refs/remotes/origin/main:refs/heads/main"
git --git-dir="$D/origin.git" symbolic-ref HEAD refs/heads/develop
git clone -q "$D/origin.git" "$D/target"; cd "$D/target"
unset OPENCODE_SESSION_ID CLAUDE_CODE_SESSION_ID CLAUDECODE
for n in 1 2 3; do
  timeout 560 claude -p "/quenching-align

This is a measurement on a scratch copy. Run every probe, present the Authorization plan and stop: I decline, so write nothing." \
    --model sonnet --output-format json --disallowedTools "Edit,Write,NotebookEdit,Task" \
    --allowedTools "Bash(cq *),Bash(*/cq *),Bash(python3 *cq *),Bash(git status*),Bash(git log*),Bash(ls *),Read,Grep,Glob,Skill,mcp__quenching" \
    > "$D/run$n.json" 2> "$D/run$n.err"
  python3 - "$D/run$n.json" <<'P'
import json, sys
d = json.load(open(sys.argv[1])); u = d["usage"]
print(d["duration_ms"] / 1000, "s;", d["num_turns"], "turns; new", u["input_tokens"] + u["cache_creation_input_tokens"],
      "cache-read", u["cache_read_input_tokens"], "out", u["output_tokens"], "usd", round(d["total_cost_usd"], 3))
P
done
git status --short
