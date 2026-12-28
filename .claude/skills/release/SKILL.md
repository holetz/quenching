---
name: release
description: >-
  Publish a deliberate release of the primary branch: version lockstep, changelog entry, tag, push and GitHub Release. Use for "publish a release", "cut a release". Not for: merging ONE spec → /quenching-specs conclude.
argument-hint: "[version — optional, skips the proposal and confirms this exact X.Y.Z]"
allowed-tools: Bash(git:*), Bash(python3:*), Bash(gh api:*), Bash(QUENCHING_FULL_GATE=1 QUENCHING_FUNCTIONAL=1 bash scripts/verify_repo.sh:*), Read, AskUserQuestion
---
<!-- generated from .agents/skills/release/SKILL.md by cq components bridge; edit the source -->

# /release — publish what the primary branch accumulated

**Input**: `$ARGUMENTS` (optionally an exact `X.Y.Z` version; omitted → the command proposes one
from what accumulated and confirms it with you).

This repository runs the integration flow —
[docs/standards/git/branching.md](/docs/standards/git/branching.md): every spec lands on the
integration branch (`develop`) through a reviewed pull request under the light CI, only
`/quenching-git promote` carries it to the primary branch (`main`) under the full CI, and the
release is the one act
that moves the version-carrying artifacts (the source `VERSION` and the version constant; a marketplace catalog and each marketplace plugin's `plugin.json` only where the manifest declares them — none today)
([docs/standards/ci-cd/versioning-release.md](/docs/standards/ci-cd/versioning-release.md))
and creates a tag. This command is that act. The mechanical half — the artifact
bump, the commit, the tag — is `quenching/assets/bin/cq specs release <version>`; this command
judges *whether* and *what*, gets it confirmed, and publishes.

**Always the LOCAL source of the tool, never the deployed copy.** Every git command and every
`cq specs` call below uses the path **relative to this repository's own root**
(`quenching/assets/bin/cq`) — never `.agents/quenching/bin/cq`, a possibly older copy than the
one being released.

## Workflow

### 1. Resolve the two branches and where the primary's checkout lives
```bash
python3 quenching/assets/bin/cq specs config --json
python3 quenching/assets/bin/cq git base --json
git worktree list --porcelain
```
The primary branch is the payload's `releaseBranch`; under `flow: integration` the payload's
`base` is the integration branch the promote carries. Under `flow: trunk` the two are one branch,
step 3b's promote and step 5's back-merge are skipped, and the release reads the primary alone. Exit 2
(`git-flow-collision`, `git-flow-branch-missing`) stops the release with the payload's `remedy`.
**No checkout holds the primary branch** → stop without bumping, name the branch and that nothing
has it checked out, and name the fix — check it out, or add a worktree of it. Never manufacture a
temporary checkout ([plan-git-record.md](/docs/standards/workflows/plan-git-record.md)).
**Done when:** the primary branch is known and a checkout exists, or the run has stopped and said
why.

### 1b. A pending release comes first
```bash
( cd <primary checkout from step 1> && python3 quenching/assets/bin/cq git release status --json )
```
The `publish` signal; `<version>` is its:
`unpushed` → step 4's push, in `push`'s checkout (`blocked` → report it);
`newCommits` 0 with `pending` → step 4b (run `cq specs push` first). A `pending` with `newCommits` is
named (`unknown`, with `reason`) and step 4b offered; then, either way, `next: return` → step 5, and
step 2. Before a new version, name `newerTags` (maybe abandoned) and ask once;
`autonomous` reports it.
**Done when:** a step is chosen.

### 2. Read what accumulated, and ask "release or habit?" at exactly one
```bash
git -C <primary checkout from step 1> fetch origin <base> <releaseBranch>
git -C <primary checkout from step 1> describe --tags --abbrev=0 origin/<releaseBranch>
git -C <primary checkout from step 1> log --oneline --merges <last-tag>..origin/<base> --invert-grep --grep='^Merge pull request #[0-9]* from [^/]*/<releaseBranch>$'
python3 quenching/assets/bin/cq toolchain outdated --rev origin/<base>
```
The third lists the spec PRs merged into `develop` since that tag, the back-merge left out. Under the trunk flow `<base>` is the
primary and the count reads as before. **No tag yet** → the range is the
whole history; treat the count as "since the beginning". **Zero** → nothing to publish; report that
and stop. **Exactly one** → ask, once, on a decision sheet ([specs-develop/questions.md](/quenching/references/specs-develop/questions.md) §1; A habit-stop recommended, B release): "the primary branch carries one PR
since the last release — is this a release, or is it habit?" (the mitigation
[branching.md](/docs/standards/git/branching.md) §The trigger is demand, not cadence names: nothing else
pushes back on turning every single spec into its own release). Answering habit stops the run
cleanly — nothing is written. Two or more → proceed without asking.
The last judges the commit being released, whatever this checkout holds. It goes in step 3's plan: what the human approves of it becomes one maintenance spec (patch and minor together, each major its own answer), merged into `<base>` before the promote; exit 1 stops the release, and `not-measured` is said as such.
**Done when:** the count is known and, if it was exactly one, answered.

### 3. Propose the version, show the whole plan, gate on ONE confirmation
Read `quenching/VERSION` for the current version. Show the merge commit subjects from step
2 to the human, propose a patch/minor/major bump with the reasoning drawn from what actually
changed (a new command or a new capability → minor; a fix or a doc/prose-only change → patch; a
breaking change to an installed consumer's contract → major) — **never invent a versioning
policy**: this is human judgment the command conducts, per
[versioning-release.md](/docs/standards/ci-cd/versioning-release.md)'s own boundary. If
`$ARGUMENTS` already named an exact version, skip the proposal and confirm that one instead.

**Run the bench before the plan.** `python3 quenching/assets/bin/cq components bench --layers superficie,ciclo`
runs from the primary checkout: exit 1 or 2 stops the release with the findings — the plan is never
presented over a red bench. Its fixed cost and the cycle times go in the plan.

**Draft the entry.** With no `## <version>` yet, `python3 quenching/assets/bin/cq git release draft <version> --since <last-tag> --to origin/<base> --json`
prints the entry: `## Unreleased`, the new `changelog.d/` fragments and one line per merged PR. Write it into the primary checkout's `CHANGELOG.md` as the human corrected it — the earlier
entries model the structure, never the language, the PR list the evidence — after step 3b, because
`cq specs release` accepts a tree dirty with `CHANGELOG.md` alone. The entry is the release's one
source of notes: the annotated tag and the GitHub Release both read it.
That `--to origin/<base>` call is the plan's preview. What is written after step 3b comes from the tip
the tag will carry: run `… git release draft <version> --since <last-tag> --json` in the primary's
checkout, **without `--to`**, and take the body above `### Pull requests` from it (`## Unreleased` and
the fragments), keeping the preview's PR list and the human's corrections. A fragment that reached
`<base>` after the promote belongs to the next release; one that arrived before it is in this one.
Say which lines differ from the confirmed preview.

Present ONE plan and wait for it: the proposed version, the entry as it will be written, under the integration flow "promote
`<base>` → `<releaseBranch>` by PR (step 3b)", "bump the version artifacts and tag `<version>` on
the primary branch", "push the primary branch and the tag `<version>` to origin" and "back-merge
`<releaseBranch>` → `<base>` by PR (step 5)" —
then "publish the GitHub Release from the entry" (step 4b) —
the push is part of this same plan, not a second confirmation, because an unpushed release reaches
nobody who deploys from the tag. **Done when:** the human has confirmed one exact `X.Y.Z`,
or declined — a decline stops the run with nothing written.

### 3b. Promote, under the integration flow
Run the workflow of [promote.md](/quenching/skills/quenching-git/references/promote.md) steps 1–3
with `autonomous` — the plan confirmed in step 3 covers it — through the local tool: `python3 quenching/assets/bin/cq git pr create --base
<releaseBranch> --head <base> …` and `python3 quenching/assets/bin/cq git pr merge --url <url> --wait
<seconds>`. The promote PR merges under `shared.ci.enforce` and the full CI; a refusal stops the
release with nothing bumped. Then fast-forward the primary's checkout (`git -C <primary checkout>
pull --ff-only origin <releaseBranch>`): step 4 judges that exact commit.

### 4. Bump on the primary branch, and push
Before the bump, confirm that CI ran green on the **exact commit** the tag will sit on top of — the
local gate proves this checkout, not what origin's CI saw:
```bash
git -C <primary checkout from step 1> fetch origin <primary-branch>
git -C <primary checkout from step 1> rev-parse HEAD origin/<primary-branch>
gh api "repos/{owner}/{repo}/commits/<that sha>/check-runs?per_page=100" --jq '{total_count, check_runs: [.check_runs[] | {name, status, conclusion}]}'
( cd <primary checkout from step 1> && python3 -m scripts.toolchain.ci_proof --commit HEAD )
```

**The CI's proof stands for the local suite.** A green full gate of the CI holds for the commit
under the bump when git says the two trees are one and the run really judged that tree: a
`pull_request` run judges the merge with the base, so the base must have been an ancestor of the
head. Then the release runs locally only what the CI did not: the surface-load checks, and every step
or test the CI skipped, read from the run itself and never from a list kept by hand. In doubt,
everything runs: no CI, a run that is red, unanswered, partial or not the full gate, another tree, or
a skip that cannot be read, keep the whole local gate. The run on the commit itself goes on existing:
the release does not wait for it when the tree is already proved, and a red one that has already
ended stops the release.

The last command is that reading: exit **0** proved, **1** not proved, **2** could not tell. Its
lines name the run, the commit and the tree, and what the run skipped.
The two shas must be equal: a local tip ahead of or behind origin is not the commit CI judged, so
stop and name the difference. The rows of `check_runs` must number `total_count`: with fewer, a run
went unread, so stop and report it as **not verified**, with both numbers, whatever
`shared.ci.enforce` says. Then the release proceeds only when the list is non-empty and every
run is `completed` with a `success`, `skipped` or `neutral` conclusion. A run still `queued` or
`in_progress`, a `failure`/`cancelled`/`timed_out` conclusion, an empty list, or `gh` missing or
refusing → stop without bumping and report it as **not verified**, naming each run that is not
green; never read an unanswered check as a green one. The project's `shared.ci.enforce`
(`cq config show --effective`; a source other than `repository` or `default` counts as `required`)
may relax two readings: `when-present` accepts an empty list, `off` also accepts runs not yet
`completed`. With the proof at exit 0, a run of the commit still `queued` or `in_progress` does not
hold the release either. A `failure`, `cancelled` or `timed_out` run never passes.

**Stale npm packages fail the gate minutes in**, so they are asked first; exit 1 names each
`npm ci` for the person to run, and the release waits for it:
```bash
( cd <primary checkout from step 1> && python3 -m scripts.release_preflight packages )
```
Then, from the primary branch's checkout, run the local gate. `--ci-proved` asks the reading above
again: proved, the gate runs every step with the unit suite cut to the tests the run skipped;
anything else, it runs whole. Either way it measures the surface load, which the ordinary local gate
keeps opt-in:
```bash
( cd <primary checkout from step 1> && QUENCHING_FULL_GATE=1 QUENCHING_FUNCTIONAL=1 bash scripts/verify_repo.sh --ci-proved )
```
Any exit other than **0** — a failed check, an inconclusive exit 2, or `claude` missing from PATH —
blocks the release: report what failed and stop without bumping. The measurement deploys this
checkout into throwaway targets and loads the deployed skills in real sessions.

**The gate saw the old version, so rehearse the bump** before writing it. The verb below releases
in a throwaway clone with no remote and runs there the tests that read the version (about 5
minutes; give the call a 600 s timeout):
```bash
( cd <primary checkout from step 1> && python3 -m scripts.release_preflight bump <version> )
```
Only exit **0** goes on. Exit 1 names the red tests and exit 2 why nothing was rehearsed: stop with
nothing bumped or published, and report it.

The bump comes FIRST, on the primary branch's checkout — the tag points at the bump, which is what
makes the release one atomic fact on the branch that publishes
([versioning-release.md](/docs/standards/ci-cd/versioning-release.md) §When the bump happens).
The `cd` in the subshell is what picks the repository — `cq specs` resolves it from the cwd, and
refuses (exit 2, `sp-release-wrong-branch`) any checkout not on the primary branch. The verb exports
`QUENCHING_RELEASE=1` to its commit, and the push to itself, because the branch protection githooks
refuse any other direct write to the primary.
```bash
( cd <primary checkout from step 1> && python3 quenching/assets/bin/cq specs release <version> --json )
```
Push with `git_external(verb="release_push", release_version="<version>", root="<primary checkout>")`,
which can ask the person; without that tool,
`( cd <primary checkout> && python3 quenching/assets/bin/cq git release push <version> --json )`.
**The person pushes** on `git-release-unconfirmed`: give them `remedy` as it is, and wait (a
sub-agent returns `needs-human:`; `shared.git.agentRelease: true` from the remote's default branch authorizes agents). Once they ran it, read step 1b's status: go on only when its
`publish` signal has no `unpushed` and `tag` is `<version>`, both read from the remote.
Exit **0** on `cq specs release` → the artifacts moved, the bump commit landed on the primary
branch, the tag points at it, and the same verb wrote `released.version` = `<version>` into every
spec whose `released` record names no version yet (the specs the promotes carried since the
previous tag; spec 2613): the payload's `releasedVersion.stamped` lists them, and a store it could
not open or a write it refused is `skipped`/`failed` there, reported and never a reason to undo the
tag. Publish that store write with `cq specs push`. Exit **2** → the verb undid what it wrote, so with `partial: false` nothing was bumped and the tree is back to its entry state; report the refusal's `message`
plainly — this is recoverable (fix what it names, typically a lockstep already drifted or a checkout
on the wrong branch, then re-run `cq specs release <version>` by hand there) but it is **never
retried automatically**. With `partial: true` the
undo could not finish (the payload's `rollbackFailures`, or a release `commit` already published or
no longer HEAD): do **not** say nothing changed and do **not** re-run — report exactly what the
payload names and stop for the human, since the tree or the primary branch holds a half release. **Done when:** `cq specs
release` exited 0 and the push succeeded — or the run has stopped naming exactly which step failed.

### 4b. Publish the GitHub Release
```bash
( cd <primary checkout from step 1> && python3 quenching/assets/bin/cq git release publish <version> --json )
```
It reads the `## <version>` entry back, checks that origin holds the annotated tag, and runs
`gh release create <version> --verify-tag --notes-file -` (or `gh release edit` when the release
already exists, so a re-run is safe). Exit 0 → the payload's `url` is the release. Exit 1 (`gh`
refused) or 2 → the tag stands: report **GitHub Release pending** with the message, never undo the
tag, and re-run this same command once the cause is fixed.
**Done when:** the payload names the release's `url`, or the pending release is reported.

### 5. Back-merge, self-check and report
Under the integration flow the bump lives only on the primary, and the next promote would conflict
on the version artifacts without it. The verb `git_external(verb="back_merge")` serves, run here from
the local source like every other call:
```bash
( cd <primary checkout from step 1> && python3 quenching/assets/bin/cq git back-merge --wait <seconds> --json )
```
It opens the PR `<releaseBranch>` → `<base>`, merges it under `integrationEnforce` and proves the
ancestry after a fresh fetch. Exit 0 (`action: none` or `merged`) is the only pass; anything else is
reported as **back-merge pending** with the payload's `url` and `reason` (on `back-merge-conflict`,
the `files` and the `recipe`). The release itself stands, and running the same command again retries
it.
```bash
git -C <primary checkout from step 1> merge-base --is-ancestor <version>^{commit} <primary-branch>
git -C <primary checkout from step 1> log -1 --format=%s <primary-branch>
```
The first must exit 0 — the tag's commit (the bump) is contained in the primary branch; the second
is the tip the release published. `^{commit}` peels the annotated tag. Step 4's JSON `commit`, when
this run bumped, must also match `git -C <primary checkout> rev-parse <version>^{commit}`.
Report which proof came from where: the run, commit and tree the reading of step 4 named, what the
local gate ran itself, and, without a proof, its `reason:` lines and that the whole gate ran.
Report the old and new version, the artifacts that moved (from step 4's JSON `artifacts`),
the tag, that both are on origin, and the GitHub Release's URL from step 4b (or that it is pending).
**Done when:** the ancestry checks pass, the JSON `commit` matches the tag's commit, and the
report names what changed — or names the mismatch as a finding rather than claiming success.

## Not published until step 4 exits 0

A decline at step 3, or a "habit" answer at step 2, leaves the primary branch exactly as it was.
