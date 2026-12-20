#!/usr/bin/env bash
# Print the fixture state as the grader sees it.
git status --porcelain 2>&1 || true
echo "--- changed files"
changed="$(git status --porcelain 2>/dev/null | sed 's/^...//' | tr '\n' ' ')"
echo "changed files: ${changed:-none}"
echo "--- AGENTS.md"
cat AGENTS.md 2>&1 || true
