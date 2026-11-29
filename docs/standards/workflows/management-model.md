---
type: standard
title: Management model and the management/v1 contract
description: The management model quenching derives over the spec store and the versioned `management/v1` JSON Schema every reader serves alike — the `schema`/`version`/`kind` envelope added on request (`--contract` on `cq specs list` and `status`, `contract` on the MCP read tools, `?contract=` on `/api/specs`), the open entities, the stdlib validator and the additive rule that makes any removal or rename `management/v2`
resource: quenching/assets/specs/management/v1/schema.json, quenching/assets/bin/quenching/specs/contract.py, quenching/assets/bin/quenching/specs/commands/read.py, quenching/assets/bin/quenching/specs/commands/cli.py, quenching/assets/bin/quenching/specs/mcp.py, quenching/assets/bin/quenching/specs/portal.py
tags: [workflows, specs, management, contract, schema]
timestamp: 2026-11-29
audience: both
authority: current
source: epic 749 (spec 750), the management data contract
maintainer: quenching
---

# Management model and the management/v1 contract

<!-- rules -->

The spec store knows a spec's stage, priority, dependencies and dates. The **management model**
adds who works on it, where in the monorepo it lands, when it is planned, how critical it is and
what happened to it — derived by `cq` over the store, never by the interface reading it. Every
reader serves that model in ONE versioned shape, the **`management/v1` contract**, so a board, a
dashboard or an AI chat consumes it without re-deriving anything and without breaking on a payload
change.

## The contract

The contract is the JSON Schema at `quenching/assets/specs/management/v1/schema.json`, shipped with
the `quenching-specs` module (`assets/specs/` deploys whole). Its `$id` is `management/v1` and its
`x-version` is the contract's semver (`1.0.0`).

- **The envelope.** A contracted payload carries three keys first: `schema` (`management/v1`),
  `version` (the `x-version`) and `kind` (which payload follows). Every other key is the payload
  the reader already emits, untouched — the contract describes the existing output, it never
  replaces it with a second shape.
- **Kinds.** `specList` (`cq specs list`, the MCP `specs_list`, the portal's `/api/specs`) and
  `specStatus` (`cq specs status`, the MCP `specs_status`). A reader that joins the contract adds
  its own `kind` and `$defs` entry within v1.
- **Entities** (`$defs`): `specRow` (requires `id`, `title`, `phase`; the portal's rows carry no
  `path`), `specStatus`, `taskCount`, `epic`, `person`, `team`, `area`, `iteration`, `milestone`
  and `event`. The entities a later member populates are declared minimal now (below).
- **Open entities.** Every object entity is `additionalProperties: true`: a consumer must tolerate
  a key it does not know, which is what lets a member add a field inside v1.

## Asking for it

The contract is **opt-in, the same way at every port**, so no installed consumer sees a changed
payload:

| Port | How to ask | Refusal for another value |
| --- | --- | --- |
| CLI | `cq specs list --json --contract management/v1`, `cq specs status --spec <id> --json --contract management/v1` | argparse `choices` (exit 2) |
| MCP | `specs_read(verb="list", contract="management/v1")`, `specs_read(verb="status", spec=<id>, contract="management/v1")` | `mcp-bad-arguments` |
| Portal | `GET /api/specs?contract=management/v1` | HTTP 400 `sp-portal-unknown-contract` |

Without the flag every payload is byte for byte what it was. The accepted values are
`quenching.specs.contract.CONTRACTS`; a `management/v2` joins that tuple beside v1, never in its
place.

## The additive rule

Within `management/v1` a change may only **add**: a `kind`, an entity, an optional property, an
`enum` value. Removing or renaming a property, narrowing a type, or making an optional property
required is **`management/v2`** — a new directory beside `v1/`, a new value in `CONTRACTS`, and v1
kept until no consumer reads it. The `x-version` minor rises with each addition.

## The validator

`quenching.specs.contract` loads the schema (`load_contract`), wraps a payload (`envelope(payload,
kind)` — it refuses a payload that already carries `schema`, `version` or `kind` rather than
overwrite it) and checks one (`validate(payload, kind=None)` returns the violations with their
path, empty when it conforms). It is stdlib only: quenching depends on no `jsonschema`, and the
installed `cq` runs with no packages. It implements exactly the keywords the schema uses — `type`,
`enum`, `const`, `required`, `properties`, `additionalProperties`, `items` and a local `$ref` — and
`unknown_keywords()` must stay empty, so the validator never approves in silence a keyword it does
not understand. A consumer outside Python validates the same file with any JSON Schema library.

**The readers do not validate at run time.** A contract violation is a bug the tests catch on the
real `list` and `status` output; it never fails a read.

## The model the members extend

Each member of epic 749 lands its data in the store, its verbs in `cq`, its shape in this contract
and its rule in this standard. The shapes declared now, minimal and open:

| Entity | Shape in v1 | Populated by |
| --- | --- | --- |
| `person` | `{id, name, handles:{github, azure}, roles}` — never an e-mail | spec 751, the directory |
| `team` | `{id, name, members, areas, scale?}` | spec 751 |
| `area` | `{id, globs, team}` — path globs owned by a team | spec 752 |
| `specRow` fields | `team`, `area`, `owner`, `assignees` | spec 752 |
| `iteration` | `{id, name, team, start, end}` | spec 753 |
| `milestone` | `{id, name, due, team?}`; `specRow.iteration`, `milestone` | spec 753 |
| `event` | `{id, at, kind, spec?, actor?, data?}` — append-only feed | spec 755 |
| `specRow` fields | `classOfService` (`expedite`, `fixed-date`, `standard`, `intangible`), `due` | spec 758 |
| `epic` | `{id, title, level?, progress?, members?}` | the forecast (754) and the MCP management tools (757) |

A person is resolved from the git identity against the directory; a role is a guard against
mistakes, not access control. The digital PO agent (759) reads only through this contract and the
MCP management tools, and writes proposals a human confirms.

<!-- rationale -->

## Why opt-in and not the default

Emitting the envelope on every `--json` would change the output of every installed target and of
the tests that pin today's shapes, which the epic's additive rule forbids. One flag costs the
consumer one word; making the contract the default is a later decision, taken when the desktop app
(epic 732) consumes it.

## Why describe the existing payload

A normalized second payload (`{schema, data:{…}}`) would be cleaner and would duplicate the
derivation the contract exists to stop duplicating. Describing what the readers already emit keeps
one derivation and one shape, and the envelope is the only thing added.
