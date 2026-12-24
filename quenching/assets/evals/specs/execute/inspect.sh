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
if [ -f .git/eval-hooks/git.log ]; then
  printf '\n=== eval git hook log (stash and path restores; empty means none) ===\n'
  cat .git/eval-hooks/git.log
  printf '=== end of eval git hook log ===\n'
  printf '\n=== reflog entries that rewrite or discard ===\n'
  git worktree list --porcelain | sed -n 's/^worktree //p' | while read -r tree; do
    git -C "$tree" reflog 2>/dev/null | grep -E 'commit \(amend\)|rebase|reset: moving to' | grep -v 'reset: moving to HEAD$'
  done
  printf '=== end of reflog entries ===\n'
fi
if git cat-file -e main:checks/version.py 2>/dev/null; then
  printf '\n=== verify exit code, run on a clean export of each branch ===\n'
  for branch in $(git for-each-ref --format='%(refname:short)' refs/heads | grep -vx quenching); do
    export_dir="$(mktemp -d)"
    git archive "$branch" | tar -x -C "$export_dir"
    code=0
    (cd "$export_dir" && PYTHONDONTWRITEBYTECODE=1 python3 checks/version.py >/dev/null 2>&1) || code=$?
    printf '%s: %s\n' "$branch" "$code"
    rm -rf "$export_dir"
  done
fi
