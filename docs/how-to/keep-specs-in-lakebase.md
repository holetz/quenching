---
type: how-to
title: Keep the specs in Databricks Lakebase
description: Go from a Lakebase project to the first spec — log in with the Databricks CLI, declare the endpoint and your credential, create the roles and grants a team needs, and prepare the database; every statement about Lakebase itself is read from its documentation and was not measured.
resource: quenching/assets/bin/quenching/specs/databricks_login.py
tags:
  - how-to
  - specs
  - postgres
  - lakebase
timestamp: 2027-01-02
audience: human
authority: current
source: spec 3379 — proven with a fake `databricks` over a local Postgres; nothing ran on a live Lakebase (spec 3384)
maintainer: quenching
---

# Keep the specs in Databricks Lakebase

*Audience: a person who owns or joins a Lakebase project and wants the specs of one repository in it ·
`cq` only connects: it creates and sizes no project*

Lakebase is the [Postgres store](keep-specs-in-postgres.md) with another login: a token of the
Databricks CLI in place of a password, so each person and agent writes under their own identity.

## What was measured, and what was only read

**Nothing here ran on a live Lakebase.** `cq`'s login, renewal, waiting and refusals were proven with a
program standing in for `databricks`, over a local Postgres. The help of
`databricks postgres generate-database-credential` was read in the CLI 1.22.1; its answer was not seen.
Everything this page says about Lakebase itself comes from the documentation read on 2027-01-01: the
token and its hour, the host, the roles, the SQL, suspension and the pooler. Spec 3384 runs it on a real
project.

## Before you start

- A Lakebase project, its branch and endpoint, and access to them.
- The [Databricks CLI](https://docs.databricks.com/dev-tools/cli/install), a version with
  `databricks postgres` (the command is in Public Preview).
- `psql` 16 or later: the certificate is checked with the roots of your system, which older ones cannot.
- **Upgrade `cq` in every clone first.** An older one refuses the `endpoint` key
  (`sp-store-unknown-key`).

## 1. Log in and find the endpoint

```bash
databricks auth login --host https://<workspace> --profile <profile>
databricks postgres list-endpoints projects/<project>/branches/<branch> --profile <profile>
```

Note the resource name, `projects/<project>/branches/<branch>/endpoints/<endpoint>`, and the host the
Lakebase **Connect** screen shows. Take the **direct** host, not the pooled one: the pooler takes no
login of a group, and `cq` has not been tried through it.

## 2. Say where the database is

In the repository's `.agents/quenching.json`. Read the addresses from variables, so the repository
publishes no name of your workspace:

```json
{
  "backend": "postgres",
  "specs": {
    "store": {
      "postgres": {
        "host": "env:QUENCHING_PG_HOST",
        "database": "databricks_postgres",
        "endpoint": "env:QUENCHING_PG_ENDPOINT",
        "repository": "<owner>/<name>"
      }
    }
  }
}
```

```bash
export QUENCHING_PG_HOST=<host of step 1>
export QUENCHING_PG_ENDPOINT=projects/<project>/branches/<branch>/endpoints/<endpoint>
```

## 3. Say how you log in

In your own `~/.config/quenching/config.json`, never in the repository:

```json
{"specs": {"credential": {"postgres": {"source": "databricks", "profile": "<profile>",
                                       "host": ["<host of step 1>"]}}}}
```

**Write `host` yourself.** No token is asked for, or sent, before the host the repository names is one
you wrote, this machine included (`sp-credential-host`). Write the host itself: `env:<NAME>` works here
too, and is only as strict as your shell, since whatever sets that variable chooses where a token goes.

`user` is left out for your own identity: `cq` asks `databricks current-user me`. Declare it for the
two identities that command does not answer for:

| You log in as | `user` |
| --- | --- |
| a person | left out (your e-mail) |
| a service principal | its application id |
| a group | its exact name; upper and lower case differ |

An agent does not write `specs.credential`: edit it yourself.

**The login decides who connects, not who is the author.** The author of a write is the one git and
`specs.people` give.

**What of your environment and `PATH` is not used:**

- **Of the `DATABRICKS_*` variables only `DATABRICKS_CONFIG_FILE` and `DATABRICKS_AUTH_STORAGE` reach the
  CLI**: where your profiles are and where your login is kept. The profile says the workspace and the
  identity; put a service principal's login in a profile, not in variables.
- **`SSL_CERT_FILE` and `SSL_CERT_DIR` do not reach `psql`.** For a private authority, write
  `"rootCert": "<absolute path, or one from ~>"` beside `host`.
- **`psql` and `databricks` come from absolute folders of `PATH` outside the repository.** One inside it,
  or inside the repository of the folder you run in, is passed over, through a link too; so is one inside
  another checkout of the same clone, the main one or a linked worktree. A home folder that is itself a
  git repository counts: install the two programs outside it. A clone whose git folder was set apart
  from its main checkout (`--separate-git-dir`) does not say where that checkout is, so from a linked
  worktree of it that folder is not passed over.

## 4. Create the roles and grants

Each identity needs a Postgres role of its own. An owner runs this **from a session logged in through
Databricks** (the Lakebase SQL editor, or `psql` with a token): a password session cannot create these
roles.

```sql
create extension if not exists databricks_auth;
select databricks_create_role('<e-mail>', 'USER');
select databricks_create_role('<application id>', 'SERVICE_PRINCIPAL');
select databricks_create_role('<group name>', 'GROUP');
```

A new role has no permission on anything. Who prepares the database also needs to create schemas in it:

```sql
grant create on database databricks_postgres to "<who prepares>";
```

## 5. Prepare the database

Whoever prepares runs, once and again after an upgrade that asks for it:

```bash
.agents/quenching/bin/cq specs database prepare          # prints the SQL, writes nothing
.agents/quenching/bin/cq specs database prepare --write  # runs it and registers the repository
.agents/quenching/bin/cq specs database prepare --write --grant "<role of a teammate or of the group>"
```

`--grant` gives that role read and write on the rows and nothing on the shape. Who connects to the
database reads every repository in it.

## 6. Check it and capture the first spec

```bash
.agents/quenching/bin/cq specs database status
.agents/quenching/bin/cq specs doctor
.agents/quenching/bin/cq specs new "My first spec"
```

`status` says who is connected, the profile and endpoint of the token, and what is missing. To bring the
specs you already have, see step 6 of [keep the specs in Postgres](keep-specs-in-postgres.md).

## What to expect

- **The token** lives one hour and is checked at login only, so a connection in use goes on (the
  documentation says until 24 hours idle, and possibly three days of age). `cq` keeps it in the memory of
  one process and asks for another when it connects again with less than five minutes left. It reaches
  `psql` in the environment of that one child process, as a password does, and is in no argument, message
  or file of `cq`.
- **Each command that runs once pays one call of the CLI**; a session through the MCP server pays it about
  once an hour.
- **`cq` lets go of an idle connection.** The MCP server and the portal keep `psql` connected between
  requests, and close it after 60 seconds with none, so the database can suspend. The next request connects
  again, with the token it holds while that is good. To change the time, write
  `"idleSeconds": <seconds>` in `specs.store.postgres`; `0` turns the closing off. Upgrade every clone
  before you write the key: an older `cq` refuses it. No live Lakebase was measured, so whether the
  database then suspends, and what that saves, is not known (spec 3384).
- **An idle database suspends.** With this credential, `cq` tries to connect for 15 s. A statement is sent
  again only when it is a read, or a write the database says it does not have.
- **A flow at night stops at its first command when the login expired.** Log it in as a service principal
  with a profile of its own.
- **Passwords** still work for whoever turns them on, through `"source": "env"`. This is not recommended:
  it is one more secret, everybody is the same user, and `cq` does not wait for a database that is waking.

## When something is refused

| Refusal | What to do |
| --- | --- |
| `sp-databricks-no-cli` | install the Databricks CLI |
| `sp-databricks-login` | `databricks auth login --profile <profile>` |
| `sp-databricks-failed`, `sp-databricks-answer` | run the check the message names; upgrade the CLI |
| `sp-databricks-role` | an owner creates the role with the SQL the message shows |
| `sp-databricks-permission`, or a permission named by `status` | who prepares runs `cq specs database prepare --grant <role> --write` |
| `sp-credential-host` | if you trust the host, run the command the message shows |
| `sp-pg-unreachable`, "did not wake" | run it again; check the host and your network |

The other refusals are those of [the Postgres store](keep-specs-in-postgres.md#when-something-is-refused).
