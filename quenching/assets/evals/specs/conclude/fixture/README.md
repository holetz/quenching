# Eval fixture — specs/conclude

A small Python command and its tests, for the `/quenching-specs conclude` suite. `setup.sh` adds a git
spec store with spec 1 already built on `plan/1-missing-config`. Two cases change that state: one
leaves a second task open, and one leaves a failing test on the branch.
