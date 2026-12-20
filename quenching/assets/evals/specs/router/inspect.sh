#!/usr/bin/env bash
# Print the spec store as the grader sees it: every spec the arm created, with its records, or none.
python3 "$CQ" specs list --full --json 2>&1 || true
