---
allowed-tools: Bash(cq:*), Bash(cq.cmd:*), Read, Bash(git status:*), Bash(git diff:*), Bash(git ls-files:*), Bash(git add:*), Bash(git commit:*), Bash(git log:*), Bash(python3:*), AskUserQuestion 
---

# /quenching-git commit-incremental — turn the current worktree into atomic commits

**Input**: `$ARGUMENTS` — an optional subject prefix; absent → use the target convention or the
fallback below.

Operate on the current checkout only. Read the shared git rules from
`.agents/quenching/references/git/conventions.md` and
`.agents/quenching/references/git/commit.md`; those references own convention precedence,
subject anchoring and commit hygiene. The report is in the repository's declared conversation
language, while commit subjects and messages remain canonical English artifacts.

## Workflow

### 1. Snapshot the worktree and guard the run

Read the target's git conventions, then collect one initial snapshot:

```text
git_read(verb="conventions")
```

```bash
git status --short
git diff --name-status
git diff --cached --name-status
git ls-files --others --exclude-standard
```

Tracked edits, staged edits, deletions and untracked files are the pending worktree. A clean
snapshot reports a no-op and ends. An unmerged status (`UU`, `AA`, `DD`, `AU`, `UA`, `DU` or `UD`),
or a file that cannot be read safely is a pre-staging refusal: report the paths and keep every
pending change in place. Read the content of each eligible file before staging, with a ceiling of
1 MiB per file and 10 MiB total. Scan content, not only filenames, for private-key headers and
credential assignments (`api[_-]?key`, `token`, `secret`, `password`, `client[_-]?secret`); on a
match report only the path and pattern, never the value. A size, unreadable-file or secret match is
also a refusal.

**Done when:** the initial path lists, convention layer and safety disposition are reported, with
no `git add` run before every guard passes.

### 2. Read and classify every pending path

Read the complete current content of every eligible file with `Read`; for a deletion, read its
complete staged or unstaged diff instead. Use the status and diff together when a path has both
staged and unstaged content: the path's complete current state is committed. The ceilings and
content scan from step 1 apply to the bytes read here.
Classify each path by the single concern its change serves.

**Done when:** every eligible path has a recorded classification, and no sensitive value appears in
the report.

### 3. Form atomic groups and resolve subjects

Create the smallest coherent groups by logical affinity. Put every eligible path in exactly one
group, keep unrelated concerns apart, and give each group one short imperative subject. Apply an
explicit `$ARGUMENTS` prefix first, then `gitConventions.commitSubject`, then the target's declared
git standard, and finally the fallback `chore: <short English imperative>` when no target rule
applies. The subject describes the group's concern, not its file list.

**Done when:** every group has a disjoint explicit path list and one resolved English subject.

### 4. Confirm, then stage and commit each group

`git commit` records the whole index, so read it before the decision sheet, and again after the
answer, before the first `git add`:

```bash
git status --long
git diff --cached --name-status --no-renames
```

Stop here, leaving the index as it is, when either holds:

- The first command reports a merge, rebase or cherry-pick in progress. Report it with the paths the
  second lists; the human ends that operation, then runs this flow again.
- The second lists a path outside the first group; the old path of a `git mv` belongs to the group of
  its new one. Report each such path and the two ways on: commit everything staged as one commit with
  `/quenching-git commit "<subject>"`, or take those paths out of the index by hand, which loses a
  staged untrack, mode bit or version that the file on disk does not have. Then run this flow again.

Before the first `git add`, show the full group table, paths, diffs, subjects and the two byte/secret
guards' clean result. Put one decision sheet ([specs-develop/questions.md](.agents/quenching/references/specs-develop/questions.md) §1; A carry out, B decline) on whether to carry out the listed commits, and end the turn;
decline leaves every pending path untouched. Then, for each group in dependency order, quote each
path and stage only that list:

```bash
git add -- <path-1> <path-2>
git commit -m "<resolved subject>"
git log -1 --format="%H %s"
```

Hooks stay enabled. If staging or a commit fails, stop the sequence at that group, leave earlier
commits intact and the remaining worktree changes in place, and report the command output; the
next invocation continues once the failure is fixed.

**Done when:** each successful group has one new commit whose logged subject and paths match the
resolved group, or the first failure has stopped the run with its residue named.

### 5. Report the result and final state

List the initial disposition, every created commit with its subject and paths, the failed group if
any, and the final `git status --short`. Report a clean final tree only when the final status proves
it; report remaining changes and the stopping reason otherwise.

**Done when:** the report accounts for every initial path and the final status has been collected
after the last commit or refusal.

## Invariants

- Stage paths explicitly with `git add --`, with hooks and signing enabled.
- Create new commits only.
- Keep secrets and credential values out of commit messages and the report.
