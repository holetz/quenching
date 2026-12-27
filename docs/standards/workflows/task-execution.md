---
type: standard
title: Task execution contract
description: How a spec's task is executed — the verification policies, `verify:` scoped at authoring, the three causes of a check that can never pass (one of them invisible to the falsification run), `files:` naming the derived artifacts an edit invalidates, the failure budget, one commit per task retained across section boundaries, the two-level review split, the four-event Handoff refresh cadence, the decision-and-real-block contract after approval, and the delegation and [P] disjunction rules
resource: quenching/skills/quenching-specs/references/execute.md, quenching/skills/quenching-specs/references/conclude.md, quenching/references/specs-execute/execution.md, quenching/references/specs-develop/artifacts.md, quenching/references/git/commit.md, quenching/assets/bin/quenching/specs/**, quenching/assets/specs/templates/spec.md
tags: [workflows, specs, execution, verification, commits, delegation, handoff]
timestamp: 2026-12-26
audience: both
authority: current
source: refine-and-execute-specs-flow, cut-specs-execute-turns; history in ADR 0002; spec 2160 (install only by deploy); spec 2345 (the residual sheet); spec 2421 (delivery through the question tool)
maintainer: quenching
---

# Task execution contract

<!-- rules -->

A task is not done when the code is written. It is done when it **ran**, its diff was
**reviewed**, and it is **committed on its own, with its own checkbox inside that commit**. This standard is the contract;
`references/specs-execute/execution.md` is the procedure that implements it, and
[plan-git-record.md](plan-git-record.md) is what the resulting commits are recorded as.

## The precondition: a clean tree

Implementation refuses to start while `git status --porcelain` is non-empty. Commits are per task,
and a commit cannot separate the task's diff from an unrelated edit already sitting in the tree.
The human may override, in which case the first commit carries the pre-existing changes **and the
report says so**. The one dirty tree that is not contamination is the **interrupted attempt** of the
next open task: every dirty path inside that task's `files:` plus the deploy's mirrors and manifest.
The run adopts it as that task's attempt, records the adoption as a `decision:` line, and continues
from the task's `verify:`, with no WIP commit and no question; one path outside that set keeps the
refusal. On a clean tree, an attempt already committed (commits after the last checked task's
`commit:` naming the next open task, inside the same set) is adopted the same way: the task is
checked on the newest of those shas with its subject verbatim once its `verify:` passes, never by
amend or reset. Not a git repo → no isolation and no commits, stated once; never `git init` on
the human's behalf.

### Dispatching a stage mid-flow costs the run its attribution

A command that hands a step to another command pays a price beyond the turns: the transcript's
`attributionSkill` pointer moves to the stage and, measured, almost never comes back — so the
conducting run's own remaining work is filed under the stage it dispatched. What that does to any
later count is owned by
[../automation/session-evidence.md](../automation/session-evidence.md) §What a command's run cost —
the stage is `closed: false`, its counts become an upper bound, and `mayIncludeTurnsFrom` names the
misread. **Cite that rule; never restate it here.**

The consequence for this contract is narrow and practical: **check before dispatching**. A step
whose delegate would report "nothing to do" is pure cost twice over — the turns, and the run's
attribution. Where there genuinely is something to delegate, dispatch anyway and accept the upper
bound; the delegate owns the work, and a measurement that says so is better than one that guesses.

## Verification is declared per spec, never decided mid-implementation

The spec's frontmatter carries `verification`, written at creation by `cq specs new --verification`:

| Policy | Runs each task's `verify:` | Fits |
| --- | --- | --- |
| `per-task` | after every task | a fast suite, or tasks where each step can break the last |
| `per-section` *(default)* | after each `## N.` section's last task | most repos — a section is the smallest independently shippable unit |
| `end-of-plan` | once, after the final task | a slow suite, or work that is meaningless until the whole plan lands |

A single global policy would be right for a fast suite and wrong for a slow one, and the spec's
author is the only party who knows which this repo has. Declaring it up front means execution
never guesses and never interrupts the human mid-task to ask.

A task with no `verify:` falls back to the spec's `## Validation`, then to the repo's own
checks. **No verification available at all is reported, never silently passed** — a checkbox must
not imply a proof that never happened.

#### The mirror case: a `verify:` that can never pass

The three above are false greens. The fourth is a false **red**, and it is the mirror rather than a
variant: the check never had the power to say *pass*, for a reason that has nothing to do with the
task. Three causes, measured on two specs — the first two on
`references-citam-standards-fora-do-esqueleto`, whose occurrences were authored minutes apart, the
third on `revisar-fluxo-do-develop-custo-e-gates`:

**A path that does not resolve from the declared `cwd:`.** A task declared
`cwd: quenching` and `verify: … cq knowledge validate docs`. The bundle is at the
repository root, so from that directory the command exits 1 with `no-bundle` whether the task is
done or not.

**A scope wider than the task's own blast radius.** A task declared the whole of
`citation-check.sh` as its gate, when its section could only touch what one half of that script
measures. Another half was already red on pre-existing residue in three files the branch never
opened, so the gate reported the section as failing for work done before it started. This is the
same rule as *scoped at authoring time, never filtered at the gate* below, seen from its failure
side.

**A phrase the target file's own language standard forbids.** A task declared
``verify: test "$(grep -c 'campo `path`' quenching/skills/quenching-specs/references/develop.md)" -ge 1`` —
a pt-BR literal demanded of a command body that
[/docs/standards/agents/communication.md](../agents/communication.md) §What it governs forces
to be English. No correct implementation could satisfy it: greening the check meant breaking the
communication standard, and honouring the standard meant a red gate forever. The two above are
authoring slips about *where* the check runs and *how wide* it reaches; this one is a collision
between two written rules, and it is the only one of the three that is settled by reading the
standards that govern the file rather than by reading the check.

**This third cause is the one the falsification step does not catch**, which qualifies the claim
below rather than joining it. A `grep` for an absent phrase exits non-zero against the unfixed tree
— exactly what a healthy check does there — so the one run says *pass* about a line that can never
say pass. The `cwd:` case announces itself (`no-bundle` on stderr) and the over-wide case fails on
files the branch never opened; a language collision has no signature at all before the fix. It is
caught by asking, at authoring time, which language standard governs the path the check names.
[/docs/standards/quality/prose-verify-pins-wording.md](../quality/prose-verify-pins-wording.md)
is the neighbour: there the pinned wording *could* have been written, and the failure is ambiguous
between a wrong text and a wrong check. Here it could not, and the check is wrong with certainty.

**Why this is worth its own entry rather than a footnote to the three.** A false green ships a lie
quietly. A false red does something worse: it puts pressure on the executor at exactly the moment
the hard rules forbid relief — *never edit the `verify:`, the test, or the assertion so it stops
failing*. An executor that yields writes a weaker check and calls the task proved; one that does not
yields a task blocked on a defect that was never in the code. Neither outcome is the task's fault,
and both are authoring defects — caught for free wherever the falsification step can see them.

**The falsification step catches all four but one, and it is one run.** Executing the `verify:` once
against the unfixed tree answers both questions at once: a line that exits 0 there is a false green,
and a line that cannot exit 0 anywhere is a false red. Authoring a `verify:` without running it is
what the four cases share. The single exception is the language collision above, whose pre-fix exit
is indistinguishable from a healthy check's — that one is caught by reading, not by running, and it
is the reason the run is not the whole of authoring a check.

### A task's `cwd:` says where `verify:` runs

A task MAY declare `cwd:`, the directory — relative to the repo root — its `verify:` runs from.
**Absent means exactly what it always meant**: the command runs from the session's root, or the
worktree's root under isolation. Write it only when the task's own check cannot resolve from
there — a plugin-internal tool that only resolves from its own subtree is the case that proves the
rule.

Declared at authoring time, on the task, next to `files:`/`pattern:`/`verify:` — never inferred by
the executor and never a spec-wide default, because one spec routinely needs two different answers
for two different tasks.

### The exit that ticks a task is the `verify:`'s own

A `verify:` runs without a pipe, and the exit the executor reads is the command's own. A pipe
returns the exit of its last stage: `python3 -m unittest … | tail` exits 0 while the suite is red,
and a task ticked and committed over that exit carries the red (spec 332, task 1.1: commit 07c0fa2
entered with a failing test, and only a second commit, ca65e16, fixed it). When a pipe is
unavoidable, the command runs under `set -o pipefail`, and the exit is read before anything
shortens the output. Shortening (`tail`, `head`) belongs to reading the result afterwards, never to
the run that decides the tick.

### A test run that executed no test proves nothing

A task is not committed or ticked when its `verify:` runs a test command that exits 0, the runner
reports a count and no test executed: none collected, or all skipped. Skipped, deselected, todo and
incomplete tests do not count as executed, and the sum over every run of the command is what is
judged. The same holds where the `verify:` runs again as proof, the conclude gate that leans on CI.

The rule is a filter in the chain, not a reading after the tick: the output of a test command goes
through `cq specs verify-ran`, which keeps the command's own exit when it is not zero. Recognised
runners: pytest, unittest, jest, vitest, `node --test`, `go test`, `cargo test`, `dotnet test`,
Maven (surefire and failsafe) and PHPUnit. A `verify:` that runs no test (grep, lint, build) keeps
the plain chain, and output with no recognised count is decided by the exit code.

What the output cannot say stays unseen: a `go test` package without `-v` whose tests all skipped
prints only `ok`, `dotnet test` output in another language is not read, and `mvn -q` prints no
summary. There is no per-task opt-out: a run that can only skip here is a required proof that cannot
run (§After approval, the executor decides, records and stops only on a real block).

### A `verify:` that cannot fail proves nothing when it passes

A declared check is a claim about what it would catch, and that claim is itself unverified until
someone runs it against the tree **before** the fix. Run it there first: it must **exit non-zero**.
Only then does its later exit 0 mean the task did something.

The failure is not hypothetical and does not look like a failure. A task declared
`verify: ! grep -rn "is the enforcement" …` to prove three sentences were deleted. Two of the three
lived in files where the phrase wraps across a line break, and `grep` matches within a line — so
against the pre-fix tree the pattern found **1 of 3**, and the task would have ticked green with two
of its three targets untouched. Replaced with a multiline check, proven to exit 1 before the fix and
0 after.

The line break is not the only way this happens, and the second way is worse because the phrase
looks contiguous. A check for `after\s+each\s+committed\s+task` found **3 of its 4** targets: in the
fourth the phrase read `after **each committed task**`, and the inline `**` sits between two words
that `\s+` expects to be adjacent. Same failure, no visible wrap. A third instance turned up in the
same run, inside a check written to *review* the first two.

**A check over prose normalizes before it matches** — strip `*`, `_` and backticks, collapse
whitespace, then look for the phrase. Read the whole file, never a line at a time. A matcher shaped
like the prose as it renders will keep missing the prose as it is written.

This is the sibling of [../quality/parse-honesty.md](../quality/parse-honesty.md) from the other
side: there, a tool misread its input and reported a confident finding about a string it never held.
Here nothing is misread — the matcher simply cannot express the thing being proven, and a check that
cannot express its claim reports success indistinguishable from the real one. **Falsify the check
before trusting it**, and treat "it passed" as evidence only once "it failed on purpose" is on the
record.

#### Three ways the falsification step is skipped, all measured on one spec

The rule above is old; what follows is what breaks when it is not applied, measured across the
`modularizar-specs-knowledge-components` spec's 59 tasks. Each form passes green, and each one
passes green for a *different* reason — so recognising one is not recognising the others.

**Inverted polarity — green means the work is NOT done.** Twelve tasks declared
`verify: git grep <the old pattern>` to prove a rename landed. `git grep` exits **0 when it finds**
and 1 when it does not, so that line passes exactly while the old name survives and fails the moment
the rename is complete. Under the `verify && task --check && commit` chain, none of those tasks
could commit once done correctly. The damage was not confined to the instrument: the spec's
`## Risks` named that same grep as the mitigation of its single largest risk — *"cada tarefa da
seção 7 só é ticável quando o grep da sua própria string antiga volta vazio"* — so the mitigation
was inverted at the same time, and nothing said so for nine sections. The correct form negates:
`! git grep …`, or `git grep …; test $? -eq 1`.

**A selector that matches nothing.** Seven tasks declared `python3 -m unittest discover -k <topic>`.
A `-k` filter with no matching test collects **zero** cases and exits **0**. Those seven proved
nothing about the pillars they named; the real coverage arrived two sections later, in the goldens
and the migrated suites. A selector-based check must assert its own case count, or name a test that
exists.

**Measuring an absence where the thing never was.** One task declared
`grep <marker> <the new package>; test $? -eq 1`, to prove a duplicated block had been deduplicated.
The marker had only ever existed in the two pre-refactor scripts, which that task could not touch —
so the check measured the absence of a string from a tree it was never in, and would have passed on
day one. The proof was a test exercising both readers against one shared case list; the grep was
decoration that read like evidence.

**The shared shape.** In all three, the check runs, exits 0, and reports nothing — the failure is
that it never had the power to say otherwise. `## Risks` mitigations get the same treatment as
`verify:` lines, because a mitigation is a check with a longer name.

### A task's `verify:` is scoped at authoring time, never filtered at the gate

What runs at a gate is decided by each task's `verify:`; the `verification` policy decides only
*when* the gate fires. So a gate that re-runs a check whose inputs the section could not have
touched is not a defect in the policy — it is a `verify:` that was written wider than its task.

Measured: on a 13-task run the same three selftests ran at the close of section 1 and again at
task 5.1, because tasks in two sections each declared all three, while the spec itself stated that
no script changed in between. The body obeyed exactly what the spec asked for.

The fix belongs at the origin. **Write each `verify:` scoped to what that task could break** — not
to what the repo can check. The alternative, a gate that skips a declared `verify:` because it
judges the inputs unchanged, is a judgment about correctness made at build time, and this contract
already refuses judgment as a trigger (§A cadence trigger can never be a judgment). Scoping at
authoring needs no judgment while building and holds for every future spec, not only the measured
one.

**A `verify:` naming a whole-bundle validator asserts zero *errors*, never a warning total.**
Resource activity rises structurally on any branch that edits a path some standard governs — the resource
moved, the rule did not — so a warning total is not a property of the change under test, and
[bundle-verification.md](../quality/bundle-verification.md) already says to read the gate as zero
errors for exactly that reason. A `verify:` written as `cq knowledge docs → 0 error(s), 0
warning(s)` is therefore false about any mature bundle *before the spec is written*, and it fails
at the gate having proved nothing about the task. Measured 2026-08-03: that assertion, authored
against the shipped `assets/docs` skeleton — conformant by construction — stopped a build whose
deliverable was correct, over 29 warnings the bundle already carried at the branch point. Assert
zero errors, and name the doc the task wrote.

**And a validator that folds warnings into a failing exit makes `exit 0` the same false
assertion, one step earlier.** Measured 2026-08-06: a task's `verify:` demanded `cq specs
validate` exit 0 against a real target workspace carrying seven pre-existing warnings —
`validate` exits 1 on any finding, error or warning alike, so that gate could not have passed on
the day it was authored, whatever the task did. It was verified instead by reading the error
count the tool prints. Same rule, one level down: **assert the count the tool reports, never the
exit code it happens to carry**, wherever a tool has no exit code that means "warnings only".

### The `files:` grammar is closed: `(new)` is the only reserved annotation

`files:` is comma-separated, and a comma inside parentheses **never** separates — a comment like
`a.md (descartável, revertido ao fim)` reads as ONE entry, not two. That split alone would still
hand the executor a path that exists nowhere with the same confidence as a real one, so the
grammar is closed on the other side too: a trailing parenthetical that is not exactly `(new)` is a
human comment the parser must not interpret, and it is **refused** — `validate` reports it as
`sp-files-annotation`, `next` refuses to hand the task out, and `parallel` refuses to prove
disjunction over it. `(new)` stays the one reserved annotation, meaning "a path this task will
create"; parentheses in the middle of a path are not an annotation. The failure this refuses is
silent by construction — an executor cannot tell an invented piece from a path the task will
create — which is exactly why it is refused instead of normalised or dropped.

### `files:` names the derived artifacts the edit invalidates, not only the files it opens

A golden fixture that snapshots a file's shape is **part of that file's blast radius**, and the task
that edits the file is the task that re-captures the golden. Declare it in `files:` — and in
`## Impact`, where the spec names what it touches — the same way the edited file itself is declared.

Measured on `revisar-fluxo-do-develop-custo-e-gates` (task 2.2, 2026-08-16): a section added to
`references/align/convergence.md` broke
the golden fixture that froze that reference's per-section character counts (retired since, with
the local backend — the path is deliberately not spelled out, because it resolves nowhere now). The re-capture was correct and sanctioned by `test_golden.py`'s own
docstring, but the fixture appeared in no task's `files:` and in no `## Impact` line, so the task
that owned the change did not own the artifact the change invalidated.

This is the machine-checked half of the fan-out
[computed-fact-prose-fanout.md](../quality/computed-fact-prose-fanout.md) describes, and it inverts
that doc's problem rather than repeating it: a golden **is** the checker prose never gets, so the
stale copy is caught within one test run. What it does not buy is the declaration — a red suite
tells the executor something broke, at the point where the diff is already written, while a declared
`files:` entry tells the author what the change reaches before it is made. A task whose `files:`
omits the fixture also loses the delegation gate and the `parallel` disjunction proof over it, both
of which read `files:` and neither of which reads the test suite.

**Generated distributions are the same rule's second instance.** A task that edits the shipped
payload under `quenching/` also regenerates everything the generators copy out of it: the
trees under `.agents/` and the deployed `.claude/` bridge are rewritten by
the commands [specs-portal.md](../architecture/specs-portal.md) §Regeneration lists. Declare those
trees in `files:` exactly as the golden above, because the repository gate's `deployed surface
lockstep` check refuses the branch until they are regenerated: a task that omits them cannot pass
its own `verify:`, and the execution that regenerates them anyway commits paths its declaration
never owned. The copies are not byte-identical to the source by design — a deployed
copy carries its harness's command spelling — so the declaration is over the trees, not over "the
same file, copied".

Measured on `2139` (task 3.1, 2026-11-01): `files:` named only
the portal stylesheet `app.css` (retired by member M12 of epic 732, spec 747), while the gate also required all four regeneration
commands, which rewrote 29 generated files — 13 `app.css` copies, 13 `app.js` copies carrying each
provider's command form, and 3 manifests — committed with the task and in no task's `files:` and in
no `## Impact` line.

## The closing gate may be the PR's CI

Where the repository names the PR check that runs its gate on the head merged into the base, that
check's `pass` is the spec's closing gate and no local gate runs; otherwise the local gate stands. The rule, with its conditions, is owned
by `quenching/skills/quenching-specs/references/specs-conclude/step-7-gate.md` §The CI as the closing
gate. Measured 2026-12-22 with up to eight specs closing on one machine: a 219–364 s suite took
2354–2395 s waiting for slots, while the same affected gate ran in CI on the merged tree in 6–11
minutes, in parallel between PRs.

Where it holds, the whole affected suite is that check's, not the task's: a task runs its own tests, and a
`verify:` that is the whole suite and cannot finish under the runtime's command ceiling is narrowed to the
tests of the task's `files:`, recorded as a `decision:` line. Measured 2026-12-24 on OpenCode: a background
`sleep 660` was killed at 600 s both without `timeout` and with `timeout: 2400000`.

## A red suite stays red, and names what to run again

A red gate prints one command that reruns only the tests that failed (`scripts/toolchain/rerun.py`), and
never runs it. Run by hand, it names each test that now passes as **intermittent** and leaves the first
output where the gate wrote it. The gate stays red either way: an intermittent test is looked at, and the
person or the release rule accepts it. Origin: a test that failed once and passed alone was a real defect
(spec 3056), which an automatic rerun would have hidden.

## A blocked task is a visible marker, not a hidden counter

On failure the code is fixed and the check is run again. Two bounds:

- **Re-read from scratch after two consecutive failures** — the task text, its declared files, and
  the *current* diff. Two failures in a row nearly always means the third attempt is repairing a
  mental model that was already wrong at the first, and each further patch compounds it.
- **Stop when attempts stop converging**, and write the reason into the file:

  ```bash
  cq specs task --spec <slug> --block <id> --reason "<why, one line>"
  ```

  which produces `- [!] <id> <title> — blocked: <reason>` in `## Tasks`. Not a sixth try, not a
  different approach, not a weaker check.

A blocked task is **distinguishable from an untried one**: `cq specs next` skips `[!]` and offers
the following task, so one bad task never stalls a spec. A human resumes it by fixing the cause and
returning it to `- [ ]` (`cq specs task --uncheck <id>`) — never merely to retry the same approach.

**`--block` requires `--reason`**; the tool refuses without one.

### Why the marker replaced the counter

<!-- rationale -->

A blocked marker replaced a hidden attempt counter: the reason now sits in the line a human reads ([ADR 0002](../../decisions/0002-task-execution-history.md) §Why the marker replaced the counter).

## Review splits by cost into two levels, owned by two commands

| | Per-task self-review | Branch review |
| --- | --- | --- |
| Scope | one task's diff | the whole branch, `<base>...HEAD` |
| Owner | `/quenching-specs execute`, inside the task | `/quenching-specs conclude`, step 2 |
| When | before every commit | once, before the merge |
| Looks for | reuse · useless defense · obvious comment · dead code | coherence, layering, whether the parts add up |

The four-item check is cheap enough to run every time; a full-diff read is not, and running it per
task would triple the cost of a three-line change. Only the whole diff can show what no single
task could — two tasks that solved the same problem differently, an abstraction that wanted
extracting once the third caller appeared, a declared `## Impact` path nothing ever wrote, a
standard the diff contradicts.

The second level is a **separate command**, not an offer at the end of the first: it reads a
different scale of diff, it precedes an irreversible merge, and bolting it onto the build meant a
run that died after task nine had to redo tasks one through eight to reach it. That it ran is
recorded as `reviewed`, per [plan-git-record.md](plan-git-record.md).

## One commit per task

```
plan/<slug>: <task-id> <task title>
```

Each task is a reviewable unit: the task's declared change, its verification, its self-review, and
its own commit. The commit remains intact when the run reaches a section boundary, so `git log` and
`git revert` can address the task that was actually built.

Sections still group tasks by dependency and are the unit used by the `verification: per-section`
policy, delegation, and Handoff scoping. That grouping is coordination metadata, not a history
rewrite.

An optional squash belongs to the merge step and combines the finished branch into its base. It is
not run when a section closes, and it does not rewrite the task records on the work branch.

When a separate incremental commit command is used, its subject follows the same task anchor. An
explicit subject wins; when omitted, it may be derived only from exactly one current spec and one
actionable task under the governing target convention. Missing or ambiguous context refuses rather
than guessing from staged content, branch recency or task order. A resolvable omission runs without a confirmation question,
while the existing-index, hook and no-rewrite rules still apply.

### The subject is the task anchor

The anchor written back onto the task line is the commit's **subject** —
[plan-git-record.md](plan-git-record.md) §The task→commit link — recorded by
`cq specs task --check <id> --subject <subject>` **before** the commit exists:

```bash
cq specs task --spec <slug> --check <id> --subject "<subject>"
git add <the task's files> <the spec file> && git commit -m "<subject>"
```

The subject is known before the commit exists, so the tick and the task's code travel in one commit.
`task --commit` remains additive for legacy records that already carry a sha; it is never a
replacement for `task --subject`. A `commit-msg` hook that replaces the subject is reported as a
finding, while hooks that add a prefix or trailer remain resolvable by substring.

When the separate incremental commit command is called without a subject, it uses the same default
grammar only after resolving exactly one current spec and one actionable task. An explicit subject
wins. Missing or ambiguous context refuses, and the command never invents a generic subject from
the diff or recent history.

### Legacy sha anchors remain readable

A repository or backend that already recorded `commit: <sha>` keeps that historical anchor. It is
resolved by sha and never backfilled to a subject; the recorded fact describes the history that
existed when it was written. New execution records use subjects, which survive the branch's later
history operations without requiring a post-commit provider write.

### Why the subject replaced sha for current execution

The subject-before-commit rule replaced sha anchoring for the current execution path for a reason
that remains useful to preserve. Under a sha anchor, the tick had to follow the commit it recorded,
so every task cost a second bookkeeping commit and "one commit per task" was an aspiration the
mechanism contradicted. Knowing the commit's subject before it exists lets the tick travel inside
the task's own commit instead:

```bash
cq specs task --spec <slug> --check <id> --subject "<subject>"
git add <the task's files> <the spec file> && git commit -m "<subject>"
```

The `task --commit` option remains additive for legacy records, never a replacement for
`task --subject`; both are accepted together or alone. This repository's `plans/` and `archive/`
remain on the code branch, while migration of an already-populated `/.specs/` to a dedicated branch
is deferred and never automatic ([spec-backend.md](../architecture/spec-backend.md) §The git store is
the source of truth). The sha anchor is therefore still valid for a backend that does
not co-branch, but it is not the new default for execution records.

If the commit fails, **undo the tick** so no box claims a commit that does not exist. A task with no
`files:` declared produces no diff of its own and records no subject or sha: tick it with a bare
`cq specs task --check <id> --spec <slug>`, without `git add` or `git commit`.

The trigger is the task's own `files:`, never the configured backend, because `files:` is already a
deliberate declaration and not a convenience (`quenching/references/specs-develop/artifacts.md`
§Execution metadata). A checkbox-only task has no commit to anchor, whether its backend stores the
spec in the working tree or outside git.

<!-- rationale -->

An archived spec's unresolvable `subject:` is not backfilled ([ADR 0002](../../decisions/0002-task-execution-history.md) §Unresolvable subject on an archived spec).

## The Handoff refresh cadence is four events

`## Handoff` carries the state of play a fresh executor would need and **cannot derive**: a parallel
session in the checkout, an unversioned hook, a design flaw found mid-build. Everything a resumed
run *can* derive — which tasks are done, which commit carried each one — already lives in `git log`
and in the `subjects` `cq specs status` returns, so the Handoff is not the resumption trail and
must not be rewritten as though it were.

It is refreshed on exactly four events:

| Event | Why it changes what nothing derives |
| --- | --- |
| the run **pauses** | the reason for stopping exists nowhere else |
| a **blocked task** is written | the attempts and why they stopped converging are not in the diff |
| a **discovery recorded** | a discovery is by definition a finding nothing else holds yet |
| the run's **last commit** | that commit is where the next run picks up |

<!-- rationale -->

The cadence it replaced was *after each committed task* ([ADR 0002](../../decisions/0002-task-execution-history.md) §Why the Handoff cadence is four events).

### A cadence trigger can never be a judgment

The rule *that* one replaced was "rewrite it when it goes stale", and it failed for a structural
reason: an unattended run never judges that something has gone stale. "Rewrite it when the
underivable state changed" is the same failure wearing a different name — it asks the run to
*evaluate* rather than to *observe*.

The four triggers above are all moments the body has **just finished doing something**, never
moments it appraises something. That is the property to preserve under any future edit: a trigger
must name an act, not an assessment.

Refreshing per `## N.` section, riding on the `verification` policy, was the strongest alternative —
mechanical, judgment-free, and five rewrites instead of thirteen. It loses because it still rewrites
when nothing changed.

## Delegation is permitted; the orchestrator never is

An executor sub-agent is permitted for a task that **declares `files:`** and **touches no
`/docs/`**, pinned to the session model by default. It is spawned by file or by section of tasks,
never per task: the cost rule is owned by `context-discipline.md` §What a delegated executor costs.

### The small-tier rung

A task may run on `haiku`, as a model downgrade inside that one sub-agent and not a spawn of its
own, for ONE attempt when **all** of ADR 0014's
conditions hold:

1. **Protected oracle** — an executable `verify:`, and the tests it runs sit outside the task's
   `files:`;
2. **Reversible** — a disposable worktree, no destructive git, nothing under `/docs/` or
   `knowledge/`;
3. **Projected context ≤ 80k** — `cq specs estimate --spec <id> --task <tid> --json` reports
   `oracleProtected` and `smallTierEligible`; 80k is the Haiku ceiling of ADR 0014, independent of the worker budget;
4. **Short ladder** — one attempt on the small tier; a failed `verify:` returns the task to the
   session model, which corrects on the diff; a second failure goes to the human;
5. **Review by reading** — execute's own self-review, on the session model, reads the diff before
   the tick.

The rung lives per task, inside execute: the whole-spec route (the orchestrator's spec-runner) does
not change, and judgment — develop, triage, conclude, spec-orchestrator, spec-verifier,
spec-reviewer, spec-runner, every `/docs/standards/` write — never descends.

The orchestrator keeps, without exception: spec selection, the isolation, every
confirmation, every `cq specs task --check` flip, every block marker, every `/docs/standards/`
write, the commit, and the decision to pause.

### This is not `context: fork`, and that rule is untouched

The standing rule forbids `context: fork` **on these commands**, because a forked context cannot
present the mid-flow confirmations every sweep depends on — the conversation carrying the human's
OK would be out of reach.

Dispatching a sub-agent for a bounded, file-scoped unit of work does the opposite: the
orchestrator **stays in the live conversation**, exactly as `/quenching-knowledge glossary-backfill` and
`/quenching-knowledge import` already dispatch. One moves the decision-maker out of reach; the other
sends a worker out and keeps the decision-maker in place. They are different mechanisms about
different things, and no future sweep may "fix" one into the other.

## Parallelism must be earned

Two tasks run concurrently only when all three hold:

1. a `[P]` marker was set on both **when the tasks were written** — never inferred while building;
2. their declared `files:` sets are **provably disjoint**;
3. neither writes into `/docs/`.

Serial is the default and needs no marker. Without proven disjunction, parallel execution trades
wall-clock for merge conflicts and loses on both.

The disjunction is **checked mechanically, not judged in prose**: `cq specs parallel --spec <n>`
reports each group and exits **0** when every marked group is eligible, **1** when any overlaps or
lacks `files:`. Two paths conflict when they are the same file or when one is a directory
containing the other. A group is bounded to one `## N.` section, so a run never straddles two
independently shippable units.

## After approval, the executor decides, records and stops only on a real block

Once `approved` is stamped, the executor decides everything the evidence answers — the spec, the code,
the standards declared under `## Impact`, the glossary — and everything the recorded intent covers by
criterion. It does not ask. Each decision is **one line** in `## Design`, under `### Decisions during the build`
(an old `## Discoveries` line holds the decisions of an older spec):

```bash
cq specs discover "<id>" "decision: <what> — <evidence or criterion>"
```

A `decision:` line is not a Handoff event: decisions accumulate for the final report and for the
`## Outcome` the conclude writes.

The run stops only on a **real block**, a closed list:

1. a task's attempts stop converging;
2. a task contradicts a standard and the evidence does not choose between revising the standard or the spec;
3. the plan needs a new grant, an altered frontmatter key or a lowered bar;
4. the action is irreversible, or is a merge, push or deploy that was not declared;
5. a proof the spec requires cannot run (missing environment variable, credential or service) — never skipped
   in silence, never marked as passed;
6. `approved` is absent under `autonomous`, because approval belongs to develop.

A pre-existing red has its own route, [Pre-existing errors](#pre-existing-errors): it is fixed by a declared `[fix-preexistente]` task or captured as a spec, never waved off.

Outside this list the executor decides and goes on. A real block returns `needs-human:` carrying the
question; it never improvises the answer. Autonomy is recognised only when declared — the literal
`autonomous`, or the human's own words asking to run to the end without asking — never inferred, and its
reach is what the declaration names: "up to the PR" does not authorise a merge.

### What reaches the human at the end is a sequence of questions

Whatever a finished or stopped run leaves for the human — a scope-changing
`decision:` to ratify, a blocked task, a residual `## Open Decisions` entry, a missing `## Outcome`, a PR
waiting for its merge, an owed post-merge step, a swept spec waiting for a go — reaches them on the
**residual sheet**, never as a prose list: one `D<n>` per item, option A recommended with its reasoning,
one line of impact per option and the exact next command of each. The sheet is asked through the client's
question tool where it exists, the context in prose first, and in prose alone where it does not (spec
2421, 2026-12-12); information that asks nothing stays in the report. The rule is owned by
`quenching/references/specs-develop/questions.md` §The residual sheet and the literal block by
`report-mold.md` §The residual sheet. A sub-agent returns the items already in that shape
(`NOTE: needs-human: D1 …`); under `autonomous` the final report carries the sheet ready and asks
nothing (spec 2345, 2026-12-07).

**A finding is counted, not listed** (spec 3124). It is not a residual: a run neither asks about it
nor stops for it, and `conclude`, `autopilot` and `align` end with one line that counts the findings
waiting and gives `/quenching-specs findings`, the one flow that asks
([findings.md](findings.md) §Who is asked, and when).

### The tasks of a repair

A spec that carries the `repair` record has one task for each finding, with the finding's id in its
title and `per-task` verification. Its RED proof is data, in `repair.json`, and its last task is
followed by the reviewer, not by the conclude: [repair.md](repair.md).

### Pre-existing errors

A red the run finds on the way — a failing gate, a broken test, surface drift — is never dismissed as "not
this spec's". The executor **diagnoses** the cause and **proves** it already existed on the base: it
reproduces the failure in the base worktree (`.quenching/red`, the mechanism of
`references/specs-execute/execution.md` §The validation loop). A failure that does not reproduce there is
this spec's own, and the validation loop applies unchanged. Pre-existence is proved, never claimed.

**The fix stays in the spec when four criteria hold together**:

1. the cause is diagnosed and reproduced on the base;
2. the fix touches few files and changes no contract (command, config key, standard);
3. an existing verification proves it — red before, green after;
4. no human decision is needed.

The fix enters as a new task tagged `[fix-preexistente]`, appended to `## Tasks` with its own `files:` (the
generated mirrors included) and `verify:`, then validated, so the verifier reads it as declared scope.
No number fixes "few files": the qualitative criterion (no contract changes) is what binds.

**Any criterion failing → capture, never fix.** While the context is warm, `cq specs new` records a spec
for the error, with `## Problem` plus the diagnosis (cause, reproduction, files). The current spec gets one
finding given to it (`finding-new --stage build`, then `finding-set --spec <id>`). This is the one exception to `plan-lifecycle.md`'s rule
that only the conclude harvest creates specs, and it covers only diagnosed pre-existing errors.

**The bar does not drop.** An uncorrected pre-existing red stays a FAIL of the gate: the PR declares the
base red and the spec capturing it, and the merge waits for that spec. Skipping, deselecting, `xfail`,
suppressing a test, editing a `verify:` or `--no-verify` is never a fix; inside a `[fix-preexistente]`
task the verifier fails it. Under `autonomous`, an uncontained pre-existing red is a real block of the
list above (a proof the spec requires cannot run): the run captures the spec, names it in the
`needs-human:` note and stops.

## What may leave a real target

A **real target** is a repository other than the one the run writes. A run takes out of it only counts
and quenching's own codes (finding codes, verbs, config keys, exit codes) and versions.

No name, path, text or fixture copied from the target goes into a spec, a commit message, a PR text, a
finding, a changelog fragment, the report, code or a test; fixtures are invented. This binds the
conductor as much as the worker, and a brief that sends anyone to a target carries it. Target content
already committed is not repaired by a later commit: stop before any push and report.
