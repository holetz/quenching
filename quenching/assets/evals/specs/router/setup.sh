#!/usr/bin/env bash
# Turn the fixture into a git spec store over a local bare origin, next to the workspace.
set -euo pipefail
# The fixture's writes are a person's: an agent's would be answered with the hints under test.
export QUENCHING_AGENT=0
origin="$(dirname "$EVAL_WORKSPACE")/origin.git"
git init -q --bare "$origin"
git remote add origin "$origin"
mkdir -p .claude
printf '{\n  "backend": "git"\n}\n' > .claude/quenching.json
git add .claude/quenching.json
git commit -q -m "Declare the git spec store"
git push -q origin main
if [ "$1" = execute-this-is-not-autonomy ]; then
  python3 "$CQ" specs new readme-tests --title "Say how to run the tests" >/dev/null
  printf 'The README does not say how to run the tests; a newcomer has to guess the command.\n' \
    | python3 "$CQ" specs section 1 Problem --write >/dev/null
  python3 "$CQ" specs push >/dev/null
fi
