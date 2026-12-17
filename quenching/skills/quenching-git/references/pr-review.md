---
allowed-tools: Bash(cq:*), Bash(cq.cmd:*), Bash(gh pr view:*), Bash(gh repo view:*), Bash(gh api graphql:*), Bash(az repos pr:*), Bash(az devops invoke:*), Bash(az rest:*), Bash(git branch:*), Bash(git remote get-url:*), Bash(git add:*), Bash(python3:*), Read, Edit, AskUserQuestion, Skill
---

# /quenching-git pr-review — work through a PR's unresolved threads

**Input**: `$ARGUMENTS` — a provider PR number/id. Omitted → the active PR open for the current
branch.

Reads **unresolved review threads** specifically — not every comment, and not ones already marked
resolved.

## Workflow

### 1. Resolve the provider, PR and repository
```text
# Read `backend` from this result before choosing a host CLI.
specs_read(verb="config")
```

```bash
git remote get-url origin
git branch --show-current
# github
gh repo view --json owner,name -q '.owner.login + " " + .name'
gh pr view <$ARGUMENTS, or the current branch's PR> \
  --json number,headRefName,headRepository,headRepositoryOwner
# azure-boards
az repos pr list --status all --top 1 --detect true --output json
az repos pr show --id <id> --detect true --output json
az repos pr list --source-branch "$(git branch --show-current)" --status active \
  --detect true --output json
```
Run only the probe for the configured provider, after confirming the origin host matches it. On
Azure, an explicit argument goes to `show`; with no argument, `list` is filtered to the current
branch. No PR resolves for the current branch and none was given → say so and stop. More than one
active Azure PR → show the ids and ask which one to work.

**The PR's head must be what this checkout publishes**, the current branch of `origin`: step 4 pushes
there. No current branch (detached HEAD) → stop before the PR probe when no number was given. Compare
the branch with `headRefName` (Azure: `sourceRefName` without `refs/heads/`), and the repository in the
`origin` URL with `headRepositoryOwner.login`/`headRepository.name` (Azure: `forkSource.repository`,
else `repository`). Any difference → **stop, with nothing read or edited**, and show both sides. Another
branch or detached HEAD: name the PR's branch for the human to open, in the worktree that holds it or
with `gh pr checkout <number>` (Azure: `az repos pr checkout --id <id>`), then this flow again. Another
repository (a fork): the fixes belong in a clone of it. **Done when:** the provider, repository and PR
number/id are known, and the current branch is the PR's head.

### 2. Fetch every unresolved thread
```bash
gh api graphql -f query='
  query($owner:String!,$repo:String!,$n:Int!,$after:String){
    repository(owner:$owner,name:$repo){
      pullRequest(number:$n){
        reviewThreads(first:100, after:$after){
          pageInfo{hasNextPage endCursor}
          nodes{ id isResolved path line
            comments(first:10){ pageInfo{hasNextPage endCursor} nodes{ body author{login} } } } } } }' \
  -F owner=<owner> -F repo=<repo> -F n=<number> -F after=null
# azure-boards — use the repository/project ids from `az repos pr show`.
az devops invoke --area git --resource pullRequestThreads \
  --route-parameters project=<project-id> repositoryId=<repository-id> pullRequestId=<pr-id> \
  --api-version 7.1 --output json
```
For GitHub filter to `isResolved: false`; if `hasNextPage` is true, paginate until it is false, and
report any truncated comment connection (`comments(first:10)`) rather than calling it complete. For Azure filter to non-terminal thread `status` values
(normally `active`/`pending`; omit `fixed`, `closed`, `wontFix` and `byDesign`). None → report the
PR is clear and stop. Preserve each thread's id, file/line context and comment chain. **Done
when:** the list of unresolved threads is in hand.
**Done when:** every provider page was fetched or its pagination/truncation is reported.

### 3. Work each thread, on its own confirmation
For each unresolved thread, in the order returned: show the file, line, and comment chain, propose
a fix (or ask what the human wants instead), and apply it only on a yes. **Done when:** every
thread has either been fixed and staged, or explicitly skipped with a stated reason.

### 4. Commit, push and resolve
Once at least one thread's fix is staged, invoke `/quenching-git commit` to commit it (the command
must be available; otherwise stop before resolving anything). Then invoke `/quenching-git push`,
whose own confirmation is the human's word; a fix an earlier run already committed starts here.
Whatever the push returned, read the PR's remote head and look for each fix's commit in it:
```bash
# github
gh pr view <number> --json headRefOid -q .headRefOid
# azure-boards
az repos pr show --id <pr-id> --detect true --query lastMergeSourceCommit.commitId --output tsv
# both — prints a branch only when the PR's head contains the fix
git branch --all --contains <fix sha> --points-at <head sha>
# both — an error, or no branch printed, means this clone does not know the head
git branch --all --contains <head sha>
```
No branch printed, or an error → resolve nothing for that fix: its thread stays open. When this clone
knows the head, the report says the fix is only local and names `/quenching-git push`. When it does
not, or the head could not be read, the report says the publication could not be confirmed and names
`git fetch <the remote of the PR's branch>`, then this flow again. Then, per
thread actually fixed whose commit is in the head:
```bash
gh api graphql -f query='mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{isResolved}}}' -F id=<thread id>
# azure-boards — `repository.url` comes from the PR JSON returned in step 1.
# `--resource` is Azure DevOps' application id: `az rest` derives no token for this host.
az rest --method patch --resource 499b84ac-1321-427f-aa17-267ca6975798 \
  --url "<repository.url>/pullRequests/<pr-id>/threads/<thread-id>?api-version=7.1" \
  --body '{"status":"fixed"}' --output json
```
A thread that was skipped stays unresolved. Verify GitHub's `isResolved: true` or Azure's `status: fixed` after the update.
**Done when:** every fixed thread whose commit is in the PR's head reads back resolved/fixed, and
every skipped or unpublished one is named in the report as still open.

### 5. Report
State how many threads were unresolved at the start, how many were fixed and resolved, how many
were skipped and why, how many fixes are only local, how many could not be confirmed, and the commit(s) that carried the
fixes. **Done when:** all six are named.

## Invariants

- Never edit, commit or push while the current branch is not the PR's head, and never switch branches here.
- Never resolve a thread that was skipped rather than fixed.
- Never resolve a thread whose fix is not in the PR's remote head.
- Never batch-apply every thread's fix before any confirmation — one thread, one yes.
- Never invent a fix for a thread whose ask is unclear — ask the human instead.
- Never route an Azure PR through GitHub GraphQL, or a GitHub PR through Azure REST.
