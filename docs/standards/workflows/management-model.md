---
type: standard
title: Management model and the management/v1 contract
description: The management model quenching derives over the spec store and the versioned `management/v1` JSON Schema every reader serves alike — the `schema`/`version`/`kind` envelope added on request (`--contract` on `cq specs list` and `status`, `contract` on the MCP read tools, `?contract=` on `/api/specs`), the open entities, the stdlib validator and the additive rule that makes any removal or rename `management/v2`
resource: quenching/assets/specs/management/v1/schema.json, quenching/assets/bin/quenching/specs/contract.py, quenching/assets/bin/quenching/specs/directory.py, quenching/assets/bin/quenching/specs/commands/people.py, quenching/assets/bin/quenching/specs/activity.py, quenching/assets/bin/quenching/specs/commands/activity.py, quenching/assets/bin/quenching/specs/backends/git.py, quenching/assets/bin/quenching/specs/commands/read.py, quenching/assets/bin/quenching/specs/commands/cli.py, quenching/assets/bin/quenching/specs/mcp.py, quenching/assets/bin/quenching/specs/portal.py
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
- **Kinds.** `specList` (`cq specs list`, the MCP `specs_list`, the portal's `/api/specs`),
  `specStatus` (`cq specs status`, the MCP `specs_status`), `personList` (`cq specs people`),
  `teamList` (`cq specs teams`) and `actor` (`cq specs whoami`). A reader that joins the contract
  adds its own `kind` and `$defs` entry within v1.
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
| CLI | `cq specs list --json --contract management/v1`, `cq specs status --spec <id> --json --contract management/v1`; the same flag on `people`, `teams` and `whoami` | argparse `choices` (exit 2) |
| MCP | `specs_read(verb="list", contract="management/v1")`, `specs_read(verb="status", spec=<id>, contract="management/v1")`; `people`, `teams`, `whoami` take the same `contract` | `mcp-bad-arguments` |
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

## The directory of people and teams

The directory lives in the store: `specs.people` and `specs.teams` in the `quenching` branch's
`quenching.json` (with `backend: git` the branch replaces the same key of `.agents/quenching.json`,
whole; with any other backend the repository file declares it). Both are **lists** of objects with
an `id`, so a duplicate id stays visible instead of vanishing in the JSON parse:

```json
{"specs": {
  "people": [{"id": "ana", "name": "Ana Souza",
              "handles": {"github": "ana-gh", "azure": "Ana Souza"}, "roles": ["po", "reviewer"]}],
  "teams": [{"id": "core", "name": "Core", "members": ["ana"], "areas": ["cli"], "scale": "t-shirt"}]
}}
```

- **A person never carries an e-mail.** `handles.github` is the GitHub login; `handles.azure` is
  the Azure DevOps display name or alias, not the UPN. Any person value shaped like an e-mail is
  left out of the read and reported.
- **Roles** are `po`, `agilist`, `dev` and `reviewer` (`quenching.specs.directory.ROLES`). The set
  is closed in code and in the doctor, never as an `enum` in the schema, so it can grow within v1.
  A role guards against mistakes; it is not access control.
- **A team** lists its `members` by person id; `areas` names area ids (spec 752) and `scale` the
  team's relative estimation scale (t-shirt by default).
- **The read never refuses.** `read_directory` keeps what it can and returns the rest as issues;
  `cq specs doctor` reports each as a `warn`: `sp-directory-malformed` (not a list, or an entry
  without `id`/`name`, dropped), `sp-directory-duplicate-id` (the first kept),
  `sp-directory-unknown-member` (a member who is no person, kept), `sp-directory-unknown-role`
  (kept) and `sp-directory-email` (the value dropped). `cq specs config` shows both keys.
- **Reading it.** `cq specs people [--role R] [--team T]`, `cq specs teams` and `cq specs whoami`,
  each with `--json` and `--contract management/v1`; the MCP serves them as
  `specs_read(verb="people" | "teams" | "whoami")`. The directory is edited in the file; no verb
  writes it.

## The current actor

`quenching.specs.directory.resolve_actor(root, cfg=None)` is the one way a member learns who is
acting (the role policy of spec 756, the feed of spec 755). It returns `{actor, via, ambiguous}`:
`actor` is the directory's person or `None`, and `via` names the step that matched, tried in
order:

1. `env` — `QUENCHING_ACTOR` names a person id or handle (an agent, CI);
2. `github-noreply` — the git author e-mail is `[N+]<login>@users.noreply.github.com`, matched to
   `handles.github`;
3. `git-name` — the git author name equals, ignoring case, a person's id, a handle or name.

Two people matching in one step return `actor: None` with their ids in `ambiguous`; nothing is
guessed. The identity is `git var GIT_AUTHOR_IDENT` (so `GIT_AUTHOR_*` apply), read in memory: the
e-mail is never in a payload. The pure core is `match_actor(people, *, override, name, email)`.
`cq specs whoami` exits 0 with or without an actor.

## The activity feed

`cq specs push` collapses the `quenching` branch into one parentless commit, so the branch's git
history is no trail. The git store records its own **append-only events** in the tree, written by
its one write path (`GitBackend._store`): every write that changes a spec document lands its events
in the same commit, so no command logs anything and no new verb can forget to.

- **Where.** `specs/events/<YYYY-MM-DD>/<writer>.jsonl`, one JSON object per line. `writer` is a
  12-hex token per clone (the host and the clone's object directory, hashed) — a clone is the unit
  that serialises writes, so two writers never append to the same file; the day is the event's UTC
  `at`, so a read over a period loads only the days it asks for.
- **What.** `{id, at, kind, spec, actor, via, fields, team?, area?}`. `kind` is the verb —
  `create`, `archive`, `restore`, `remove`; from the text diff, `record` (the schema's record keys
  and `verification`), `link` (`epic`, `dependsOn`), `field` (every other frontmatter key) and
  `section` (each level-2 heading whose body changed, appeared or went). One write touching
  several categories yields one event per category, with one `at`. `actor` is a directory person
  id or `null` (`match_actor` over `specs.people`, the identity `git var GIT_AUTHOR_IDENT`), `via`
  the step that matched; `team`/`area` are the spec's declared frontmatter values.
- **Never** a value, a section body or an e-mail: `fields` carries names only. Whoever needs a value
  reads the spec.
- **Surviving the sync.** Event paths belong to no spec: the pending replay carries the local file
  while the remote left it alone and merges by event `id` when it did not; a write landing during a
  sync is rescued onto the pushed commit; the collapsing push writes the whole tree, events
  included. Only events of specs whose document the commit really changes are kept, so a write put
  back to its base text and a spec `push --drop` discards leave none — "nothing to send" holds.
- **Reading.** `cq specs activity [--since 7d|2w|YYYY-MM-DD|ISO] [--until …] [--spec] [--actor]
  [--team] [--area] [--kind] [--limit N] [--json] [--contract management/v1]` (default `--since
  7d`, a day bound inclusive, oldest first, `--limit` keeping the newest). `--team T` matches the
  event's `team` or an actor who is a member of `T` in the directory. The MCP serves it as
  `specs_read(verb="activity")` and the portal as `GET /api/activity` (the same filters as query
  parameters). The filter is `--kind`, not `--verb`: the grouped MCP tools reserve the `verb` argument. Each reads `quenching.specs.activity.activity_payload`; the contract kind is
  `activity`, whose rows validate as `event`. A line that is not an event is skipped and counted
  in `skipped`, never fatal. A store other than git refuses with `sp-activity-unsupported`.
- **Retention and size.** Nothing is pruned: the feed is the trail. A line is about 200 bytes, so
  200 writes a day are about 40 KB a day and 15 MB a year on the branch, and a read by period loads
  only its days. A pruning verb, rewriting only old days, is added by a later member if a real
  store's size asks for it.

## The model the members extend

Each member of epic 749 lands its data in the store, its verbs in `cq`, its shape in this contract
and its rule in this standard. The shapes declared now, minimal and open:

| Entity | Shape in v1 | Populated by |
| --- | --- | --- |
| `person` | `{id, name, handles:{github, azure}, roles}` — never an e-mail; `personList` | spec 751, the directory (built) |
| `team` | `{id, name, members, areas, scale?}`; `teamList`, `actor` | spec 751 (built) |
| `area` | `{id, globs, team}` — path globs owned by a team | spec 752 |
| `specRow` fields | `team`, `area`, `owner`, `assignees` | spec 752 |
| `iteration` | `{id, name, team, start, end}` | spec 753 |
| `milestone` | `{id, name, due, team?}`; `specRow.iteration`, `milestone` | spec 753 |
| `event` | `{id, at, kind, spec?, actor?, via?, fields?, team?, area?, data?}` — append-only feed; `activity` | spec 755 (built) |
| `specRow` fields | `classOfService` (`expedite`, `fixed-date`, `standard`, `intangible`), `due` | spec 758 |
| `epic` | `{id, title, level?, progress?, members?}` | the forecast (754) and the MCP management tools (757) |

A person is resolved from the git identity against the directory (`resolve_actor`); a role is a guard against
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
