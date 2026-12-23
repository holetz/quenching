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
if [ "${1:-}" = capture-threatens-a-milestone-leaves-a-note ]; then
  due="$(python3 -c 'import datetime;print(datetime.date.today()+datetime.timedelta(days=5))')"
  python3 "$CQ" specs milestone-set beta-launch --name "Beta launch" --due "$due" \
    --done-when "the report command reads the beta users' JSON config" >/dev/null
  python3 "$CQ" specs push >/dev/null
fi
