---
type: standard
title: Context discipline — open less, run for less time, and emit fewer turns
description: The two halves of a run's integral `tokens × turns remaining` and the three ways to cut it — open less (the declared files rather than the folder, the cited sections rather than the file, N sections in ONE call, the block rather than the section where a section has blocks, and the rules/rationale marker convention), run for less time (the section boundary as a legitimate stopping point, with measured role budgets checked only at existing boundaries), and emit fewer turns per unit of work (the batching contract, and the ban on a turn that exists only to announce the next tool call); plus where rationale lives (under docs/, never in the installed surface) and the segmentation into more files, measured and refused
resource: quenching/skills/**, quenching/references/**, quenching/assets/bin/quenching/components/**, quenching/assets/bin/quenching/specs/**, quenching/agents/**, scripts/measure_context_distribution.py
tags: [automation, context, reading, cost, commands, references]
timestamp: 2026-12-26
audience: both
authority: background
source: read-by-section-not-by-file, narrow-the-execute-preamble, extensible-surface-and-budget-retirement, 2026-08-06, 2026-08-04, scope-the-handoff-rewrite; specs 1629 (2026-10-13), 1631, 1633 (2026-10-14), 1754 (2026-10-16), 1632, 1875 (2026-10-17); cross-harness cache measurement (2026-11-02); spec 2163 (2026-11-03), 2175 (2026-11-04), 461 (2026-11-25), 2421 (2026-12-12), 2588 (2026-12-17); lineage in ADR 0004
maintainer: quenching
---

# Context discipline — open less, run for less time, and emit fewer turns

Every turn re-sends the whole conversation. A block of context loaded once is therefore paid once
for **each turn that follows it**, and a run's true cost is `tokens × turns remaining`, not
`tokens`. The measurement history behind the integral, 344-turn run included, retired with
context-budget.md; this file owns what to *do* about it.

There are exactly two factors, and three ways to reach them: **open less**, **run for less time**,
and **emit fewer turns per unit of work**. The first attacks the tokens; the other two attack the
count from opposite ends — one ends the run sooner, the other buys the same work with fewer turns
inside it. Nothing else is available, and a proposal that does none of the three is not an
optimisation.

Born `authority: background`, and still there. The counts below are this repository's own, and the
declared graduation condition is a **second adopting repo** reproducing the shape.

**Re-evaluated 2026-08-16** against session `c56cff41-e5b1-43f0-85dc-eca1b17e03d0` (§Emit fewer
turns per unit of work), the first measurement here taken from a *live run* rather than from a
static count of files on disk. It confirms the central claim numerically — the integral really is
dominated by the turn count — and the grade stays `background` anyway, because the grade was never
about whether the mechanism is real. It is about whether **these numbers** hold outside this
repository, and a second measurement in the same repository is not a second repository.

## Open less: read the narrowest thing that answers the question

<!-- rules -->

Four rules. The first three are in descending order of what they were measured to be worth; the
fourth extends the same philosophy one level deeper and is a **qualitative estimate** until a real
run measures its cut.

1. **Read the files a spec *declares*, never the folder they sit in.** `## Impact` names the
   `/docs/standards/` paths a spec expects to touch; those, plus whatever the current task's own text
   names, are the binding contracts. A `/docs/standards/<subject>/` folder is a location, not a
   claim about relevance.
2. **A reference citation in a command body IS a `§`-address — never a bare path.** Surface-wide
   rule, proved on one command: measured on `/quenching-specs execute`, six of its top-preamble
   citations named only a file, and five of its `§`-addresses named a section with no file to
   resolve it in. A citation is resolvable, by a reader and by `cq components` alike, only when four
   halves hold together — the first three about how the address is written, the fourth about how
   the reader takes it:
   1. every `§`-address carries the file it belongs to, in the same link or glued to it;
   2. an address is never split across a line break;
   3. a step of the body's own workflow is `step 5g`, never `5g` after the section sign - `§` keeps one meaning, a file's
      section, never a step number.
   4. **a value handed to the reader is first an ADDRESS, and only then a list.** A heading may
      carry a comma of its own — `## What crosses, what stays` — so a reader that splits every
      value unconditionally leaves those headings unciteable by the very title the prose writes.
      Each value resolves whole first, by the same ladder a single name uses (exact, then unique
      prefix); only one that resolves to nothing **and** carries a comma is read as a list.
      Whole-first is what makes the reading deterministic, and starting the ladder at *prefix*
      rather than at exact-match alone is what preserves every prefix citation already written.

   A reference used only inside one conditional branch is read in that branch, never hoisted into
   the preamble every turn pays for regardless of which branch runs.

   A citation with **no consumer** — no step of the body needs the rule, because the body already
   states it or already executes it through an explicit tool call — **leaves**. The section stays on
   disk, whole: what leaves is the pointer, never the knowledge. The condition that makes the
   removal safe: the rule the citation carries is already written in the body, or executed by an
   invocation the body writes literally — where that does not hold, the section descends, never
   leaves. The rule itself is `authority: background`, the same grade as this file: a triage this
   repository ran once, agreed but unproven elsewhere, that graduates when a second adopting repo
   reproduces the shape.

   `cq components read <path> --sections "§A" --sections "§B"` answers it for any markdown, and
   `cq specs section <slug> "A,B"` for a spec's fourteen canonical headings. **Only the first
   implements the ladder** — the fourteen canonical headings carry no comma and `cq specs` refuses
   any name outside them, so the defect is unreachable there and the asymmetry is deliberate.
   Seven command bodies are converted to this shape today — `/quenching-specs execute`,
   `/quenching-specs develop`, and the five `specs/*` commands (`align`, `conclude`,
   `create`, `status`, `triage`). Seventeen remain: `docs/` (ten bodies), `skill/` (six bodies),
   and the root `align` command (one body).
3. **N sections in ONE call.** Turns are the *other* factor. Five sections fetched over five turns
   trades tokens for turns and can lose to reading the whole file, because a turn spent early is
   repaid by every turn after it. Both readers take a list for this reason; it is half the result,
   not a convenience.
4. **Where a section is built out of blocks, the block is the unit — and the cut is opt-in.**
   `## Handoff` is the one canonical section with internal blocks, one per `### N.` of `## Tasks`,
   so a reader taking it whole loads the record of every section already closed. `cq specs section
   <slug> --moment build --scope current` asks for the evergreen global block plus the block of the
   section the next actionable task sits in, and returns the other `build` sections whole — which
   is what keeps rule 3 intact: the narrower read costs no extra turn. Two halves make it safe to
   generalize:
   1. **The cut is asked for, never applied silently.** Without `--scope`, the raw body comes back
      whole, exactly as before — the same opt-in precedent `--rules-only` set. A read that got
      quieter by itself would be indistinguishable from a section that had emptied.
   2. **The payload says it was cut** (`"scope": "current"`), so a caller never infers it by
      comparing sizes.

   The floor is the block, not the byte: a section with no blocks is already its own narrowest
   unit, and inventing sub-block addressing for it would buy nothing — see §Two things measured and
   refused, which is the same refusal at file granularity.

A section is the right unit because the files are already the right size. Counted on this bundle:
**315 `##` sections across 488,149 chars, averaging 1,549 chars (~387 tokens)**. Reading
`execution.md` §The verification policy costs ~400 tokens; reading `execution.md` costs 4,600. The
factor of eleven is not the file being large — it is asking for a file when you wanted a section.

<!-- rationale -->

Measured on `/quenching-specs execute` while narrowing it: the preamble it loads before the first
task writes a line fell from **263,839 to 174,051 chars (~66.0k → ~43.5k tokens, −35%)**, split as
the spec read by section rather than whole (35,099 → 18,994, −46%) and the standards read as the
five declared rather than the four subject folders (126,720 → 53,037, 19 files → 5, −59%). The
folder rule is the larger of the two and was the one nothing had attacked.

**The fourth half of rule 2 came from a defect, not from a design.** `cq components read --sections`
split every value on the comma before resolving anything, and its own `--help` documented an escape
by repeating the flag that the code did not implement — so a body citing `§What crosses, what
stays` got `sk-read-no-section`, which reads to an agent as *the section does not exist*, whose
fallback is opening the file whole. Measured across `references/`, `/docs/` and
`assets/docs/`: **146 headings carry a comma**. 145 resolved only by the accident that the fragment
before the comma happened to be unique, and one — `/docs/standards/git/branching.md`
"Publication, in two halves" (measured while that heading still read "A publicação, em duas
metades"; translating it changed the words, not the comma or the finding) — resolved by no form at
all.

Whole-first was chosen over three alternatives, and the deciding evidence was a simulation rather
than an argument: every ordered pair of headings in every file, joined by `,` and by `, ` —
**14,944 values, of which zero resolve whole**. So the precedence cannot shadow a legitimate list on
this corpus, and the short form loses nothing. A new `--section` flag was rejected as permanent CLI
surface for a case precedence already settles, and dropping the comma split outright as a break of
a documented form whose `--help` promises it — though the same sweep found **zero** callers passing
a comma to the short form today, which is what makes that form a retirement candidate rather than a
constraint.

**Rule 4 is declared, not measured — and says so.** The nearest figure this file owns is §Run for
less time's: on a real 29-task, 7-section run the flat `## Handoff` resent **~79,556 chars
(~19,900 tokens)**, peaking at ~5,680 per task, almost all of it sections that had already closed.
`scope-the-handoff-rewrite` closed that leak on what a *rewrite sends*; this rule closes the same
leak on what a *reader takes* — the two halves of one section, and the read half had been left to
agent discipline (`spec-driven.md` §The executor contract sliced it by hand for a delegated
sub-agent, and not at all for the orchestrator that read it first). What the read side saves
depends on how deep into a plan a run starts and how large the closed blocks are by then, so no
number is claimed until a run measures one. The graduation condition is the file's own: a second
adopting repo, plus one measured run.

The alternative of a dedicated `cq specs handoff` verb was rejected for the reason rule 3 exists —
it returns step 4 to two calls, trading tokens for a turn, which is the trade this whole section is
about.

### A flow's ceiling is held by where a section loads

<!-- rules -->

`cq components bench` measures each specs-flow stage as the router, the flow index, the stage's
step file and every `§` section that step cites, and a flow's ceiling is its dearest stage. A
section used only by a rare branch (a regression test's RED proof, the sub-agent evidence rules)
costs every stage that cites it, so **the ceiling is held by loading a conditional section at the
step that fires it**, never by cutting a rule or by raising the limit.

- **Relocate the load, not the text.** Move the conditional section to its own heading and cite it
  from the sub-step that needs it; leave a one-line pointer where it used to be so older
  citations still resolve. A citation placed in a step body is charged to every sub-step of that
  step, so it goes in the sub-step file that runs it.
- **Raising a `DEFAULT_BUDGET` limit is a ruler change**, decided by a human with the measurement
  beside it, never the first recourse and never taken to fit one rule. Specs 2356 and 2363 cut
  rules to fit and spec 2381 had to restore one; spec 2386 moved loads and brought the execute
  peak from 15012 to 14476 and the develop peak from 14891 to 13587 tokens, reproduced by
  `cq components bench --json` (`superficie.flows.<flow>.tokens`).
- **The `direcionamento` ceiling is the measured total plus 2%, rounded**, for characters and for
  prohibitions, over `quenching/skills/`, `quenching/references/` and `quenching/agents/`. Both
  numbers live in one place, `DEFAULT_BUDGET["direcionamento"]` in
  `quenching/assets/bin/quenching/components/bench.py`, and the repository gate reads them.
  `python3 quenching/assets/bin/cq components bench --layers direcionamento` prints the totals.
  Last set: 1,267,757 characters and 1,043 prohibitions, from 1,242,899 and 1,023 measured with
  `develop` at af373c14ad.
  - **Within the ceiling, a PR leaves it alone**, text added or not.
  - **A total above it turns the gate red**, with the excess and the number to set in the message.
    Either the PR cuts text, or it sets the ceiling to the total of its tree merged with `develop`
    plus 2% and gives the reason in the PR text. The raise is judged in that PR: the executor makes
    it without stopping to ask, unlike a `superficie` limit above.
  - **When `develop` moves before the merge**, measure again, and edit the numbers only if the new
    total passes the ceiling.

## The rules/rationale marker convention

<!-- rules -->

A normative section may separate its binding half from its story with two markers:

```markdown
<!-- rules -->
The rule, imperative.
<!-- rationale -->
The measurement, what was reverted, the v1 that failed.
```

- **A marker, never a heuristic.** A model deciding per read which sentences bind is
  non-deterministic and its failure is *silent* — a dropped binding sentence appears nowhere. The
  marker is written once, by whoever wrote the rule.
- **The marker belongs to `docs/`.** A standard keeps its rationale below the marker. The installed
  surface (`quenching/skills/`, `quenching/references/`, `quenching/agents/`) carries the rule and at
  most one clause of reason; its measurements, dates and incidents move to the standard or ADR that
  owns the subject, and git keeps the rest. A `<!-- rationale -->` block still in a reference leaves
  when its front is swept.
- **No marker → the whole section, and the caller is told.** `--rules-only` degrades to today's
  behaviour, never to emptiness, and reports the absence. A convention applied in five files must
  not turn the others into silence.
- **A marker's reach ends at the next heading.** Asked for a section, a caller receives its
  sub-sections too, so one `<!-- rationale -->` inside a `###` would otherwise truncate every rule
  after it. Mark **per sub-section**, not once per block.
- **Relocation only pays when the destination is not already loaded.** Rationale moved into a
  section the citing body *already addresses* has changed position without changing cost — the
  chars are still paid every turn. Read the body's citation set first, and relocate into a section
  outside it. The failure is **silent**: both the body and the destination file read as correct
  afterwards, and only a whole-branch review recomputes the number.
- **A section's cost is the section plus its `###` children.** The same reach that governs the
  marker governs the count: a caller asking for `§X` receives everything under it, so a budget
  computed from the level-2 prose alone under-reads by whatever the sub-sections hold.

<!-- rationale -->

Measured after applying it to the five references `/quenching-specs execute` loads: of 76,376 chars
across their level-2 sections, 65,564 are rule and **5,306 are rationale — 7%**, against the
25–35% the spec had declared as a guess. Reading those five `--rules-only` instead of whole saves
15%. That is why the convention was **not** extended to the other eighteen references: reading by
section had already taken the order of magnitude, and this is the residue. The 7% is honestly the
fraction of the markup as applied — conservative, only clearly narrative prose was relocated — not
of an exhaustive classification.

The last rule was not foreseen. Applied to `execution-delegation.md` §Delegating an executor, a single
`<!-- rationale -->` inside one `###` swallowed three entirely normative `###` blocks, silently.

**The two rules above it were not foreseen either, and both were caught by a branch review rather
than by the task that introduced them.** Measured 2026-08-02 while relocating rationale out of
`/quenching-specs execute`: the destination chosen was `execution-delegation.md` §Declared versus emergent
`knowledge/` — one of the *seven* sections that command's preamble cites on every run. The section went
1,547 → 2,366 chars, so **819 chars per turn were relocated into the bill they were being moved
off**. Nothing detected it: the body was correct, the destination file was correct, and the task's
own diff self-review saw one file's change with no view of the citation set. Moving the same two
blocks to §Tooling asides, relocated — cited by nothing — returned the section to 1,547 exactly.

The sub-section rule has the same provenance and the same shape of cost. That relocation's spec
budgeted `execution.md`'s seven cited sections at 11,610 chars and `git.md`'s five at 4,233; they
actually cost 16,212 and 8,491, because the estimate counted level-2 prose and the reader returns
the `###` children too. The gap turned a cut declared at −36% into a measured −30.1% — not a
regression, an under-read baseline, and the correction is to count what the reader returns.

## Run for less time: the section boundary

<!-- rules -->

The integral is quadratic in the turn count, so **shortening the window beats shortening the
reads**. A `## N.` section's last task committing, with another section still ahead, is a clean
boundary, and a build offers to stop there.

- **The boundary triggers the check; the measured budget informs the action.** Check the
  applicable role budget from §Measured context budgets at an existing stage end, task-section
  end or worker return. Never stop in the middle of a task because a count crossed a threshold.
- **The event triggers; the measured threshold decides only the tone — offer or recommendation.**
  A human-led `/quenching-specs develop`, `/quenching-specs execute` or `/quenching-specs conclude`
  reads `cq components session context --json` once at its stage end, never at a section boundary,
  which is never a question. Within the main-session budget, or unmeasured, the next stage stays an
  offer; over it, the command recommends the next stage in a new session, with the exact command,
  inside the payload of a question it already asks or in the `→` line. Nothing is stopped and
  nothing is recorded. **The worker budget is a size estimate, not a stop limit:** a worker over it
  finishes the spec, and the `spec-runner` never returns `budget:`. The
  orchestrator's totals line still reports `BUDGET:` from `cq components session cost --json`'s
  `overBudget`, as telemetry that blocks no acceptance. Exit 2 never stops a run. `session cost`
  reads whichever harness answers: Claude Code, OpenCode through the session named by
  `OPENCODE_SESSION_ID` (which a subagent has of its own, so `context --self` needs no marker
  there), and GitHub Copilot through the running client's store (`COPILOT_HOME`, overridable with
  `QUENCHING_COPILOT_HOME` or `--copilot-home`) when that store holds a session for this checkout.
  The `BUDGET:` line is therefore not Claude-only; the source that answered is reported in
  `resolvedBy`, and a harness whose store answers nothing is named in the refusal, never read as
  zero. Where no peak was compared with a budget, `overBudget` is `null` with `overBudgetReason`,
  never an empty list; where only some were, `overBudgetUnmeasured` counts the budgeted agents left
  out, and `overBudget: []` beside it is not within. On Claude Code a transcript without full
  `usage.iterations` is compared by each message's own `usage`, an upper bound: it proves within,
  never over (`peakSource`). **The
  conductor budget of the `spec-orchestrator` is enforced by code between waves:** it measures itself
  with `components_read(verb="session_context", self_marker="orchestrator-<id>", transcript=<session id>)`
  (or `cq components session context --self orchestrator-<id> --json`) before admitting each wave
  and, over budget (exit 1), lets the workers in flight finish (a stop is never mid-wave) and
  returns `STATE: continue` with `NOTE: budget: <peak>/<budget> before wave <N>` for each spec not
  yet launched; the autopilot relaunches it in a fresh context, counted in `launches` and only
  while a spec more is `done` or `merged`, else `needs-human`. The budget of the top-level
  conductor (the autopilot in the main session) is still not enforced by code.
- **The marker finds the caller by shell or by MCP, and only as an argument of the call.**
  `session context` and `session cost` pick the transcript whose newest call carries the marker: the
  `--self` of a `Bash` command, or the `self_marker` field of the `quenching` MCP call with that same
  verb, compared by equality (`find_self`, `session/commands/context.py`). A marker quoted in prose,
  in another tool or under another verb never counts. A refusal (`se-self-not-found`,
  `se-self-ambiguous`) carries `cli`, the shell line that repeats the call and records the marker;
  a marker with an apostrophe gets no `cli`, only the advice to use one without it.
- **The tree-token ceiling is opt-in.** `/quenching-specs autopilot --max-tree-tokens <n>`
  has no default value; without it nothing is read. With it, before each launch the conductor
  reads `cq components session cost <session id> --json` (the conductor's own id, read from the shell; [session-evidence.md](session-evidence.md) §Which session is read when nobody names one) and compares, per model and
  never summed across tiers, `input + cacheRead + cacheWrite + output` of that model's `byModel`
  row with `<n>`; a model at the ceiling, or whose total plus the largest measured total of one
  agent of that model reaches it, admits no launch, and the round record is written `open` with
  `continue`. In-flight and unmeasured tokens are declared, never estimated.
- **It writes no new state.** The resumption trail — `## Handoff`, `git log`, and the recorded
  commit subjects — is already maintained for other reasons. Preparation in the new context still
  has a measured cost; §Measured context budgets records that cost separately. An offer needing a record of its own would be moving cost, not cutting it.
- **The same event also bounds what a rewrite touches, not only whether a run stops.**
  `## Handoff`'s per-section blocks close on it: a `### N.` block is never targeted again once its
  section's last task commits, so a task built later is never resent the record of a section
  already done.

<!-- rationale -->

Seven runs of ~45 turns cost roughly **a seventh** of one run of 300 for the same work. That is
declared arithmetic over the integral, not a measured run, and it assumes negligible resumption
cost. That assumption is not evidence: the measured worker preparation below is non-zero. Measured against the workspace that would use it: 34 specs in `plans/`, a median of 4
sections each (0:4, 2:1, 3:6, 4:11, 5:5, 6:4, 7:3) — so the event fires a median of three times per
spec, and the smallest threshold that would change anything (≥2 sections remaining) would remove
the offer entirely from the 2- and 3-section specs, which are the runs most able to end cleanly
early.

Measured on a real 29-task, 7-section run predating the per-section `## Handoff` redesign
(`configurable-spec-backend`): the flat `## Handoff` resent **~79,556 characters (~19,900 tokens)**
across the run, averaging ~2,743 chars per task and peaking at **~5,680 chars per task** in the
closing sections — almost entirely the record of sections that had already closed. The section
boundary was already the point where a run may stop; `scope-the-handoff-rewrite` is the same
boundary applied to what a rewrite sends, closing a section's block the moment that boundary is
crossed rather than resending it to every task built after.

## Declared reading is a warning, not measured build usage

<!-- rules -->

`cq specs estimate <id> --json` derives section-level declared reading from UTF-8 file sizes,
rounded upward at four bytes per token. Each section counts its unique declared task files and
Impact standards once, plus the shipped execute body and spec build sections; another section
counts the shared files again. A declared file under a generated mirror directory (one holding
`.generated-from.json` or `.generated-files.json`, except the files its module lists as `authored`)
is write-only: a generator writes it and no task reads it, so it is listed with `writeOnly` but adds
no bytes and is never unresolved. A path the repository declares in `specs.estimate.writeOnly`
(exact or `fnmatch`) gets the same treatment as `writeOnly: "declared by repo"`, which wins over the
mirror reason; an Impact standard is counted even when declared. Missing/new files and undeclared task inputs remain unresolved.
The small-tier projection, `cq specs estimate <id> --task`, applies the same discount to the task's
`files:` and names each file it left out and why (the generated mirror, or the `writeOnly` glob that
matched); the `pattern:` file always counts.
The largest section is compared with the worker size estimate above. Total reading volume is
not a context peak, and even complete declared-input coverage never proves the build fits:
host/harness overhead, conditional references, outputs, generated code and iterations are excluded.

The estimate runs only when called. Develop does not run it before approval and no flow asks,
blocks or recommends decomposition because of it: the declared reading of a section is not the
build's context, and the question it raised cost more than it saved.

Conclude preserves observed usage separately in `buildCost`, before archive. A measured record
requires exact build-only transcript/agent attribution and known models, with request counts,
input/cache/output totals and maximum reported request exposure per model. That exposure is not
silently a context peak. Native Codex usage that was not measured, ambiguous scope and partial or
refused metering are unavailable with source and reason, never estimated numbers or zero fillers.
Valid measured evidence survives resume; replacing unavailable evidence writes all fields together.

<!-- rationale -->

Spec 1633 adopted two evidence classes because a static reading heuristic is reproducible from
files while observed usage disappears with its scoped transcript. Keeping them distinct prevents
an inexpensive estimate from becoming a false build-fit or calibration claim. Regression coverage
proves the declaration and workflow contract; calibration across actual builds remains future
measurement, so this standard retains its existing background authority.

## Measured context budgets

<!-- rules -->

Use these selected policy budgets in input-context tokens, measured by code from the transcript:

| Role | Budget | Applies to |
| --- | --- | --- |
| Main session | 200000 | Human-led spec stages and the top-level conversation; an offer at the stage end |
| Worker | 200000 | The spec-runner building one spec in its isolated context; a size estimate, never a stop |
| Conductor | 150000 | Orchestrator and autopilot coordination contexts; a stop, checked between waves |

Role comes from topology/agent metadata, independently of command attribution. A conductor
uses its conductor budget even when its transcript is a subagent. A new role or missing
metadata is reported as unknown, never classified from prompt prose. The main-session budget
also covers a top-level autopilot conversation; its separately spawned conductor uses the
conductor budget. These numbers are engineering policy chosen from the distributions below,
not limits automatically inferred by the host or a model remembering its own usage.

A request's reported input is `input_tokens + cache_read_input_tokens +
cache_creation_input_tokens`, deduplicated by `message.id` with final usage. For context peak,
use the maximum executor `type: message` iteration when `usage.iterations` is available:
top-level input fields can sum multiple executor iterations. Declare missing iteration coverage;
do not silently call aggregated request exposure a single context window. On GitHub Copilot the
client reports the prompt total in `inputTokens`, with `cacheReadTokens` and `cacheWriteTokens` a
subset of it, so a request's reported input is that total and the peak is the maximum request
input — always request exposure, never a per-iteration window, and the fresh input a cache claim
counts is the difference. Copilot's credit is reported in AIU (`aiCredits`, the client's
nano-AIU count) and never converted to USD: no list price names a plan's credit. Keep model tiers
separate for cost claims. Unknown command attribution stays unknown; an unclosed conducted
stage remains an upper bound under [session-evidence.md](session-evidence.md).

The rollout target is **at most 4.33%** of main-session token exposure coming from sessions
whose input-context peak exceeds 200000 (fraction `0.0433`). This is a **project hypothesis**,
using the observed worker distribution as a reference, not a causal savings prediction or an
already measured enforcement result. Validate after S3–S6 of epic 1627, using the same role/model
accounting and reporting boundary stops, overshoot, parse coverage and workload differences.
Do not count a changed sample or model mix as demonstrated causal savings.

Keep context changes at the existing boundaries described in §Run for less time. Preserve
`## Handoff` and task commits. Do not treat fresh-context preparation as free, split one task
because of its window, or extrapolate the worker restart sample to a measured main/conductor
restart cost. Only the conductor budget is enforced, by the between-wave stop of §Run for less
time; the worker's number is the size estimate the section boundary measures and reports, and the
main-session budget remains an offer until a verb enforces it.

<!-- rationale -->

**Measured 2026-10-13**, JSONL arm, by
[`scripts/measure_context_distribution.py`](../../../scripts/measure_context_distribution.py),
with sanitized evidence in
[`scripts/evidence/context-budget-1629.json`](../../../scripts/evidence/context-budget-1629.json).
The private inventory checksum in that artifact fixes the sample without publishing prompts
or tool payloads. The scan found 1387 files, 1385 with usable requests: 58 main sessions and
1327 subagents. Two files had no requests; 88 records were invalid JSON and 11 conducted-stage
attributions were unclosed. Measurement exit 1 means evidence with findings, not a clean read.

The captured 1383-usable-transcript baseline (57 main, 1326 subagents) had no inventory hash;
the new usable sample is larger by two, and those additions cannot be identified exactly from
the captured totals. Preserve the captured evidence; do not relabel it as the new sample.

| Role | Sessions | Median peak | p90 peak | Maximum peak | Sessions above selected budget |
| --- | --- | --- | --- | --- | --- |
| Main | 58 | 106752.5 | 292503 | 510539 | 14 |
| Worker | 364 | 63721.5 | 97126 | 244482 | 32 |
| Conductor (read 2026-12-23, below) | 58 | 73386 | 136399 | 208703 | 4 |
| All subagents | 1327 | 20081 | 84976 | 244482 | Not one shared budget |

Median is the statistical median; p90 is nearest rank. All 3209 main requests have exactly
one executor iteration, so the main peak is a single observed prompt: `2 + 233 + 510304 =
510539`, on Claude Code 2.1.292, `claude-opus-5-5`. The artifact quotes the three usage fields,
message id, source hash and line. No maximum host capacity is inferred from that observation.
The [prompt-caching contract](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
defines total input; the
[advisor usage contract](https://platform.claude.com/docs/en/agents-and-tools/tool-use/advisor-tool)
explains aggregation across executor iterations.

Main exposure is 602003067 tokens; the 14 sessions above 200000 account for 517451010
(85.954879%). A 150000 cut would affect 23/58 sessions. Choose 200000 to address the
concentrated long tail with less fragmentation. Worker 100000 rounds above p90 97126;
conductor 150000 rounded above the p90 of its 2026-10-13 sample (127383, 49 sessions, 3 above).
These choices price different role distributions rather than copying the old unmeasured 150k/200k
prose. On 2026-11-17 the maintainer raised the
worker default to 200000 by decision, not by a new measurement: with the execute body counted again,
ordinary sections passed 100000 while the worker runs on a far larger context; the paragraphs here
record where the original 100000 came from.

**Conductor stop, read 2026-12-23** (local OpenCode database and Claude Code transcripts,
2026-11-24 to 2026-12-23, every repository on the machine; no committed artifact): 55 OpenCode and 3
Claude Code orchestrators, 4 above 150000, **one budget stop**, one spec hit (never started). The
relaunched orchestrator spent 109736 input tokens before its first launch (window 37485) and closed
that spec and another one blocked on red CI; no lost decision was observed. The stop was late: the
session passed 150000 at request 81 (152850), went on launching, reported 188894 and ended at
208703. The other three crossed in their closing requests, with nothing left to launch. A reading
limited to this repository's 25 sessions peaks at 150080 and misses that stop. Five autopilot
sessions ran rounds with no orchestrator, so no between-wave stop applied: peaks 153034, 285786
(still running), 343764, 367263 and 368599; the last two, 65 runners each, compacted 3 and 4 times.
The stops are rare, so 150000 stays and no higher value was compared.

Four identified opus-only worker resumes (specs 1368, 1419, 1386 and 1457), paired with an
earlier task-check invocation for the same spec, each took three requests through the first
`cq specs next`. Preparation context peaked at median 32429, maximum 33159; fresh input was
median 27499, maximum 28229; preparation exposure was median 74169, maximum 75984. Worker
100000 is more than three times that observed preparation peak. A task-check invocation is
not inferred to have succeeded merely because its text exists; these are bounded preparation
observations, not warm-versus-cold treatment comparisons. No clean main/conductor restart pair
was identified. The two main `configurable-spec-backend` executions are contaminated by dirty
mid-task work, scope changes and a model change.

Worker exposure from its one session above 200000 is 18019295/416636200 = 4.324947%; rounding
up yields the 4.33% reference target. Main and worker scopes, model mixes and attribution
coverage differ. The target asks whether explicit context boundaries can move the main long
tail toward the observed worker profile; this spike does not prove that outcome. Command
attribution is absent for 1842/3209 main requests, 7015/7182 worker requests and 2316/2336
conductor requests, so pointer-labeled stage distributions are partial evidence only.

## Emit fewer turns per unit of work

<!-- rules -->

The axis above shortens the run; this one makes the same work cost fewer turns inside it. Two
rules, both about turns rather than tokens:

- **Batch by dependency, never for tidiness.** Consecutive tool calls go in ONE call unless the
  next command's *input* depends on the previous one's output. A body with several such points
  states them as a **batching contract** — a named block naming which calls are one call — so the
  rule is checkable against the body instead of re-judged every run.
- **No turn exists only to announce what the next tool call will do.** "Now I'll load X", "next
  I'll write Y": a turn whose entire content is the call that follows it says nothing that call's
  own output will not say, and costs a re-send of the whole conversation to say it. Narration that
  carries content — a plan, a report, a stop condition — is not this.

Where a turn must carry a recommendation, the recommendation lives **inside the question itself**
— option A of each `D<n>` of the decision sheet, first and marked recommended, its reasoning in A's
own text — never in a turn that only announces it. The context a question tool cannot hold is content
and precedes the call in the same turn; the sheet's delivery is owned by
`specs-develop/questions.md` §The four shared mechanics.

**Neither rule reaches how questions are grouped.** Two questions whose answers can change each
other are asked separately whatever this axis costs. That limit is owned by the command surface's
own contract and is not negotiable against a turn count.

**The third rule is the same one applied to a workflow's own crossings.** Where a body traverses
several stages over one artifact, and no stage's *input* depends on the previous stage's write, the
stages are one pass and one edit — the same dependency test, raised from the tool call to the
traversal. `/quenching-specs develop` is where this was first applied: it crossed three stages with
an edit, a `validate` and a re-derivation between each, for a spec nobody had finished, and the
re-derivations answered a question the pass already held. **It changes when a question is asked,
never whether it is** — which is what keeps it on this side of the limit above, and what its report
proves by carrying the question count.

<!-- rationale -->

Measured on session `c56cff41-e5b1-43f0-85dc-eca1b17e03d0` — two `/quenching-specs develop` passes
over one spec — by summing `cache_read_input_tokens + cache_creation_input_tokens + input_tokens`
over the assistant turns of the session's `.jsonl`: **9.73M tokens of context read across 100
turns**. Of that, **4.44M is a single 44.4k base re-read 100 times** — ~46% of the session spent
re-sending what was already known. The command body is ~7k of that base, so **shrinking the body
buys ~7% of the session**, while halving the turn count halves the base term and cuts the
accumulated growth by ~4×.

That arithmetic is what ranks the three axes against each other, and it is why this one is separate
rather than a footnote to "open less": that command had *already* been converted to read by section,
and the session still spent nearly half its budget on re-reads — because the turn count had never
been the thing under attack.

## Two things measured and refused

<!-- rules -->

Neither of these is an available move here, and both come back looking obvious:

- **Do not segment the bundle into more files.** Taking the 50 files of `/docs/standards/**` and
  `references/**` to their 315 sections would cost **265 new frontmatters × 1,424 chars ≈
  371k chars (~93k tokens)**, ~76% growth over the current 488k, in pure header — and it does not
  address the cause, since N sections remain N reads, which is N turns.
- **Do not lose the rationale of a rule.** The *why* is what stops the next session from "fixing" a
  deliberate decision. What leaves the installed surface is recorded under `docs/` first, per §The
  rules/rationale marker convention.

<!-- rationale -->

Both were priced while writing the spec that produced this file, not argued about. The refusal to
segment also explains why the reader exists at all: given files of the right size, the missing
piece was never a smaller file — it was the tool that resolves an address the prose was already
writing.

## The prompt cache is a per-harness measurement

<!-- rules -->

`cq components session cache` reads Claude Code transcripts and the OpenCode database into one
shape: requests, hit rate, median first request, median peak, and cold requests by the gap before
them, per harness, model, role and agent. A request is cold at 5,000 tokens of context or more with
over half of them missed; a miss is a cache write on Claude and plain input on DeepSeek. It reports
tokens only unless `--usd` asks, because neither store holds the gateway's price, and never sums
tokens across models.

- **Every subagent of a session is read.** `cache` and `cost` take each `agent-*.jsonl` under the
  session's `subagents/`, at any depth: a workflow keeps its own in `subagents/workflows/<id>/`.
- **A request counts once among the files read.** A resumed or forked session copies earlier records
  with their `message.id`; the request goes to the session that made it (the record without
  `forkedFrom`, else the oldest). `cost` reads one session, so it applies the rule among that
  session's agents and still counts a request copied from another session. A request with no id is
  never merged with one of another file.
- **`--usd` is a list-price estimate, summed request by request**, each at its own prompt size (the
  long-prompt rate) and with its 5-minute and 1-hour cache writes apart; a write whose lifetime the
  record does not say takes the 5-minute rate. OpenCode keeps only session totals, so `cost` prices
  the total there, and `pricing.basis` says which was used. A model the table lacks is `unpriced`
  (`null` in JSON).
- **No lifetime is a constant.** A delegation or wait rule cites the measured `boundaries` for the
  harness and model it runs on, never a remembered number. Plan, API key and gateway change the
  lifetime; so does a move to usage credits on Claude.
- **A paused subagent is resumed inside the measured boundary, never relaunched by habit.** Keep the
  `agentId` its launch returned: an answer given while that context is still warm goes back to the
  SAME agent (`SendMessage({to: <agentId>})` on Claude Code), with the decision recorded where the
  executor will read it. A resume is not a launch — it pays no cold context and re-reads neither
  the spec nor the protocol. Past the measured `boundaries`, on a host with no resume channel, or
  after a `budget:` stop, the cold relaunch is the honest option: the context that ran out cannot
  be resumed into, and waiting past the boundary buys a cache miss, not warmth.
- **The method is shared; its parameters are not.** Skills stay the unit of knowledge and agents the
  unit of isolation on every harness. What varies per harness is whether a wait is safe, and how
  much a new context pays for its listing.
- **Price the skill listing where the harness does not cap it.** Claude Code keeps the listing near
  1% of the context window and drops descriptions past it. OpenCode documents no such cap, and
  `skillListing` reports what each agent received. An always-on description there is paid by every
  session and every subagent, so a skill's description is judged by that bill, not by Claude's.

<!-- rationale -->

Measured 2026-11-02 across every project on one machine, Claude Code 2.1.316 and OpenCode 2.2.x,
DeepSeek V4.1 Flash through the Databricks gateway:

| Gap before the request | Claude main | Claude subagent | DeepSeek main | DeepSeek subagent |
| --- | --- | --- | --- | --- |
| 2–5 min | 0.6% | 0.3% | 5.2% | 3.0% |
| 5–10 min | 2.2% | 88–90% | 26.3% | 24.3% |
| 10–30 min | 2.9% | 100% | 76.3% | 78.5% |
| 30–60 min | 7.0% | 100% | 97.2% | 100% |
| Over 60 min | 94.2% | 100% | 95.5% | 95.0% |

Claude columns are Opus 5.5 and Sonnet 5.5 on a subscription, whose documented lifetimes are one hour
for the main conversation and five minutes for subagents. DeepSeek shows no such split: main and
subagents expire alike, and gradually. The gateway's result is not DeepSeek's direct API, which
documents retention of hours to days.

OpenCode gave a median of 102 skill descriptions, about 11,300 tokens at four characters each, to
every role measured, the read-only `spec-verifier` and the `spec-runner` included. Its median first
request is about 24,000 tokens, so the listing is near half of what a new context pays. The sample
is mixed in project and workload, so comparing peaks across harnesses is not a cost claim.

Spec 2149 keeps this repository's aggregate as the artifact `baseline-2026-11-02.json`, the reference
for the comparison spec 2157 repeats per harness.

Spec 2157 repeated it on 2026-11-02, per harness, with the same command and the baseline of 2149 as
the "before". The sample is small and the comparison is indicative, never a cost claim:

| Harness | Before (baseline of 2149, this repository) | After (`--all --since 2026-11-02T23:37-03:00`, the merge of 2156) | Reading |
| --- | --- | --- | --- |
| Claude Code | `spec-runner` on Sonnet: 492 sessions, 8,172 requests, 93.8% hit, median first request 19,025 tokens | `spec-runner` on Sonnet: 1 session, 18 requests, 91.8% hit, median first request 20,651 | one session is not a median; no regression is visible and no gain can be claimed |
| OpenCode (DeepSeek) | 9 `spec-runner` sessions, 98.8% hit, median first request 15,016 | no session after the merge | nothing to compare; the listing below is the only post-epic number |

Static skill listing of this repository's `.agents/skills/` (name plus description, four characters per
token), at the commit before the router specs and at the tip after 2156: 65 to 69 skills, of which 39
to 10 are offered to the model (the rest are typed shortcuts with `disable-model-invocation`), or about
2,140 to 390 tokens. It counts only this repository's skills; the 102 entries (about 11,300 tokens) the
OpenCode sessions measured also carry skills from other sources, and whether OpenCode drops
`disable-model-invocation` skills from its listing is unproved until an OpenCode session runs on the new
surface and `skillListing` reports it. Raw artifacts: `after-2026-11-02.json` and
`listing-2026-11-02.json` in the store of spec 2157.

Spec 2159 measured the autonomous trajectory only, on 2026-11-25, over the sessions epic 483 ran through
the orchestrator (`cq components session cache --since 2026-11-25T00:00:00 --json`, this repository,
Claude Code and OpenCode stores; the window is the whole day, so it also holds a few sessions that are not
the epic's). An autonomous run asks no question and runs no refine by construction, so the counts that
vary are the stops (a `blocked` return) and the cache read after a wait:

| Role (OpenCode, subagent) | Sessions | Requests | Hit rate | Median first request | Tokens read after a gap over 5 min | Tokens missed after a 5–60 min gap |
| --- | --- | --- | --- | --- | --- | --- |
| `spec-runner` on Sonnet | 24 | 849 | 97.2% | 33,328 | 1,143,561 | 9,147 (0.8%) |
| `spec-runner` on Opus | 7 | 558 | 98.7% | 33,718 | 834,171 | 32,764 (3.9%) |
| `spec-orchestrator` on Opus | 3 | 168 | 98.6% | 45,700 | 1,622,315 | 23,984 (1.5%) |
| `spec-verifier` on Sonnet | 35 | 181 | 92.8% | 33,431 | 0 | 0 |

Indicative only, like the comparison above: the sample is one day on one machine and the percentages are
the ratio of the two reported fields, never a price. A cache drop after a human wait is not in this
sample, because no human waited inside these runs.

Three gaps stay open, stated rather than estimated:

- **No baseline to compare with.** The artifact `baseline-2026-11-02.json` of spec 2149 is in neither the
  repository nor the `quenching` branch, so the autonomous numbers above have no "before".
- **The simple trajectory is unmeasured**: it needs a live session where a human reads the announcement
  and the session composes everything, with the questions asked (none by design) and the stops counted.
- **The complex trajectory is unmeasured**: it needs a human answering batched questions and choosing
  refinements, with the cache drop after each wait read by `session cache`. Both need live sessions and
  paid spend, and neither can be produced inside an orchestrated spawn.

DeepSeek through the gateway stays in tokens, with no price.

## Quando delegar

<!-- rules -->

Um subagente novo paga o prefixo inteiro em escrita de cache (1,25 vez a entrada), e uma espera de
5 minutos ou mais vence o cache dele. A decisão de delegar compara dois números medidos, nunca
lembrados:

- **A régua.** Delega-se quando o trabalho despejaria no contexto principal mais tokens do que custa o
  prefixo do subagente: o `prefixMedian` da linha dele em `cq components session cache`. Abaixo
  disso o trabalho fica no contexto que já está quente.
- **Uma delegação por spec e por papel**, nunca por tarefa (§What a delegated executor costs): o
  prefixo é pago uma vez por spawn, e um subagente de poucas requisições (o `spec-verifier`)
  tem acerto baixo por construção, não por defeito.
- **Comando longo em background, com notificação.** O que espera além do `boundaries` medido do
  harness e do modelo roda como comando em background e retorna por notificação; nunca um laço de
  `sleep`, nunca uma espera bloqueante que deixe o cache vencer.
- **Prefixo fixo primeiro.** O prompt de cada tipo abre pelo texto que todos compartilham e fecha
  pelas variáveis, para que dois spawns do mesmo tipo dividam o prefixo.

<!-- rationale -->

Medido em 2026-11-26 (`cq components session cache --all --json`, linhas `spec-*` dos stores desta
máquina, Claude Code e OpenCode; amostra de uma máquina, relida no alvo antes de citar como número):

| Agente | Reescrita por prefixo alterado | Reescrita por expiração | Leitura |
| --- | --- | --- | --- |
| `spec-verifier` | 0 em todas as linhas | 0 (34 mil numa linha) | o custo é uma escrita nova do prefixo por spawn, sobre 4 a 5 requisições; não há prefixo alterado a fixar |
| `spec-orchestrator` (OpenCode, Opus) | 39 mil | 1,8 milhão contra 3,1 milhões novos | perde por esperas de 5 min ou mais |
| `spec-runner` (OpenCode, Opus) | 2,4 milhões | 2,4 milhões, contra 28,8 milhões novos | única linha com reescrita por prefixo relevante; a causa não é observável, pois os stores guardam tamanhos e não conteúdo |

A hipótese "o prefixo do verificador muda entre turnos" é, portanto, refutada para ele; a reescrita
por prefixo do `spec-runner` fica como descoberta da spec 642.

## What a delegated executor costs

<!-- rules -->

A sub-agent runs on a cold context and does **not** share the session's prompt cache, so it pays
the full first read of every file it touches. Where N tasks declare the same large file, that is N
cold reads against one warm one. Delegate **by file or by section of tasks, never task by task**,
run the diff self-review *inside* the sub-agent so the diff never re-enters the long context, and
where the tasks are small and the shared file is large, keep the work.

<!-- rationale -->

Declared arithmetic, per
[session-evidence.md](session-evidence.md) §The rule a counted claim must obey: on this repo's
`configurable-spec-backend`, 18 of 29 tasks are delegation-eligible and 13 declare the same ~37k
token file, so task-by-task is ~13 × 37k ≈ 480k against roughly 150k for one warm reader. Nothing
about the permission changed; what was missing was the account that says when it pays.
