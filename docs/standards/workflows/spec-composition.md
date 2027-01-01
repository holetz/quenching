---
type: standard
title: Spec composition contract
description: Any spec may list other specs as members of its `## Tasks` — one item grammar for a task and a member, composition derived from the document and never declared, the three levels (story and feature read off the composition, epic declared by the `level` key), the member's state read from its own document and never ticked, the `link add`, `link remove` and `link move` verbs with their `epic add` alias, cross-repository members read-only, the tracker card that keeps one work-item type and links members as predecessors, and the `sp-link-*` findings validate raises
resource: quenching/assets/bin/quenching/specs/parse/epics.py, quenching/assets/bin/quenching/specs/parse/tasks.py, quenching/assets/bin/quenching/specs/parse/derive.py, quenching/assets/bin/quenching/specs/members.py, quenching/assets/bin/quenching/specs/commands/epic.py, quenching/assets/bin/quenching/specs/cards.py, quenching/assets/bin/quenching/specs/backends/azure.py, quenching/assets/bin/quenching/portal/panels/tarefas.py, quenching/assets/bin/quenching/specs/commands/validate.py, quenching/assets/bin/quenching/specs/commands/next.py, quenching/assets/specs/schema.json
tags: [workflows, specs, composition, orchestration]
timestamp: 2026-12-28
audience: both
authority: current
source: spec 2137 (spec composition); retired with epics.md (spec 2137, 2026-11-01); the declared epic of spec 2756; the shared database of spec 3382
maintainer: quenching
---

# Spec composition contract

Any spec may contain other specs. There is no second document type and no declared parent to keep
in sync: an item under `## Tasks` is a task or a member spec, and the
composition of the store is whatever those items say.

This file replaces `epics.md`. The old contract — an epic as a `workItemType: epic` spec, a
member's `epic:` back-reference, one parent per spec — is retired; what survives is the derived
model and the compatibility spellings named below.

## One grammar, two readings

```markdown
## Tasks

### 1. Foundations

- [ ] 1.1 Write the parser — files: parse/refs.py
- [ ] S1 Honest local gate — spec: #2138

### 2. Rollout

- [ ] S2 Migration — spec: #2139 — after: S1
- [ ] 2.1 Wire the job — after: S2
```

- A checkbox whose text carries `— spec: #<id>` (or `— spec: <owner>/<repo>#<id>`) is a **spec
  item**: the first token is its **label** (`S1`), the rest its title, the reference its **member**.
- Every other checkbox is a **task item**, unchanged since v1 — `- [ ] <id>. <text>` plus its
  indented metadata (`files:`, `pattern:`, `verify:`, `subject:`, `commit:`).
- `after: S1,S2` is read on both kinds: on a task it orders work inside this document, on a spec
  item it orders the member. A task's `after:` names a task id or a spec item label of the same
  document — the set `cq specs next` counts as done; a label outside it, or a loop between tasks,
  is never met, so `next` marks the waiting row (`unknown`, `cycle`) and points at `validate`.
- `### N.` headings are **waves** — the groups the document already had. The first heading is
  wave 1; items before any heading are ungrouped.

`info["tasks"]` holds the task items and `info["links"]` the spec items, split once at parse time
(`parse/derive.py`); every caller reads the split instead of re-parsing the line.

**Composition is a property, not a type.** A spec with at least one spec item is a composite. It
may be a member of another composite, and one spec may belong to several composites — the same
member listed by two different programs is not an error, it is two edges. `workItemType: epic` is
still a legal declared type, but nothing derives composition from it.

## The levels: three read off the document, one declared

```text
Story    — a spec with tasks and no spec item. The only mandatory level.
Feature  — a spec with at least one spec item in `## Tasks`.
Release  — a composite titled `Release <YYYY-MM-DD> …`, as the release flow titles it.
Epic     — a spec that declares `level: epic`.
```

| Document | Level |
| --- | --- |
| no spec item, no `level:` | `story` |
| one or more spec items, no `level:`, in any number of waves | `feature` |
| the same, with a title matching `RELEASE_TITLE` (`parse/epics.py`) | `release` |
| `level: epic`, with zero, one or many spec items | `epic` |

`###` headings stay waves and take no part in the level, and neither does `workItemType`: a
`workItemType: epic` spec stays readable and is not an epic for it. No agglomeration is rewritten:
the ones that exist read as features. `presentation_level` (`parse/epics.py`) is the one place that
decides; cards, `list`, `status`, the contract and the portal read it.

- **The key.** `level:` in the frontmatter admits one value, `epic`. Absent, the composition
  answers. Any other value is `sp-bad-level` (error). A feature is never declared: that would copy a
  fact the document already shows.
- **The verbs.** `cq specs level <id>` reads, `cq specs level <id> epic` declares, `--clear`
  withdraws, and `cq specs new --level epic` captures a spec already declared; both are on the MCP
  too. Under the role policy, declaring is a `plan` write.
- **An epic is not a build unit.** It gathers features and loose stories, takes a new member at any
  time and may have members in other repositories. It has no tasks of its own (`sp-epic-has-tasks`,
  warn), no design approval (`sp-epic-level-no-approval`, exit 2) and no ready gate
  (`ready.applies: false`). `next` never hands over its work and `next --front` does not offer it.
  The autopilot closes it once all members are terminal; `done` is refused with a member open or none.
- **A story in two features** is `sp-feature-shared` (warn) in `validate`, counted over the open
  composites it reads. It blocks nothing, and an epic is never a second feature.

The level reaches the tracker as a projection: the label `spec:feature` / `spec:epic` on the card
(`spec:story` writes nothing) and a `Level: Feature` line in the card body. `list` and `status` rows
carry `level`. `workItemTypes` in `plugin-configuration.md` has nothing to configure for it.

The verbs that spell `epic` in their names (`status --epic`, `next --epic`, `epic_progress`,
`link add <composite>`) serve a feature and an epic alike.

## State is derived, never ticked

An item's state is computed from the member document on every read and written nowhere:

| Member | Item |
| --- | --- |
| archived with `outcome: done`, no `pr:` record or its PR `MERGED` (or the PR state unreadable) | `done` |
| archived with `outcome: done`, a `pr:` record and its PR explicitly not `MERGED` | `unmerged` — never satisfies a dependency, stays on the critical path and in `blocked` |
| archived with `outcome: done` and a `pr:` record whose state the lookup could not read | `unverified` — never claims a delivery |
| archived with any other outcome | `dropped` — never satisfies a dependency |
| open, one of its own tasks is `[!]` | `blocked` |
| open, an `after` item is not `done` | `waiting` |
| open, approved or the ready gate met | `ready` (`in-progress` when it is already executing) |
| absent from a store that was read | `missing` |
| in a store that could not be read | `unreadable` — never satisfies a dependency, keeps the composite from archiving as `done` |

The box written in the composite is never read as state, which is why `cq specs task` refuses every
action on a spec item (`sp-link-derived-task`, exit 2): a tick there would be a second, stale copy
of a fact the member owns. A composite archives as `done` only when its own tasks are done and every
member is `done`; `promote` counts both (`sp-open-tasks` names the open count and the total).

## The item is the only link

The composite's `## Tasks` is the single place an edge lives. The member writes nothing.

- `cq specs link add <composite> <spec> [--after S1,S2] [--group "Wave 1"] [--label S9]` lists the
  item with the title read from the member, in one write, and is idempotent — the repair for a
  half-written link. An unknown member is `sp-unknown-id`; a label that is taken or not a plain
  token is `sp-link-bad-label`; an `after:` naming no item is `sp-link-unknown-dependency`; a spec
  linking itself is `sp-link-self`; a member that would close a composition cycle is `sp-link-member-cycle`
  (exit 2, nothing written), with the path in `cycle`. Only the new item is judged: a cycle already in the store blocks neither
  `link remove` nor a link that does not close one, and another repository's store is never followed.
- `cq specs link add <composite> --batch` reads the members from stdin — a JSON list of `{spec,
  group?, after?, label?}`, at most 50 — and places each in list order as the single form would,
  over the document the previous one left, in ONE write. `after` may name a label or a member spec
  already listed or earlier in the list; a member already listed is kept (`changed: false`). Any
  refusal above, or a repeated member (`sp-link-batch-duplicate`) or a bad list
  (`sp-link-batch-bad`), refuses the whole list with nothing written. The MCP form is
  `specs_write(verb="link_add", epic=<composite>, members=[…])`; the payload's `members` carries
  each label.
- `cq specs link remove <composite> <spec>` drops the item, and reports `changed: false` when it was
  not listed. It refuses (`sp-epic-move-dependents`, nothing written) while another item of the
  composite waits `after` the one being removed.
- `cq specs link move <spec>... [--from <parent>] [--to <parent>] [--group G] [--after S1]` moves members
  between composites in ONE write of every parent it touches; `specs_write(verb="link_move")` is the
  MCP form. §Moving a member between homes.
- `cq specs epic add` is the historical spelling of `link add` and stays accepted. `--move` is
  accepted as a no-op: with no single parent there is nothing to move out of, and a spec may belong
  to several composites at once.
- A member's `epic: <id>` key is **deprecated and ignored**. Derivation never reads it; `validate`
  reports it once per document as `sp-epic-key-deprecated` (warn) with the remedy "remove the key"; an archived
  member is never reported, because an archived spec is never rewritten.
  The composite is found from its own items, never from the member.

## Moving a member between homes

A **home** is a composite that organises work: neither a release nor an autopilot composite, which
list specs without being their home and which a move leaves as they are. A removal followed by an
addition is two writes and can leave a spec in no parent or in two, so a move is one verb.

- `--from` is what the person saw. A spec no longer listed there refuses the whole move
  (`sp-link-moved`, naming where it is), checked on every attempt of the write. Without `--from` the
  spec must have no home; without `--to` it leaves its home and stays loose.
- The move is one write sent at once, never kept pending: it is judged on what the remote holds with
  the clone's unsent writes over it, and judged again after a lost push, so of two clones that move
  one spec the second is refused. The unsent writes go in the same push; a refused move leaves them
  pending. Offline the move is refused and nothing is saved.
- An archived spec is never rewritten or moved: an archived destination, `--from` or member refuses the
  whole move (`sp-place-closed`, naming it), on every attempt, so an archive sent by another clone
  counts.
- The level is checked, unlike `link add`, which other flows depend on: a feature takes stories, an
  epic takes features and stories, an epic goes nowhere, and a story under a feature takes no member
  (`sp-link-level`). A spec never goes under its own descendant (`sp-link-member-cycle`).
- A sibling left behind that waits `after` a moved spec refuses the move
  (`sp-epic-move-dependents`). The group and the `after:` inside the old parent do not travel.
- A live claim of another session on a parent or a moved spec refuses it (`sp-link-claimed`, naming
  the holder). As for `link remove`, an agent takes nothing out of a composite a human step holds
  (`sp-step-needs-person`).

## Members in another repository

`spec: holetz/quenching#2036` names spec 2036 of the `holetz/quenching` store. The item key is
`owner/repo#id`, owner and repo lower-cased; `#<id>` keeps meaning this store. A reference naming
this repository's own `<owner>/<repo>` reads the local store, and `link add` writes it as the bare
id, so a member is never listed under two spellings.

- **This repository's own name has one source**: the declared `specs.store.postgres.repository` on the
  Postgres store, and the `<owner>/<repo>` of `origin` on git.
- **From the Postgres store, the same database comes first.** A repository registered there, `open` and
  holding specs is read there, with no mirror, no `origin` and no write. One that is not (never
  registered, prepared and not moved yet, or moved away) is looked for in git, as below, where one whose
  remote has no store branch is `unreadable`: its specs may be anywhere. A git store that says it moved
  (`moved.json`) is `unreadable` too, with a line that says where its specs went.
- **In git, resolution is derived from `origin`, never configured.** The foreign store's URL is this
  repository's `origin` URL with its trailing `<owner>/<repo>[.git]` swapped: `https://`, scp-like
  `git@host:` and local paths alike. A URL without that path shape (Azure DevOps `/_git/`)
  resolves nothing: its foreign members are `unreadable`.
- **Read-only by construction.** The store is read through the git backend's read-only mirror under
  `$XDG_CACHE_HOME/quenching/mirrors/`, one `read_specs` per foreign repository; nothing is written
  into either repository's `.git` or store. The fetch TTL and `QUENCHING_SPECS_NO_FETCH` apply as on
  the local store; with fetching off and no mirror yet, the member is `unreadable`. The mirror reads
  only the remote branch: a member's writes still pending in its own clone are invisible here until
  that clone syncs.
- **Unreadable is a state, not an absence.** A store that cannot be fetched makes its items
  `unreadable`; a store that was read and lacks the id makes the item `missing`.
- **PR state** of a foreign member is read with `gh pr view <n> --repo <owner>/<repo>`, never
  against this repository.
- `cq specs link add <composite> <owner>/<repo>#<id>` lists the item with the title read from the
  foreign store and writes nothing there; an unreadable store refuses it
  (`sp-link-member-unreadable`).

`status --epic`, `next --epic`, `validate`, the archive gate and the project portal's epic views
(the Tarefas and Portfólio panels, which read `cq specs status`) all resolve foreign members the same way.

## Reading a composite

- `cq specs status --spec <id>` — the ordinary status payload carries `level`, and on a composite
  or a declared epic a `composition` block (`progress`, `groups`, `items`, `blocked`, `criticalPath`, `cycle`); the
  task, records and gates half is untouched, because a composite is also a spec that is developed,
  approved and executed. `cq specs status --epic <id>` returns that same block as the whole payload,
  for a caller that only wants the composition. Any spec id is accepted: a spec with no member
  derives an empty composition, never an error (`sp-unknown-id` is the only refusal).
- `cq specs next --epic <id> [--limit N] [--offset N]` — the ready set an orchestrator runs: for a
  feature, in-flight members first, then item order (wave, position), with `leftOut`; for a declared
  epic, the run set of [spec-delegation.md](spec-delegation.md) §What a run executes. A paged answer carries `nextOffset` (null on
  the last page) and `readyTotal` counts every page. It is the only entry an orchestrator needs.

Members are read in one `read_specs` call per store, a single snapshot on each git store.

## The card: one work-item type, members as predecessors

A composite is a card like any other. The tracker keeps the project's default work-item type — the
`workItemTypes` catalogue entry the spec was born under (`User Story`, `Technical Story`, whatever
the project calls it) — and **never** a type invented for the level: composition is a property of
the document, so the card must not encode a hierarchy the model does not have.

- **Level** rides in the body (`Level: Feature`) and in the label (`spec:feature`, `spec:epic`).
- **Members** ride as lines in the body (`S1 spec 2138 — ready: Foundations`), and as **predecessor
  links** from the composite to each all-digit member id
  (`System.LinkTypes.Dependency-Reverse`). Never a parent-child link: a member may belong to several
  composites, and a hierarchy cannot say that.
- **The lane follows the members.** `board_state_of` returns `executing` when any member is
  `in-progress`, `ready` or `unmerged`, so the composite's card moves when its work starts without
  anyone touching the document. `lifecycle_key` includes the member states, so a member transition
  is a real card write; nothing else about the members is written back.
- The decomposition reads the document: `derive_labels`, `card_state` and `render_card_body` all
  compute level and members on read, so the tracker is a projection, never a second source.

## What `validate` raises

Errors: `sp-link-missing-member` (the id names no spec in a store that was read),
`sp-link-item-unlinked` (an item that looks like a spec item and names nothing),
`sp-link-duplicate-label`, `sp-link-duplicate-member`, `sp-link-unknown-dependency`,
`sp-link-cycle` (an `after:` cycle inside one document) and `sp-link-member-cycle` (a document-level
loop across composites, reported once; `link add` refuses to close one, so what is left is an item
written by `create`, by `section --write` or by two machines at once). On a task's own `after:`: `sp-after-unknown` (a label that
names neither a task id nor a spec item of the document, one per task and label, with its line) and
`sp-after-cycle` (a loop between tasks, reported once with its path). Warnings:
`sp-link-member-unreadable` (a cross-repository member's store could not be read — a network failure is not a defect of the composition),
`sp-link-manual-tick` and `sp-link-too-large` (over 100 items, a GitHub parent-card
ceiling), plus `sp-epic-key-deprecated` for the retired back-reference.

The `sp-epic-*` codes were renamed to `sp-link-*`; `sp-epic-key-deprecated` keeps its name because
it names the retired key, not the composition.

## What composition is not

- **It is not `dependsOn`.** `dependsOn` is a frontmatter edge between whole specs, written by
  `cq specs depends` and fed to `cq specs schedule`
  ([spec-dependencies.md](spec-dependencies.md)); composition is membership, written in the
  composite's body. A member may also be a dependency of something else; the two graphs never merge.
- **It is not a work-item hierarchy.** No parent-child link is written, no type changes, and the
  level never reaches the tracker as anything but a label and a body line.
- **It is not a project.** A project is a store element that links composites, milestones and
  loose specs ([management-model.md](management-model.md) §Projects). It is no fourth level: a spec
  never says which project holds it, and no project is needed to compose or to deliver.
- **It is not a license to tick.** A spec item's box stays open; the state lives in the member.
