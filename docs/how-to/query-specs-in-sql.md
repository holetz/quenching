---
type: how-to
title: Query the specs in SQL
description: Give a dashboard a read-only role on a Postgres spec store, ask the first questions through the views of quenching_v1, upgrade and rebuild a database, and reach the views from Databricks.
resource: quenching/assets/bin/quenching/specs/commands/database.py, quenching/assets/specs/postgres/0005-open-views.sql
tags:
  - how-to
  - specs
  - postgres
timestamp: 2027-01-01
audience: human
authority: current
source: spec 3381; the Databricks steps are written from its documentation and not yet run
maintainer: quenching
---

# Query the specs in SQL

*Audience: who looks after a repository whose specs are in [Postgres](keep-specs-in-postgres.md)*

You end with a role that reads the views and writes nothing. The columns are in
[views of the Postgres spec store](../standards/data-modeling/spec-store-views.md).

## 1. A database prepared before the views

```bash
cq specs database prepare --write --grant <daily-role>   # name the daily role again
cq specs database rebuild --write
```

Without `--grant`, the daily role has no right on the new tables and **every write it makes is refused**
(`sp-pg-denied`) until you run it. A `cq` older than the views can neither read nor write from then on.
`rebuild` derives the rows of what was written before; without `--write` it only counts them.
`cq specs doctor` says when it is needed (`sp-pg-derived-stale`).

A database that already has the views takes `prepare --write` too. From then on they show the **open**
repositories alone: after `cq specs move-store --to git` a repository has no row but in
`quenching_v1.repository`, which gives its `state`. Readers keep what they had; give each one the new view
with step 2.

## 2. Give a role the views

Create the role with your server's own tools, then:

```bash
cq specs database prepare --write --reader dashboard                 # no texts
cq specs database prepare --write --reader dashboard --with-texts    # the sections and tasks too
```

## 3. Ask

```sql
select team, count(*) from quenching_v1.spec
 where repository = 'acme/app' and phase = 'plans' group by team;

select id, severity, age_days from quenching_v1.finding
 where repository = 'acme/app' and state = 'waiting' order by age_days desc;
```

## From Databricks

These steps follow the platform's documentation and have not been run against a workspace (spec 3384).

**A registered database** ([Register a Lakebase database in Unity
Catalog](https://docs.databricks.com/aws/en/oltp/projects/register-uc)) is governed by Unity Catalog and
**not by the Postgres role**, and the catalog shows every schema, the internal tables with all the texts
included. So never grant `SELECT` on the catalog. Without the texts, grant view by view:

```sql
grant use catalog on catalog <catalog> to `<group>`;
grant use schema on schema <catalog>.quenching_v1 to `<group>`;
grant select on table <catalog>.quenching_v1.spec to `<group>`;   -- and each other view but *_text
```

`grant select on schema <catalog>.quenching_v1` covers every view of it, `section_text` and `task_text`
too: give it only to who may read the texts.

**A federated query** ([query
federation](https://docs.databricks.com/aws/en/query-federation/database-federation)) logs in with the
role of the connection, so the Postgres role governs what it reaches:

```sql
create connection specs_pg type postgresql options (
  host '<host>', port '5432', user 'dashboard', password secret('<scope>', '<key>'));
create foreign catalog specs using connection specs_pg options (database '<database>');
select * from specs.quenching_v1.spec;
```

The connection keeps one password. A new Lakebase project has password login off, so turn it on for this
role, or register the database instead.
