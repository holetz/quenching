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

Treat tracked edits, staged edits, deletions and untracked files as the pending worktree. A clean
snapshot reports a no-op and ends. An unmerged status (`UU`, `AA`, `DD`, `AU`, `UA`, `DU` or `UD`),
a file that cannot be read safely, or a merge, rebase or cherry-pick still in progress (a full
`git status` names it) is a pre-staging refusal: report the paths or the operation, and keep every
pending change in place. Git refuses a commit by path during a merge or a cherry-pick (exit 128);
during a rebase it accepts one, which lands in the middle of the replayed commits. Name the step
that ends the operation:

| In progress | Next step |
| --- | --- |
| merge or rebase, with an unmerged path | `/quenching-git conflict-resolve` |
| merge, every conflict resolved | `git commit --no-edit` |
| rebase, no unmerged path | `git rebase --continue` |
| cherry-pick | resolve and `git add` any unmerged path, then `git cherry-pick --continue` |

Read the content of each eligible file before staging, with a ceiling of
1 MiB per file and 10 MiB total. Scan content, not only filenames, for private-key headers and
credential assignments (`api[_-]?key`, `token`, `secret`, `password`, `client[_-]?secret`); on a
match report only the path and pattern, never the value. A size, unreadable-file or secret match is
also a refusal.

A path staged as deleted whose file is still on disk is an **untrack** (`git rm --cached`). With any
staged deletion, list them; each deleted path this prints is one:

```bash
git ls-files --others -- <staged deletions>
```

**Done when:** the initial path lists, the untracks, convention layer and safety disposition are
reported, with no `git add` run before every guard passes and no bypass path available.

### 2. Read and classify every pending path

Read the complete current content of every eligible file with `Read`; for a deletion, read its
complete staged or unstaged diff instead. Use the status and diff together when a path has both
staged and unstaged content, because this command commits the path's complete current state.
The per-file and total-byte ceilings and content scan from step 1 still apply to the bytes read
here.
Classify each path by the single concern its change serves. Keep the classification in the current
run; no external plan or confirmation is needed.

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

Before the first `git add`, show the full group table, paths, diffs, subjects and the two byte/secret
guards' clean result. Put one decision sheet ([specs-develop/questions.md](.agents/quenching/references/specs-develop/questions.md) §1; A carry out, B decline) on whether to carry out the listed commits, and end the turn;
decline leaves every pending path untouched. Then, for each group in dependency order, quote each
path and commit only that list, whatever else is already staged:

```bash
git add -- <path-1> <path-2>
git commit -m "<resolved subject>" -- <path-1> <path-2>
git log -1 --format="%H %s"
```

A rename lists both its old and new path. A path already staged as deleted, the old side of a
`git mv` included, goes only in the `git commit` list, because `git add` fails on it (exit 128);
with no other path in the group, skip `git add`.

**Untracks go last, in one group, with no path in the commit.** `git commit -- <path>` reads the
file on disk and tracks it again, and so does `git add`. After every other group is committed, add
only the group's other paths (its `.gitignore` line, say; none → skip `git add`), check that the
index holds exactly this group, and commit the index:

```bash
git add -- <other paths of the group>
git diff --cached --name-only
git commit -m "<resolved subject>"
```

Any other path in that list stops the run before the commit. The file stays on disk and belongs to
no other group, even when the status also lists it as untracked.

Execute the sequence immediately after its group is resolved. Hooks stay enabled. If staging fails
or a commit fails, stop the sequence at that group, leave earlier commits intact, preserve the remaining
worktree changes, and report the command output. Continue only on a later invocation after the
failure has been fixed.

**Done when:** each successful group has one new commit whose logged subject and paths match the
resolved group, or the first failure has stopped the run with its residue named.

### 5. Report the result and final state

List the initial disposition, every created commit with its subject and paths, the failed group if
any, and the final `git status --short`. Report a clean final tree only when the final status proves
it; report remaining changes and the stopping reason otherwise.

**Done when:** the report accounts for every initial path and the final status has been collected
after the last commit or refusal.

## Invariants

- Stage paths explicitly with `git add --`; the command never uses `git add -A`, `git add .`, or an
  equivalent broad selector.
- Commit by path; a bare `git commit` takes everything staged. Only the untracks' group uses one, last.
- Keep hooks and signing enabled; never use `--no-verify` or `--no-gpg-sign`.
- Create new commits only; never amend, reset, rewrite history or force-push.
- Keep secrets and credential values out of both commit messages and the report.
