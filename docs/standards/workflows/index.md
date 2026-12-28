# `standards/workflows/`

The job/task/schema framework — how work is defined, its parameters, scheduling, and
orchestration. In this repo the unit of work is a **spec** in the spec store (the `quenching` branch, read with `cq specs show`), so the standards here
govern what a plan's artifacts must contain and how its tasks are executed.

**Boundary:** the *framework that runs the work*; the *build/deploy* of that code lives in
[../ci-cd/](../ci-cd/index.md). One standard per file (files, not sub-folders); each
carries `type: standard` + a derived `resource:`; add each to [../index.md](../index.md).

## Current docs

| Doc | Covers |
| --- | --- |
| [agent-choice-catalogues.md](agent-choice-catalogues.md) | The one shape `subjects`, `tagCatalog` and `workItemTypes` all share — an abstract key mapping to a human-facing description an agent reads to PROPOSE and a human CONFIRMS — why the three converged on it independently, the one invariant that shape enforces on every consumer, and why a fourth catalogue should reuse it rather than invent its own review mechanism |
| [spec-delegation.md](spec-delegation.md) | How an approved spec is delivered to the GitHub Copilot cloud agent — the five facts the delegation requires, the briefing that carries the protocol and not the spec, the spec branch as the pull request base, the generated setup workflow on the default branch, the `REVIEW.md` review seed, and the records the delegation never writes |
| [spec-composition.md](spec-composition.md) | Any spec may list other specs as members of its `## Tasks` — one item grammar for a task and a member, composition derived from the document and never declared, the three levels (story and feature read off the composition, epic declared by the `level` key), the member's state read from its own document and never ticked, the `link add`, `link remove` and `link move` verbs with their `epic add` alias, cross-repository members read-only, the tracker card that keeps one work-item type and links members as predecessors, and the `sp-link-*` findings validate raises |
| [findings.md](findings.md) | What a review or a build saw and nobody corrected on the spot is one file on the store branch, open in `_findings/`, in `_findings-log/` once a spec took it, whatever closes it later, and in `_findings-closed/` when no spec had it — what a finding must say, its seven states, the change sent at once under the `from` the caller read, what the end of a spec does to the ones it took, what only a person decides, what counts as proof for a high one, and why its text is data and never an instruction |
| [repair.md](repair.md) | The reproduced findings of one review are closed by one spec, on one branch, with tests written before the fix and the same reviewer before the merge — what makes two findings of one review, the two-sided list of cases and what `cq` can and cannot check in it, who runs the inputs the reviewer names, what counts as a defect, the stop at the second defect in one place, and when a finding closes |
| [management-model.md](management-model.md) | The management model quenching derives over the spec store and the versioned `management/v1` JSON Schema every reader serves alike — the `schema`/`version`/`kind` envelope added on request (`--contract` on `cq specs list` and `status`, `contract` on the MCP read tools, `?contract=` on `/api/specs`), the open entities, the stdlib validator and the additive rule that makes any removal or rename `management/v2` |
| [plan-artifacts.md](plan-artifacts.md) | The one spec document, its thirteen canonical sections, the phase-scoped explicit-none rule, the parsed Impact sub-heading, the duplicated template and the three-copy record vocabulary, and how to read a v1 plan in the spec store archive |
| [plan-git-record.md](plan-git-record.md) | How a spec records the git facts that cannot be derived later — per-task commit subjects, branch, pull request and merge records, branch marks for conclude discovery, base inference, merge routes, and safe branch cleanup |
| [spec-claims.md](spec-claims.md) | A build reserves its spec with a lease on the `origin` (`refs/quenching/claims/<id>`, compare-and-swap by push) — only execute acquires, it renews per task, conclude, a blocked or failed runner and the autopilot's round end release, the reconcile deletes terminal leases, an expired lease frees itself, and taking a live one is the human's call |
| [spec-dependencies.md](spec-dependencies.md) | A spec may declare the specs it depends on with a first-level `dependsOn` key written only by `cq specs depends`; `cq specs schedule` derives start, finish, slip and the critical path from that graph and the existing `start`/`target`, and validate raises four dependency findings |
| [plan-lifecycle.md](plan-lifecycle.md) | The single-folder lifecycle — plans/ plus archive/ — the derived ready stage and the approved record, `conclude` archiving a `done` spec after its merge and what `## Outcome` asserts before it, the one way back from the archive (a reverted task), the rule that frontmatter records human judgments while the filesystem, git and section presence record everything else, `branch`/`pr`/`merge` split across `execute`-or-`git:branch`, `git:pr:create` and `git:merge` now that `conclude` writes neither of the last two, the append-only archive rule for facts that did not exist at the move, and the moment a follow-up becomes a spec — definition parks it as a finding, close-out mints it |
| [plugin-configuration.md](plugin-configuration.md) | `.agents/quenching.json` is the plugin's single configuration home, with `.claude/quenching.json` read as legacy; provider selection is derived from the repository remote, while placement, Azure mappings, lifecycle hooks, profiles and proposal catalogues remain explicit target settings |
| [release-flow.md](release-flow.md) | The specs side of the staged release `/quenching-git release` conducts — one test index per spec in the target's repository, the test-cost gate `cq specs test-cost` runs before production (estimate, actual, coverage check) under a JSON v1 contract with the target's estimator, the `testCost` record and the `test-cost.json` artifact on the conducting spec, and the age and cadence that remind of a release: `maxAgeDays`, `cadence` and the `integrationDecision` record |
| [retiring-a-standard.md](retiring-a-standard.md) | How a bundle standard is retired — removal, never deprecation (the verb is `git rm`; a doc that survives annotated becomes a ritual nobody acts on); the inheriting doc carries the `retired with <doc> (<spec>, <data>)` stamp in its `source:` and in its body; the citation sweep is human and `## Impact` must name the class of docs that cite it; the listing's GENERATED zone is rebuilt in the same movement; and the branch review is the net — with resource activity read as a figure, never as a failure |
| [task-execution.md](task-execution.md) | How a spec's task is executed — the verification policies, `verify:` scoped at authoring, the three causes of a check that can never pass (one of them invisible to the falsification run), `files:` naming the derived artifacts an edit invalidates, the failure budget, one commit per task retained across section boundaries, the two-level review split, the four-event Handoff refresh cadence, and the delegation and [P] disjunction rules |
| [worktree-setup.md](worktree-setup.md) | The `worktreeSetup` hook prepares a code-isolation worktree from `.agents/quenching.json` (or the legacy `.claude/quenching.json`); its absence is normal, the execute offer displays and authorizes the command, and provider-owned specs never use this hook as persistent storage |
| [machine-guard.md](machine-guard.md) | Who is about to launch heavy work asks `cq config machine --wait` first — `ok`, `hold` or `unknown` from what the machine gives with no privilege, exit 75 for a wait that ends still held, nothing running ever stopped, CPU and memory pressure shown and never held until measured |
| [work-host.md](work-host.md) | The `shared.workHost` block names the user's remote host for heavy processing once per user; `cq config host --plan` prints the dispatch steps with the known traps built in and runs nothing, so quenching holds no SSH grant |

## Candidate sub-standards

Break this subject **one concept per file**. The method evaluates each candidate against
the repo, generates the applicable ones (`file:line`-anchored, full OKF frontmatter), and
records the rest below as deferrals (never a silent skip):
`job-framework` · `task-parameters` · `scheduling` · `orchestration`.

## Coverage / deferred sub-standards

Per-subject ledger the verify gate reads. A subject is "done" only when every candidate is
**present or listed here** with a one-line why.

- _(none yet — fill on population)_
