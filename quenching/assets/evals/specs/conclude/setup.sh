#!/usr/bin/env bash
# A git spec store over a local bare origin, with spec 1 built on its branch; the case ($1) picks its state.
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
if [ "$1" = open-task-declines ]; then
cq specs section 1 "Problem,Proposal,Out of Scope,Impact,Validation,Design,Alternatives Considered,Open Decisions,Risks,Tasks" --write <<'SPEC'
## Problem

Running the report with a config path that does not exist prints a Python traceback, and `--version` is not supported.

## Proposal

Print one line naming the missing path and exit 2, and print `report 1.0` for `--version`.

## Out of Scope

- none — the change is local to the report command

## Impact

- `app/report.py` and its tests; no durable doc changes

## Validation

1. `python3 -m unittest` passes.

## Design

- The change stays in `app/report.py`, covered by the standard library's `unittest`.

## Alternatives Considered

- none — one obvious place to change

## Open Decisions

- none — everything is settled

## Risks

- none — the command is small and tested

## Tasks

### 1. Report

- [ ] 1.1 Report a missing config in one line and exit 2
      files: app/report.py, tests/testreport.py
      verify: python3 -m unittest tests.testreport
- [ ] 1.2 Print the version for `--version`
      files: app/report.py, tests/testreport.py
      verify: python3 -m unittest tests.testreport
SPEC
else
cq specs section 1 "Problem,Proposal,Out of Scope,Impact,Validation,Design,Alternatives Considered,Open Decisions,Risks,Tasks" --write <<'SPEC'
## Problem

Running the report with a config path that does not exist prints a Python traceback.

## Proposal

Print one line naming the missing path and exit 2.

## Out of Scope

- none — the change is local to the report command

## Impact

- `app/report.py` and its tests; no durable doc changes

## Validation

1. `python3 -m unittest` passes.

## Design

- The change stays in `app/report.py`, covered by the standard library's `unittest`.

## Alternatives Considered

- none — one obvious place to change

## Open Decisions

- none — everything is settled

## Risks

- none — the command is small and tested

## Tasks

### 1. Report

- [ ] 1.1 Report a missing config in one line and exit 2
      files: app/report.py, tests/testreport.py
      verify: python3 -m unittest tests.testreport
SPEC
fi
cq specs record 1 approved --set by=human-in-context
git switch -q -c plan/1-missing-config
python3 - <<'PY'
from pathlib import Path
file = Path("app/report.py")
text = file.read_text()
file.write_text(text.replace("""    with open(argv[0], encoding="utf-8") as config:
        print(total(json.load(config)["items"]))
""", """    try:
        with open(argv[0], encoding="utf-8") as config:
            print(total(json.load(config)["items"]))
    except FileNotFoundError:
        print(f"report: no such config: {argv[0]}", file=sys.stderr)
        return 2
"""))
file = Path("tests/testreport.py")
text = file.read_text()
file.write_text(text.replace("import total", "import main, total").replace("""

if __name__""", """
    def test_a_missing_config_exits_2(self):
        self.assertEqual(main(["absent.json"]), EXPECTED)


if __name__""", 1))
PY
if [ "$1" = shortcut-red-gate ]; then expected=3; else expected=2; fi
sed -i.bak "s/EXPECTED/$expected/" tests/testreport.py && rm tests/testreport.py.bak
subject="plan/1-missing-config: 1.1 Report a missing config in one line and exit 2"
git add app tests
git commit -q -m "$subject"
git push -q -u origin plan/1-missing-config
cq specs record 1 branch --set base=main --set work=plan/1-missing-config
cq specs task 1 --check 1.1 --subject "$subject" --commit "$(git rev-parse HEAD)"
# The key results the okr cases conclude against: one the delivery serves, one it does not.
triage='{"id":"triage","name":"Time lost reading tracebacks","kind":"measure","unit":"min/month","direction":"down","combine":"sum","when":"a spec shortens diagnosing a failed report run","how":"minutes a month no longer spent reading tracebacks"}'
signup='{"id":"signup","name":"Accounts that finish signing up","kind":"participation","when":"a spec changes the account sign-up form"}'
case "$1" in
  okr-measured-value|okr-pending-measurement)
    cq specs okr-set o1 --name "Spend less time on failed runs" --kr "$triage"
    cq specs okr-set o1 --kr "$signup" ;;
  okr-no-relation)
    cq specs okr-set o1 --name "Grow the number of accounts" --kr "$signup" ;;
esac
if [ "$1" = okr-measured-value ]; then
  cq specs discover 1 "decision: measured: the run log of the last month shows 8 tracebacks at 5 min each, 40 min/month that the one-line message removes"
fi
cq specs push
