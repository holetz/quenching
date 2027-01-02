---
type: decision
title: A host may open writes of the portal by name, over a store that commits at once
description: Why a hosted portal can write again and only over Postgres, why the host names each write in its code, why the role policy is access control there and not on a machine, and what this amends in ADR 0029
resource: quenching/assets/bin/quenching/portal/**, quenching/assets/bin/quenching/specs/store_loan.py, quenching/assets/bin/quenching/specs/roles.py
tags: [decision, architecture, portal, security, postgres]
timestamp: 2027-01-01
audience: both
authority: current
source: epic 3383 (spec 3380)
maintainer: quenching
---

# 0033 — A host may open writes of the portal by name

Accepted on 2027-01-01. Amends [ADR 0029](0029-portal-core-extended-in-place.md), which wanted a remote person's write
confirmed after a push. The rules live in
[specs-portal](../standards/architecture/specs-portal.md) §A host that answers for other people.

## Context

- Over the branch a hosted write waited in a clone that every reader shared. One person could neither send theirs alone
  nor take it back, so spec 3263 left no write of the core for a host.
- A Postgres store has every write when it answers ([ADR 0032](0032-postgres-is-a-second-spec-store.md)): there is
  nothing to push and nothing shared to take back.
- The role policy lets pass whoever it does not know, because on one machine it guards against mistakes. On a network
  that is anybody.

## Decision

- **The host opens writes by name, in its code.** `embed(writes=…)` says which, `Caller.writes` says who has them. None
  is open by default, and no word opens all: approving lets agents build, so a host writes `approve` to open it.
- **Only over a store that commits at once.** Over the branch the host does not start.
- **Under a host the role policy is access control.** It is read as `enforce`, and who has no role in the directory
  writes nothing. On a machine it stays as it was.
- **The store stays shut but for the verbs a route declares.** A mistake in a screen cannot reach another verb.
- **The host needs no clone.** It gives a folder with `.agents/` and a function that answers the login of the database.

## Why not

- **A key of the repository's file to open writes**: whoever may write the file would open the network's door.
- **The actions of the extensions (`Caller.actions`)**: a host that already sends `approve` would gain writes on an
  upgrade.
- **A login of the database for each person**: the author would be right without the host, but every host would manage
  logins, and the policy would still have to be asked.

## Consequences

- The login of the host reaches every repository of its database, whatever the portal shows. Who needs them apart gives
  each a database.
- The host proves who is calling. A host that gets it wrong writes as somebody else, and nothing in the core sees it.
- The contract of the extensions goes to 1.5. A host written for 1.4 works as before.
- What would reopen this: a store over git whose write is everybody's when it answers.
