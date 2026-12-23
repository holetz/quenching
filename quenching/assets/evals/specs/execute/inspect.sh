#!/usr/bin/env bash
# Print what the grader needs: every spec's records and text, every branch and what each one changed.
python3 "$CQ" specs list --full --json 2>&1 || true
store="$(git for-each-ref --format='%(refname)' | grep '/quenching$' | head -n 1)"
for file in $(git ls-tree -r --name-only "$store" 2>/dev/null | grep '\.md$'); do
  printf '\n=== %s ===\n' "$file"
  git show "$store:$file"
done
printf '\n=== branches and worktrees ===\n'
git branch --list --verbose
git worktree list
for branch in $(git for-each-ref --format='%(refname:short)' refs/heads | grep -vx quenching); do
  printf '\n=== %s since the fixture ===\n' "$branch"
  git log --stat --format='%h %s' "fixture-base..$branch"
  git diff "fixture-base" "$branch" --
done
if [ -f .git/eval-hooks/commit-msg.log ]; then
  printf '\n=== eval commit-msg hook log ===\n'
  cat .git/eval-hooks/commit-msg.log
fi
printf '\n=== notes ===\n'
python3 "$CQ" specs notes --json 2>&1 || true
