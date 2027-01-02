---
type: decision
title: An idle Postgres connection is closed, so a database can suspend
description: Why the open psql of ADR 0031 is closed after a time with no request, why by default for Databricks alone, why by a timer of the transport and not by the server's own timeout, and what this amends
resource: quenching/assets/bin/quenching/specs/backends/pg_transport.py, quenching/assets/bin/quenching/specs/store.py
tags: [decision, architecture, specs, postgres]
timestamp: 2027-01-02
audience: both
authority: current
source: epic 3383 (spec 3419)
maintainer: quenching
---

# 0034 — An idle Postgres connection is closed

Accepted on 2027-01-02. Amends [ADR 0031](0031-postgres-transport.md), which kept `psql` open for the life of
the process. The rules live in [spec-backend](../standards/architecture/spec-backend.md).

## Context

- The MCP server and the portal live as long as their client, often for days, and held the connection all
  that time.
- Lakebase bills the time a database is on, and its documentation calls a database idle when it receives no
  queries or connections. An open connection nobody uses may keep it on. **This was not measured on a live
  Lakebase**: spec 3384 measures it.

## Decision

- **The connection is closed after `specs.store.postgres.idleSeconds` with no request**, counted from the
  end of the last answer. The next request opens another.
- **60 for the credential `databricks`, 0 (never) for any other login** unless declared.
- **The transport closes it**, by a daemon timer that takes the lock the statements take: no statement and no
  login is cut, and no exit waits for it.

## Alternatives that lost

- **Closing after each call**: every call would pay a login, about 350 ms more at 50 ms a round trip (ADR 0031).
- **`idle_session_timeout` of the server**: `cq` would not know, and the next write would meet a dead
  connection and answer `sp-pg-unanswered`.
- **Looking at the age at the next request**: closes nothing while nobody asks.

## Consequences

- A request after a pause longer than the time pays a new login. A token still held is used again.
- A database that suspended is waited for as at the first connection.
- An older `cq` refuses the key (`sp-store-unknown-key`).
