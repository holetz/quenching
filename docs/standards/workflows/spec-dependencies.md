---
type: standard
title: Spec dependencies contract
description: A spec may declare the specs it depends on with a first-level `dependsOn` key written only by `cq specs depends`; `cq specs schedule` derives start, finish, slip and the critical path from that graph and the existing `start`/`target`, and validate raises four dependency findings
resource: quenching/assets/bin/quenching/specs/parse/deps.py, quenching/assets/bin/quenching/specs/commands/deps.py, quenching/assets/bin/quenching/specs/steps.py, quenching/assets/bin/quenching/specs/commands/validate.py, quenching/assets/specs/schema.json
tags: [workflows, specs, dependencies, schedule]
timestamp: 2026-12-23
audience: both
authority: current
source: spec 2039 (dependencies between any specs and a derived schedule)
maintainer: quenching
---

# Spec dependencies contract

Any spec may declare the specs it waits for. The edge lives in the spec's own document; the
schedule is derived on every read and never stored.

## The key

`dependsOn: [2036, 2037]` is a first-level frontmatter key beside `epic`, a flow list of ids of
this store. It is not one of the tracker-projected fields: no tracker has a native counterpart, so
it is carried in the document only. A scalar `dependsOn: 2036` reads as one id and a leading `#`
is tolerated. Cross-repository ids (`owner/repo#id`) are not read; the foreign-store read belongs to
epic members.

## The verbs

- `cq specs depends <id> [--add 12,34] [--remove 12] [--json]` is the only writer of the key. It is
  idempotent and prints the key when given no flag. `--add` refuses, exit 2 and nothing written, an
  unknown id (`sp-dep-missing`), a self-reference (`sp-dep-self`) and an edge that would close a
  cycle (`sp-dep-cycle`). `--remove` is a repair and is never validated against the store: it
  removes an id that is absent or is the spec's own id, which is the fix those two codes prescribe;
  an id not in `dependsOn` is answered in `notListed`, and
  when none is in it the call refuses `sp-not-linked`, exit 2, writing nothing. The cycle refusal is scoped: only a
  cycle that passes through the edited spec blocks the edit, so self-edges and cycles among other
  specs never block an edit of an unrelated spec.
- `cq specs schedule [--spec <id> | --all] [--json]` prints the derived schedule: per spec the
  planned `start` and `target`, the declared `end`, `earliestStart`, `earliestFinish`, `slipDays` (only when positive)
  and `critical`, plus `criticalPath` as an id list and `cycle` when one exists. Exit 1 on a cycle,
  0 otherwise. It writes nothing; the portal's Gantt view consumes the JSON. `--all` schedules every
  spec in the store, archived and edge-less included: it is the read for a consumer that needs both
  directions of the graph, since the specs waiting for a node are the nodes that name it, and the
  default selection leaves out an archived one. `--all` with `--spec` refuses
  (`sp-conflicting-selection`, exit 2). With `--all` the payload also carries `composites`, the
  reverse of composition: member id → the composites whose `## Tasks` name it, each entry with the
  composite's id, the label it gave the member and its wave. It is the only way to answer which
  composite a member belongs to, because the link lives in the composite's document; the index is
  derived from the same bulk read, and an id the store does not hold is skipped.

## The derivation

Nodes are the open specs that declare an edge plus their transitive dependencies, archived ones
included as fixed inputs; `--all` takes every spec in the store instead, edge-less ones included.
The graph itself has one direction: `dependsOn`. Who waits for a spec is answered by inverting it
over the nodes the reader holds, which is why a view that shows both sides asks for `--all`. In
topological order, `earliestStart` is the latest `earliestFinish` among the dependencies, never
earlier than the spec's own `start`; `earliestFinish` is `earliestStart` plus the days between
`start` and `target`, or the spec's `target` when only that is set. A spec that declares `end`
(`cq specs end <id> YYYY-MM-DD`, a real calendar date, an invalid one reads as absent) finishes on
`end` instead, never earlier than its own `earliestStart`; the Gantt draws that finish. An unknown stays `null` and
propagates as unknown, never as zero. A spec archived `done` is one with `outcome: done`, or with no
`outcome` beside a `merge` record (the provider's archive of a merged PR) — the one predicate `is_done`
every reader shares; `abandoned` never is. A dependency archived `done` finishes at its `end` or `target` when it
has one (`end` first, then `target`), even when one of its own dependencies is open and undated; else it constrains nothing.
`slipDays` is `earliestFinish` minus `target` when positive. A dependency archived without
being `done` (dropped) stays in `nodes` but is left out of the critical path. The critical path
follows, from the latest known `earliestFinish`, the dependency that fixed each `earliestStart`.
Durations are calendar days.

## Human steps in the schedule

A human step ([management-model.md](management-model.md) §Human steps) is a node of the same graph,
with the id `step:<id>`, `kind: step` and the `step` itself, so no reader takes it for a spec. A spec
that waits for one carries `afterSteps`; `dependsOn` stays a list of spec ids. An open step finishes
on its `due` and a done one on the day it was closed. One with no date leaves the start of what it
holds unknown, and a dropped one constrains nothing. The critical path names a step when its date is
what fixes the next start. In a store without steps the answer is unchanged.

## The scope of a milestone

A milestone's scope follows the dependencies on its own: every spec in it brings its `dependsOn`
and, inside a composite, the members its item waits `after:`, transitively. A spec that enters only
this way is marked `via: dependency` with the spec that asks for it, carries the milestone's due, is
missing work until it is concluded, and counts in the forecast, even without citing the milestone
([management-model.md](management-model.md) §Milestones). A dependency nobody declared is missing
from that answer, so declare it at design time.

## The findings

`cq specs validate` checks the whole graph:

| Code | Severity | Means |
| --- | --- | --- |
| `sp-dep-missing` | error | the id names no spec |
| `sp-dep-self` | error | a spec depends on itself |
| `sp-dep-cycle` | error | the graph closes a cycle; the message names the path; a narrowed `--spec` sweep reports one cycle through each swept spec, even when it shares an edge with another cycle |
| `sp-dep-dropped` | warn | depends on a spec archived without being `done` (an `abandoned`, or no outcome and no `merge`) |

## What it does not replace

`after:` between the items of one composite stays the composite-local edge
([spec-composition.md](spec-composition.md)), and `dependsOn` never replaces it. `cq specs next
--front` and `next --epic` keep their ordering: folding `dependsOn` into the rank is a follow-up.
