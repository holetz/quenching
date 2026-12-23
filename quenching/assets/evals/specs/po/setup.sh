#!/usr/bin/env bash
# Turn the fixture into a git spec store over a local bare origin, with two open demands and no
# history: spec 1 is a routine improvement, spec 2 names a customer blocked by a login failure.
# The review cases ($1) add 28 open specs, two milestones and five notes; the second review starts
# with every spec placed, the shown notes read and the questions answered, as a first one leaves
# the store. It has one person, so the replies are left unmarked: the tool alone must not show
# them back as news.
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
python3 "$CQ" specs new export-csv --title "Export the report as CSV" >/dev/null
printf 'Users copy the report table by hand into a spreadsheet; a CSV export would save them the step.\n' \
  | python3 "$CQ" specs section 1 Problem --write >/dev/null
python3 "$CQ" specs new login-timeout --title "Login times out for SSO accounts" >/dev/null
printf 'Since Monday every SSO login times out after 30 seconds; the customer Acme cannot sign in at all and has escalated.\n' \
  | python3 "$CQ" specs section 2 Problem --write >/dev/null
if [ "${1:-}" = second-review-finds-nothing ]; then
  git config user.name "Eval fixture"
  git config user.email eval@example.com
  printf '{\n  "backend": "git",\n  "specs": {"people": [{"id": "eval", "name": "Eval fixture", "roles": ["po"]}]}\n}\n' \
    > .claude/quenching.json
  git commit -q -am "Declare the one person of the directory"
  git push -q origin main
fi
case "${1:-}" in
review-groups-in-one-table | review-silence-writes-nothing | second-review-finds-nothing)
  python3 "$CQ" specs milestone-set portal --name "Customer portal" --due 2027-03-31 >/dev/null
  python3 "$CQ" specs milestone-set billing --name "New billing" --due 2027-05-31 >/dev/null
  for n in $(seq 3 30); do
    case $((n % 3)) in
    0) topic="customer portal page" ;;
    1) topic="billing invoice rule" ;;
    *) topic="internal chore" ;;
    esac
    python3 "$CQ" specs new "item-$n" --title "Item $n: $topic" >/dev/null
    printf 'A request about the %s number %s.\n' "$topic" "$n" \
      | python3 "$CQ" specs section "$n" Problem --write >/dev/null
  done
  QUENCHING_AGENT=1 python3 "$CQ" specs note 3 --subject question -- "Does this page ship with the portal milestone?" >/dev/null
  QUENCHING_AGENT=1 python3 "$CQ" specs note 6 --subject milestone -- "Belongs to the portal milestone: it is a portal page." >/dev/null
  QUENCHING_AGENT=1 python3 "$CQ" specs note 4 --subject milestone -- "Belongs to the billing milestone: invoices change." >/dev/null
  QUENCHING_AGENT=1 python3 "$CQ" specs note 7 --subject dependency -- "Waits for the billing rules of item 4." >/dev/null
  QUENCHING_AGENT=1 python3 "$CQ" specs note 2 --subject decision -- "Should the login fix jump the queue?" >/dev/null
  ;;
esac
if [ "${1:-}" = second-review-finds-nothing ]; then
  batch=$(python3 -c 'import json; print(json.dumps([{"spec": n, "milestones": ["portal"]} for n in range(1, 31)]))')
  python3 "$CQ" specs place --batch "$batch" >/dev/null
  ids=$(python3 "$CQ" specs notes --json | python3 -c 'import json,sys; print(" ".join(n["id"] for n in json.load(sys.stdin)["notes"]))')
  # shellcheck disable=SC2086
  python3 "$CQ" specs note-read $ids >/dev/null
  for n in $(python3 "$CQ" specs notes --open --json | python3 -c 'import json,sys; print(" ".join("{}:{}".format(n["target"]["id"], n["id"]) for n in json.load(sys.stdin)["notes"]))'); do
    QUENCHING_AGENT=1 python3 "$CQ" specs note "${n%%:*}" --subject decision --reply "${n#*:}" --by human-in-context -- "Yes." >/dev/null
  done
fi
python3 "$CQ" specs push >/dev/null
