---
type: decision
title: A repository has one spec store, and it may be git or Postgres
description: Why a second store became something a repository declares, why nothing chooses it for anyone, and what an installed cq does with a store it does not know, one that moved and a file that is gone
resource: quenching/assets/bin/quenching/specs/**
tags: [decision, architecture, specs, configuration, postgres]
timestamp: 2027-01-01
audience: both
authority: current
source: epic 3383 (specs 3373, 3375 and 3376)
maintainer: quenching
---

# 0032 — A repository has one spec store, and it may be git or Postgres

Accepted on 2027-01-01. Amends [ADR 0030](0030-one-spec-store.md), which made the git branch the only
store. The transport is [ADR 0031](0031-postgres-transport.md). The rules live in
[spec-backend](../standards/architecture/spec-backend.md).

## Context

- A branch shares a write only when it is pushed. A team that wants every write to be everybody's at
  once, or that has a database it already runs, had no way to use it.
- ADR 0030 removed the other stores because each carried its own write half and a remote chose the
  store for a repository that declared nothing. The Postgres store carries none of the rules: they
  are written once, over sets of paths, and only the transport differs.

## Decision

- **A repository has one store.** `git` is the default and needs no change in any repository;
  `"backend": "postgres"` declares a database. Nothing chooses it for anyone, and nothing falls back
  from it to git: a database that does not answer refuses.
- **The repository file says where, the person's layer says how to log in.** The password is read from
  a named variable at the call.
- **A person prepares the database**, with a command that shows its SQL first. The database carries the
  version of its shape, so an older `cq` and a newer one know what they may do.
- **A missing configuration file is not a choice of git.** When `HEAD` names another store, every spec
  command refuses and names the file to restore.
- **A store that moved, or is being filled, is refused** from this version on, before anything writes the
  mark, so that more installed versions know it when the first move happens.

## Consequences

- A `cq` installed before this refuses a repository that declares `postgres`, saying only `git` exists,
  and writes nowhere. Every clone is upgraded first.
- What stays git's alone: cards after a push, `cq specs push`, the read-only mirror of a sibling
  repository and the finding sent to another repository.
- A move of existing specs between stores is not part of this decision.
