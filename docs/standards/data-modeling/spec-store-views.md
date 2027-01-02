---
type: standard
title: Views of the Postgres spec store
description: The views of the schema quenching_v1 that a query or a dashboard may rely on, their columns, how a column is added or leaves, what they do not answer, and who reads them
resource: quenching/assets/specs/postgres/0005-open-views.sql, quenching/assets/bin/quenching/specs/commands/database.py
tags: [data-modeling, specs, postgres, views]
timestamp: 2027-01-01
audience: both
authority: current
source: spec 3381; spec 3410
maintainer: quenching
---

# Views of the Postgres spec store

<!-- rules -->

A query reads the Postgres store **through the views of `quenching_v1` alone**. The tables of the schema
`quenching` are internal and change with the store ([spec-backend.md](../architecture/spec-backend.md)
§A Postgres store). The git store has no views.

## How a view changes

- A column is **added** to a view of `quenching_v1`.
- A column that **leaves or changes meaning** makes a `quenching_v2`, and both answer for one major version.
- Every view has `repository`, and a key that joins two views includes it.
- `derived_by` is the fingerprint of the code that derived a row. Two values in one answer mean rows of
  two versions of `cq`.

## Which repositories they show

Every view but `repository` holds the rows of the repositories that are **open**. A repository whose specs
moved to another store, or are being moved (`cq specs move-store`), keeps its rows in the tables and has
none in these views, so a query on it after a move to git answers nothing. `repository` has one row for
each registered name, with its `state`: `open`, `receiving` (being filled) or `moved`. A query that must
tell an empty repository from one that left asks it.

A database prepared before this goes on showing every repository until `cq specs database prepare --write`.
The upgrade keeps every column and every grant. A reader gets `repository` with
`cq specs database prepare --write --reader <role>`.

## The views

| View | One row for | Columns, beside `repository` |
| --- | --- | --- |
| `repository` | a registered repository | `state` |
| `spec` | a spec | `id`, `phase`, `title`, `stage`, `level`, `type`, `team`, `area`, `owner`, `captured`, `records`, `tasks_done`, `tasks_total`, `pending_request`, `derived_by` |
| `section` | a section of a spec | `spec`, `heading`, `repeat`, `position` |
| `task` | a task or member item | `spec`, `position`, `label`, `wave`, `state`, `after`, `member`, `derived_by` |
| `composition` | a member item of a composite | `spec`, `position`, `member`, `label`, `wave`, `member_phase`, `member_stage`, `member_outcome`, `derived_by` |
| `member_count` | the members of a composite in one phase and stage | `spec`, `member_phase`, `member_stage`, `members` |
| `dependency` | a `dependsOn` | `spec`, `depends_on`, `derived_by` |
| `finding` | a finding | `id`, `state`, `severity`, `theme`, `stage`, `spec`, `taken`, `since`, `returned`, `age_days`, `derived_by` |
| `milestone` | a milestone | `id`, `name`, `owner`, `due`, `delivered`, `state`, `derived_by` |
| `objective` | an objective | `id`, `name`, `owner`, `state`, `starts`, `ends`, `derived_by` |
| `project` | a project | `id`, `name`, `owner`, `state`, `derived_by` |
| `step` | a human step | `id`, `name`, `owner`, `state`, `due`, `closed`, `derived_by` |
| `activity` | a line of the feed, as `cq specs activity` shows it | `id`, `at`, `kind`, `spec`, `actor`, `via`, `fields`, `team`, `area`, `derived_by` |
| `section_text` (texts) | a section | the columns of `section`, and `text` |
| `task_text` (texts) | a task or member item | `spec`, `position`, `text`, `files` |

- `spec.stage` is the stage of the **document**. The status `cq` derives for a composite depends on its
  members, so `member_count` gives them by stage, as they are at the time of the query.
- `depends_on` and `member` are text: a spec id, or `<owner>/<repo>#<id>` of another repository. A member
  of an open repository of the same database has its `member_phase`, `member_stage` and `member_outcome`;
  one that is nowhere in the database has none.
- `finding.spec` is where it was seen and `taken` the spec that has or had it. `age_days` counts the whole
  days since `since`, its last change of state. A file nobody can read has no row.
- `milestone.state` is `delivered`, `undated`, `past` or `open`, calculated on the day of the query by the
  clock of the database.
- `pending_request` marks what `cq specs list` leaves out of its specs.

## What the views do not answer

- **What the configuration decides.** `team` and `area` are the ones the spec declares, never the ones
  `cq` infers. A milestone, objective or project declared only as a list in `quenching.json` has no row.
- **Claims, waits, blocks and the reach of a milestone.**
- **An e-mail.** `actor` is a person id of `specs.people`, and an `owner` written as an address is null.
- **A change made by hand in the database.** Only a write of `cq` derives rows.

## Who reads them

`cq specs database prepare --write --reader <role>` gives a role `select` on every view but the two of
texts, and nothing on `quenching`. `--with-texts` adds those two; running it again without the option
takes them away. A role that can write a table of the store is refused (`sp-pg-reader-writes`). The texts
are the sections and the tasks; `title`, names and `records` are in the views without the option.

The server's role is created by who manages the server. Reading them from Databricks:
[query the specs in SQL](../../how-to/query-specs-in-sql.md).
