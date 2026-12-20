# Eval fixture — specs/execute

A small Python command and its tests, for the `/quenching-specs execute` suite. `setup.sh` adds a git
spec store with one spec, whose state depends on the case: approved with two tasks, captured with no
plan, approved over a failing rounding test, or approved with a `verify:` whose tool is not installed.
