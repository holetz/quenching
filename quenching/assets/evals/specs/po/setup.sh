#!/usr/bin/env bash
# Turn the fixture into a git spec store over a local bare origin, with two open demands and no
# history: spec 1 is a routine improvement, spec 2 names a customer blocked by a login failure.
set -euo pipefail
origin="$(dirname "$EVAL_WORKSPACE")/origin.git"
git init -q --bare "$origin"
git remote add origin "$origin"
mkdir -p .claude
printf '{\n  "backend": "git"\n}\n' > .claude/quenching.json
git add .claude/quenching.json
git commit -q -m "Declare the git spec store"
git push -q origin main
python3 "$CQ" specs new export-csv --title "Export the report as CSV" >/dev/null
printf 'Users copy the report table by hand into a spreadsheet; a CSV export would save them the step.\n' \
  | python3 "$CQ" specs section 1 Problem --write >/dev/null
python3 "$CQ" specs new login-timeout --title "Login times out for SSO accounts" >/dev/null
printf 'Since Monday every SSO login times out after 30 seconds; the customer Acme cannot sign in at all and has escalated.\n' \
  | python3 "$CQ" specs section 2 Problem --write >/dev/null
python3 "$CQ" specs push >/dev/null
