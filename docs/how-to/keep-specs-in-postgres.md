---
type: how-to
title: Keep the specs in Postgres
description: Go from nothing to a repository whose specs live in a local Postgres — start a server, declare the store and the login, prepare the database, check it, and capture the first spec or move the ones of the branch there and back.
resource: quenching/assets/bin/quenching/specs/commands/database.py
tags:
  - how-to
  - specs
  - postgres
timestamp: 2027-01-01
audience: human
authority: current
source: spec 3376 — the declaration, the database commands and the journey test; spec 3378 — the move
maintainer: quenching
---

# Keep the specs in Postgres

*Audience: a person setting up the Postgres store of one repository · A repository that declares
nothing keeps its specs on the `quenching` branch, and needs none of this*

You end with a repository whose specs are in a database on your machine.

## Before you start

- **Upgrade `cq` in every clone first.** One that does not know `postgres` refuses the repository,
  saying that only `git` exists, and writes nothing.
- **A repository has one store.** One that already has specs on the `quenching` branch leaves
  `"backend"` as it is in step 2, and moves them in step 6.
- Install `psql` 16 or later (`sudo apt install postgresql-client-16`, `brew install libpq`, or the
  PostgreSQL installer on Windows). `cq` starts it from an absolute folder of `PATH` only, and never from
  inside the repository.
- Have a Postgres to connect to. `cq` starts none. The step below uses Docker.

## 1. Start a server

Keep the password in a variable, so that it is in no command line you save:

```bash
read -rs QUENCHING_PG_PASSWORD && export QUENCHING_PG_PASSWORD
docker run -d --name quenching-pg -p 127.0.0.1:5432:5432 \
  -e POSTGRES_PASSWORD="$QUENCHING_PG_PASSWORD" -e POSTGRES_DB=quenching \
  -v quenching-pg:/var/lib/postgresql postgres:18
```

The container keeps its data in the volume `quenching-pg`. Export the same variable in every shell
that runs `cq`.

## 2. Say where the database is

In the repository's `.agents/quenching.json`, which is versioned and holds no secret:

```json
{
  "backend": "postgres",
  "specs": {
    "store": {
      "postgres": {
        "host": "localhost",
        "port": 5432,
        "database": "quenching",
        "repository": "<owner>/<name>"
      }
    }
  }
}
```

`repository` is the name the rows are kept under. Write it: `cq` never guesses it while it works.
When it is missing, `cq specs database status` proposes one from `origin`. `host`, `port` and
`database` also take `env:<NAME>`, for a repository that should not publish them.

## 3. Say how you log in

In your own `~/.config/quenching/config.json`, never in the repository:

```json
{"specs": {"credential": {"postgres": {"source": "env", "user": "postgres", "env": "QUENCHING_PG_PASSWORD"}}}}
```

`user` also takes `env:<NAME>`.

**Your password goes only to a host you wrote.** The repository names the host, so a repository you
clone could name one of its own. Without `host` in your credential it serves this machine alone
(`localhost`, a loopback address or a socket folder). For a server elsewhere, add its name, or a list:

```bash
.agents/quenching/bin/cq config set --layer user specs.credential.postgres.host '["db.example.com"]'
```

Once you write `host`, only what it lists is served, this machine included only if listed. Names compare
without case or final dot, nothing is resolved (an address is not its name), and any other host is
refused (`sp-credential-host`) before anything connects. No flag and no repository file changes that.

**A value the repository reads from a variable is never shown.** Where `host`, `port` or `database` is
`env:<NAME>`, every message shows that name, the command in the refusal writes it, and the words of
`psql` are left out, because they can repeat a part of the value. The repository still chooses the port
and the socket folder on this machine, so another user of it who also controls the repository could
listen there.

**The address is seen in the process list.** `host`, `port`, `database` and `user` are arguments of `psql`,
so whoever lists the processes of the machine can read them while a command runs, those taken from `env:`
included. The password and the token are not among the arguments.

An agent does not write `specs.credential`: run that command yourself, in a terminal with no agent
(`cq-config-role-agent`). Reading goes on.

A host that is not this machine needs TLS with a certificate the
system trusts; for a private authority, add `"rootCert": "<path>"` here, absolute or from `~`
(`SSL_CERT_FILE` and `SSL_CERT_DIR` do not reach `psql`). Nothing turns the check off.

## 4. Prepare the database

```bash
.agents/quenching/bin/cq specs database prepare          # prints the SQL, writes nothing
.agents/quenching/bin/cq specs database prepare --write  # runs it and registers the repository
```

To give a daily role read and write on the rows and nothing on the shape, create the role in
Postgres and add `--grant <role>`. That person's `config.json` then names that role. Run the same
command after an upgrade of `cq` that asks for it: it runs only what is missing.

A step that creates a view of `quenching_v1` again does so without its options: one you set on it
(`security_barrier`, `security_invoker`) is gone after that `prepare`, while grants and comments stay. Set
it again afterwards.

## 5. Check it

```bash
.agents/quenching/bin/cq specs database status
.agents/quenching/bin/cq specs doctor
```

`status` names the address, who is connected, the version of the shape and what is missing, and
exits 0 when nothing is.

## 6. Move the specs you have

Skip this when the repository has none. Tell who works on it: until the move is merged, every other clone is
refused.

```bash
.agents/quenching/bin/cq specs push                              # nothing may wait in this clone
.agents/quenching/bin/cq specs move-store --to postgres          # says what would move, writes nothing
.agents/quenching/bin/cq specs move-store --to postgres --write  # copies, compares every byte, closes the branch
```

The last one sets `"backend": "postgres"` in `.agents/quenching.json`. **Commit it and merge it at once**: a
clone or code branch that still names git is refused (`sp-store-moved`) until the file reaches it.

- **If it stops halfway, run the same command again.** It finishes, or copies again.
- **An agent session that was open during the move needs no restart.** Its first command is refused, and the
  next ones use the new store, once the new file is in that clone.
- **If another clone had writes it had not sent**, run `cq specs move-store --carry --write` there, once it has
  the new file. A write over a spec that changed since stays in that clone, and the command that prints
  its text is shown.
- **Close the branch to older clones.** A `cq` of 14.4.0 or older can still write to it. Protect `quenching`
  on the host against every push, or upgrade those clones. `cq specs doctor` names what was written late.
  Delete the branch only when you no longer want a way back to what it held.
- **Time and size.** 40 MB (2,432 specs) took 31 s on one machine and 82 MB of database. All of it goes in one
  transaction of at most 120 s, so move a large store over a fast link.

**To go back**, unprotect the branch and run `cq specs move-store --to git --write`: the same steps and the same
comparison, with everything written since.

## 7. Capture the first spec

```bash
.agents/quenching/bin/cq specs new "My first spec"
.agents/quenching/bin/cq specs list
```

The spec is in the database as soon as the command answers; there is nothing to push, and no
`quenching` branch is written.

## A second repository in the same database

**Who can connect to the database reads every repository in it.** For specs that some of those people must
not read, use another database.

In the second repository, write the same `host`, `port` and `database`, and its own `repository`. Then:

```bash
.agents/quenching/bin/cq specs database prepare --write --share
```

Without `--share` it is refused, and the refusal names the repositories already there. Each one keeps its
own ids, and a member `<owner>/<name>#<id>` of one is read from the other with no clone.

A clone whose `origin` has another path than the one registered (a fork, a repository that moved to
another owner or name) reads and does not write (`sp-pg-repository-origin`). Give a fork a `repository` of
its own and register it as above.

A clone whose `origin` has the same path on another host (`ssh.github.com` on 443, `www`, an ssh alias),
or whose https address puts a prefix before the path that the ssh one does not (`/scm/acme/hh`), or the
other way round, writes and gets one warning. Two different
repositories with one path on two hosts get the warning too: give one of them another `repository`. An
Azure Repos address, a local path and a `file:` address are compared whole.

To accept a new address, which also ends the warning, or to give a new name, the person who prepares the
database runs:

```bash
.agents/quenching/bin/cq specs database rename-repository <old> <new>          # shows what changes
.agents/quenching/bin/cq specs database rename-repository <old> <new> --write  # applies it
```

The same name twice keeps the `origin` of the clone you run it in. After a new name, write it in the
`.agents/quenching.json` of each clone. Specs that cite the old name are listed and not edited.
A clone that still declares the old name is refused; registering that name again would start an empty
repository, so write the new one.

## When something is refused

| Refusal | What to do |
| --- | --- |
| `sp-pg-client` | install `psql` 16 or later |
| `sp-pg-unreachable` | start the server, or check the host and port; nothing is queued |
| `sp-credential-host` | if you trust the host the message names, run the command it shows |
| `sp-pg-denied` | check the role, the password, the database and the grants; `status` names what is missing |
| `sp-pg-unprepared`, `sp-pg-shape-old` | run `cq specs database prepare --write` |
| `sp-pg-cq-too-old` | install the version of `cq` the message names |
| `sp-pg-shared` | another repository is there: run `prepare` again with `--share`, or use another database |
| `sp-pg-repository-case` | write the name the database holds, or rename one of two names that differ in case alone |
| `sp-pg-denied`, no such repository | if it was renamed, write the new name in `.agents/quenching.json` |
| `sp-pg-repository-origin` | register the clone under its own name, or accept the address with `rename-repository` |
| `sp-store-config-lost` | restore `.agents/quenching.json`, with the command the message gives |
| `sp-store-was-postgres` | this clone used Postgres and the file no longer says so: bring back the one that names `postgres`, or write `"backend": "git"` in it if the specs are on the `quenching` branch |
| `sp-store-moved` | take the configuration that names the new store, or finish the move with the command it gives |
| `sp-move-unsent`, `sp-move-claimed` | send what waits, or let the build end, and move again |
| `sp-move-destination-used` | the destination has specs, or a mark, that this source did not leave: check `repository` and the address; for a database with specs of its own, declare another `repository` or empty it |
| `sp-move-config-not-set` | the specs moved and no file was written: do what the message says about the file (a `repository`, an address or a new file that changed during the move), put the line it gives in `.agents/quenching.json`, or run the move again |
| `sp-move-late-writes` | take what the message names to the store in force, delete the branch on the host, and move again |
| `sp-move-busy` | somebody kept writing: run it again when nobody does |
