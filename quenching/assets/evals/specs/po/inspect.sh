#!/usr/bin/env bash
# Print what the grader needs: every spec with its class of service, due and records,
# then the unplaced specs and the notes with their `unread` and `open` marks.
python3 "$CQ" specs list --full --json 2>&1 || true
python3 "$CQ" specs rank --json 2>&1 || true
python3 "$CQ" specs list --unplaced --json 2>&1 || true
python3 "$CQ" specs notes --json 2>&1 || true
