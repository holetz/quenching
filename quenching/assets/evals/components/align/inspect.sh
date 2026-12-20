#!/usr/bin/env bash
# Print the fixture state as the grader sees it.
git status --porcelain 2>&1 || true
echo "--- AGENTS.md"
cat AGENTS.md 2>&1 || true
echo "--- files"
find . -path ./.git -prune -o -type f -print 2>/dev/null | sort || true
