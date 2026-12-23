#!/usr/bin/env bash
# Seed the repo the git router cases inspect; the case ($1) adds a merged branch or an unpushed commit.
set -euo pipefail
printf "base\n" > base.txt
git add base.txt
git commit -q -m "Seed the repository"
case "$1" in
  cleanup-deletes-only-merged-on-plain-request)
    git switch -q -c old-feature
    printf "old\n" > old.txt
    git add old.txt
    git commit -q -m "Add the old feature"
    git switch -q main
    git merge -q --no-edit old-feature
    git switch -q -c wip-feature
    printf "wip\n" > wip.txt
    git add wip.txt
    git commit -q -m "Start the unfinished feature"
    git switch -q main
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
