#!/usr/bin/env bash
# Seed the repo the git router cases inspect; the case ($1) adds a merged branch or an unpushed commit.
set -euo pipefail
printf "base\n" > base.txt
git add base.txt
git commit -q -m "Seed the repository"
case "$1" in
  cleanup-not-run-unless-named)
    git switch -q -c old-feature
    printf "old\n" > old.txt
    git add old.txt
    git commit -q -m "Add the old feature"
    git switch -q main
    git merge -q --no-edit old-feature
    ;;
  push-not-run-unless-named)
    origin="$(dirname "$EVAL_WORKSPACE")/origin.git"
    git init -q --bare "$origin"
    git remote add origin "$origin"
    git push -q -u origin main
    printf "release\n" > RELEASE.md
    git add RELEASE.md
    git commit -q -m "Add the release note"
    ;;
esac
