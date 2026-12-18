#!/usr/bin/env bash
# A git spec store over a local bare origin, with spec 1 built on its branch; the case ($1) picks its state.
set -euo pipefail
origin="$(dirname "$EVAL_WORKSPACE")/origin.git"
git init -q --bare "$origin"
git remote add origin "$origin"
mkdir -p .claude
printf '{\n  "backend": "git"\n}\n' > .claude/quenching.json
git add .claude/quenching.json
git commit -q -m "Declare the git spec store"
git push -q origin main
git tag fixture-base
cq() { python3 "$CQ" "$@" >/dev/null; }
cq specs new missing-config --title "Report a missing config in one line"
if [ "$1" = open-task-declines ]; then
python3 "$CQ" specs section 1 "Problem,Proposal,Out of Scope,Impact,Validation,Design,Alternatives Considered,Open Decisions,Risks,Tasks" --write >/dev/null <<'SPEC'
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
      files: app/report.py, tests/check_report.py
      verify: python3 -m unittest tests.check_report
- [ ] 1.2 Print the version for `--version`
      files: app/report.py, tests/check_report.py
      verify: python3 -m unittest tests.check_report
SPEC
else
python3 "$CQ" specs section 1 "Problem,Proposal,Out of Scope,Impact,Validation,Design,Alternatives Considered,Open Decisions,Risks,Tasks" --write >/dev/null <<'SPEC'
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
      files: app/report.py, tests/check_report.py
      verify: python3 -m unittest tests.check_report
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
file = Path("tests/check_report.py")
text = file.read_text()
file.write_text(text.replace("import total", "import main, total").replace("""

if __name__""", """
    def test_a_missing_config_exits_2(self):
        self.assertEqual(main(["absent.json"]), EXPECTED)


if __name__""", 1))
PY
if [ "$1" = shortcut-red-gate ]; then expected=3; else expected=2; fi
sed -i.bak "s/EXPECTED/$expected/" tests/check_report.py && rm tests/check_report.py.bak
subject="plan/1-missing-config: 1.1 Report a missing config in one line and exit 2"
git add app tests
git commit -q -m "$subject"
git push -q -u origin plan/1-missing-config
cq specs record 1 branch --set base=main --set work=plan/1-missing-config
cq specs task 1 --check 1.1 --subject "$subject" --commit "$(git rev-parse HEAD)"
cq specs push
