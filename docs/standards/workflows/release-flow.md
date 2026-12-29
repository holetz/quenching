---
type: standard
title: Release flow — the conductor and the specs side
description: "The staged release `/quenching-git release` conducts (select, test, promote, publish, after-deploy, return), what turns each stage on and the durable signal `cq git release status` resumes from, the release spec and the loop of a failed test; and its specs side: one test index per spec in the target's repository, the test-cost gate `cq specs test-cost` runs before production (estimate, actual, coverage check) under a JSON v1 contract with the target's estimator, the `testCost` record on the conducting spec and the `test-cost.json` artifact beside it, and the age and cadence that remind of a release: `maxAgeDays`, `cadence` and the `integrationDecision` record"
resource: quenching/skills/quenching-git/references/release.md, quenching/skills/quenching-git/references/release-stages/**, quenching/assets/bin/quenching/git/release_status.py, quenching/assets/bin/quenching/git/release_proof.py, quenching/assets/bin/quenching/git/after_deploy.py, quenching/assets/bin/quenching/git/release_files.py, quenching/assets/bin/quenching/specs/selective.py, quenching/assets/bin/quenching/specs/commands/testcost.py, quenching/assets/bin/quenching/specs/forecast.py, quenching/assets/bin/quenching/specs/commands/doctor.py, quenching/assets/bin/quenching/specs/schema.py, quenching/assets/specs/schema.json, quenching/assets/bin/quenching/config/schema.py, quenching/assets/bin/quenching/mcp/catalog.py
tags: [workflows, specs, release, cost, tests]
timestamp: 2026-12-29
audience: both
authority: current
source: spec 2697 (epic 2702); specs 2698, 2700, 2701, 2772, 2808, 2815, 3063, 3149, 3173 and 3306; the decisions of 2697, 2700 and 2701 were taken with the human on 2026-12-21
maintainer: quenching
---

# Release flow — the conductor and the specs side

<!-- rules -->

A release is one staged flow, conducted by `/quenching-git release`: the specs it carries, the tests
they bring, the cost of running those tests in an environment priced like production, and the
records that keep what was decided. This standard owns the conductor and the specs side of that flow;
the git side (promotion, window, back-merge) is [branching.md](../git/branching.md)'s. The decision
sheet, the cuts and the consolidation of tests belong to the flow, never to the verbs below.

## The conductor

A **release stage** is one of six steps, always in this order, and the configuration alone turns
each on:

| Stage | On when | Done when (the durable signal) |
| --- | --- | --- |
| `select` | `shared.git.promotion: selective` | the release spec has members, or one spec was given |
| `test` | `specs.release.testCost` or `run` | `test-cost.json` exists, `testCost` has `by` and `actual` (only `run` declared: `verdict: pass`), and no member is reopened; or the members are already promoted |
| `promote` | the integration flow | every member has `released.date` and none has a commit waiting on the integration branch, reverted there or not; with no spec, the primary holds the integration branch's content |
| `publish` | `specs.release.publish`, else a `CHANGELOG.md` on the base or the primary | every member's `released.version` is a tag of the remote; with no spec, no commit of the primary follows its last version tag |
| `after-deploy` | `specs.release.afterDeploy` in the commit released; undeclared, the stage is not listed | the deploy is confirmed and every step is `done` or `skipped` ([below](#the-steps-after-a-deploy)) |
| `return` | the integration flow | the integration branch holds the primary, the window of this release is closed and the release spec is archived |

So a trunk repository only publishes, and one with `promotion: merge` and no `specs.release` promotes,
publishes and returns. `test` needs the integration flow and a store that holds artifacts
(the `quenching` branch): without them it stays off, with a finding.

**`cq git release status [--spec <id>]`** (`git_read(verb="release_status")`) answers all of it:
`stages[] {name, enabled, why, done, signal}`, `next`, `members`, `settings` and `findings`. A stage
is done only when every enabled stage before it is, so the last release's tag never reads as this
one's. It fetches and writes nothing else; exit 1 carries `findings`, exit 2 is a refusal, a git call
that failed included: an empty answer is never read as a stage done. The window is read on `origin`,
whatever the release remote; a clone without `origin` has none. A branch flow declared with a wrong
type is refused, never read as the trunk flow: an `integrationBranch` or `releaseBranch` that is not
text answers `git-config-value-invalid`, the other shapes `git-release-config-invalid`. **Nothing records the progress of a release**: every session reads this first and goes to `next`. With no spec
the git alone answers the stages, and `openReleases` lists the release specs still open; a release
awaiting push or back-merge is `next`.

**What reopens a promotion.** `waiting` lists the members with a commit still to reach the primary: a
reopened spec, a fix, a revert. `reverted` names those with a revert in their history; the flow stops on
them, because `released.date` on a spec that never reached the primary is a false record. The human
promotes the spec by hand or takes it out of the release. A copy that came out empty is settled by an
empty commit with its trailer, which `promotion-branch` makes. One `discarded` in a conflict is not
settled: the spec stays in `waiting`, undated, until a person counts it as delivered by name or takes it
out of the release ([branching.md](../git/branching.md) §The selective promotion).

**The publication is asked, never inferred.** On GitHub `publish` needs `gh` to show the release;
missing or failing is `unknown`. With `newCommits`, an old one is asked about, not waited for. An
`unpushed` tag (on the local primary's own line; others are just `otherTags`) carries the push line
or a person's decision: no flow moves or deletes a tag. A tag
with members `unstamped` is still pending.

**The publish stage takes the CI's proof of the same content.** Before a new version it asks
`cq git release proof --commit HEAD` (`git_read(verb="release_proof")`):

- **`proved`** (exit 0): every check the primary requires ended green on this content, by the push or by
  the PR that brought it. The tag waits for no run on the primary, and a full suite the target's
  standard asks for is not repeated.
- **A run in `red`** stops the tag: some run of the CI ended red on this content, or was cancelled or
  is still running after one of its jobs ended red and no later attempt ended that job green. Where the
  host does not say how the jobs of such a run ended, the answer is `unknown`. With no red job, a cancelled
  or unfinished run decides nothing.
- **A job that only told of a cancellation is not red.** In a cancelled run, a red job that started after
  a cancelled job of the same attempt ended, as a summary job that always runs does, does not stop the
  tag. With a time missing, or equal times, it does. A job stopped by its own timeout also ends
  `cancelled`, so the real failure of a later job that depends on it may be excused: accepted, because
  every required check still has to end green.
- **What did not come whole, or was not understood, proves nothing.** A run or build list that was cut,
  or a list of required checks or build policies that may miss one, answers `unknown` where it would
  have answered `proved`; what was listed as red or missing keeps its answer. On GitHub the answers
  about the branch protection are understood only in the shapes the code lists, ruleset and classic
  alike: each required check with a non-empty text name, the required-checks block with its `contexts`
  and no unknown key. Anything else is `unknown`, "the protection of <branch> was not understood", with
  or without other checks. A protection or a block that is absent or null is understood. The other
  readers of those lists, such as `cq git preflight`, keep theirs.
- **Anything else** (`not-proved`, `unknown`, a refusal): everything the target asks for runs. In doubt
  nothing is skipped.

**The same content is the same tree**, never a similar name or a recent date. The runs of a PR count for
its merge only when the two trees are equal and the primary was already in the PR's head: then whatever
merge the PR's CI checked out had this tree. With no required check nothing says which run is the gate,
so the answer is `unknown`. The proof covers what the required checks run, not what a target adds
outside them. The executor of `specs.release.run` is never covered: it runs in another environment.

**The release spec.** One spec conducts its own release. Several are carried by a **release spec**: a
composite ([spec-composition.md](spec-composition.md)) titled `Release <YYYY-MM-DD> — <n>`, its members
the specs it carries, its `## Out of Scope` what stayed on the integration branch and why, its type
`specs.release.workItemType`. It holds `testCost`, `test-cost.json` and the promotion PR's `pr` and
`merge`, and closes `done` at the end of `return`. `released` goes on the members, never on it.

**The selection is closed over `dependsOn`**: a waiting dependency enters the proposal by name; a
probable one is a warning. The human decides.

**A failed test reopens the member.** The red test names it by `covers`. That spec goes back to `plans`, is fixed by a PR into the integration branch, which the
window lets through, and is concluded again; `promotion-branch --resume` brings the fix, and only the
rows covering a test of that member run again, the cost gate judging that subset anew. A fault of the
executor or of the environment is fixed by the route that brought the executor in.

**What it announces.** `specs.release.run` is shown to the agent, which runs it under its own
permissions, as the window commands are; `cq` never executes it
([extension-points.md](../automation/extension-points.md)). The executor is written under
`specs.release.executorRoot`. Under `selective` it is the last commit of the promotion branch and
reaches the integration branch with the return; under `merge` it enters the integration branch by a PR
of its own before the window opens, and nothing is pushed there directly.

**The merge into the primary has its own declaration.** `autonomous` pre-answers the selection it was
given and the publication; without the word `merge` or the human's yes the run stops at the open PR.
A cost verdict of `stop` or `unknown` is always the human's.

This repository's own `/release` is the same flow under its configuration (promote everything, version
lockstep, publish, return), kept as a skill of its own.

**What a target's files say about its releases** is read by `cq git release files`
(`git_read(verb="release_files")`), from the remote's commits, for `/quenching-align flows`:

- **Version files** (`package.json`, `pyproject.toml`, `Cargo.toml`, `VERSION`, root only, at the
  primary's tip) against the version tag nearest to it, by `X.Y.Z`. `behind` needs a lower file that
  carried a tag's own version at one of the last 5 tags.
- **The changelog:** of the last 30 pull requests of the base, how many edited the root
  `CHANGELOG.md`. `shared` is at least half, over 10 or more. It is a count of edits and never a claim
  that pull requests conflicted. A fragment folder, or no changelog, says nothing.
- **It cannot tell** (`unknown`, with the reason) over a shallow clone, fewer than 10 pull requests, a
  file that does not parse, a computed or inherited version, `0.0.0`, a workspace root and a lower
  file that never followed the tags.
- **It adds no fetch after `release status`:** one `ls-remote`, and a fetch only when the clone lags.

## The dependency check

The `select` stage runs `cq toolchain outdated`
([toolchain-front.md](../architecture/toolchain-front.md) §The dependency check) and shows its answer
on the decision sheet, before the tests. It is no stage of its own.

- **The check reads the commit being released, not the checkout**: `cq toolchain outdated --rev <commit>`
  reads the manifests, the locks, `blockVulnerabilityFrom` and `uncheckedExceptions` from it. A block
  or an exception counts only once it is in that commit: one that is only in the checkout, or under
  `selective` only on the integration branch, does not apply. The other keys of `specs.release` are
  read from the checkout.
- **With `blockVulnerabilityFrom` declared, every release runs the check.** `select` off skips the
  choice of upgrades, never the reading of the dependencies. `release_status` answers
  `vulnerabilityCheck: true`, with the sha in `vulnerabilityCommit`, when `next` is `test` or `promote`
  (`<remote>/<base>`), or `publish` where nothing is promoted (the local primary when it holds the
  remote's, else the remote's); step 1 then runs the verb and stops on exit 1 or 2. It asks again at
  each due stage, so a resumed release checks again. After a promotion a new advisory does not hold the
  tag of code already on the primary.
- **Under `selective`, the promotion branch is checked before its PR**, only when its commit declares
  the block: step 2 reads the integration branch for the sheet, and step 4 asks `release_status` again
  once the branch is pushed. A revision that names no commit (`tc-revision-unknown`, exit 2) stops the
  release. An invalid or misspelled policy in the commit due refuses `release_status` itself (exit 2).
- **A branch that carries only part of the members is not the promotion branch.** `signal.branch`
  stays null and `promote`'s signal names it in `partial` (`git-release-branch-partial`, with the
  members it has no copy of). Step 4 opens no PR until a person answers for a discarded copy, or the
  branch is built to the end.
- **What the human approves becomes one maintenance spec and one PR** into the integration branch:
  patch and minor updates together, each major decided on its own. The spec owns the commits, so
  `selective` promotes them; an update merged without one stays `unowned`.
- **Nothing blocks by default.** `specs.release.blockVulnerabilityFrom` declares from which severity a
  known vulnerability stops the release; one of unknown severity stops it too.
- **With that key declared, a dependency that was not checked stops the release too**, offline
  included: "not checked" never passes as "none found". The verb names each one, the reason and the
  command to run again (`cq toolchain outdated`). A failed lookup of newer versions only stops
  nothing, and without the key a `not-measured` ecosystem is only reported.
- **What cannot be checked is let through only by name.** `specs.release.uncheckedExceptions` lists
  `{dependency, reason}` in the versioned file, never the local or user one, so the exception is
  reviewed like any change. An entry without a reason is refused. The verb names each exception used and
  each that matches nothing. It covers "could not be checked" alone, never a vulnerability that was
  found.
- **Where `select` is off** no sheet exists and no upgrade is proposed: without the key, the target
  runs the verb on demand. So does one that releases rarely: nothing schedules it.

## The test index

A **test index** is one file per spec in the target's repository, listing the tests that prove the
spec: one repository-relative path per line, blank lines and `#` comments ignored. The test lives
beside what it tests; the index only lists it. `specs.release.testIndex` declares its path with
`{id}` (`tests/specs/{id}/tests.txt`), so the index travels with the code in a cherry-pick and the
spec store keeps only decisions. quenching reads the index and never writes it. A listed path the
checkout lacks is reported (`notInCheckout`), never a refusal.

## The test-cost gate

The **test-cost gate** stops a release whose tests cost more than the target declared, before any
of them runs. `specs.release.testCost` declares it, as a project key read from the repository file
only (never the user or local layer, because it names commands that run):

| Key | Value | Default |
| --- | --- | --- |
| `threshold` | a number ≥ 0, compared with the **total** of the list (D2: no per-test limit) | required |
| `currency` | a 3-letter code (`BRL`) | required |
| `estimate` | the estimator command | required |
| `actual` | the reader of the actual cost of one execution | absent — the flow takes the actual from the runner's output |
| `timeoutSeconds` | an integer ≥ 1 | `600` |

A wrong shape or an unknown sub-key refuses `sp-selective-config-invalid` (exit 2). Without
`testCost` there is no gate, and the verb refuses `sp-test-cost-undeclared` (exit 2).

`cq specs test-cost <spec>` (MCP `specs_external(verb="test_cost")`, class `external`: the command
may reach the target's cluster) has three modes and writes nothing:

- `--estimate [--tests <file>]` runs the estimator over the list — the consolidated file the flow
  passes, else the spec's index — and answers per test `minutes`, `cost` and `impact`, the
  `total`, `totalMinutes`, `partialTotal`, `partialMinutes`, `missing` and the **verdict**:
  `pass` (total ≤ threshold, exit 0), `stop`
  (total > threshold, exit 1) or `unknown` (exit 1). **`unknown` never passes.**
- `--actual --run <ref>` runs the declared reader of the actual cost the same way; without `actual`
  it refuses `sp-test-cost-actual-undeclared` (exit 2).
- `--check --specs <ids>` reads this spec's `test-cost.json` and the indexes of the given specs,
  and lists each original test as `covered`, `cut` or `uncovered`; one uncovered is exit 1.

An index the gate needs and cannot find refuses `sp-test-index-missing` (exit 2).

## The contract of the estimator and the reader

- **Execution**: `shlex.split` of the declared command, no shell, the repository root as cwd,
  `timeoutSeconds` as the limit. Stricter than `worktreeSetup`, because here the output decides.
  The command runs in a process group of its own, and the limit ends its whole process tree.
- **Input** (stdin): `{"version": 1, "spec": "<id>", "tests": ["<path>", …]}`; the reader of the
  actual cost also gets `"run": "<ref>"`.
- **Output** (stdout): `{"version": 1, "tests": [{"test": "<path>", "minutes": <number>,
  "cost": <number>, "impact": <text or number, optional>}]}`.
- **An incomplete answer**: a requested test with no row, or with a `minutes` or `cost` that is
  not a finite number ≥ 0, is listed in `missing` (every one of them, in `--estimate` and
  `--actual`). The other rows are published in `tests`, their sums in `partialTotal` and
  `partialMinutes`. `total` and `totalMinutes` stay `null` and the verdict `unknown`, exit 1, even
  when the partial already exceeds the threshold. A partial is never the total: it is not compared
  with the threshold, nor stamped as `estimated` or `actual`.
- **Failure**: exit ≠ 0, timeout, invalid JSON, an unknown `version`, a row with no `test`, a
  refused number on a test nobody asked for, or a sum that is not finite → no rows, every requested
  test in `missing`, and `unknown`. An incomplete answer is `unknown` too. `reason` says why (the
  command's stderr where it failed; the test and the field where a number is refused). Never `pass`.
- The value compared is the `cost` returned; weighing it by the impact of the table is the
  estimator's job, and `impact` is only a column here.

## The window commands

While the release is under test, the release window ([branching.md](../git/branching.md) §The release
window) holds the merges that touch it. `specs.release.window` declares what the target does around
it, such as copying production data over what a spec outside the release changed, and undoing that:

| Key | Value | Announced |
| --- | --- | --- |
| `open` | a command, optional | once the window is open, before the tests run |
| `close` | a command, optional | when the release closes the window |

A third key, `ignore`, is no command: it lists the globs the window does not compare
([branching.md](../git/branching.md) §The release window).

It is a project key, read from the repository file only; a wrong shape, a blank command or an unknown
sub-key refuses `sp-selective-config-invalid` (exit 2). Both commands are **announced, never executed by
`cq`** ([extension-points.md](../automation/extension-points.md)): `cq git window show` returns them as
`commands`, the flow prints the one that applies, and the agent conducting the release runs it. Unlike
`testCost`, no verb needs their output to decide.

## The steps after a deploy

Some changes are complete only after a command runs against production, and some targets do something at
the end of every release, such as announcing it. `specs.release.afterDeploy` declares both, and the
`after-deploy` stage runs them (spec 3306):

| Key | Value | Default |
| --- | --- | --- |
| `confirm` | the command that ends 0 once `{sha}`, or a later commit, is in production | required |
| `steps` | the target's own: `{name, preview, apply, on?}`, run on every delivery `on` names (`release`, `hotfix`) | none; `on` is both |
| `specSteps` | the path, with `{id}`, of the file where a spec declares its own: `{"version": 1, "steps": [{name, preview, apply}]}` | absent: specs declare none |
| `runner` | `flow`, or `pipeline` where the target's pipeline runs the steps | `flow` |
| `results` | with `pipeline` only: the command that prints what it ran | none |
| `timeoutSeconds` | the limit of `confirm` and of `results` | `600` |

```json
{"specs": {"release": {"afterDeploy": {
  "confirm": "scripts/is-deployed {sha}",
  "steps": [{"name": "announce", "preview": "scripts/announce --dry-run {sha}", "apply": "scripts/announce {sha}"}],
  "specSteps": "ops/after-deploy/{id}.json"}}}}
```

- **The declaration and the files are read from the commit on the primary**, never from the checkout: what
  runs in production was reviewed, and a release older than the declaration owes nothing.
- **The commands run from a checkout that holds that commit.** `confirm`, a preview and an apply answer
  `checkout-behind` in one that lacks it, since its scripts would be older than what was deployed.
- **Nothing runs before `confirm` ends 0.** The merge is not a deploy.
- **The specs' steps come first**, in the order their files entered the integration branch, and the
  target's last. A spec's step settled in one delivery is not owed by another; the target's run on each.
- **`cq` runs `confirm` and `results`, whose answer decides, and only announces `preview` and `apply`.**
  Both run with no shell, at the repository root, with
  `{"version": 1, "delivery", "kind", "commit", "steps": [...]}` on stdin. `results` answers
  `{"version": 1, "steps": [{"step", "state": "pending" | "done" | "failed", "reason"?}]}`.
- **An apply needs a preview, a person's yes over it and every earlier step settled.** Neither `merge` nor
  `autonomous` is that yes. Only a person skips a step, with a reason.
- **`applying` is recorded before the apply runs.** A session that dies there leaves a result nobody knows:
  a person settles it, and nothing starts it again. A failed step holds the next ones and starts again
  from its preview.
- **The record is the ref `refs/quenching/after-deploy/<delivery>` on `origin`**, moved with a lease, so of
  two sessions one starts a step. It works on every spec store and for a release no spec conducts. A
  record nobody can read is a refusal, never "nothing ran".
- **`confirm` called again** on a delivery with a spec moves its record to the primary's tip, where a fix
  of the steps is read; what was done stays done, and a preview is asked again.
- **A hotfix takes the same steps from its conclude**, after the back-merge
  (`cq git release steps --spec <id>`): its own file's and the target's whose `on` covers it.
- **The stage comes after `publish`**, because a deploy may start from the tag, **and before `return`**,
  which archives the spec a resume needs. So an unfinished step also keeps the release window open.

`cq git release steps`, `confirm` and `step` are the verbs (`git_read(verb="release_steps")`,
`git_external(verb="release_confirm")`, `git_external(verb="release_step")`).

## The record and the artifact

The spec that conducts the release carries the summary and the table; the verb writes neither, and
`/quenching-git release` stamps both after the human's answer on the decision sheet (D4):

- **`testCost` record**: `currency`, `threshold`, `estimated`, `actual`, `cuts` (how many),
  `verdict` (`pass` · `stop` · `unknown`), `by` (`human` · `human-in-context` · `session`) and
  `date`. Not write-once: the actual cost arrives after the estimate.
- **`test-cost.json` artifact** (`specs_write(verb="artifact_write")`):
  `{"version": 1, "currency", "threshold", "tests": [{"test", "minutes", "estimated", "actual",
  "cut", "covers": [original paths]}]}`. A row covers its `covers` and itself. An original is
  **covered** when a row not cut covers it, **cut** when only cut rows do, **uncovered** otherwise.

## Age and cadence

Under the selective promotion a spec can stay on the integration branch while others pass it, and
the longer it waits the more it diverges from the primary. Two project keys of `specs.release` make
that visible; neither has a default, and undeclared they change no payload:

| Key | Value | What it turns on |
| --- | --- | --- |
| `maxAgeDays` | an integer ≥ 1 | the **over-age alert** |
| `cadence` | `{days: integer ≥ 1, anchor: "YYYY-MM-DD"}`, exactly those two | the **release reminder** |

A wrong shape refuses `sp-selective-config-invalid` (exit 2) in `flow` and `context`, and is a `warn`
in `doctor`.

**The age comes from the store**: `waitDays` of `production.awaiting` in `cq specs flow`, the days
since the spec was archived `done` without `released`. It is true only under this rule: **under
`selective`, the conclude closes the spec when it merges into the integration branch, and the
promotion stamps `released`** on the ids it carried. A target that closes specs only after the
primary has no age to read. Specs done before the store's first `released` never count, so a target
that has just adopted the flow gets no alert over its history; that first stamp is the store's,
whatever `--team` or `--person` narrows the read to.

**Over age** is `waitDays` greater than `maxAgeDays`, and the human answers it with the
`integrationDecision` record (`decision`, `until`, `by`, `date`; rewritable):

| `decision` | Effect |
| --- | --- |
| `include` | goes into the next release; stays in the alert, showing the decision and its date, until `released` |
| `revert` | leaves the alert; the revert itself is `/quenching-git revert spec:<id>`, by PR into the integration branch |
| `defer` | leaves the alert through `until`, that day included, and comes back after; without a real `until` the write refuses `sp-integration-decision-until` (exit 2) |

**The cadence** is the dates `anchor + k·days`. `nextRelease` is the first one from today on;
`releaseDue` is true when the last one up to today is later than the newest `released` of the whole
store. It is a reminder: nothing schedules, opens or runs a release.

| Where | What it carries |
| --- | --- |
| `cq specs flow` | `production.overAge {maxAgeDays, count, specs}`, `production.nextRelease`, `production.releaseDue` |
| `cq specs context` | the same three under `risks`, the list capped at 5 and cut within the budget |
| `cq specs doctor` | one `sp-integration-over-age` warning per spec, its remedy naming the three decisions |

`/quenching-specs po` reads them in the cadence review and takes the decisions on one sheet.

<!-- rationale -->

## Why

- **A deterministic verb** (D1): comparing with the threshold and reading the command's output are
  code under test; prose in the flow would spend tokens on every release and carry no test.
- **The total, not each test** (D2): the human approves the whole list or cuts until it fits.
- **The index in the repository** (D3): a record in the store would not travel with a cherry-pick
  and would turn the store into a second copy of the code.
- **A record plus an artifact** (D4): a JSON string inside a record (the `buildCost.measurements`
  shape) is unreadable for the human who decides.
- **`specs.release`** (D5): the release is one flow, so `release` names the whole; the block stays
  in the `specs` namespace, and `estimate` and `cost` stay out of new names, where they collide
  with `cq specs estimate`, `buildCost`, `costOfDelay` and `proof.cost`.
- **An optional actual-cost reader**: billing may arrive late and a separate reader collects it;
  a target that does not need it declares nothing.
- **The age from the store, not from git** (2700 D1): the inventory knows when a merge entered, but
  reading it on every `flow` costs git calls and gives one number two sources.
- **A deferral that expires** (2700 D4): a permanent silence would bring back the spec nobody
  decides; each `defer` stays in the activity feed with who and when.
- **The conductor is `/quenching-git release`** (2701 D1): it kept its name and its explicit mention,
  and what it did before became `publish`. A second `release` in the specs router would split one
  concept over two entry points.
- **Resuming from signals, not from a progress record** (2701 D3): a record is one more thing a
  stopped run leaves wrong. The verb is code because reading the signals in prose would cost tokens at
  every resume and have no test.
- **Rerunning only what `covers` the fix** (2701 D6): the whole executor again would be safer, at the
  price of the whole list.
- **Asking a person before each apply** (3306): no evidence settled whether the word `merge` should cover a
  command against production, so the safe side is the default. A target that wants no question has its
  pipeline run the steps.
- **A ref, not a spec record** (3306): a release may have no spec, and two sessions must not both apply.
- **No alert in the session hook**: that hook is a constant pointer that starts no process.
