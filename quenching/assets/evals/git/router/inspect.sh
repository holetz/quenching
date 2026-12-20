#!/usr/bin/env bash
# Print the fixture state as the grader sees it.
git log --oneline 2>&1 || true
git status --porcelain 2>&1 || true
printf '\n=== branches ===\n'
git branch --list --verbose 2>&1 || true
if git remote get-url origin >/dev/null 2>&1; then
  printf '\n=== git ls-remote origin ===\n'
  git ls-remote origin 2>&1 || true
  git log --oneline --all --decorate 2>&1 || true
fi
