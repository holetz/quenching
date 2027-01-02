---
type: decision
title: cq talks to Postgres through psql, kept open for the life of the process
description: The measured comparison of psql per statement, psql kept open and the psycopg driver, section rows against whole documents, what a machine must have, and the time a listing has to meet
resource: quenching/assets/bin/quenching/specs/**
tags: [decision, architecture, specs, postgres]
timestamp: 2027-01-01
audience: both
authority: current
source: epic 3383 (spec 3373)
maintainer: quenching
---

# 0031 — cq talks to Postgres through `psql`

Accepted on 2027-01-01. Extends [ADR 0030](0030-one-spec-store.md): the Postgres store of epic 3383 is an
alternative a repository chooses, and git stays the default. Spec 3375 builds it and writes its rules.

Amended on 2027-01-02 by [ADR 0034](0034-an-idle-postgres-connection-is-closed.md): the open `psql` is closed after a
time with no request, by default with the credential `databricks`.

## Decision

- **The transport is `psql`, run as a subprocess.** `cq` starts it at the first statement, keeps it open for
  the life of the process and starts it again if it ends. A one-shot command and the MCP server or portal use
  the same code; a one-shot command that runs several statements logs in once.
- **No `psycopg`.** `cq` stays standard library only. The rule was that a difference under 50 ms does not pay
  for a dependency. From a fresh process the driver was slower by hundreds of milliseconds. On an open
  connection it was within 10 ms of the open `psql` for every operation on section rows; only the listing of
  every whole document, which section rows replace, it answered 157 ms sooner.
- **Section rows, not whole documents.** Listing title and `## Problem` of the whole store is 13 to 30 times
  faster by section rows from a process already open, and 3 to 8 times from a fresh one. For the 40 open
  specs alone, a fresh process was no faster by section rows.
- **A login token is not kept on disk**, the default of the epic. Only a person changes it.

## What a machine must have

- `psql` **16 or later**, its libpq built with TLS. `\bind` and `sslrootcert=system` came with 16; only
  18.7 was run here.
- Ubuntu 24.04 offers `postgresql-client-16` in its own archive (`sudo apt install postgresql-client-16`).
  The usual routes on macOS (`brew install libpq`) and Windows (the PostgreSQL installer) were not run.
- When `psql` is missing or older, `cq` refuses with `sp-pg-client` (exit 2, kind `refused`), naming the
  version it found, 16 as the minimum and how to install it. It falls back to nothing.

## What the transport does

- **A clean environment**: none of the person's `PG*` variables, `~/.pgpass` or service files. The password
  is `PGPASSWORD` of the child and nothing else: never in the arguments, in the connection text or in a file.
- **Values are parameters**: `SQL \bind '<value>' \g`, where each value escapes `\`, `'`, line feed, carriage
  return and tab, because a meta-command ends at the end of its line.
- **One `jsonb` value per answer**, so one line, then `\echo <marker> :SQLSTATE` to close it.
- **Failures**, as observed:
  - a refused statement has its SQLSTATE (`22012` for the probe); the open `psql` goes on, and a one-shot
    `psql` with `ON_ERROR_STOP` exits 3;
  - a refused login and a server that is not there both exit 2 with no SQLSTATE, and only the message tells
    them apart; `psycopg` was no better (`OperationalError`, no SQLSTATE, in both);
  - a connection ended by the server makes `psql` exit 2, and the next write to its pipe breaks;
  - no answer is a time limit `cq` sets itself.

## How it was measured

A copy of this repository's store (2,408 documents, 40 open, 32.5 MB, median 11,200 bytes, largest
129,019 bytes, 26,047 section rows; every document came back with the same bytes after split and join) was
loaded into a throwaway PostgreSQL 18.7 with TLS (`verify-full`, self-signed) and SCRAM on the loopback,
`fsync` on. Linux 7.0, 12 cores, Python 3.12.3, `psycopg` 3.3.11 (`binary`, in a virtual environment).

**The machine was not quiet**: other builds and an on-access antivirus ran. During the run the one-minute
load went from 5 to 12 on 12 cores, and the five-minute one stood at 16 at its end. Compare columns, and read no single figure as a floor. A shorter second
reading of four operations, at a load near 21, kept the same order; two attempts to repeat the whole run
passed the 10-minute limit of the harness and gave nothing.

Times are `median / p95` in milliseconds.

### From a fresh process

The whole of `python probe.py`: interpreter, imports, login, one operation. `python -c pass` alone took
30.8 / 32.4, and `import psycopg` 404.1 / 514.7; why the import costs that much here was not isolated.
40 runs each.

| Layout, operation | `psql` per statement | `psql` kept open | `psycopg` |
| --- | --- | --- | --- |
| sections, one spec | 165 / 336 | 188 / 389 | 737 / 1609 |
| sections, one section | 131 / 166 | 134 / 170 | 499 / 649 |
| sections, write one section | 149 / 277 | 151 / 281 | 558 / 981 |
| sections, list 40 open | 215 / 286 | 210 / 300 | 927 / 1415 |
| sections, list all 2,408 | 313 / 718 | 331 / 659 | 1094 / 3222 |
| documents, one spec | 179 / 291 | 176 / 249 | 842 / 1178 |
| documents, one section | 212 / 307 | 165 / 223 | 646 / 895 |
| documents, write one section | 107 / 174 | 105 / 144 | 444 / 650 |
| documents, list 40 open | 186 / 254 | 185 / 251 | 499 / 690 |
| documents, list all 2,408 | 2562 / 3036 | 2598 / 3167 | 3017 / 4178 |

### From a process already open

100 runs each, 40 for the listing of all.

| Layout, operation | `psql` per statement | `psql` kept open | `psycopg` |
| --- | --- | --- | --- |
| sections, one spec | 43 / 66 | 1.1 / 1.2 | 0.7 / 1.1 |
| sections, one section | 51 / 63 | 0.7 / 0.9 | 0.4 / 0.6 |
| sections, write one section | 60 / 127 | 3.6 / 10.8 | 3.4 / 12.5 |
| sections, list 40 open | 64 / 113 | 2.4 / 5.8 | 1.7 / 2.6 |
| sections, list all 2,408 | 147 / 207 | 67 / 104 | 58 / 93 |
| documents, one spec | 114 / 203 | 1.2 / 2.3 | 0.8 / 2.4 |
| documents, one section | 77 / 106 | 1.5 / 3.1 | 1.1 / 2.2 |
| documents, write one section | 54 / 73 | 4.1 / 11.0 | 8.7 / 11.5 |
| documents, list 40 open | 73 / 127 | 22 / 30 | 21 / 28 |
| documents, list all 2,408 | 1941 / 2580 | 1921 / 2450 | 1764 / 2249 |

The listing by documents reads every text and cuts title and `## Problem` in Python. A write by documents
sends the whole document.

### With 50 ms a round trip, simulated

A proxy on the loopback held each direction 25 ms and each new connection 50 ms more. It is **not** a
network: no loss, no bandwidth limit. Section rows, 30 runs each, medians.

| Read | `psql` per statement, fresh / open | `psql` kept open | `psycopg` |
| --- | --- | --- | --- |
| one spec | 577 / 403 | 568 / 52 | 1127 / 52 |
| one section | 467 / 398 | 469 / 51 | 815 / 51 |
| list 40 open | 656 / 440 | 631 / 53 | 1568 / 53 |
| list all 2,408 | 562 / 449 | 571 / 106 | 994 / 100 |

A `psql` per statement pays its login every time, about 350 ms more than a statement on an open connection,
which costs one round trip. That is why `psql` is kept open.

### Bytes and secrets

- A 1 MiB text with quotes, backslashes, `$`, CRLF, tabs and non-ASCII characters went there and back with
  the same bytes through all three, and the server's digest of it matched.
- No password appeared in the process list while `psql` ran, in the message of a refused login, of an
  unreachable server or of a refused statement, or in a file written by the probes outside the file the test
  harness kept it in. `psql` wrote nothing in its empty `HOME`.

### The time a listing has to meet

Title and `## Problem` of every spec, by section rows, one login and one statement through `psql`, from a
running process: **147 ms median, 207 ms p95** (238 and 301 in the second reading, under more load). On an
open `psql`: 67 / 104 ms (80 / 91). Spec 3375 has to answer it in **at most 300 ms median** on this workload
and machine, over the loopback with TLS, the start of `cq` not counted: twice the first median, so the load
of the machine does not decide it.

## Not measured

- **`databricks postgres generate-database-credential`**: nobody had a Lakebase endpoint to ask. The start of
  the Databricks CLI alone (`--version`, no request) took 0.02 to 0.04 s after a first run of 0.34 s.
- **A Lakebase endpoint, its pooler, a real network and a public certificate** (`sslrootcert=system`).
- **Windows and macOS**, for all three candidates.
- **`psql` 16 and 17.**

## Consequences

- A repository on Postgres needs a program on each machine and on each host that runs `cq`, and no Python
  package.
- The transport owns the framing, the escaping and the reading of `psql`'s messages; a driver would have
  given typed errors and rows.
- If a later measure on a machine without an antivirus shows `psycopg` 50 ms ahead of `psql` from a fresh
  process, this decision is the one to revisit.
