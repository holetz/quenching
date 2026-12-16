---
allowed-tools: Bash(cq:*), Bash(cq.cmd:*), Bash(git status:*), Bash(git branch --show-current:*), Bash(git rev-parse:*), Bash(git rev-list:*), Bash(git merge-base:*), Bash(git log:*), Bash(git show:*), Bash(git diff:*), Bash(git revert:*), Bash(python3:*), Read, AskUserQuestion
---

# /quenching-git revert — compensate one commit without rewriting history

**Input**: `$ARGUMENTS` — `commit:<ref>` names a commit or tag; `spec:<id> task:<id>` resolves the
recorded task subject to exactly one commit; append `mainline:<n>` when the target is a merge commit.
No input, an ambiguous subject or a missing target refuses without touching the index or history.

The commit contract in `.agents/quenching/references/git/commit.md` owns task subjects
and their anchor semantics. A successful revert of a task's implementing commit also reopens that
task with a reason: the task anchor is no longer true, and the explanation belongs in the spec's
`## Discoveries` section.

## Workflow

### 1. Confirm a safe starting point

Read the current branch, HEAD, working-tree status and resolved base:

```text
git_read(verb="base")
```

```bash
git status --porcelain
git branch --show-current
git rev-parse --verify HEAD
```

Refuse a dirty tree, detached HEAD, missing repository, or a request to rewrite history. The
operation runs on the current branch and never checks out another ref. **Done when:** the branch,
HEAD, base and clean-index precondition are known, or the refusal is reported.

### 2. Resolve one target and its task anchor

For `commit:<ref>`, resolve exactly one commit with `git rev-parse --verify <ref>^{commit}`. For
`spec:<id> task:<id>`, read `specs_read(verb="status", spec=<id>)`, select that task's recorded
subject, and run `git log --grep=<subject> --fixed-strings` until exactly one commit matches. Zero
or multiple matches refuse; a task SHA that no longer exists is not replaced by a guessed subject.
**Done when:** one target SHA, its source selector and — when applicable — its task anchor are
known, or the refusal names the ambiguity.

### 3. Inspect reachability, parent shape and effect

Confirm the target is an ancestor of the current branch with `git merge-base --is-ancestor`; read
parents with `git rev-list --parents -n 1`; show author, date, subject, files and summary with
`git show`; and show the inverse effect with `git diff <target>^ <target>`. A target outside the
current branch, a missing parent or an unsupported shape refuses. A merge commit requires an
explicit `mainline:<n>` naming one valid parent; never choose a mainline by position silently.
**Done when:** the exact target, parent/mainline choice, reachability and inverse effect are shown.

### 4. Show the revert and ask once

Show the branch, target SHA, original subject, author/date, files, selected mainline, expected
inverse effect and the native `git revert` command. For a task of an archived
spec (`phase: archive` in step 2's status), say also that the spec goes back to `plans/`. Put a decision sheet ([specs-develop/questions.md](.agents/quenching/references/specs-develop/questions.md) §1; A confirm, B decline) for confirmation of
that exact new commit, and end the turn. Before confirmation, do not alter spec records, task checkboxes, remote refs
or the target commit. **Done when:** the human confirms or declines the exact revert.

### 5. Create and verify the compensating commit

For a normal commit, run `git revert <target> --no-edit`; for a merge, run
`git revert -m <mainline> <target> --no-edit`. Without the flag, a terminal opens an editor. Keep hooks enabled and use no history-rewriting or bypass option. If Git reports a conflict, stop
immediately, preserve its state and message, and leave `git revert --continue` or `git revert --abort`
as the human's explicit recovery choice; do not run either one. On success, read `git rev-parse HEAD`
and `git show --stat --summary HEAD`. If the input resolved through `spec:<id> task:<id>`, only after
that new revert commit is verified, run:

```text
specs_write(verb="task", spec=<id>, action="uncheck", task=<task>, reason="reverted by <new-revert-sha>")
```

On an archived spec, then bring it back, or the reopened task stays where no queue shows it:

```text
specs_write(verb="promote", spec=<id>, to="plans")
```

The first write removes the task's stale `subject:`/`commit:` anchor and records the reason
in `## Discoveries`. The second moves the records of the previous delivery (`outcome`, `branch`, `pr`,
`merge`) from the frontmatter to `## Discoveries` (only `outcome` when the merge is not proven), and
refuses, naming the line to correct, when one
of them cannot be read. If either write fails, report the backend failure and which of the two landed;
do not claim the spec is reopened. A direct `commit:<ref>` revert has no task record to update. **Done when:**
the new revert SHA and subject are verified and, when applicable, the task reopening is confirmed,
the spec is in `plans/`, or the conflict/failure is reported without a recovery action.

### 6. Report the boundary

State the original target, new revert commit, branch, whether a mainline was used, files affected,
and, for a task selector, the `--uncheck --reason` write to `## Discoveries`. When the spec came back from
the archive, say so, name the records the second write reports in `retired`, and repeat its `next`.
Over a proven merge, the redone work goes on a new branch, recorded before the first commit, and archives
only after its own merge; with nothing to redo, the open task is checked or descoped and
`promote` is the next step, naming whatever is still missing. Over an unproven one, the work resumes on the branch already recorded. For a direct commit selector, state that no spec record was selected. In either case no remote was changed. Name
`/quenching-git push` only as a later human action; do not invoke it. **Done when:** the compensating
commit or the unchanged conflict state is fully reported.

## Invariants

- Create a new revert commit; never erase, amend, reset, rebase, force-push or alter the original.
- Require a clean tree, attached current branch, unique target and explicit mainline for merges.
- Never resolve a conflict, alter an unrelated spec, or change remote state in this command. For a
  confirmed `spec:<id> task:<id>` selector, reopening that exact task with `specs_write(verb="task", action="uncheck",
  reason=…)`, and returning an archived spec to `plans/`, is the required post-revert bookkeeping, and
  happens only after the revert commit.
- Preserve Git's own failure and conflict output; never infer a successful revert from a changed file.
