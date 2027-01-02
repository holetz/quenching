---
type: standard
title: Plan lifecycle contract
description: The single-folder lifecycle — plans/ plus archive/ — the derived ready stage and the approved record, `conclude` archiving a `done` spec after its merge and what `## Outcome` asserts before it, the one way back from the archive (a reverted task), the rule that frontmatter records human judgments while the filesystem, git and section presence record everything else, `branch`/`pr`/`merge` split across `execute`-or-`git:branch`, `git:pr:create` and `git:merge` now that `conclude` writes neither of the last two, the append-only archive rule for facts that did not exist at the move, and the moment a follow-up becomes a spec — definition parks it as a finding, close-out mints it
resource: quenching/assets/specs/schema.json, quenching/assets/bin/quenching/specs/**, quenching/skills/quenching-specs/**, quenching/skills/quenching-git/references/branch.md, quenching/skills/quenching-git/references/merge.md, quenching/skills/quenching-git/references/pr-create.md, quenching/references/specs-develop/questions.md
tags: [workflows, specs, lifecycle, stages, frontmatter, records, findings]
timestamp: 2026-12-28
audience: both
authority: current
source: specs-flow-consolidation, move-conclude-merge-last, retire-docs-log, derived-from-the-basename, evaluate-spec-creation-flow, rework-specs-isolate-flow; lineage in ADR 0004
maintainer: quenching
---

# Plan lifecycle contract

<!-- rules -->

Where a spec lives over its life, which of its states are computed, and which facts are recorded
because nothing can compute them. This is the v3 lifecycle — one active folder, stages derived,
human judgments in frontmatter. The spec-*file* contract (the fourteen canonical sections, the
phase-scoped explicit-none rule, the duplicated template) is
[plan-artifacts.md](plan-artifacts.md) and is untouched by v3; that file's v2 *lifecycle* claims —
the three-folder phase model, promote-as-the-human-OK, and the minimal frontmatter list — are
superseded by this one.

## One active folder

A spec spends its whole pre-archive life as an open spec (`specs/<id>.md` on the `quenching`
branch) and moves once, to `specs/archive/<id>.md`, when it closes; the phase is the
directory, never a frontmatter fact. The capture date is declared as `date:` in the frontmatter and
never rewritten, and identity is the spec ID ([plan-artifacts.md](plan-artifacts.md) §One spec is
one document). A card, when configured, closes with the archive.

v3 folded `backlog/` and `ready/` into `plans/` because the split lied twice: `backlog/` held both
one-line captures and fully designed specs (it was never an inbox, only "not building yet"), and
`ready/` restated a fact the sections already carry — completeness — which is now derived. The one
fact the `backlog/ → ready/` `git mv` recorded that no derivation reproduces is *a human said go*,
and that fact moved into frontmatter as `approved: {date, by}`.

`promote` therefore has one hop, `plans/ → archive/`, and one way back: `/quenching-git revert` of a
task of an archived spec reopens the task and runs `cq specs promote <id> --to plans`, because no
queue lists a task still open in the archive. That return moves `outcome`, `branch`, `pr` and `merge`,
with their values, to one line of `## Execution` (spec 2543): they prove the previous delivery, never
the redone work, which is cut on a new branch and archives after its own merge. `branch` goes too because
the tip of a merge commit stays in the base for good. With nothing to redo, the next step is
`cq specs promote <id> --to archive --outcome done`, which names whatever is still missing (open tasks, the
sweep). Without a proven merge
(abandoned, closed with `--force`, a commit added after the merged PR, or a provider that does not answer
about the recorded PR) only `outcome` goes: the other records name the work to resume and keep its merge
gate. Accepted limit: after a proven delivery, work redone with no new `branch` record is archived by a
direct `promote` with no merge check, like any spec without isolation; execute records the branch, and the
reopening message asks for it before the first commit. A `branch`, `pr`
or `merge` that cannot be read refuses the return until the line is corrected.

Archiving as `done` refuses while `- [ ]` boxes remain (`--force` overrides); `abandoned` is
always allowed, because open tasks are what closing out unbuilt work looks like.

### A `done` spec is archived after its merge, and `## Outcome` asserts only what it delivered

`/quenching-specs conclude` writes `## Outcome` before the PR or the merge and archives only after
it, through `cq specs reconcile`; the gate and its evidence are
[plan-git-record.md](plan-git-record.md) §A `done` spec is archived after its merge, never before.
`abandoned` has no merge to wait for and is archived in the same run.

So what a `done` `## Outcome` can honestly assert is bounded by what is true when it is written:
that the branch was **reviewed** and the emergent `/docs/` was **written** — never that the work is
merged, live on the base, or that a PR exists. Those are the `merge:` and `pr:` records' to say, and
the git host's.

### The archive is append-only, for facts that did not exist at the move

`archive/` is history, and nothing revises it. The one thing that may be added is a fact that
**came into being after the move** — which is not a revision of what the spec claimed, but a
record of what happened to it. The current order leaves none: the distillation's lines, `pr:` and
`merge:` are all written before the archive. The rule stays for a spec archived earlier than its
merge, by an older version, whose `merge:` or `pr:` is still missing.

An append is permitted only when the fact was **unavailable at promote time and unwritable anywhere
else**. A spec reopened by a revert leaves the archive first, so the rule does not bind it.

**A further exception is argued for, never assumed from the ones already here.** Precedents are how
a bounded rule becomes an unbounded one; if a future run wants to write into `archive/`, the case is
that the fact meets both clauses, not that the archive was already written to before. A spec other
than the one being closed is never touched.

## Frontmatter records human judgments; everything else is derived

The organizing principle, and the admission test for every frontmatter key:

> A field earns its place only when it records a **fact no derivation can reproduce**. The
> filesystem, git, and section presence record everything else.

Most of those facts are a human's judgment. Two are not, and both declare their own provenance
inside the value rather than by being quiet about it: `priority.complexity` is computed by `create`
and re-evaluated by `develop` (it records the depth the session computed), and `approved` carries
`by:` — `human-in-context` for a person's go on a complex path that the session read in the
conversation, `human` when the client itself confirmed that go, `orchestrator-forced` for autonomy the human
declared, and, on the simple path where evidence alone closed the trust criterion, the session's own
stamp (`by: session`; the historical `low-gear` stays valid, read and never rewritten). The test did not bend: whose word
approved a spec is no more derivable from the sections than a person's word is.

That is why there is no `phase` (the folder), no `ready` flag (the ten gate sections), and no
attempt counter (the visible `- [!]` marker).

**`date` was the first field to move the other way, and the test is what moved it.** It used to be
excluded on exactly these grounds — the filename's `YYYY-MM-DD-` prefix recorded it, so a field
would have been a second copy. The test says a field earns its place when no derivation reproduces
it, and the derivation that supported the exclusion was *the basename*. A store with no filenames
has none, and the native value that looks like a substitute is a different fact: an issue's
`created_at` is when the issue was made, not the capture date. So `date`
is **declared, not derived**, and the basename went back to being the slug alone. The rule did not
bend; the derivation it relied on stopped existing.

**`complexity` is the second — and it moved against the test rather than by it.** It used to earn
its place as a human's guess, the sweep's rough size in hours, a judgment like any other.
Then part of it became computed: `/quenching-specs create` derives a level from its own classification of
the input (a sentence is `low`, a plan file is `medium`), `/quenching-specs develop` re-evaluates the level
when a pass closes, and both write through `cq specs record` on a human's confirmation, never a
silent restamp — the judgment left in the field is the word on the proposal, not the value itself.
What keeps it in frontmatter is its provenance: no file, filesystem or git state carries the
human-involvement judgment, and the sections do not exist when `create` first records it. So the
field declares its own writers — `[autopilot, create, develop]` — under a record whose owner stays
`autopilot`, and the admission test keeps its shape for every other key.

**What the level measures is not the size of the change.** `complexity` answers how much a human
needs to be part of the process — `low` says the LLM can carry it with close to no supervision,
`medium` accepts some real risk in leaving stage-by-stage judgment to it alone, `high` and `xhigh`
escalate the need for a human's presence — never the size, scope or difficulty of the input, which
the `level`/`criticality` pair of `priority` already answers on its own axis. The recorded level remains a
human-involvement signal for the ordinary create, develop and execute lifecycle; no separate
multi-spec route or configurable fan-out floor is derived from it.

Beyond the declared identity (`slug`, `title`, `date`) and the optional `verification` — absent
means the default, applied on read, never stamped to make it explicit — every optional key is one
record:

| Record | Written by | Write-once | What only a human can answer |
| --- | --- | --- | --- |
| `card: {number}` | `create` | yes | not a human's answer but a tracker's: the card number when the store already held it as a spec ID, so the spec took another — absent, the card number is the ID |
| `priority: {level, criticality, complexity, date}` | `autopilot` — `complexity` its own `[autopilot, create, develop]` | no | this spec's rank against every other one — `complexity` is the exception below |
| `refined: {mode, date}` | `develop` | no | that a real interrogation happened, and in which mode |
| `approved: {date, by}` | `develop`, or `execute` inline | yes | that this spec may be built, and on whose authority — a human's word on a complex path — the go the session read in the conversation (`by: human-in-context`) or one the client confirmed (`by: human`) —, autonomy the human declared (`by: orchestrator-forced`), or the session's own stamp on a simple path, where evidence alone closed the trust criterion (`by: session`; historical `by: low-gear` stays readable) |
| `branch: {base, work}` | `execute`, or `git:branch` when it hands off there | yes | after a merge, git cannot say what the base was |
| `pr: {number, url, date}` | `git:pr:create` | no | which pull request carries this spec, before any merge decides its fate — restampable because a PR may be reopened or recreated |
| `reviewed: {date, by, commit, fixed, open, repair, spec, question, dismissed}` | `conclude` | no | who read the whole branch diff, at which head, and how many findings came of it ([findings.md](findings.md)) — `date` alone is the old form and that of a store that keeps no findings |
| `merge: {strategy, subject, pr}` | `git:merge` | yes | the strategy was a choice; the subject names the merge it produced; `pr` names the pull request when one came first, unwritable before it exists |
| `outcome: done \| abandoned` | `conclude` | yes | the verdict on whether the work completed |

<!-- rationale -->

Read top to bottom, the table order is the order the table's own writers touch a spec still open —
ranked, interrogated, approved, isolated (or explicitly not), reviewed, merged, closed — except
`pr:`, opened after the review. `pr:` and `merge:` are written by `git:pr:create` and `git:merge`, separate runs the human chooses
on their own word, and a local merge carries no `pr:` at all. **Not** "built" —
`branch` narrates which work ref was resolved, taken (a worktree or a branch cut) or declined
(`work` equal to `base`), never that the work finished; "built" is the derived stage `executing`
(`stages.derived`, keyed off task state or a filled `## Handoff`), which a spec built in place
reaches exactly the same way an isolated one does. **`work == base` is a record about isolation,
not a live work ref** — the base branch never dies, so anything asking git whether that ref is
alive gets *yes* forever ([plan-git-record.md](plan-git-record.md) §Three frontmatter records).
`writeOnce: true` marks an irreversible transition —
rewriting the value would falsify a fact that already happened; the restampable three each carry
their own `date` because their owning command may legitimately re-judge. In neither case may a
command other than the one named in `writtenBy` touch the record — `complexity` excepted, which
names its own list because part of it is computed (see above), under a record whose owner stays
`autopilot`. The vocabulary lives in
`assets/specs/schema.json` (`frontmatter.records`), which `cq specs` embeds as its fallback.

## `ready` is derived, and `approved` names whose word it is

Every stage is computed from heading presence and frontmatter — last match wins, and derived state
regresses automatically when a section empties, which declared state never does:

`captured` → `proposed` → `designed` → `refined` → `ready` → `approved` → `executing`

`requested` comes before them all and overrides them: a spec somebody asked for that no triage has
accepted is that and nothing else, and no execute, develop or autopilot takes it
([management-model.md](management-model.md#requests)).

`ready` is the v3 replacement for the `ready/` folder: the **same ten sections** that were its
entry gate (`## Problem` through `## Risks`, plus `## Tasks`), resolved by computation instead of
a `git mv`. Its rule in `schema.json` carries `gate: true` and is the single source of the ready
set — nothing may restate those ten sections elsewhere. It refuses nothing: a gate that moves no
file is a **floor** that `execute` reports against, not a verdict.

`approved` sorts after `ready` but does not require it — a human may say go before every section
is filled. `execute` on a `ready` spec with no approval **never refuses**: before the claim and the
worktree it shows a recap of how the spec was developed
(`references/specs-execute/step-3b-recap.md`, at most one screen) and offers approve, refine or stop.
A yes stamps `approved: {date, by: human-in-context}` (it was read in the conversation, so the stamp
never asks it again) and the build proceeds — refusing would rebuild the folder hop v3 removed. A
refinement runs the refine stage of `develop` and comes back to a new recap; a stop reserves nothing
and cuts nothing. An `autonomous` run gets no recap: a missing approval blocks it. The
distinction between `ready` and `approved` matters because an agent can satisfy every section itself (`- none — <reason>` counts
as filled), so section completeness can never stand in for the human OK.

The orchestrator draws the line before any worker starts, because a worker never talks to the
human: a spec of `medium` or above with no `approved` fails fast as `needs-approval`, with its
dependents, unless the run is `--autonomous` — in which case `develop` stamps
`by: orchestrator-forced` on the way to `ready`.

## When a follow-up becomes a spec

A pass that **defines** parks; only the pass that **closes out** mints. The rule is about the
moment in the lifecycle, not about which command happens to be running:

| Moment | What happens to an out-of-scope finding |
| --- | --- |
| definition — `/quenching-specs develop`, any stage | one finding in the registry (`cq specs finding-new --stage session --spec <id>`), registered with the pass's one consolidated edit |
| close-out — `/quenching-specs conclude` on a `done` outcome | the harvest turns it into a fresh spec, if it still deserves one |

**One exception: a pre-existing error.** `/quenching-specs execute` and `conclude` may mint a spec at once for a
pre-existing error they diagnosed and proved on the base but could not contain in the running spec
(`task-execution.md` §Pre-existing errors): `cq specs new` with `## Problem` plus the diagnosis, and a
finding of the running spec given to it (`finding-new`, then `finding-set --spec <id>`). The exception covers only diagnosed
pre-existing errors; `develop` still only parks.

The asymmetry is the whole rule. At definition time nobody knows whether the parent will ship, so
a spec minted then is a bet placed before the information arrives; at close-out that fact is in
hand, which is why the harvest table in `specs-conclude/distill.md` is the only place a follow-up
becomes a file.

**The measurement.** One autonomous `/quenching-specs develop` pass over 32 open specs, one agent per spec,
raised 4–6 follow-up candidates each — well over a hundred — and the same `cq specs` defects
surfaced independently in three or four agents that could not see one another. A definition-time
offer scales with what the pass *imagines*, and the queue it fills is charged again to every
`cq specs next --front` ranking, `/quenching-specs status` view and `/quenching-specs autopilot` read that has to walk
past it. Duplicates arriving through that door are turned away at it: the findings stage reads the front
first and gives a finding an open spec already covers to that spec, never to a new one.

Where the rule is written: `quenching/skills/quenching-specs/references/develop.md` carries it as an `## Invariants` entry, with
the guard that `cq specs new` runs inside a develop pass **only** to give a finding to a spec;
its step 5 shows the follow-up in the consolidated plan and its step 6 makes the `finding-new`
call part of that same edit, because nothing may be written mid-pass.
`references/specs-develop/questions.md` carries the dedup step on the stage's resolution
table.

**The dependency that makes parking free.** `assets/specs/schema.json` derives the stage ladder
from `## Problem` through `## Risks` plus `## Tasks`; a finding lives outside the spec, so
registering one moves nothing. Parking therefore costs one finding and no derived state. A future change
that made a finding a stage trigger would silently turn every parked one into a stage
regression — which is why the independence is recorded here rather than left to be rediscovered.

**One route this does not touch.** A human who asks mid-pass for something that would rewrite an
already-agreed spec is not filing a follow-up: the alternative there is damaging the spec that
exists, so `/quenching-specs develop`'s intent-change route still names `/quenching-specs create`. Parking is for what
the pass surfaced on its own.

### Refining the process surface alongside a spec

The workflow, a skill, a reference, the structure that holds them or an automation can be the
constraint a spec's objective exposes. Without an ask it is a follow-up like any other, and the
table above applies: one finding carrying `path:line` and the consequence, minted or
not by the close-out harvest.

**An explicit ask makes it the spec's own work instead.** The input asks for it — the human's own
words, or `--with-surface` — and the definition pass plans the process surface in the same spec, as
`### 1. Process surface`, the first group of `## Tasks`, ahead of the objective's tasks that rely
on the new behaviour. `/quenching-specs execute` writes it then, one task at a time, exactly like
any other task; the definition pass writes the spec and nothing else. The trigger is a declaration
in the input, never a reading of `## Impact`, a missing section or the pass's own judgment.

The axis is unchanged. Declared work is a task — the fourth `## Impact` sub-heading,
`### Process surface this spec expects to touch`, names the paths and every one of them is named by
a task; what the work merely reveals still parks as a line and still crosses to `/docs/` at
close-out, never at definition.

<!-- rationale -->

The objective and the instrument that carries it ship together: a workflow change requested beside
a spec is part of that spec's answer, and a companion spec captured at definition time is a bet
placed before anyone knows whether the parent ships — the same bet
`specs-conclude/distill.md` defers to close-out. Planning it as tasks rather than editing it in the
pass keeps one property intact: the pass that is running obeys the doctrine it is changing, and the
change is proven by the pass that runs after it.

## The v2→v3 migration

The fold happened once, through a converter since removed: every file in `backlog/` and `ready/`
moved to `plans/` with its basename unchanged, and `archive/**` was not touched. Nothing was renamed,
so every recorded slug, date and cross-reference survived; the completeness `ready/` used to imply is
recomputed on each read, and the human OK it used to carry is whatever `approved` records say.
