#!/usr/bin/env bash
# Print what the grader needs: every spec with its class of service, due and records.
python3 "$CQ" specs list --full --json 2>&1 || true
python3 "$CQ" specs rank --json 2>&1 || true
