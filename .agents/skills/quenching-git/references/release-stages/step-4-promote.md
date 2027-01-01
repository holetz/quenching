# /quenching-git release — step 4, promote

Follow [promote.md](.agents/skills/quenching-git/references/promote.md) from its step 1 with what this
flow already holds; its back-merge is step 6 here.

- **`signal.undone` or `signal.undoneDoubtful` is there** → stop before anything else, stamping none,
  whatever `waiting` says: a revert on the primary took out, or may have taken out, what a promote
  delivered. Report the `remedy` of each row of `git_read(verb="inventory", remote="<remote>")`'s `undone` and
  `undoneDoubtful`. Merging the integration branch again brings nothing back: the revert itself is
  reverted through a PR into the primary. A sub-agent returns `STATE: blocked`, `NOTE: needs-human:`.
- **`signal.reverted` lists a member** → stop before anything else, stamping none. It has a revert in its
  history, and the human decides: promote it by hand, by the `remedy` of `git_read(verb="inventory", remote="<remote>")`, or
  take it out of the release spec's `## Tasks`. A sub-agent returns `STATE: blocked`, `NOTE: needs-human:`.
- **`signal.doubtful` lists a member** → it is in doubt (an equal patch, or a copy in part): report its `remedy` of
  `git_read(verb="inventory", remote="<remote>")` and stop, stamping none; a person picks the way out (a sub-agent returns
  `needs-human:`). The promote is not done while it is listed.
- **`signal.joint` is there** → a member has a part in the merge of a spec outside the release: it stays in
  `waiting` and is never stamped until that spec is promoted too. Show each `message`: the person adds
  that spec to the release or takes the member out.
- **`promotion: merge`** → its steps 2 and 3, the whole integration branch.
- **`selective`** → its §Selective promotion with the members' ids. `signal.branch` names the branch
  step 3 built and pushed: go to the PR, after the check below. `signal.missing` lists commits it lacks: a fix that
  arrived later (`resume=true`, and step 3's part f). A copy that came out empty (`skipped`, reason
  `empty`) is already declared on the branch by its own empty commit. One `discarded` in a conflict is
  not: its spec stays in `waiting` and is never stamped, until the person counts it as delivered, by
  name (promote.md), or takes it out of the release spec's `## Tasks`.
- **`signal.partial` there** (`git-release-branch-partial`, given under `selective` only) → `partial.branch` carries no copy of
  `partial.specs`, so `signal.branch` is null and `vulnerabilityCheck: false` does not clear the check:
  open no PR. A `discarded` copy waits for the person's answer above, a branch not built to the end for
  `resume=true`; push, then read the status again.
- **Under `selective`, the pushed promotion branch is checked before its PR.** After its last push and
  before `pr_create`, read `git_read(verb="release_status", spec=<id>, remote="<remote>")` again.
  `vulnerabilityCheck: true` → `.agents/quenching/bin/cq toolchain outdated --rev <vulnerabilityCommit>`; exit 1
  or 2 stops before the PR, shown as in step 1.
- A release spec (a composite) goes as `spec=<release>` on `pr_create` and `pr_merge`, which stamp its
  `pr` and `merge`. A spec conducting its own release passes no `spec=`: those records are its own PR's.
- **An `after-deploy` stage is there** → the PR body also lists its `signal.steps`, in order, each with
  its spec, `preview` and `apply`, under the heading `After the deploy`: who approves the PR sees what
  will run in production. Read them after the promotion branch is pushed.
- `waiting` empty with `unreleased` listed → the PR merged and only the stamps are missing: stamp
  `released.date` with `remote="<remote>"` and go on.

**The merge asks for its own declaration.** The word `merge` in the input, or the yes on the sheet that
shows the PR, the specs and the test verdict, authorizes it. With `autonomous` alone, open the PR and
stop with that sheet; a sub-agent returns `STATE: blocked`, `NOTE: needs-human:` carrying it.
