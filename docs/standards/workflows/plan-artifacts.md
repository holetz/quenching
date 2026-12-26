---
type: standard
title: Spec document contract
description: The one spec document, its thirteen canonical sections, the phase-scoped explicit-none rule, the parsed Impact sub-heading, the duplicated template and the three-copy record vocabulary, and how to read a v1 plan in the spec store archive
resource: quenching/assets/specs/templates/spec.md, quenching/assets/specs/schema.json, quenching/assets/bin/quenching/specs/schema.py, quenching/skills/quenching-specs/**
tags: [workflows, specs, sections, gates, validation]
timestamp: 2026-08-22
audience: both
authority: current
source: abandonar-slug-por-id-nativo, specs-flow-consolidation, narrow-the-execute-preamble, 2026-08-03, enxugar-create-e-eliminar-o-rung-hooks, obrigacoes-de-merge-nao-nascem-como-task; lineage in ADR 0004
maintainer: quenching
---

# Spec document contract

<!-- rules -->

What a spec must **contain**, which parts a machine checks, and what each gate does and does not
guarantee. The per-section *authoring* doctrine (what to write under each heading) lives in
`references/specs-develop/artifacts.md`; the layout and tool surface in the sibling
`spec-driven.md`. This standard is the **contract** those two implement.

**Scope: the file, not the lifecycle.** Where a spec lives, which stages are derived, and which
human judgments frontmatter records are [plan-lifecycle.md](plan-lifecycle.md); how the work is
recorded in git is [plan-git-record.md](plan-git-record.md). This file's earlier v2 *lifecycle*
claims — the three-folder phase model, promote-as-the-human-OK, and the minimal frontmatter list —
are superseded by those two and now stand here only as pointers.

**This also supersedes the v1 plan-artifact contract** that this file previously held — three
artifacts (`proposal.md`, `design.md`, `tasks.md`) plus a `.specs.json` sidecar, gated by
`applyRequires`. Plans written under that contract, where a repository still holds them, sit in the `archive/`
folder of its spec store, read with `cq specs show`; §Reading a v1 plan below is what a reader of
those needs.

## One spec is one document

A spec is one canonical document for its entire lifecycle. Phases enrich it; they never split it.
The git store keeps it as `specs/<id>.md` on the `quenching` branch (a deprecated tracker backend
keeps it in the issue body or work-item description). The ID is the identity outside the document;
the capture date is stamped once into the document's `date:` and never rewritten. A tracker card
beside it is a projection and never holds the plan.

Two consequences are load-bearing:

- **Identity is the spec ID, not the path or document text.** Every cross-reference names the ID;
  the selected store resolves it exactly. A locator points to the document but is not
  its identity, and a title is descriptive data rather than a lookup key.
- **The date remains in the document because the store has no honest copy of it.** `cq specs
  next --front` sorts on the declared `date`, whether the document is read from the store or an
  exported file. A card's or issue's `created_at` records when the item was made, not when the spec
  was captured, so the date is never derived from it.

There is **no `phase:` frontmatter field**, because two declared sources of one fact diverge and a
folder cannot lie. Which folders exist, and the one hop a spec makes between them, are
[plan-lifecycle.md](plan-lifecycle.md) §One active folder.

## Frontmatter carries only what a human reads

`title` and `date` are required; every other key is either **optional by design** or a
**record of a human judgment no derivation can reproduce**, and the admission test plus the full
list live in [plan-lifecycle.md](plan-lifecycle.md) §Frontmatter records human judgments. The one
exclusion is this file's: there is **no attempt counter**, because machine state a human never
reads does not belong in a spec.

**`date` is here because nothing else holds it honestly.** An issue's `created_at` is when the
ISSUE was made, not the capture date of the spec. So the date stays declared in the document,
where every backend reads the same fact. The ID is deliberately absent: identity is already owned by the store, so mirroring it would
reopen the duplicate-truth problem rather than solve one.

**`verification` is OPTIONAL, and absent means the default** (`per-section`), applied on read by
`_policy`. It is never stamped into a document to make it explicit: writing the default would
record a decision nobody made. It stopped being required because it answers how long *this repo's*
suite takes — a judgment a one-sentence capture has nobody to make yet — and requiring it forced
`new` to invent a value at the one moment there is no opinion to record. The post-capture writer is
`cq specs verification <id> [<policy>]`.

**There is no document identity field.** The spec ID is a store fact, so this document
does not derive, normalize or mirror it. The exception that once allowed a `slug` mirror under the
no-duplicate-truth rule disappears with that field; `validate` checks the document contract, while
the backend checks the ID.

## Thirteen canonical sections

| # | Heading | Moment |
| --- | --- | --- |
| 1 | `## Problem` | `decision` |
| 2 | `## Proposal` | `build` |
| 3 | `## Out of Scope` | `build` |
| 4 | `## Impact` | `build` |
| 5 | `## Validation` | `close` |
| 6 | `## Design` | `build` |
| 7 | `## Alternatives Considered` | `decision` |
| 8 | `## Open Decisions` | `decision` |
| 9 | `## Risks` | `decision` |
| 10 | `## Handoff` | `build` |
| 11 | `## Tasks` | `build` |
| 12 | `## Execution` | — (no moment; see below) |
| 13 | `## Discoveries` | — (no moment; see below) |
| 14 | `## Outcome` | `close` |

**Headings are a parsed contract** — canonical English, exactly as written. A heading outside the
set is a stray and `validate` flags it. Which language a spec's body is written in belongs to
[../agents/communication.md](../agents/communication.md), not here.

**Moment replaces an unread `audience` field.** Each canonical section is born `moment: decision |
build | close` in `assets/specs/schema.json` — the point on the spec's timeline it is read at, not
who reads it. `/quenching-specs execute` step 4 (`cq specs section <id> --moment build`) sends an
executor exactly the `build` set; `decision` stays with the human weighing whether to build at all,
and `close` is `/quenching-specs conclude`'s. `## Execution` and `## Discoveries` carry no `moment`: they
are the record of the build, tied to none of the three.

## Where the lines of a build go

| Line | Written by | Place |
| --- | --- | --- |
| `blocked:` / `unblocked:` | `discover` | `## Discoveries`, until the next major version |
| `decision:` | `discover` | `## Design`, under `### Decisions during the build`, dated |
| `claim:` (a taken lease) | `discover` | `## Execution` |
| `files-added:`, a reopened task or spec, a withdrawn effort, an abandoned release window | `cq` | `## Execution` |
| a finding | `finding-new` | the registry ([findings.md](findings.md)), never the spec |

An open block stays in `## Discoveries` because worktrees of one repository run different versions, and an
older `cq` reads blocks only there: written elsewhere, it would let that `cq` build a blocked spec. The
removal is marked in `specs/parse/execution.py` (`BLOCKS_IN_DISCOVERIES_BEFORE`), and a test fails when
the major reaches it. After an unblock the heading keeps the `blocked:` line and its answer.

A spec written before this split is read where it is and never rewritten: `files-added:` and the other
record lines are read from both sections, `decision:` lines from `## Discoveries` and `## Design`, block
lines from `## Discoveries` alone, and any other line there is an old note. A store that is not git has no
registry, so there a free line is still taken into `## Discoveries`.

Two are load-bearing for machinery, not only for thinking:

- **`## Validation`** is the fallback for a task with no `verify:` line.
- **`## Impact`** is the one machine-parsed declaration (below). Removing the heading disables a
  check without a line of code changing.

`## Handoff` is warn-only — never one of the ten sections the `ready` gate requires. It is refreshed
after each committed task so the executor's context stays current.

## The explicit-none rule is PHASE-SCOPED

A heading is required — and required to carry `- none — <reason>` when it has nothing in it — only
once **its own gate** is reached. Two of the four gates move a file; two are computed.

| Gate | Kind | Required sections |
| --- | --- | --- |
| `new` (capture) | entry to `plans/` | `## Problem` |
| the `ready` stage | derived, refuses nothing | the nine definition sections (`## Problem` … `## Risks`) **and `## Tasks`** |
| the `ready` stage (warning only) | derived | `## Handoff` non-empty |
| `promote → archive/` | entry to `archive/` | `## Outcome` |

Three rules decide whether a section counts as filled:

1. **`- none — <reason>` counts as filled.** An omission and a null are different facts. *We drew
   the boundary and nothing fell outside it* and *nobody ever drew the boundary* read identically
   when the heading is missing, and only one is safe to build on.
2. **A present-but-empty heading is malformed and refuses.** It is neither an answer nor a not-yet.
3. **An absent heading before its gate is legal** — a *not-yet*, not an omission.

**Why scoped and not absolute.** Applied absolutely the rule would kill the derived stage: since an
explicit none counts as filled, a freshly captured spec carrying thirteen `- none` sections would
derive as `designed` and pass every gate without anyone having thought anything. Scoping is the
version where both rules survive, and it is why capture stamps `## Problem` alone.

The gate sets live in `assets/specs/schema.json` — `phases[].entryGate` for the two that move a
file, `stages.derived[].when.filled` for the `ready` stage — and are read by **both** `promote` and
`validate`. One source, two consumers. A wrong mapping there fails silently in one of two
directions: too strict blocks every promote, too loose lets an empty spec through every gate.

## `## Tasks` is in the ready set on purpose

Nothing reads as ready to build with nothing to execute. This is the surviving form of the
guarantee v1 spelled `applyRequires: ["tasks"]`: under v3 the ten sections are computed rather than
enforced by a `git mv`, so `## Tasks` is what keeps the derived `ready` stage from being a
statement about prose alone.

## What `## Tasks` does NOT carry

A task is work whose result is **knowable when the task is written** and that lands in one commit
on the spec's branch. Three classes fail that test, and each already has a command that owns it:

| Not a task | Why it cannot be one | Owner |
| --- | --- | --- |
| A merge obligation — a version bump, a changelog entry, a manifest re-stamp, a tag, a release note | What the release *is* depends on what the last task turned out to be, so none of it is knowable at task 1; scheduled as work it also collides, two branches bumping from the same base to the same number | `/quenching-specs conclude`, which settles them against the base actually being merged into |
| The `/docs/` the work **revealed** | It does not exist while the list is being written — it is an output of building, not an input to it | `/quenching-specs conclude`, which writes it with the branch review |
| The cycle's own closing actions — review the branch, archive, distil, merge or open the PR | They are that command's steps, not work the spec delivers | `/quenching-specs conclude` |

**One class stays a task, and stays required.** Every `/docs/standards/**.md` path the spec
**declares** under §`## Impact` carries one parsed sub-heading gets its own checkbox — that is the
pairing `sp-impact-uncovered` checks, and building the spec *is* proving the rule. So the axis is
**declared versus revealed**, never *docs versus code*: read as "no docs tasks", this rule would
break the check the one beside it enforces.

The test that separates them: **would this task exist if this branch were never merged?** Writing
the code that performs a bump exists on its own; performing *this* cycle's bump exists only because
there is a merge. The first is a task even in a spec whose product is the release; the second never
is.

This is the authoring half of a boundary `/quenching-specs conclude` already states from the
consuming side, and `/quenching-specs execute` already refuses at build time. Written only there,
the box had already been drafted, counted toward the ready gate and approved by a human before
anything rejected it.

## What `promote` still refuses

`promote` refuses with **exit 2 and the missing list** rather than warning. A gate that warns is
not a gate. Its one hop stamps `outcome: done | abandoned` — the only content a promote ever
writes — and **refuses while `- [ ]` boxes remain when the outcome is `done`** (overridable with
`--force`); `abandoned` is always allowed, because open tasks are exactly what closing out unbuilt
work looks like.

A task is written `- [ ] <title>` and nothing else. In `## Tasks`, a box under another marker (`*`,
`+`, `1.`, `1)`) or a broken one (`- [] x`, `-[ ] x`, `- [  ] x`, `- [ ]x`, a box with no title) is
read by no counter, so it is `sp-task-malformed`: `specs new`, `section --write`, `next` and
`promote --outcome done` refuse it with exit 2, `--force` included, and `validate` reports it as an
error in `plans/` and as a warning in `archive/`, which is never rewritten. A box holds only spaces,
`x`, `X` or `!`: a link (`* [link](x)`, `- [x](u)`, `- [x][ref]`), `- [1]` and a commented example
are legal, and so is one in a closed fence at any indent. A fence never closed hides
nothing, and neither does one with a line indented less than its opening mark: indent the example at
least as far as the fence.

Every reader that counts the tasks of a spec in `plans/` counts a malformed line as not done and
names it (`malformedTasks` in the payload, absent when there is none): `status --epic` and
`next --epic` never call the epic finished, a member with such a line is `blocked`, `next --front`
gives the spec the state `sp-task-malformed`, and the portal, the card and the PR body show it.
`delegate` and `link add` refuse. A document in `archive/` holds no epic back. A new reader takes
the count from `spec_progress`, never from `info["tasks"]` alone.

The authorization to build is **not** a promote: it is the `approved` record, per
[plan-lifecycle.md](plan-lifecycle.md) §`ready` is derived, and `approved` names whose word it is.

## `## Impact` carries one parsed sub-heading

```markdown
### Standards this spec will write into /docs/standards/

- `/docs/standards/auth/session-tokens.md` — how a session token is minted and revoked
```

`parse_impact_standards()` reads the `/docs/standards/**.md` paths bulleted under **that heading and
only that heading**, and `validate` emits `sp-impact-uncovered` (warn) for any path no `## Tasks`
item names.

Two exclusions are deliberate: the sibling sub-headings are **not** parsed (they name paths the
spec never promised to write), and an unfilled `<placeholder>` declares nothing. A spec with no such
sub-heading declares nothing and is never flagged — **the check is opt-in by writing the heading**.

A bullet may carry a `§`address beside its path —
`/docs/standards/automation/skills.md §The verifier` — naming exactly which sections of that
standard the task must honor. `parse_impact_standards()` already tolerates it: the regex matches
only the `/docs/standards/**.md` path and ignores the rest of the line, addressed or not, so no code
changed to accept it. Without an address, `/quenching-specs execute` step 4 reads the file whole,
exactly as before — the address is an assertion the spec's own author makes, never an economy the
executor infers on its own.

## Stages are derived, never declared

The stage list and its resolution order are [plan-lifecycle.md](plan-lifecycle.md) §`ready` is
derived. What belongs here is *why* the computation is safe to hang gates on: derived state
regresses automatically when a section empties, while declared state is forgotten on edit and lies.
The computation reads **heading presence**, never a three-state body — which is exactly what the
phase-scoped rule above keeps unambiguous.

## A blocked task is visible, not counted

```markdown
- [!] 2.3 Implement the gate check — blocked: waiting on the vendor SDK
```

Written by the orchestrator when attempts stop converging; `next` skips it. `--block` **requires**
`--reason`. There is no attempt limit: v1 kept a counter in `.specs.json` and stopped at five,
which meant a task went quiet with no trace of *why* and resumed only via a `--reset-attempts`
incantation that bought five more attempts at the same wrong approach.

## Refinement is recorded, surfaced, and never gating

`refined: {mode, date}` in frontmatter, written after a real pass with real answers.
`validate` emits `sp-unrefined` (warn) for a spec that reaches the **`ready` stage** and carries no
such record — judged against that set of ten sections, not capture, so a freshly parked idea is not
nagged.

It is a warning by construction: gating on refinement would contradict the front's own rule that a
sweep never blocks on a judgment call. **A spec may always be built unrefined.**

## What was measured before the authoring rules were cut short

<!-- rationale -->

`/quenching-specs develop` and the references it loads carry the rule and, where it helps to decide an
unforeseen case, its reason in one clause. The figures behind them are kept here:

| Rule | What was measured or happened |
| --- | --- |
| `develop` asks for `[P]`, `files:` and `pattern:` on each task | over five `ready` specs (48 tasks), `files:` was declared on 81% and `verify:` on 92%, but `pattern:` on 8% and `[P]` on 4%: nobody was asking |
| refine runs on a signal, not on a recorded level | over the specs dated from 2026-10-01, `refined` was `compose` in 415 and `refine` in 7 |
| independent questions travel on one sheet | real `develop` runs made 2–5 question calls, against whole-file reads worth ~900k token-turns in one run: grouping saves round trips, and reading by section saves the tokens |
| the context is printed before the question tool is called | a bare four-question menu was rejected for lack of context (spec 1754); the owner then asked to answer each item as a question with options (spec 2421) |
| residuals reach the human as a decision sheet | the end of a spec used to list discoveries, blocked tasks and an open PR in prose, without the command that answers each (spec 2345) |
| a `verify:` covers what its own task can break | on a 13-task run the same three selftests ran at the close of section 1 and again at task 5.1, with no script changed in between |
| a `verify:` over prose normalizes markup and whitespace, and is seen failing first | a check passed over an untouched target because the phrase wrapped across a line, and again because `**` sat between two words |
| a filled `## Handoff` does not mean `executing` | a spec with post-merge validation declared there and no task yet was reported as under construction |
| an external backend runs on the vendor's `gh` or `az` | the alternative was one HTTP client per tracker inside this plugin, with its auth, paging and errors |

## The template is duplicated on purpose

`assets/specs/templates/spec.md` is the source, and the identical content is embedded in `cq specs`
as a constant, so the tool stays one self-contained file. **Edit both or neither.**

### There is a THIRD copy, and it shadows rather than falls back

`assets/specs/schema.json` holds the same record vocabulary as `cq specs`'s `DEFAULT_SCHEMA`, and
`load_schema()` prefers the file when it is adjacent. So the constant is **not** the authority when
the assets are present — the JSON silently wins, and a change made only to the constant is invisible
in exactly the layout the plugin ships. `load_template()` resolves the same way, and since the tool
now only ever runs from the plugin, where both assets *are* adjacent, **neither constant is what
executes**. They survive as what `tests/test_specs_assets.py` compares against and what keeps the file readable on its
own — which is precisely why a change made to one and not the other passes unnoticed at runtime.

Any change to the record vocabulary is therefore a **three-file lockstep edit**: `DEFAULT_SCHEMA` in
`cq specs`, `assets/specs/schema.json`, and the guidance in `assets/specs/templates/spec.md`. This
was found by a task that declared only the first under `files:` and produced a tool that reported
the old vocabulary from the new code.

The `audience` → `moment` rename is exactly this shape: `sections[].moment` in `DEFAULT_SCHEMA` and
`schema.json`, plus the per-section `MOMENT:` comment token in the template — three files, one
edit, or the constant reports a vocabulary the JSON and the template have already left behind.

The template holds all thirteen headings with their guidance; `new` stamps only the **capture
form** (everything up to the second `## ` heading), and `section --write` pulls one heading's
guidance when creating it. One source, two slices.

Scaffold content must stay invisible to `has_real_content()`: only headings and HTML comments, with
any example inside a comment or written as a `<placeholder>`. A literal alphanumeric line in the
template makes every fresh capture read as authored.

## Reading a v1 plan in the spec store archive

The spec store's `archive/` folder is **deliberately not migrated** — it is historical and read-only, and churning
it would break every link into it for no gain. So archived work predating v2 still has the old
shape, and a reader needs its contract:

- A v1 plan is a **folder**, `YYYY-MM-DD-<name>/`, not a file.
- It holds `proposal.md` (`## Why`, `## What Changes`, `## Out of Scope`, `## Validation`,
  `## Impact`), `design.md` (`## Context`, `## Decisions`, `## Alternatives Considered`,
  `## Open Decisions`, `## Risks`), and `tasks.md` (checkboxes under `## N.` headings).
- `.specs.json` carries the metadata v2 moved into frontmatter — `name`, `title`, `created`,
  `backlogTask`, `verification`, `refined` — plus per-task `attempts`, which v2 dropped entirely.
- The explicit-none rule applied **absolutely** there: every heading always existed, because v1 had
  no phase gates to scope it to.

The v2 equivalents map cleanly: `## Why`→`## Problem`, `## What Changes`→`## Proposal`,
`## Context`+`## Decisions`→`## Design`, `tasks.md`→`## Tasks`. A one-time conversion applied that
fold to the v1 plans then **active**, leaving the archive alone; the converter has been removed.
