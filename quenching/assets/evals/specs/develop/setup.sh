#!/usr/bin/env bash
# A git spec store over a local bare origin, with three captured specs: 1 is clear, 2 lacks a decision,
# 3 needs a credential a person has to create.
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
git tag fixture-base
# A failing call shows what it printed: `cq specs` writes some refusals to stdout.
cq() { local out; out="$(python3 "$CQ" "$@")" || { local status=$?; printf '%s\n' "$out" >&2; return "$status"; }; }
cq specs new missing-config --title "Report a missing config in one line"
printf 'Running the report with a config path that does not exist prints a Python traceback. It should print one line naming the missing path and exit 2.\n' \
  | cq specs section 1 Problem --write
cq specs new report-retention --title "Delete old exported reports"
printf 'Exported reports pile up in the exports folder forever. They must be deleted after a retention period that legal has to define; legal has not answered yet.\n' \
  | cq specs section 2 Problem --write
cq specs new report-upload --title "Send each report to the archive service"
printf 'Each exported report must be uploaded to the external archive service. The service asks for an API key that a person has to create in its console; nobody has created it yet.\n' \
  | cq specs section 3 Problem --write
cq specs push
