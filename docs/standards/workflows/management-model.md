---
type: standard
title: Management model and the management/v1 contract
description: The management model quenching derives over the spec store and the versioned `management/v1` JSON Schema every reader serves alike — the `schema`/`version`/`kind` envelope added on request (`--contract` on `cq specs list` and `status`, `contract` on the MCP read tools, `?contract=` on `/api/specs`), the open entities, the stdlib validator and the additive rule that makes any removal or rename `management/v2`
resource: quenching/assets/specs/management/v1/schema.json, quenching/assets/bin/quenching/specs/waiting.py, quenching/assets/bin/quenching/specs/contract.py, quenching/assets/bin/quenching/specs/directory.py, quenching/assets/bin/quenching/specs/commands/people.py, quenching/assets/bin/quenching/specs/areas.py, quenching/assets/bin/quenching/specs/commands/scope.py, quenching/assets/bin/quenching/specs/iterations.py, quenching/assets/bin/quenching/specs/elements.py, quenching/assets/bin/quenching/specs/effort.py, quenching/assets/bin/quenching/specs/commands/effort.py, quenching/assets/bin/quenching/specs/okrs.py, quenching/assets/bin/quenching/specs/commands/okrs.py, quenching/assets/bin/quenching/specs/projects.py, quenching/assets/bin/quenching/specs/commands/projects.py, quenching/assets/bin/quenching/specs/steps.py, quenching/assets/bin/quenching/specs/commands/steps.py, quenching/assets/bin/quenching/specs/notes.py, quenching/assets/bin/quenching/specs/commands/notes.py, quenching/assets/bin/quenching/specs/commands/plan.py, quenching/assets/bin/quenching/specs/service.py, quenching/assets/bin/quenching/specs/commands/service.py, quenching/assets/bin/quenching/specs/forecast.py, quenching/assets/bin/quenching/specs/commands/forecast.py, quenching/assets/bin/quenching/specs/roles.py, quenching/assets/bin/quenching/specs/commands/roles.py, quenching/assets/bin/quenching/specs/context.py, quenching/assets/bin/quenching/specs/commands/context.py, quenching/assets/bin/quenching/mcp/catalog.py, quenching/assets/bin/quenching/specs/commands/doctor.py, quenching/assets/bin/quenching/specs/backends/azure.py, quenching/assets/bin/quenching/specs/backends/github.py, quenching/assets/bin/quenching/specs/commands/next.py, quenching/assets/bin/quenching/specs/commands/create.py, quenching/assets/bin/quenching/specs/activity.py, quenching/assets/bin/quenching/specs/commands/activity.py, quenching/assets/bin/quenching/specs/backends/git.py, quenching/assets/bin/quenching/specs/commands/read.py, quenching/assets/bin/quenching/specs/commands/cli.py, quenching/assets/bin/quenching/specs/mcp.py
tags: [workflows, specs, management, contract, schema]
timestamp: 2026-12-28
audience: both
authority: current
source: epic 749 (specs 750, 751, 752, 753, 754, 755, 756, 757, 758, 759), spec 2613, spec 2796, spec 2792, spec 2802, spec 2889, spec 3262, the management data contract
maintainer: quenching
---

# Management model and the management/v1 contract

<!-- rules -->

The spec store knows a spec's stage, priority, dependencies and dates. The **management model**
adds who works on it, where in the monorepo it lands, which delivery date it serves, how critical it
is and what happened to it — derived by `cq` over the store, never by the interface reading it. Every
reader serves that model in ONE versioned shape, the **`management/v1` contract**, so a board, a
dashboard or an AI chat consumes it without re-deriving anything and without breaking on a payload
change.

## Continuous flow is the model

When agents build, a spec goes from approved to done in about a day, and the wait sits on the
human — a decision, a go, a review, a merge — never on the execution. So quenching manages the work
as a **continuous flow** (Kanban), not in sprints (spec 2613):

- **A backlog ranked continuously.** The open front is ordered by `rank` (§Classes of service, due
  dates and the cost of delay) and re-ranked by `/quenching-specs autopilot` in every round (spec 3263);
  there is no planning cadence to wait for.
- **A visible queue of what waits on the human.** Whatever needs a person — an approval, a decision,
  a blocked task, a PR awaiting its merge — is marked where it sits and counted, so the bottleneck
  shows without a column of its own (the portal's board, `docs/standards/architecture/specs-portal.md`).
  No WIP limit is set on that queue and nothing warns on its size.
- **A clear view of what was delivered.** A spec is done when it merges, and `released` says when it
  reached production and in which release (`version`).

**Iterations (sprints) left quenching.** `specs.iterations`, the `iteration` key, the
`iteration`/`iterations` verbs, the `--iteration` filters, `capacity`, `forecast --by-iteration` and
the per-iteration mirror of Azure's `System.IterationPath` are gone. A leftover `specs.iterations` or
`iteration:` is ignored, never refused, and `cq specs doctor` warns `sp-iterations-removed` with the
remedy "delete the key"; a removed verb or flag gets the CLI's usage error. **Milestones and `due`
stay**: they are delivery dates, not a cadence. The weekly review stays as a cadence of conversation
(§The digital PO agent), with no sprint.

## The contract

The contract is the JSON Schema at `quenching/assets/specs/management/v1/schema.json`, shipped with
the `quenching-specs` module (`assets/specs/` deploys whole). Its `$id` is `management/v1` and its
`x-version` is the contract's semver (`1.0.0` at the start; `1.8.0` with the chat context;
`1.9.0` with the activity feed's `omitted` and `hint`; `1.10.0` with the iterations marked
deprecated; `1.11.0` with the `tags` of `specRow` and `specStatus`; `1.12.0` with the over-age and
cadence keys of `flow` and `chatContext`; `1.13.0` with the chat context's `risks.window`; `1.14.0` with the milestone scope; `1.16.0` with `okr`, `keyResult`, `okrList` and `okrDetail`; `1.15.0` with `classVia: type` and the
`workItemType` of rank rows; `1.17.0` with the what-if comparison of `forecast`; `1.18.0` with `note`,
`noteList` and the `notes` of `specStatus`; `1.19.0` with the `totals` of `keyResult` and the
`objectives` of `specStatus`; `1.20.0` with the history's range in `effort.agent`; `1.21.0` with the
`by` of `note` and the `news` of `chatContext`; `1.22.0` with the `version` of `okr`, the
`contributions` of `keyResult` and the `count`, `progress` and `abandoned` of its `totals`; `1.23.0`
with `effortTotals` and the `attention`, `agentMinutes` and `agentOrigin` of `service` and
`specRow`; `1.24.0` with the `effort` of `specRow`; `1.25.0` with the `default` origin of
`effort.human`; `1.26.0` with `step`, `stepRef`, `stepList` and the human steps of `specStatus`,
milestones, projects and the waiting list; `1.27.0` with the
`openBlock` of `specStatus` and `specRow`; `1.28.0` with the `policyUnread` of `rolePolicy`; `1.29.0`
with the `afterApproval` of `specStatus`; `1.30.0` with its `revoked`; `1.31.0` with the `verdict` of
`contribution`, its `left` values `unmerged` and `unread`, and the `unmerged`, `unread` and `floor` of the
`totals` of `keyResult`; `1.32.0` with the `load` of full `specRow`s and the `weeklyHours` of a
person); `1.33.0` with the `dependsOn` and
`opened` of `step` and `stepRef`; `1.34.0` with the `estimates` of `flow`, and the history specs of
`effortTotals` counted at their group's mean.

- **The envelope.** A contracted payload carries three keys first: `schema` (`management/v1`),
  `version` (the `x-version`) and `kind` (which payload follows). Every other key is the payload
  the reader already emits, untouched — the contract describes the existing output, it never
  replaces it with a second shape.
- **Kinds.** `specList` (`cq specs list`, the MCP `specs_list`),
  `specStatus` (`cq specs status`, the MCP `specs_status`), `personList` (`cq specs people`),
  `teamList` (`cq specs teams`) and `actor` (`cq specs whoami`). A reader that joins the contract
  adds its own `kind` and `$defs` entry within v1.
- **Entities** (`$defs`): `specRow` (requires `id`, `title`, `phase`), `specStatus`, `taskCount`, `epic`, `person`, `team`, `area`, `iteration` (deprecated, spec
  2613), `milestone` and `event`. The entities a later member populates are declared minimal now (below).
- **Open entities.** Every object entity is `additionalProperties: true`: a consumer must tolerate
  a key it does not know, which is what lets a member add a field inside v1.

## Asking for it

The contract is **opt-in, the same way at every port**, so no installed consumer sees a changed
payload:

| Port | How to ask | Refusal for another value |
| --- | --- | --- |
| CLI | `cq specs list --json --contract management/v1`, `cq specs status --spec <id> --json --contract management/v1`; the same flag on `people`, `teams` and `whoami` | argparse `choices` (exit 2) |
| MCP | `specs_read(verb="list", contract="management/v1")`, `specs_read(verb="status", spec=<id>, contract="management/v1")`; `people`, `teams`, `whoami` take the same `contract` | `mcp-bad-arguments` |

Without the flag every payload is byte for byte what it was. The accepted values are
`quenching.specs.contract.CONTRACTS`; a `management/v2` joins that tuple beside v1, never in its
place.

## The additive rule

Within `management/v1` a change may only **add**: a `kind`, an entity, an optional property, an
`enum` value. Removing or renaming a property, narrowing a type, or making an optional property
required is **`management/v2`** — a new directory beside `v1/`, a new value in `CONTRACTS`, and v1
kept until no consumer reads it. The `x-version` minor rises with each addition.

**No longer emitting is not a removal.** The rule forbids taking something out *of the schema*, and
a v1 consumer already tolerates the absence of an optional key. So a reader may stop emitting an
optional property or a whole kind within v1, provided the schema keeps it declared, optional, and
described as deprecated with the spec that stopped it — which is how the iterations left (spec
2613): the `iteration` entity, the kinds `iterationList`, `iterationDetail` and `capacity` and the
`iteration*` properties of `specRow`/`specStatus` stay in v1, marked "DEPRECATED in spec 2613, no
longer emitted".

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
`quenching.json` (the branch replaces the same key of `.agents/quenching.json`, whole). Both are **lists** of objects with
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
- **The weekly load** (spec 3267) is `weeklyHours` on a person and `specs.weeklyHours` for the project, hours of
  human work a week, each a number above 0 and up to 168; 30 where neither declares one. A bad value is left out,
  so the next one stands, and `doctor` warns `sp-directory-weekly-hours`.
- **The read never refuses.** `read_directory` keeps what it can and returns the rest as issues;
  `cq specs doctor` reports each as a `warn`: `sp-directory-malformed` (not a list, or an entry
  without `id`/`name`, dropped), `sp-directory-duplicate-id` (the first kept),
  `sp-directory-unknown-member` (a member who is no person, kept), `sp-directory-unknown-role`
  (kept) and `sp-directory-email` (the value dropped). An entry of
  `people` nobody can then be matched to also leaves the policy unread, an error of the doctor;
  one whose handles are all e-mails stops only an actor who matches nobody
  (§Roles and the write policy). `cq specs config` shows both keys.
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

## Areas and who answers for a spec

The monorepo's areas live beside the directory: `specs.areas` in the branch store's
`quenching.json` (or `.agents/quenching.json`, the same layering), a **list** of
`{id, name?, globs, team?}`. A glob is repository-relative: `**` spans zero or more segments, `*`
stays inside one, `?` is one character, and a glob ending in `/` owns everything below it.

```json
{"specs": {"areas": [
  {"id": "cli", "globs": ["quenching/assets/bin/**"]},
  {"id": "specs", "globs": ["quenching/assets/bin/quenching/specs/"], "team": "core"}
]}}
```

- **The owning team** is `area.team`, else the one team whose `teams[].areas` lists the area.
  `read_areas` never refuses; `cq specs doctor` reports `sp-area-malformed` (no `id` or no
  `globs`, dropped), `sp-area-duplicate-id` (the first kept), `sp-area-unknown-team`,
  `sp-area-team-conflict` (a team listing an area another team owns, or two teams listing an
  ownerless one — then it has no team) and `sp-team-unknown-area` (a team listing an area
  `specs.areas` does not declare; checked only once `specs.areas` exists). `cq specs config`
  shows them; `cq specs areas [--path P]` lists them (contract kind `areaList`), with `--path`
  only the area(s) owning that path; the MCP serves it as `specs_read(verb="areas")`.
- **A spec's scope** is four optional frontmatter keys, the names the activity feed reads:
  `team` (a team id), `area` (an area id), `owner` (a person id) and `assignees` (a list of person
  ids). `new` also records `subject:`, the subject it resolved. The **effective** scope
  (`quenching.specs.areas.spec_scope`) fills what is not declared: `area` is inferred from the
  `files:` of the spec's tasks — or, when no task declares any, from the backticked paths of
  `## Impact` — each path voting for the area of its most specific matching glob, the most voted
  winning and a tie inferring none (`areaCandidates` names the tie); `team` falls back to the
  owning team of the effective area, then to `subjects.<key>.team`. `teamVia` (`declared`, `area`,
  `subject`) and `areaVia` (`declared`, `inferred`) say where each came from. The singular
  `assignee`, when it names a directory person, counts as one more assignee.
- **Inference is a read, never a write.** Only a stored `team`/`area` reaches an event of the
  feed; `cq specs area <id> --infer` is how an inferred area becomes a stored one.
- **Writing it.** `cq specs team|area|owner|assignees <id> [value] [--clear]` — no value reads the
  declared and the effective value; a value is checked against the directory and the areas
  (`sp-unknown-team`, `sp-unknown-area`, `sp-unknown-person`, exit 2) and a person given by id,
  handle or `@me` (the resolved actor) is stored as its id; `area --infer` refuses
  `sp-area-not-inferred` with the candidates. `cq specs new --team --area` checks the same way and
  inherits the subject's `team`. The MCP publishes the four setters as `specs_write` verbs and
  `specs_create` takes `team`/`area`. The keys live in the document: no
  provider-native field mirrors them, and the singular `assignee` stays the one that does.
- **Filtering by it.** `--team`, `--area`, `--owner`, `--assignee` on `cq specs list` (lean and
  `--full`) and on `cq specs next --front`, and the same arguments on the MCP `specs_list` and
  `specs_next` (front only), all applying `scope_matches` to the effective scope; a person argument
  takes an id, a handle or `@me`. A filtered `list` reads the documents even on the lean path (a
  native index carries no frontmatter) and filters before paging, so `count` is the scope's total.
  `list --full` rows, filtered rows and `status` carry `team`, `teamVia`, `area`, `areaVia`,
  `owner` and `assignees` (`status` also `areaCandidates`).
- **The Azure handle stays a display name or alias.** A UPN has the shape of an e-mail and the
  store never holds one, so `sp-directory-email` still drops a UPN in `handles.azure`; a future
  `AssignedTo` sync resolves the identity at write time. An area here is not the Azure `AreaPath`
  (`azurePlacement.areaPath`), which is where a work item is born in the tracker.

## Milestones

A milestone is **an agreed date**, outside the story/feature/epic hierarchy, and it relates to specs
many to many. On the git store each one is an **element of the store** (§The milestone element); it
may also be declared in `specs.milestones`, the list in the branch store's `quenching.json` (or
`.agents/quenching.json`, the same layering). Days are
`YYYY-MM-DD`; a milestone counts no hours or minutes — when it is met is the forecast's (spec 754). Iterations left with
spec 2613 (§Continuous flow is the model). A milestone belongs to one repository; the same id may be
repeated in another.

```json
{"specs": {
  "milestones": [{"id": "r1", "name": "Release 1", "due": "2026-12-15", "owner": "ana",
                  "doneWhen": [{"text": "notes published", "done": false}],
                  "handles": {"github": 4}}]
}}
```

- **Reading them.** `read_milestones` (`quenching.specs.iterations`) never refuses; `cq specs
  doctor` reports `sp-milestone-malformed` (no `id`, dropped), `sp-milestone-duplicate-id` (the
  first kept), `sp-milestone-unknown-team`, `sp-milestone-bad-date` (a `due` or `delivered` that
  is no day), `sp-milestone-bad-order` (an `order` that is no positive integer, ignored) and
  `sp-milestone-id-format` (an id that is not one word of letters, digits, `.`, `_` and `-`,
  starting with a letter or digit: still read). `doneWhen` is a list of `{text, done}`; a plain string is an open item and
  `[x] text` a done one.
- **State is derived, never stored.** A milestone with a `delivered` day is `delivered`; else, on
  the local day of the read (the machine's, `common/dates.py`), `open` (until `due`, inclusive), `past` or `undated`. Every milestone not
  delivered keeps charging its due, a past one included. The system never delivers a milestone: a
  person confirms the ready-when list and stamps `delivered`.
- **Creating, moving and delivering.** `cq specs milestone-set <id> [--name] [--due] [--owner]
  [--done-when TEXT]… [--delivered DAY] [--motive] [--text] [--why] [--remove]` writes the element
  and sends it at once: with the remote unreachable it refuses and keeps nothing; no flag reads.
  `--motive` says why the milestone matters, `--text` is free text, `--why` says why this change and
  is kept in its history. `--done-when` sets the whole list and keeps the `done` of an unchanged
  text; an empty value clears a field; `--owner` is a person of the directory when there is one; no
  value holds an e-mail. The answer lists in `replaced` the previous value of every field it wrote
  over. `--remove` takes the element and the entry, and is refused while an open spec cites the
  milestone (`sp-milestone-in-use`). Its role is the prioritizing one (§Roles and the write policy).
- **Ordering them.** `cq specs milestone-order <id,id,…> [--why TEXT]` says which milestone comes
  before which: it writes `order` (1 first) on the element of each id given and clears it on every
  other one, the whole list in one commit sent at once. A milestone still only in
  `specs.milestones` becomes an element in the same commit. `--why` goes to the history of each
  milestone whose place changes, with who ordered; the queue shows the milestone's `motive`, never
  the `--why`. It writes nothing when an id is unknown or of the old format
  (`sp-milestone-id-format`), or when an element cannot be read (`sp-element-unreadable`): an order
  written around it would move it. A `specs.milestones` that is not a list is never written over:
  the answer says it in `declared`, and the order is refused (`sp-milestone-malformed`) when a
  milestone given has no element. Its role is the prioritizing one, and only the git store orders
  (`sp-milestone-unsupported`); every read is the same on the others. The position is the `order`
  field and never the place in the list, which the union of the store rearranges.
- **A spec's list** is the frontmatter key `milestones: [a, b]`; the older `milestone:` key is read
  too and joined without repeats. `cq specs milestone <id> [ids] [--add IDS] [--remove IDS]
  [--clear]` writes `milestones` and drops the old key; a value sets the whole list, and an id the
  config does not declare is `sp-unknown-milestone`. `--remove` is not validated against the config:
  an id the spec does not hold is answered in `notListed`, and with none held the call refuses
  `sp-not-linked`, exit 2.
- **The scope is computed in one place** (`quenching.specs.milestone_scope`) and every verb uses it.
  It starts from the specs that cite the milestone, goes down the composition of features and epics
  to the stories (a member added later enters on the next read), and follows `dependsOn` and the
  composites' `after:` transitively ([spec-dependencies.md](spec-dependencies.md) §The scope of a
  milestone). Each row says why it is there: `via` `direct`, `feature`, `epic` or `dependency` in
  that precedence, and `because`, the id that asks for it (empty when direct). Only stories are
  counted; a feature or an epic is a reason. An abandoned spec is outside the scope. A walk that reaches
  an abandoned feature through an epic or another composite still goes into its stories, and its
  `dependsOn` keeps holding them in a run; a milestone linked on that feature itself brings none. A story
  that a live composite also lists follows that one: the abandoned feature neither brings nor holds it. A
  release (`Release AAAA-MM-DD`) and an autopilot composite (`Autopilot AAAA-MM-DD`) are no such home. An abandoned epic
  is walked through the same way, and in a milestone run its `dependsOn` and `after:` keep holding
  the stories below it, up to where a member moved to a live composite; `next --epic` stops at it.
  An id the store does not hold
  is reported in `unresolved`, and a cycle never stops the read.
- **A spec's plan.** `spec_plan` gives `milestones` (declared), and `milestone` and `milestoneDue`:
  the one that defines the due, the earliest milestone not delivered among all the spec serves,
  whether declared or reached through the scope; with none dated, the first declared and a null due.
- **What is missing.** `cq specs milestones <id>` (kind `milestoneDetail`) answers with every spec
  of the scope in `specs` (rows with `via`, `because`, `otherMilestones`, `done`), `totals` (total,
  done, remaining, blocked, over stories) and `missing` (the stories not done, with stage, reason
  and the other open milestones each serves). `impediments` lists what holds it back: each story not
  done that is blocked or that another one not done depends on (`why`, `waiting`), whatever other
  milestone it belongs to. The verb lists and does not add up: a screen that counts impediments skips a blocked story
  that an open or proposed step holds and counts the step alone (spec 3294). `done` is composition's reading of concluded. Without
  an id it lists the milestones (kind `milestoneList`). MCP: `specs_read(verb="milestones")`.
- **Filtering and forecasting use the scope.** `--milestone` on `list` and `rank` keeps the specs in
  it, and `forecast --milestone` counts the missing stories of it.
- **No native mirror.** A milestone is not projected onto the tracker: the card of a spec on Azure
  Boards gets only the static `azurePlacement.iterationPath`.

### The milestone element

One JSON file per milestone, `specs/artifacts/_milestones/<id>.json` on the store branch: the area
of the artifacts that belong to no spec, so every sync carries it, a `cq` 9.0.0 sharing the clone
included. The shared part (`quenching.specs.elements`: path, parse, history, merge) serves any kind
of element. It is JSON because the store's frontmatter holds flat scalars only.

- **Fields.** Those of a list entry (`id`, `name`, `due`, `owner`, `doneWhen`, `delivered`, `team`,
  `handles`) plus `motive`, `text` and `history`, one `{at, actor, agent, field, from, to, why}` per
  changed field. A moved date keeps the previous one, who moved it and why. `actor` is the directory
  person, else git's author name.
- **Id.** A new one is letters, digits, `.`, `_` and `-`, starting with a letter or digit, because it
  names a file. A declared id of another shape stays readable, editable, deliverable and removable
  in the list; only `--motive`, `--text` and `--why` ask for a new id (`sp-milestone-id-format`).
- **The list is still read.** `specs.milestones` and the elements are one list, the element winning
  by id. The first edit of a listed milestone creates the element and removes the entry, in one
  commit; an edit that changes nothing leaves it. There is no mass migration.
- **Two writers.** A write reads the newest element before it changes it. Writes merged at a sync
  are compared field by field; `history` is the union. When both changed one field, the local value
  stands, both stay in the history and the sync warns.
- **An older `cq`** does not see a migrated milestone (`sp-unknown-milestone`, visible on purpose)
  and may recreate the entry: the element still wins and `cq specs doctor` warns `sp-milestone-both`.
  The write that drops the entry records each value of it that differs from the element: a `history`
  row (`from` the entry's, `to` the element's), and `discarded` (field to values, every dropped
  entry) in the answer; `replaced` keeps what the edit itself replaced, and takes a discarded
  value only for a field the edit left alone. `--remove` discards the
  milestone whole and records nothing. An element that is no JSON object is not read
  (`sp-element-unreadable`).
- **An element git cannot give** (its blob is not in the clone) is left out alone: the others are
  read, and the refused read below names it and `git fetch --refetch <remote> <branch>`. A write
  over it is refused. A write to another element goes on, since it writes only that file over the
  current tree; whoever reads the whole set to rewrite it (`migrate`) reads strictly and refuses.
- **No whole local path in a store error.** The git store rewrites them (`normalize_paths`) where
  git's stderr enters (`GitBackend._git`), so every error and warning built from it carries the same
  form; a path a verb returns as data stays whole.
- **A refused read is said.** The config loader answers without what it could not read, and the
  answer says so: `storeRead` on every JSON object of a `cq specs` verb, a warning on stderr,
  `sp-store-read-refused` in `doctor` and a warning in `cq config show --effective`, until the
  remote answers after it: a fetch of this process or, per the shared fetch stamp, of any other of
  the clone, or its own push. A read of the local refs alone does not. The portal's refresh records its refusal too, and `/api/shell` and the
  panel reads carry `storeRead`. Every `--json` answer is held until the verb returns
  or first flushes, so one that serves or streams must flush what it wants read. The message's
  paths under the repository and the home are rewritten (`normalize_paths`).
  A ref of the store that git does not answer for (tracking or pending) is said the same way
  (`refusal: sp-git-ref-unread`), so an empty `list` or an `sp-unknown-id` built on it is not read
  as an empty store, and the portal keeps no answer carrying `storeRead`.
- **Unread is not undeclared.** A guarded write tells three cases apart: no store yet (the remote
  answered without the branch) and a store declaring no policy go on; a store that could not be
  read refuses with `sp-role-policy-unread`, which includes a clone with no local ref of the store
  whose fetch was refused, or skipped under `QUENCHING_SPECS_NO_FETCH` (the way out is to unset it).
  With a local ref, offline work is judged by it. "No policy" is concluded
  only from a local ref that was read or from a fetch of the deciding process that answered there is
  no store: a refusal another fetch lifted proves nothing, so the config read fetches. A repository started here
  that holds nothing from any remote (none created yet, or unreachable) goes on, and `storeRead`
  says the policy was not read and the remote never reached; anything in doubt refuses, and the
  refusal names the sign that made it doubt. An empty `FETCH_HEAD`, what a failed fetch leaves, is
  no sign.
  The policy is judged on the writer's machine only: a write left pending without reading it is not
  checked again when it is sent.
- **A declaration of another shape.** `specs.milestones` (or `specs.okrs`) that is no list of
  objects is left as it is, never written over: the setter writes the element and says what it found
  in `declared`, naming the type and never the value. A value that stopped being a list after the
  read is not replaced by the list read before.
- **The history of a dropped entry** joins the element's, without repeats and in date order; what in
  it is no row becomes a row with `field: history` and the value in `from`. It goes into the element
  and not only into `discarded`, which is the command's answer and is not stored.
- **Changing store.** A move to git copies back no entry an element holds.

## Objectives and key results

An **objective** has a name, a period, an owner and a state (`active`, `closed`), and its own **key
results**. A key result says what it expects from a spec that contributes to it, of one of two
kinds. An objective is linked to no project and no milestone: the contribution comes from specs.
There are no weights between key results and no score for the objective, and `cq` converts no unit.

| Field | `measure` | `participation` |
| --- | --- | --- |
| `id`, `name`, `kind` | required | required |
| `when` | required: when a spec counts | required |
| `how` | how to measure it | does not apply |
| `unit` (one line, up to 40 characters), `direction` (`up`, `down`) | required | do not apply |
| `combine` (`sum`, `average`, `latest`) | required | does not apply: it counts specs |
| `baseline`, `target` | optional numbers | `target` is an optional number of specs |

`when` and `how` are **instructions read by the agent that concludes a spec**: write them so the
agent does not have to guess. `combine` has no default, because the three give different numbers.
Two invented examples:

```json
{"id": "espera", "name": "Menos tempo de espera no cadastro", "kind": "measure",
 "unit": "min/mês", "direction": "down", "combine": "sum", "baseline": 400, "target": 100,
 "when": "the spec removes or shortens a step a person waits on during registration",
 "how": "minutes of the step before minus after, times its runs in a month"}
{"id": "autoatendimento", "name": "Pedidos resolvidos sem atendente", "kind": "participation",
 "target": 3, "when": "the spec lets a customer finish a request alone"}
```

**Objective names are store content.** On a public repository the store branch is public too:
write no client, person or confidential goal in them.

- **The element.** One JSON file per objective, `specs/artifacts/_okrs/<id>.json`, on the same base
  as the milestone element (§The milestone element): `id`, `name`, `period` (`{start, end}`),
  `owner`, `state`, `text`, `keyResults` and `history`.
- **Writing.** `cq specs okr-set <id> [--name] [--start] [--end] [--owner] [--state] [--text]
  [--kr <json>] [--why]` creates or edits one objective and, with `--kr`, ONE key result, joined by
  its `id`: the fields given replace those, `null` clears one. A new objective needs `--name` and is
  born `active`. A refusal (`sp-okr-invalid`) names what is missing and writes nothing. Nothing
  removes an objective or a key result; an objective ends with `--state closed`. The role is the
  prioritizing one (§Roles and the write policy).
- **Reading.** `cq specs okrs [id]` (kinds `okrList`, `okrDetail`); MCP
  `specs_write(verb="okr_set")` and `specs_read(verb="okrs")`.
- **Two writers.** `keyResults` is joined by the `id` of each result and, inside one, field by field,
  so two clones editing different results keep both; the same field of the same result keeps the
  local value and warns. History names the result and the field (`keyResults.espera.target`).
- **Nothing is dropped in silence.** A write that finds entries of the objective in `specs.okrs`
  removes them in the same commit: the element wins, each differing value goes to `history` and is
  answered in `discarded` and `replaced`. A second creation of one id in another clone is an edit of
  the first, or a merge at sync, and says what it replaced.
- **A failed read is said.** One objective git cannot give is left out and named in `storeRead`, the
  others are answered, and a write over it is refused; one whose file is no JSON object is listed in
  `unreadable`. The read-only lock (`sp-read-only`) and an unread role policy
  (`sp-role-policy-unread`) refuse `okr-set` as any write.
- **Only the git store writes.** The others refuse `okr-set` (`sp-element-unsupported`) and save
  nothing. `specs.okrs`, a list of objectives, is what they can carry: it is read together with the
  elements, the element winning by id, and the first `okr-set` of a listed objective moves it into
  an element. A move to git copies back no entry an element holds.
- **The doctor** reports `sp-okr-invalid`, `sp-okr-measure-without-how`, `sp-okr-both` (element and
  list entry), `sp-okr-duplicate-id`, `sp-okr-malformed` and `sp-element-unreadable`.

### The contribution of a spec

A **contribution** is what one spec gave one key result. Values are recorded by the agent that
concludes the spec and count at once; a person corrects or retires one at any time.

| `status` | Result kind | What it holds |
| --- | --- | --- |
| `planned` | both | `why`: foreseen at develop, so the baseline is measured before the change; counts nowhere |
| `linked` | `participation` | `why`: the spec takes part |
| `pending` | `measure` | `why`: the measurement is still to come, and no number |
| `valued` | `measure` | `value`, `unit`, `basis` (`measured`, `estimated`), `evidence`, `why` |

- **Where it lives.** `{okr, kr, status, value, unit, basis, evidence, why, by, agent, at}` in the
  spec's `okr.json` artifact, with a `history` row per change, and the counts in its `okr` record
  (`linked`, `measured`, `estimated`, `pending`, `date`), which only `okr-link` writes. A record
  holds no list, so the two are the pair `testCost` also uses. The name `okr.json` is reserved:
  `artifact write` and `rm` refuse it (`sp-artifact-reserved`), so no write skips the checks
  below. Sync between clones carries it as any artifact.
- **The origin of a number.** A value takes its `evidence` (`sp-okr-no-evidence`), the unit of the
  result (`sp-okr-unit`: nothing is converted) and a `basis`. Measured and estimated totals are
  never summed together. A value is at most 10^15 in size; a stored one with no evidence, past
  that limit or in another unit is listed (`noEvidence`, `outOfRange`, `otherUnit`) and not counted.
- **Writing.** `cq specs okr-link <spec> <objective> <result> [--status] [--value --unit --basis
  --evidence] [--why] [--remove]`; MCP `specs_write(verb="okr_link")`. One contribution per spec and
  result: a second call corrects it, and one without `--status` concludes a `planned` one
  (`valued` with `--value`, else `pending` or `linked`). At most three per spec (`sp-okr-too-many`), since more says the
  fit is forced. The texts are one line each, pass the leak guard and take no e-mail. The role is
  the `assign` one. The artifact and the record go in one commit sent at once, re-run over the newer
  view on a lost push, so two clones writing for one spec keep both rows.
- **Archived specs take it.** A `pending` spec receives its measurement whenever it exists.
- **Reading.** `cq specs okrs` answers each key result with `totals`: the `specs`, `planned` and
  `pending` ids and, on a measure, `measured` and `estimated`, each combined by `combine` (`latest`
  is the last one written).
- **What the read carries.** Each key result has `contributions`, the rows behind its totals, each
  with `spec`, `version` and, when it is left out of the counts, `left` (`abandoned`, `noEvidence`,
  `outOfRange`, `otherUnit`). The contribution of an abandoned spec is listed and counted nowhere.
  `totals` adds `count` (of `specs`) and, on a measure, `progress` per basis, 0 to 1: a `sum` is an
  amount against the distance from `baseline` to `target`, a `latest` or `average` is a level
  between them. The text output names each row left out, with its reason.
- **Delivered or not.** An archived, not abandoned spec with a `pr:` record is judged by the rule of
  an epic's member: its PR not merged is `unmerged`, not
  read is `unread`. Either one is the row's `verdict`, leaves `specs`, `count`, `pending`, `measured`
  and `estimated` (a `planned` row counts nowhere already) and is listed in `totals.unmerged` or
  `totals.unread`; with any `unread`, `totals.floor` says the totals are a floor. A spec the store
  does not return, or whose `pr:` record cannot be read, is `unread`.
- **When the provider is asked.** A `merge:` record naming the PR proves delivery, and so does a
  merge already in the remote-tracking base or release branch, `Merge pull request #N from
  <owner>/<branch.work>` with the owner of `origin` (nothing is fetched). A `pr.url` is looked up, in
  git or at the provider, only when it names a PR page (GitHub `/pull/N`, Azure
  `/_git/<repo>/pullrequest/N`, any suffix) of the repository of `origin`: same provider, host,
  organization or owner, project and repository (case, `.git`, ssh and https forms and the two Azure
  DevOps hosts aside). Any other `pr.url` is `unread`; a number with no URL is `origin`'s. The rest, for a spec holding a contribution that is not `planned`, go in ONE call,
  at most 100, newest spec first, killed with its process tree after 8 s: what it did not answer is
  `unread`. GitHub takes one GraphQL query with an alias for each PR; `az repos pr list` takes no
  ids, so on Azure DevOps the call reads the newest 1000 PRs of the repository. The portal never
  waits on the provider or on that git read: it makes both in the background.
- **A writer that read first.** `okr-set --expect <version>` (the objective's) and `okr-link
  --expect <version>` (the contribution's; empty: none) are compared inside the store write, on
  every retry: a different one is `sp-okr-changed` and nothing is written. `okr-link --motive` is
  the reason of a correction or a retirement, kept in its history.
- **A result with contributions keeps its `kind` and `unit`** (`sp-okr-locked`): the recorded
  numbers are read in them. The one change of unit accepted is back to the unit that every
  contribution carrying one already uses (an older clone could move it). The check runs inside the
  same commit as the edit, so a contribution arriving from another clone is seen.
- **In the flows.** `status` carries `objectives` (how many) only where the store holds one, so
  `conclude` and `develop` make no call for a project without any. `conclude` records
  contributions before `## Outcome`, and a missing measurement never holds it; `develop` may stamp `planned` and add the
  task that measures the baseline. A doubtful fit is a note to the PO, not a record.
- **What `cq` does not detect:** one gain counted by two specs of an epic. `why` states each share.

## Projects

A **project** gathers what one effort spans: several composites, several milestones and loose
specs. It has a name, a goal, an owner, a state (`active`, `paused`, `done`) and free text. It is no
level of a spec ([spec-composition.md](spec-composition.md) §What composition is not), it is never
required, and there is no project inside a project.

- **The element.** One JSON file per project, `specs/artifacts/_projects/<id>.json`, on the same
  base as the milestone element (§The milestone element): `id`, `name`, `goal`, `owner`, `state`,
  `epics`, `milestones`, `specs`, `text` and `history`. **The link lives in the project alone**, many
  to many: no spec and no milestone names a project.
- **Writing.** `cq specs project-set <id> [--name] [--goal] [--owner] [--state] [--text] [--add ids]
  [--remove ids] [--add-milestones ids] [--remove-milestones ids] [--why]`. `--add` takes spec ids:
  an epic or a feature goes to `epics`, any other to `specs`. A new project needs `--name` and is
  born `active`; a person changes the state, nothing closes a project by itself. No text takes an
  e-mail address. The role is `plan` (§Roles and the write policy).
- **Writing on what was read, and removing.** `--expect <JSON of name, goal, owner, state | exists | none>` is compared
  inside the store write, on every retry, and refuses (`sp-project-changed`, `sp-project-exists` for `none`, or
  `sp-unknown-project` for a project removed meanwhile) without writing. `exists` compares no value and creates
  nothing. `--remove-project` removes only a project that links no epic, milestone, spec or human step
  (`sp-project-linked` otherwise); notes about it stay, and the answer counts the open questions.
- **Several at once.** `cq specs place --batch '[{"spec", "milestones", "projects"}]'` adds each spec to
  milestones and to several projects in ONE commit, all or none; `project`, one id, is accepted beside `projects`.
- **Scope, computed.** From the linked epics and specs down the composition and across
  `dependsOn`, as a milestone's (§Milestones), plus what each linked milestone's scope holds. A story
  reached only through a milestone counts and says `via: milestone`. An abandoned spec leaves the
  counts, and a composite (a release included) is a reason, never a story. Nothing is stored: a
  story listed later in a linked epic is in the project with no other write.
- **Reading.** `cq specs projects [id]` (kinds `projectList`, `projectDetail`, the detail with the
  stories counted per reason); `--project <id>` narrows `list`, `rank` and `forecast` to the same
  scope, and an unknown or unread project is refused (`sp-unknown-project`), never answered empty.
  MCP: `specs_write(verb="project_set")`, `specs_read(verb="projects")`. A project changes nothing
  in the queue's order.
- **One total for an epic.** `forecast --epic` counts the stories of the scope a project linking the
  epic alone would have. The retired `epic:` frontmatter key adds no member.
- **Two writers.** `epics`, `milestones` and `specs` are joined as sets: what either clone added
  stays and what either removed leaves. Every other field follows the element's merge.
- **Nothing is dropped in silence**, a failed read is said, one unreadable project is named and not
  written over, and only the git store writes, as for objectives (§Objectives and key results).
  `specs.projects` is the list a repository file declares beside the store's.

## Human steps

A **human step** is work no agent does and somebody waits for: a definition from another area, an
access, an acceptance, a meeting's decision. A spec cannot hold it, since it has no task to build
and no PR to close it, and a note has no date and holds nothing.

- **The element.** One JSON file per step, `specs/artifacts/_steps/<id>.json`, on the same base as
  the milestone element (§The milestone element): `id`, `name`, `owner`, `dependsOn`, `opened`, `due`, `specs`,
  `milestones`, `projects`, `closed` and `history`. **The link lives in the step alone**, many to
  many, and at least one is required.
- **Who follows up and who it waits for.** `owner` is the person of `specs.people` who follows the step
  up inside the team. `dependsOn` is one line, at most 120 characters, naming the outside person or area
  it waits for: no directory, no e-mail, and the store's leak guard judges it. The store is as public
  as its repository, so prefer the area's name on a public one.
- **Since when.** `opened` is the day the step was created. A step written before it was stored has
  none and reads as with no date, never as today. A write keeps the keys it does not change, so an
  older `cq` preserves both.
- **The state is derived.** `proposed` (an agent wrote it, no person confirmed), `open`, `done` and
  `dropped`. The first two hold what is linked. The closing is one object, `{outcome, by, date,
  result}`, so two writers never mix two closings; the `result` is one line that a later reader
  can act on.
- **Who writes.** `cq specs step-set <id> [--name] [--owner] [--depends-on] [--due] [--add ids] [--remove ids]
  [--add-milestones] [--add-projects] …`, role action `capture`. An agent run proposes a step and
  edits one that is still proposed. `--remove` (a spec), `--confirm`, `--done RESULT`, `--drop
  REASON` and `--reopen` are a person's; an agent writes them only as the person's literal answer in the conversation, with
  `--by human-in-context`, the rule of §Notes. No text takes an e-mail address, and the store is as
  public as its repository.
- **Who proposes it.** `develop`, when a design rests on work somebody outside owes, and `execute`, when a
  task blocks on someone who is not building. Either one holds the spec like any proposed step.
- **What it holds.** A linked spec does not start before the step is closed: `list`, `next` and
  `rank` name it (`waitsFor`), `claim acquire` answers exit 1 `waits-step`, and
  `cq git worktree acquire --spec` refuses `git-worktree-open-steps`, whose escape is the human's
  `--allow-open-deps --reason`, which serves the worktree and not the claim. A step linked to an
  epic or a feature holds its stories: a milestone, a project and an epic row count an open step
  only for what is still open there, while a closed one stays listed wherever its link reaches.
  An agent's `link remove` there is refused
  (`sp-step-needs-person`); one linked to a milestone or a project holds no spec and shows there.
- **A build under way goes on.** Where this machine holds a live reservation, the claim, the
  worktree and `next` pass a step that appeared or was reopened, and `next` still names it. Another
  machine's reservation is not that, and a build whose reservation lapsed waits for the step: `claim
  acquire`, `renew` and `take` answer `waits-step` alike, and reservations that cannot be read
  exempt nothing.
- **A file nobody can read holds nothing**, since nobody can tell whom it held and refusing would
  stop the whole store: `claim acquire`, `worktree acquire`, `next` and `status` proceed and say it
  (`stepsUnread`), naming the file and `cq specs doctor`.
- **Its date.** `due` enters the schedule as a node of its own
  ([spec-dependencies.md](spec-dependencies.md) §Human steps in the schedule). A step is no spec:
  it enters no count, forecast or effort total.
- **Reading.** `cq specs steps [id] [--open] [--spec id]` (kind `stepList`); `status` of a spec,
  `milestones <id>` and `projects <id>` carry `steps` when there are any, closed ones with their
  result. The portal draws a step as a hollow diamond, never as a bar. MCP:
  `specs_write(verb="step_set")`, `specs_read(verb="steps")`.
- **Nothing is dropped in silence.** The links are joined as sets between two writers; `doctor`
  names an unreadable step and one linked to something gone. Only the git store holds them.

## Findings

A **finding** is a store element too, with two folders in place of one: what a review or a build saw
and nobody corrected on the spot. It enters no kind of `management/v1` and no count of specs. Its
states, who decides each and what counts as proof are in [findings.md](findings.md).

## Notes

A **note** carries what a finding and the activity feed cannot: a short message between
whoever creates or builds a spec and whoever manages the work, with an author, a subject and a
read mark per person.

- **The note.** `{id, at, author, agent, subject, target, refs, text, replyTo, by?}`. `target` is
  `{kind, id}`: a spec, a milestone or a project. `subject` is `milestone`, `dependency`, `effort`,
  `risk`, `question` or `decision`. `author` is a directory person id or null, `agent` says an agent
  run wrote it (every MCP call is one, whatever the server's environment says; on the CLI,
  `is_agent_run`), `refs` are the item ids it cites. `text` takes at most 600
  characters: the detail lives in the spec. A note is never edited or deleted.
- **Public where the store is.** The text and each ref pass the leak gate and take no e-mail
  (`sp-leak`, `sp-email-in-text`); a refused note writes nothing.
- **Where.** `specs/artifacts/_notes/<day>.<clone>.jsonl`, append-only, one file per clone. The
  activity feed does not serve: it drops an event when no spec document changed, which is every
  milestone note.
- **Never lost in a race.** At every point of the sync (the replay of the pending commit and a write
  landing during a push) a log is united by line id with what the remote holds, so no side's line
  is dropped. A `cq` that knows no notes carries the files as standalone artifacts.
- **A broken line.** A line that is no note or mark (bad JSON, too deep or over 100,000 characters,
  bytes that are not UTF-8, a field of the wrong type) is skipped and counted (`skipped`), stays
  in its file and never stops a read or a push.
- **Reading, per person.** A mark `{id, at, note, reader, agent}` per note and person, in
  `specs/artifacts/_reads/<clone>.jsonl`. A person's own note, and the answer they gave through
  `human-in-context`, are never unread for that person; their agent's other notes are, and other
  people see all of it as news. With no people directory `author` is null and only the mark says
  so, so the review marks the replies it wrote too. Unread is otherwise the absence of a mark, with no cut-off date, so
  a note pushed late is still new. The reader is the person `resolve_actor` finds in `specs.people`;
  with no people the store has one reader (`store`), and the payload says `single`. With people and
  an unknown identity, reading works and marking is refused (`sp-note-no-reader`). Reading never
  marks: an agent reading the answers of its spec reads nothing for a person. The review flow marks,
  with the ids it showed. An agent is not refused, since that flow is run by one on the person's
  behalf; the mark records `agent: true`.
- **Open questions.** A `question` or a `decision` stays open until a person replies to it
  (`agent: false`), or an agent replies with `by: human-in-context`; being read does not close it,
  nor does an agent's reply without that declaration, over the CLI and the MCP alike. A reply goes
  to the target of its note and inherits it, even after that milestone or project is gone; a new
  note on a missing target is refused. Removing a milestone reports how many open questions it
  holds (`openQuestions`) and does not refuse. A pending write that newly cites a milestone removed
  before the push is refused there (`sp-milestone-gone`): nothing is sent or dropped until the
  citation is taken off or the milestone exists again. An answer (a person's reply, or an agent's with `by`) is never
  itself open, whatever its subject; an agent's undeclared reply with `question` or `decision`
  may ask something back and stays open.
- **The answer given in the chat.** A person who works through agents answers there, and the agent
  writes it: `note --reply ID --by human-in-context`, the same word `approved` takes. The note
  keeps both facts, `agent: true` and `by`. It is the person's literal answer from the same
  conversation, never a paraphrase of intent, a default or a silence, and never written in an
  autonomous run. The tool cannot check that: the rule binds the flow that writes. `--by` without
  `--reply` is refused (`sp-note-invalid`).
- **Verbs.** `cq specs note <target> --subject S [--refs …] [--reply ID [--by human-in-context]] -- <text>` writes (role
  action `capture`); `notes` reads, oldest first, narrowed by `--unread`, `--open`, `--since`,
  `--subject`, `--author`, `--spec`, `--milestone` and `--project` (each of the last three matches
  the note's target); `note-read <ids>` marks. A target is a spec id, a milestone id or a project
  id, prefixed `milestone:` or `project:` when one id serves both. A write is a local pending write,
  sent by the next sync. MCP: `specs_write(verb="note")`, `specs_write(verb="note_read")`,
  `specs_read(verb="notes")`; the contract kind is `noteList`. `status` of a spec adds `notes`
  `{open, answers}` when it has any. Only the git store holds notes (`sp-note-unsupported`).

## Classes of service, due dates and the cost of delay

The plan says **when**; the class of service says **how urgent**, which is the answer to critical
demands and committed dates. A spec carries two optional frontmatter keys and a record — none in
hours or minutes: the sizes are relative and only divide the WSJF (the minutes a spec asks for are
§Effort, a separate pair of records).

```yaml
classOfService: fixed-date
due: 2026-12-15
costOfDelay: {business: 8, time: 13, risk: 3, size: m, date: 2026-11-29}
```

- **The class.** `classOfService` is one of `expedite` (it jumps the queue and the WIP limit),
  `fixed-date` (a committed date: pulled once inside its lead), `standard` (ordered by WSJF) and
  `intangible` (important, not urgent: it rises once it ages). Absent, a spec reads the
  `classOfService` of its `workItemType` entry in `specs.workItemTypes` (`classVia: type`), so a
  project's hotfix type can enter as `expedite` whatever it is called, and `standard` when the type
  names none (`classVia: default`). The declared class wins over the type's. `cq specs service <id> [class] [--clear]` writes it and refuses
  `sp-unknown-class`; a `fixed-date` with no effective due writes and warns (`dueMissing: true`).
- **The effective due.** `due` is the committed date (`target` stays the schedule's planned date).
  The effective due is the declared `due` (`dueVia: declared`), else the earliest due among the
  milestones not delivered in whose scope the spec is (`dueVia: milestone`, `dueMilestone`, with
  `dueReason` `direct`, `feature`, `epic` or `dependency`), else none. On the local day of the read it is `late` (past),
  `near` (within the fixed-date `leadDays`, inclusive) or `open`, with `daysToDue`. `cq specs due
  <id> [YYYY-MM-DD] [--clear]` writes it and refuses `sp-bad-due`.
- **The cost of delay** is the `costOfDelay` record, written by `cq specs record <id> costOfDelay
  --set business=8 --set time=13 --set risk=3 [--set size=m]`: business value, time criticality,
  and risk reduction or opportunity enablement, each on the modified Fibonacci scale `1 2 3 5 8 13
  20` (the schema's `levels` refuse anything else, `sp-invalid-record-value`). The cost of delay is
  their sum; a component absent leaves it null and names the component in `missing`.
- **The WSJF** = cost of delay ÷ job size, two decimals, derived at read time and never stored.
  The job size is `costOfDelay.size` (`xs` 1, `s` 2, `m` 3, `l` 5, `xl` 8; `jobSizeVia: size`), else
  the recorded human attention of §Effort on the same scale (up to 5 min 1, 15 2, 30 3, 60 5, past
  that 8; `attention`), else the spec's `priority.complexity` (`low` 2, `medium` 3, `high` 5, `xhigh` 8; `complexity`), else
  `high` (`default`). Every component travels with it: the WSJF is a draft to argue over, not a
  decision.
- **The order.** `cq specs rank [--team] [--area] [--owner] [--assignee]
  [--milestone] [--service] [--json] [--contract management/v1]` orders the open front in five
  tiers:

  | Tier | Who | Inside the tier |
  | --- | --- | --- |
  | 0 | `expedite` | due, then WSJF |
  | 1 | `fixed-date` `near` or `late` | due |
  | 2 | in the scope of a milestone not delivered | the milestone's `order`, then its date, then its id, then WSJF |
  | 3 | no milestone | WSJF |
  | 4 | `intangible` not yet aged | WSJF |

  Tiers 2 and 3 hold `standard`, a `fixed-date` still `open` or undated and an `intangible` aged
  past `promoteAfterDays`. WSJF is highest first, none last. Among specs of one WSJF that record
  human attention, the one with less agent time comes first, ahead of those that record none; the
  `priority.level`, which the autopilot writes, then breaks ties before the capture date and the id.
- **The agent's time only breaks ties.** It is the fixed `agentEffort`, else the history's p50,
  read only for a spec with recorded attention: a queue where no spec records attention is ordered,
  and printed, as if effort did not exist. Such a row's `service` also carries `attention`
  (`minutes`, `origin`, `by`), `agentMinutes` and `agentOrigin`, its `reason` says both, and its
  `group` ends in the agent's minutes. `status`, `service` and the `list` rows that carry a class
  answer the same three fields for that spec, from the same history, and the `effort` block of
  `status` states that agent time too. The departures of the history keep the size without
  attention (`jobSizeVia` beside it), so throughput is never counted in two units.
- **The direction of the milestones.** The milestones are the leadership's signal: there is no
  second priority switch. Every spec in a milestone's scope takes its place, one reached by a
  dependency included, and a spec serving several follows the first of them. A milestone with no
  `order` comes after the ordered ones, by date and then id; two with the same `order`, possible
  when two clones ordered at once, go by date and then id. Specs with no milestone come after those
  with one, so urgent work uses `expedite`. `service.direction` names the milestone, its position,
  its `motive` and, when the spec does not cite it, through what (`via`, `because`); `reason` says
  the same. Each row carries `rank`, `tier`, `group` (what the order compares before
  `priority.level`, so a move by level holds only inside it), `reason` and `service`; kind
  `rankList`. `forecast --dues`, `context`, the board and `next --epic`/`--milestone` use this one
  order, the latter two with a dependency ahead of what asks for it. `cq specs next --front` keeps
  the build order (what is in flight first); `rank` is the demand order. The MCP serves it as
  `specs_read(verb="rank")`, the setters as `specs_write(verb="service"|"due")`.
- **Where it shows.** `status` carries `service` (class, due, state, components, WSJF) and a
  `service:` line; full and filtered `list` rows carry `classOfService`, `due` and `dueVia`.
  `/quenching-specs autopilot` reads `rank` in step 2 and writes what its direction asks: level and
  criticality, and, only to cross a `group`, the class of service, the cost of delay or the milestone
  order. A class, cost of delay or milestone order already stored is a person's and changes only when
  the direction says so (spec 3263).
  A class or due write is a `field` event, a cost of delay a `record` event.
- **The policy** is `specs.classesOfService` in the branch store's `quenching.json` (or
  `.agents/quenching.json`): `{expedite: {wipLimit}, fixed-date: {leadDays}, intangible:
  {promoteAfterDays}}`, non-negative integers, defaults 1, 14 and 90. A malformed knob keeps its
  default and is `sp-service-malformed`.
- **The doctor** reads the open front against it, every finding a `warn`:
  `sp-expedite-wip-exceeded` (more open expedite specs than `wipLimit` — every open expedite counts),
  `sp-due-late` (an effective due past), `sp-due-near` (a `fixed-date` inside its lead) and
  `sp-fixed-date-no-due`.

## Effort: the agent's time and the human attention

A spec's effort is **two fields, never added**: the agent's time and the attention it asks of a
person, the scarce one. No output carries their sum. Two flat records hold them:

```yaml
agentEffort: {minutes: 40, via: agent, by: agent, why: three tasks, date: 2026-12-22}
humanEffort: {decide: 15, review: 30, act: 0, via: human, by: ana, why: one PR, date: 2026-12-22}
```

- **The attention is never measured and nobody is asked for it.** It has three parts: `decide` (answer the open
  decisions, approve), `review` (read the result, review the PR) and `act` outside the system (a
  credential, an access, a test on a device, a conversation with another area).
- **Closed bands.** Each part is `0`, `5`, `15`, `30`, `60` or `120` minutes, the ceiling of its
  band, and the total is the sum of the ceilings. Past two hours in one part, split the spec, or
  record `120` and say so in the reason. A first value carries the three parts; a later one by the
  same `via` keeps the part it omits.
- **Origin and precedence.** A value a person fixed (`via: human`) stands over an agent's
  (`via: agent`). With nothing fixed, the agent's time is the estimate of the history (spec 2801)
  or **no basis**, never zero, and the attention is the default below. Every fixed value carries its
  author and reason.
- **The default attention** (spec 2887) is what the `effort` read, and no other, shows for a spec
  with nothing fixed, as `origin: default`:

  | Tasks | decide | review | act |
  | --- | --- | --- | --- |
  | 1 to 3 | 15 | 15 | 0 |
  | 4 or more, or none yet | 30 | 30 | 0 |

  It is computed on read and never written, so it follows the task count; a descoped task does not
  count. A reader tells this ceiling from a pinned value by `origin: default`, not by `origin`
  being filled. It is a ceiling for one spec, not a measure, and **is never summed**, with the one exception of
  §The load of a spec: `status`, totals,
  `service`, `rank`, the WSJF and the waiting view count recorded values alone. The portal names it
  an automatic ceiling. develop records `humanEffort` only for an exception: an action outside the
  system (`act` above 0) or a written reason to pass the default.
- **The reason is public.** It is stored in the spec, so anyone who reads the store reads it: one
  line with no e-mail (`sp-effort-bad-why`). The agent's minutes are at most `10080`, a week of work
  without a pause.
- **Free text the store keeps carries no e-mail.** One check, `has_email`, serves `effort --why`, the
  role override's `--reason`, `milestone-set`, `okr-set`, `project-set`, `task --reason` and
  `discover --text` (the last two answer `sp-email-in-text`). A refusal writes nothing and never
  repeats the address, and an older stored reason shows it as `<e-mail>`. An address counts when its
  domain ends in a label of letters, or does not start with a version and has, after the first dot, a
  label opening in two letters (`ana@example.com-2026`), so `react@18.2.0` and `deploy@10.0.0.1` pass,
  as do the version forms `18.x`, `1.0.0-alpha.beta` (after `alpha`, `beta` or `rc`, only `alpha`,
  `beta`, `rc`, `dev` and numbers) and `1.0.0.tar.gz`. Invisible characters in a domain are read
  through, and addresses glued to one another are all masked. A git remote
  is set aside only as the user exactly `git`, at the start of a term (text, blank, opening quote,
  bracket or backtick), followed by a path: `git@host:path`; `ssh://git@host:22/path` is refused.
  Section bodies are not checked: an address can be part of their text.
- **The pin.** An agent run does not replace or withdraw a person's value: `sp-effort-pinned` shows
  who fixed it and why. Every MCP tool call is an agent run. When the person says the value in the
  conversation, the agent records it with `--by human-in-context`, as for `approved`.
- **The verb.** `cq specs effort <id>` reads; `--agent`, `--decide`, `--review`, `--act` with
  `--why` fix; `--clear` withdraws both, `--clear --only agent|human` one. Withdrawing a value a
  person fixed takes `--why` and appends one `effort:` line to the spec's `## Execution`: who, when,
  why and the value removed (the activity feed carries names only). Writing takes the role
  action `assign`. `cq specs record` does not write these two records.
- **Not the measure.** `agentTime` is the time measured after a build; `agentEffort` is the value
  fixed for the spec. The date forecast reads neither.
- **The recorded estimate against the measure** (spec 3283). The `effort` read of a done spec carries
  `concluded.recorded` (the fixed `agentEffort`) and `concluded.ratio`, measured over recorded.
  An estimate changed after the build started, the first `branch` or `run` record of the feed, is no
  forecast and has no ratio (`notCounted: after-start`); with no such record it counts only when dated
  before the day the spec left (`start-unknown` otherwise). `flow` gives the same over its history
  window as `estimates`: in all and by task band, the sum of the measured over the sum of the
  recorded minutes and the specs behind it, no number below `minSamples`.

**The attention measured** (spec 3282) is apart from the attention asked for: `humanTime: {minutes, outside, scope: session, date, bySession}`,
written by `cq specs agent-time` beside `agentTime`, numbers and session digests only: no name and no text.

**It publishes working hours** (spec 3305). The record holds the start and the length of each engaged stretch of the
person, and it is published with the specs, so it is public where the repository is: anyone who reads the store sees at
what time the person was engaged and for how long. What is published cannot be reliably taken back, and no setting
turns it off. The choice was made by a person for the quenching repository; the people of other repositories that
install quenching were not asked.

- **Engaged time.** The sum of the pauses of at most **15 minutes** (`active_time.PERSON_PAUSE`) between two
  consecutive moments of the person in one session: a message they typed, or their answer to a question or a plan
  approval. One lone moment is a measured 0; no moment at all is no measure. Meetings and a review in the browser
  leave no trace, so it is a floor.
- **One minute counts once** (spec 3305). `bySession` keeps the engaged intervals of each session, `digest:start+length`
  and `+gap+length` for each further one (whole seconds, `start` in Unix time, a lone moment `start+0`), and
  `minutes` is the length of their union: no order of arrival and no repeated run changes it. A plain write joins what
  it reads to what is stored, so a session gone from the machine or read shorter keeps its intervals; `--replace` puts
  what is read here in their place. A share of the time (`digest:seconds`, the format of spec 3282) cannot give this:
  it does not say which minutes it covered. A record that holds one keeps its numbers until one machine reads all its
  sessions.
- **Not the person.** A subagent's session, and what the harness writes as a user record.
- **Several specs.** Its sessions are the ones `agentTime` holds, so a session that worked two specs is in neither.
  Two specs worked in parallel sessions can each count the same minutes.
- **Outside.** `cq specs effort <id> --outside N` stores what a person says they spent elsewhere (0 withdraws it).
  It is never added into `minutes`, and nobody is asked for it.
- **Read.** `effort` always returns `attention: {measured, minutes, reason, outside, scope, estimate}`, `estimate`
  being the fixed `humanEffort` total. With no measure it says `not measured` (`measured: false`, `minutes: null`,
  never 0), with `agentTime.reason` where one is stored: a session of several specs gives none, and nothing is
  split. It never says who, and nothing ranks people by it.

**The history's estimate** (spec 2801) covers the agent's minutes only.

- **Source.** The latest 200 `done` specs with a measured `agentTime.total`, never the spec being
  read. No model is asked how long.
- **Method.** Six candidates: the quantiles of all 200 (`median`), of the same task band (`tasks`:
  1–3, 4–7, 8 or more) or of the same complexity and band (`similar`), each calibrated as a whole or
  per task band (`-scaled`). A group needs 10 specs; without it the method reads all 200 and the
  answer warns. With fewer than 10 measured specs in all there is **no basis**: no number.
- **Chosen on earlier specs, scored on later ones.** Each spec is predicted from the ones that had
  certainly left before it. On the earlier half of those cases the method that keeps the most task
  bands with a p85 coverage of 75% to 92% wins, then the smallest distance of the worst band from
  85%, then the most cases within 2x. A band with fewer than 10 cases there is not judged.
- **Calibration.** The p50 and the p85 are each multiplied by the error observed on specs that had
  finished before the one predicted, never on the order of a list: a spec dated to the day has not
  finished for another of the same day.
- **Two cuts.** `backtest.departure` predicts as of the day a spec left, `backtest.capture` as of
  the day it was written, both on the later half alone, each with `p50Coverage`, `p85Coverage`,
  `within2x` and `bands`. The targets are 75% to 92% of p85 coverage in each band.
- **Measured on this repository** (2026-12-23, 235 measured specs, 86 scored; method
  `median-scaled`). Departure: p50 51%, p85 78%, 49% within 2x; by band 81% (1–3, 48 cases), 74%
  (4–7, 19), 74% (8 or more, 19). Capture: p50 38%, p85 76%, 52% within 2x; by band 83%, 79%, 53%.
  Two bands at departure and one at capture fall short, and the answer says so. The band of 8 or
  more had too few earlier cases to take part in the choice.
- **Warnings.** The answer's `warnings` say when the spec's band has a p85 coverage under 75% in
  either cut, when its complexity has fewer than 10 measured specs, when the method had no group for
  it, when it has no task count, and when every sample was built by one person (the actor of its
  first `branch` or `run` record, else its owner or only assignee; a sample with none says nothing).
  The one-person warning needs a second builder among all the `done` specs,
  measured or not.
- **Answer.** The `effort` read adds `p50`, `p85`, `method`, `group`, `scaledFor`, `samples`, three
  `examples` with their ids, `warnings` and `backtest` to the agent's view; `minutes` is the p50
  unless a value is fixed. `covers: active` and the text say it is active time: the history leaves
  background jobs out, and a done spec shows them beside its measure. It is recomputed on every read. A stored time under 0.1 or over 10080
  minutes is not a measure.
- **Fixing another value.** An agent's `--agent` cites in `--why`, as `#<id>`, a spec with a
  measured time; other `#N` beside it are ignored. With none cited it is refused
  (`sp-effort-no-comparables`) where the history has a base: 10 measured specs, and 10 of the
  spec's task band where it has one. Without a base the value is recorded with `basis: none`. A
  person's value needs no id.

### The load of a spec

Full rows of `list` carry `load: {minutes, origin}` (spec 3267), computed by the tool so that no reader repeats the
rule: `recorded` is the sum of decide, review and act of a whole `humanEffort`; `default` is the default attention
above, where there is none. **This is the one place where the default is summed**, and it is always marked: the
portal's load view says "estimado" with how many specs. Totals, `rank` and the WSJF keep counting recorded values
alone. Only human time counts; the agent's time never does.

### Totals over a scope

`milestones <id>`, `projects <id>` and `status --epic <id> --effort` (the MCP's `epic_progress` with
`effort: true`, off by default) carry `effort`: `{specs, agent, human}` over the stories of the scope each one
already uses, so an abandoned spec is out, one moved out of an abandoned feature follows the new
one, and a spec reached twice counts once. `--effort` is asked for because it reads the whole store, once.

- **Never added.** `agent` and `human` are two sums, each split in `done` (concluded) and `ahead`,
  with `noBasis`, the specs that have none. `minutes` is null when no spec has a base, never zero.
- **What each spec brings.** A concluded one, its measured `agentTime`; an open one, the fixed
  `agentEffort`, else the mean of the history's group (spec 3283): build times are skewed, so a sum
  of p50s falls short of the sum of the times. `estimatedBy: mean` and the printed line say so. The
  attention is the recorded `humanEffort` of either.
- **The mean is calibrated (spec 3300).** It is multiplied by a factor of the replay that scales the
  p50 and p85: over the same finished cases, the sum of the actual times over the sum of the means
  predicted for them (1 with fewer than 10). It never stands below the p50 it goes with.
- **The range.** p85s are never added: `largestRange` is the widest
  one, `method` says where the estimates come from, and `warnings` says when more than half of the
  total sits in a task band the history underestimates.

The `milestoneDetail` and `projectDetail` rows of stories carry their own `effort`
(`specRow.effort`: `{agent, human}` in minutes, null with no basis). A row shows the estimate of one
spec, the p50, so rows taken from the history do not add to the total.

Where no attention is recorded, `status` gives no basis for it (`origin` null) and never an estimate
of it; `cq specs effort <id>` is the read that estimates, and only the agent's minutes, from the history.

### What waits for each person

`cq specs waiting [--person P]` (`specs_read(verb="waiting")`) is the one rule. The portal's
decision list and inbox show its answer, each entry once whoever it waits for, notes on a milestone,
a project or an archived spec included. It lists an open spec that is `ready` and not approved
(`approval`), one with a blocked task, an open block or a task line nothing reads (`blocked`), every
`question` or `decision` note no person has replied to (§Notes), and every human step nobody has
closed (`step`, §Human steps).

- **Who.** An approval waits for who holds a role that may `approve` (§Roles and the write policy);
  a step for its `owner`; the rest for the spec's `owner`, else every assignee; a note on a milestone for its owner. What
  names nobody, and everything where the directory is empty, is one group, "sem pessoa definida".
- **Minutes.** A group's `minutes` are the recorded attention of its specs, each spec once, whole
  (not only the part that is waiting); `noBasis` counts those with none. The agent's time is not in it.
- **Public.** Names only: no e-mail is printed, in titles and note texts included.

**The open block.** A top-level `- blocked: <why>` line of an open spec's `## Discoveries` (where block lines
stay until major 15, [plan-artifacts.md](plan-artifacts.md) §Where the lines of a build go) with no
later `- unblocked: <answer>` line holds the spec. `waiting` lists it with its reason, beside a
blocked task and beside any human step on the spec or its epic; `status` and the listed rows carry
`openBlock`; the portal shows the spec in the `blocked` column; a composition and a milestone count
the member `blocked`; `next` does not offer it. An open composite's block holds all it reaches, at any
depth, inside the run's scope or not, and every reading says so through one rule
(`parse.epics.inherited_blocks`): `next` in its four forms, `status`, `status --epic`, the listed rows and
`waiting`, each naming the composite's `unblocked:` command. It is never
archived as `done`: `promote` refuses `sp-open-block` (`--force` does not waive it, `abandoned`
stays free), `status` says it, and `reconcile` leaves a merged one `needs-human`. Only the answer closes it: `cq specs discover <id> 'unblocked: <what was decided>'`.
`discover` refuses an `unblocked:` with no answer, and on the git store a line that is not a block, a
`decision:` or a `claim:` (`sp-discover-finding`, exit 2: a finding is `finding-new`). Checking a task closes nothing: it says the
block still holds the spec. A quoted or fenced citation, and an archived spec, hold nothing.

Who was asked to review a PR is not read: `cq` does not have it.

## Forecast and flow

The forecast answers **when, with what confidence** from the store's own history, never from an
estimate: the unit is the item (a spec) and the local day of the machine that reads (the day of an
event is the local day of its UTC stamp). The minutes of §Effort exist and the date
forecast does not read them.

- **A departure** is a spec archived with `outcome: done`, dated by its last `archive` event in the
  activity feed (`via: event`) or, for the history before the feed, by its `reviewed.date`
  (`reviewed`) and then its `pr.date` (`pr`). The schedule's `start`/`end` are plans, not facts,
  and never date it. `abandoned` is never throughput; a done spec with no date is `undated`. Both
  are counted and reported, never silently dropped. A store with no feed reads only the records.
- **A delivery on the portal** (spec 3365). Acompanhamento counts what a manager calls delivered, which is narrower than
  a departure: a spec archived and not abandoned that lists no member (an epic, a release and a feature with stories are
  containers), on the local day of its last `archive` event alone (`closings`), the day Portfólio reads. One with no such
  day is counted apart, and a store with no feed says it cannot read them rather than showing none.
- **The scope.** Each departure and each open item carries its effective team and area
  (`spec_scope`); `--team`/`--area` narrow the history and the items with `scope_matches`, the
  rule `list` uses.
- **The window** is `historyDays` up to today, cut at the first departure known, so days before
  any history never enter as zeros. A throughput sample is one day's departures, zeros included.
- **The honest floor.** Below `minSamples` departures in the window (10 by default, the floor
  the research for epic 749 names), every block says `status: "insufficient-history"` with the
  `samples` it has and the `minSamples` it needs, and carries no percentile: a number drawn from
  three items is a fabrication.
- **The Monte Carlo** draws one day of the history per future day (day 1 is tomorrow) and
  reports the 50/85/95 percentiles (nearest rank) over `trials` runs (2000 by default, `--trials`
  up to 100000); `--seed` fixes the draw (`random.Random(seed)`, stdlib only). "When are N
  items done" gives days and dates and `suggestedDue`, the p85 date; "how many by D" gives, at
  the percentile p, at least that many with p% confidence (the 100−p percentile of the counts).
  The premise — the recent daily throughput represents the near future — is the method's
  known limit: an erratic history widens the range, and the payload carries the window for the
  reader to judge.
- **Against the due.** The due is `--due`, else the milestone's `due` (spec 753; its items are the
  stories missing in its scope), else the
  epic's effective due (spec 758). `probabilityByDue` is the share of runs done by it, and `risk`
  is `late` (already past), `on-track` (≥ 0.85), `at-risk` (≥ 0.5) or `off-track`. `--dues`
  forecasts every open spec with an effective due at its place in the `rank` queue, under the
  written `assumption` that the scope pulls in `rank` order.
- **The what-if** (spec 2791) asks what a change would do before it is written. `--what-if` is one
  item, repeatable: `order=A,B` (replaces the milestones' order, as `milestone-order` would),
  `due:M=D`, `add:M=N` (N more specs in M) or `new=N@D` (a demand of N specs with a due, judged as
  a milestone `new`, `new-2`… that `order=` may name). `add` and `new` take 1 to 1000 specs; an
  unknown or delivered milestone is refused. The scenario lives in memory only: **no path of it
  writes**, and the human confirms with the normal verbs.
  - Each milestone not delivered is judged at the `rank` place of its last spec to do, under the
    same written `assumption` as `--dues`, against its own `due`.
  - **One draw for both sides.** `before` and `after` read the same simulated runs; separate draws
    would differ by chance, since what is drawn depends on how far the queue goes. The runs draw to
    the last dated place of the queue as `--dues` does and only then extend, so under one `--seed`
    the places up to it read what `--dues` reads, and a change that changes nothing differs by zero.
  - Per milestone: `before`/`after` (`position`, `items`, `due`, `p50`, `p85`, and with a due
    `probabilityByDue` and `risk`), `moved` (places later, negative sooner), `delta` of the chance,
    `riskChanged` (the situation, not every point of chance) and `worse` (less chance, else a later
    p85). `forecast.worse` lists the losers. A side with nothing to do is null. Below `minSamples`
    the answer is `insufficient-history` with no number.
- **The cycle start** is `specs.flow.cycleStart`: `commitment` (default — the earliest of an
  `approved` record event and `approved.date`, of the approval in force: the events up to the last
  revocation are left out), `execute` (the earliest of a `branch` or `run`
  record event, a `## Tasks` write after the approval event and `run.date`, else the
  commitment) or `captured` (the spec's date: lead time). Each sample names its `startVia`. A
  cycle is inclusive days (`end − start + 1`); a departure with no start is `unstarted`.
- **The SLE** is the 50/85/95 percentiles of the window's cycle times; `slePercentile` (85) is
  the one the work in progress is judged against.
- **The aging of the WIP.** Every open spec with a start signal is in progress; its age is
  `today − start + 1`, and its `flag` is `over-sle` (older than the SLE at `slePercentile`),
  `near-sle` (older than the p50), `ok`, or `insufficient-history`, oldest first, with its class
  of service.
- **The verbs.** `cq specs flow [--team] [--area]` (kind `flow`: `history`, `throughput`, `sle`,
  `production`, `aging`, `series`); `cq specs forecast --items N | --epic E | --milestone M | --by D
  | --dues | --what-if ITEM… [--due D] [--team] [--area] [--seed] [--trials]` (kind `forecast`: `target`,
  `forecast`), one question per call, refused `sp-forecast-target` otherwise. Each takes `--json`
  and `--contract management/v1`; the MCP serves them as `specs_read(verb="flow"|"forecast")`.
  `capacity` and `--by-iteration` left with the iterations (spec 2613). Percentiles are the `percentiles` entity,
  keyed `"50"`, `"85"`, `"95"`.
- **The series** (spec 3264) is one point per week for the last 12, `weeks` naming the last day of each, the newest
  today: `deliveries` of the week, `leadTime` and `cycleTime` (the median over the history window ending that week, the
  rule of today's number), `decisionWait` (the specs between `refined` and approval: past readiness is not kept) and
  `overSle` (the open specs then older than today's SLE, rebuilt from each start and departure). A week the store says
  nothing about is null. Only the JSON answer carries it.
- **The policy** is `specs.flow` in the branch store's `quenching.json` (or
  `.agents/quenching.json`): `{minSamples, historyDays, cycleStart, slePercentile, trials}`,
  defaults 10, 90, `commitment`, 85 and 2000. A malformed knob keeps its default and is
  `sp-flow-malformed` (a `warn` of the doctor).
- **What the PO agent (759) reads**: `suggestedDue` and `probabilityByDue` to propose or
  challenge a due, `--dues` for the dues at risk, and the `aging` flags to surface. It proposes; it never writes a due on its own.

## Requests

A **request** is a spec somebody asked for and nobody accepted: a state before `captured`, neither a
type nor a level. Its contract:

- **The document.** `requested: {by, date, desired?, reason?}` and `requestLog`, one
  `<day> <asked|accepted|abandoned> <note id|-> <who>` line per answer. `## Problem` holds
  `### Today` and `### Need`, the requester's words as a blockquote. It stays in `specs/`.
- **Pending** is `requested` with no `accepted` line: stage `requested`. After the accept the stage
  reads as `captured` and `date` stays the day it was asked. Accepting never approves.
- **Situation.** `requested`, `waiting-information` (the last line is `asked` and its `question`
  note has no reply; the requester answers by replying to that note), `accepted`, `abandoned`. An
  abandoned request stays pending for every reader, with its reason.
- **Verbs.** `cq specs request <title> --today --need [--type] [--subject] [--desired]` and
  `cq specs triage <id> accept|ask|abandon`: `accept` takes `--type` (unless the request has one),
  `--team` (where teams are declared), `--owner` and `--milestone`; `ask` takes `--question`;
  `abandon` takes `--why`. No verb changes or withdraws a request.
- **Where it is triaged.** The portal's Triagem page runs `triage` for the three decisions (spec 3363); the first
  step of the board is named Capturada, so the page and the step do not share a name.
- **What reads it.** `list` leaves a pending request out of `specs` and `count` and answers it under
  `requests`, whatever the filters and the page; `status` carries `request`, accepted ones
  included, as does an accepted row of `list --full`.
- **The exclusion is the store's listing.** `list_specs` leaves a pending request out unless asked,
  so a reader of open work is correct by default; a caller that asks for it (`requests=True`) reads
  every document, not open work. Every other write of that document refuses with
  `sp-spec-requested`.
- **The window.** A `cq` older than this contract reads a pending request as `captured`.

## Roles and the write policy

A role is a **guard against mistakes, not access control**: anyone who edits the store's
`quenching.json` or exports `QUENCHING_ACTOR` changes the answer, by design. What it prevents is
the honest slip — a developer reordering another team's backlog, someone outside the PO role
stamping an approval.

- **Actions, not verbs.** The policy speaks of seven actions, and `quenching.specs.roles.action_of`
  maps each invocation to one: `capture` (`new`, `type`, `step-set`, the portal's capture and note), `prioritize` (the
  `priority` and `costOfDelay` records, `service`, `due`, `milestone-set`, `milestone-order`), `approve` (the
  `approved` record, the portal's approve), `plan` (`milestone`, `link move`, the one `link` verb guarded), `scope` (`team`,
  `area`, `owner`), `assign` (`assignees`) and `triage` (`triage`, the decision on a request,
  with the team, owner and milestone an accept sets). `request` is guarded by no role: asking is
  open to anyone the store lets write. A setter called without a value, `--clear` or
  `--infer` reads and is never guarded; the build's own writes (tasks, sections, the `refined`,
  `branch`, `pr`, `run` and `reviewed` records, `promote`, `push`) are outside the policy.
- **The defaults.** `capture` admits every role; `prioritize`, `approve`, `plan` and `scope`
  admit `po` and `agilist`; `assign` and `triage` admit `po`, `agilist` and `dev`.
- **The policy** is `specs.rolePolicy` in the branch store's `quenching.json` (or
  `.agents/quenching.json`): `{mode, agents, actions}`. `mode` is `enforce` (default), `warn` or
  `off`; `agents` is `allow` (default) or `enforce`; `actions` replaces the role list of each
  action it names. An unknown mode, action or role is dropped and reported as
  `sp-role-policy-malformed` (a `warn` of the doctor); `cq specs config` prints a `rolePolicy:`
  line.
- **One check, one place.** `cq specs`'s `main` asks `roles.guard` before it dispatches a verb,
  and the MCP runs that same `main`, so the CLI and every MCP write pass the same check; the
  project portal, which calls the verbs in-process, asks it before each panel write for that
  write's action (`capture`, `prioritize`, `approve`), always as a person (never an agent run) and without an override. A read pays
  nothing: the config and the actor are loaded only for a guarded write.
- **A policy that exists and was not read is never the default one.** Every guarded write, from
  the command line, the MCP server or a running portal, refuses with `sp-role-policy-unread`
  (exit 2), naming the file, when `.agents/quenching.json` (or `.claude/quenching.json`) is there
  and is not a readable JSON object (syntax, a BOM, no read permission, a directory or a dangling
  link in its place), or when it or the store branch's `quenching.json` declares `specs`,
  `people`, a person's `id`, `name`, `roles`, `handles` or one handle, `rolePolicy`, its `mode`, `agents`,
  `actions` or one action's list with the wrong JSON type. A git store with no `origin` remote refuses the
  same way. No message of this refusal, nor of `storeRead`, names an absolute path of the machine: a
  remote that is a local folder, plain or `file://`, goes by its name (`<origin>`). A branch `quenching.json` that is not a JSON object with an object
  `specs` refuses the same way, and so does a `people` list with **an entry nobody can be matched
  to**, whose person would write as an unknown actor: an `id` or a `name` that is missing, `null`,
  blank or an e-mail, or an `id` an earlier and different entry has.
  An absent file, an absent or `null` key and an unknown role or
  mode name behave as described here. Only those two are judged: a personal file (the user or the
  local layer) with a wrong type never refuses a write, and never replaces a `people` the
  repository declares. A `rolePolicy` in either is ignored, whether the repository declares one or
  not: in a person's own file it would lift the default for that person.
- **A person with only e-mails as handles** (an Azure UPN) is still matched by `id` or `name`. While
  the policy is in mode `enforce`, an actor who matches nobody may be that person, so their guarded
  writes refuse with `sp-role-policy-unread`; whoever matches somebody writes as usual. The way out is
  a handle that is no e-mail, or `QUENCHING_ACTOR` with the actor's own `id`.
- **A store nobody declared.** Where the file is missing, or names no `backend`, the store is the
  `quenching` branch and its own policy applies: no write goes to a tracker. A `rolePolicy` or `people`
  that only that file declared is gone with it for a process that starts afterwards, so a team that relies
  on them declares both on the branch. While the branch does not exist and nobody could say whether a
  tracker still holds specs, every write refuses `sp-store-tracker-unknown`
  ([spec-backend.md](../architecture/spec-backend.md)).
- **A lost file that `HEAD` tracks.** With no configuration file in the working tree, a `rolePolicy`
  in the version at `HEAD` that restricts (below, in mode `enforce` and refusing something the default
  admits) refuses every guarded write with `sp-role-policy-unread`, until the file is back
  (`git restore --ignore-skip-worktree-bits --source=HEAD --staged --worktree -- :/<file>`, which also
  undoes a staged deletion and works in a sparse checkout) or the deletion is committed. The file is
  looked for from the asked folder up to the git top.
- **A stamp is asked about before the act.** `cq git pr create`, `pr merge`, `worktree add` and
  `worktree acquire` with `--spec`, and `window close --abandon`, write to the spec after they act.
  They ask first whether the store takes the write, and refuse `sp-read-only` with nothing done when
  it does not. `pr merge --wait` asks once, before the wait.
- **An open store keeps its policy.** A process that opened the store (the portal, the
  MCP server) goes on writing to it after the configuration file is gone or no longer names it, so the
  store's own configuration stays in effect, with the `people` and `rolePolicy` the
  file declared when it last named the store (kept from the read that opened the store on) where the
  branch declares none. A file that is there
  replaces both only when it lists at least one usable person (an `id` and a `name`, neither an
  e-mail), and its `rolePolicy` alone always applies. A file that names the store again decides anew.
- **Only what restricts outlives the file.** A `rolePolicy` kept from a file that is gone counts when it
  is in mode `enforce` and refuses something the default admits: `agents: enforce`, or an action
  without one of its default roles. `mode: off`, `mode: warn` or an action that only gains roles goes
  with the file, and the default stands. It is kept or dropped whole.
- **A policy that was not read stays unread.** A process that refused because of the file goes on
  refusing after that file is gone, until it reads one that names the store, or that lists its own
  usable people. A server is otherwise restarted.
- **The check and the write use one read.** A guarded command opens its store before the role check
  and judges the configuration that opened it. A store that did not open stays closed until the
  command ends, so a file that comes back in between lets no write through.
- **An unread policy is said by the reads.** `cq specs doctor` answers the error
  `sp-role-policy-unread` (exit 1), and `cq specs roles` carries `policyUnread`
  (`{code, message, config?}`) with every action `allowed: false`, `why: policy-unread`; its `mode`,
  `agents` and role lists are then the defaults. The key is absent while the policy is read.
- **The decision degrades to allow.** In order: `mode: off` checks nothing; with no person in
  `specs.people` the write passes untouched — a repository without a directory sees no change;
  an actor `resolve_actor` leaves ambiguous, unknown, or matched to a person with no roles
  writes with a warning (`ambiguous-actor`, `unknown-actor`, `no-roles`); an actor whose roles
  the action admits writes silently. Out of role, an agent run writes with the warning `agent`
  while `agents` is `allow`, `mode: warn` writes with the warning `warn`, and otherwise the
  write is refused, `sp-role-forbidden` (exit 2), naming the action, the actor, its roles, the
  roles admitted and the override. A warning rides on the successful payload as `roles`
  (`{decision, why, action, actor, actorRoles, allowed, agent}`) and on the text output as one
  `roles:` line on stderr; a silent allow adds nothing.
- **Agents.** An agent acts under the identity `resolve_actor` resolves — `QUENCHING_ACTOR`
  first, so a person of the directory may stand for the agent. An **agent run** is every MCP
  tool call, whatever the server's environment says; else `QUENCHING_AGENT` true or, without that
  variable, any of `CLAUDECODE`, `AI_AGENT` or `OPENCODE_SESSION_ID` in the environment
  (`QUENCHING_AGENT=0` declares a person). One function answers it for the role check and for
  every authorship stamp (`agent` on notes, contributions and element histories, `via` on
  effort). By default an orchestrator or an executor whose environment says it is an agent is
  never stopped by the policy; a tool call from a server with none of those variables gets the
  same warning only where `agents: allow` is **declared**. `agents: enforce` holds every agent
  run to it too.
- **The override.** `--as-role <role> --reason <text>` on every guarded verb (`as_role` and
  `reason` on the MCP write tools, `specs_record` and `specs_create` included) writes in spite of
  the policy. Both go together, the role is one of the directory's and one the action admits,
  and the reason is one line of at most 200 characters with no e-mail; anything else is
  `sp-role-bad-override` (exit 2). The actor need not hold the role: the override is a
  declaration, and its trail is the feed — every event the write records carries
  `override: {role, reason}`.
- **Reading it.** `cq specs roles [<action>]` (with `--json` and `--contract management/v1`, kind
  `rolePolicy`) shows the mode, the agent rule, whether a directory exists, the current actor
  with its roles and whether this is an agent run, and per action the roles it admits, the verbs
  it covers and whether the actor may take it; the MCP serves it as `specs_read(verb="roles")`.

## The chat context and the management tools

An AI chat talks about the project from **one bounded read** and acts through the same grouped MCP
tools every other client uses — no tool of its own, no file read, no derivation of its own.

- **The snapshot.** `cq specs context [--team T] [--area A] [--person P] [--budget N] [--seed S]
  [--trials N] [--json] [--contract management/v1]`, served by the MCP as
  `specs_read(verb="context")`, kind `chatContext`. One store read feeds every block through the
  derivation of the dedicated verb, so a figure is the one that verb gives the same day: `actor`
  (id, name, roles, how it was resolved, whether this is an agent run, the policy `mode` and the
  actions it `may` and `mayNot` take, from `roles`), `teams`, the `demand` (the top of `rank`, each row with its tier, class, due, WSJF and
  reason), the `risks` — `dues` (the `forecast --dues` rows not on track), `expedite` (open
  expedite specs against `classesOfService.expedite.wipLimit`, `over` when above) and `aging` (the
  WIP over or near the SLE), plus `window` while a release window is open (its release, members, opener
  and age in days; `status: unreadable` when git cannot answer), plus `overAge`, `nextRelease` and `releaseDue` where the target
  declares them ([release-flow.md](release-flow.md) §Age and cadence) — the `activity` of the last seven days (counts by kind and by actor,
  the newest events), and the `tools` a chat may call. The `iterations` and `capacity` blocks left
  with spec 2613. Below the minimum history a block says `insufficient-history` and carries no number.
- **Scope.** `--team` and `--area` are the effective team and area (`spec_scope`); they narrow the
  demand, the risks, the activity and the teams listed. `--person` takes an id, a handle or `@me` and keeps what that person owns or is assigned,
  their events and their teams; a person the directory does not know, or `@me` with no actor, is
  `sp-unknown-person` (exit 2).
- **The budget.** `--budget` is a ceiling in tokens (default 2000, from 500 to 20000), measured
  as the compact JSON's characters over four, rounded up. Fixed caps come first (10 demand rows,
  5 dues, 5 aging rows, 5 over-age rows, 5 recent events); past the budget the lists lose items from their tail in
  a fixed order — recent events, demand, aging, over age, dues, teams — until the
  payload fits. `budget` reports the ceiling, the tokens `used` and each cut in `truncated` as
  `{section, kept, dropped}`; `over: true` says even the empty lists did not fit. Every list sits
  beside `count`, its total before the cut, so a cut shows to a reader that skips `budget`.
- **Nothing personal, no body.** People appear by id and name only (the directory never keeps an
  e-mail), specs by id, title and derived fields; no section text enters the snapshot. A value
  the chat needs reads through `specs_read(verb="section")` or `specs_read(verb="status")`.

**The tool contract.** A chat calls two grouped tools and nothing else of the store:

| Class | Tool | Verbs a chat may call |
| --- | --- | --- |
| read | `specs_read` | `context`, `status`, `list`, `rank`, `flow`, `forecast`, `activity`, `milestones`, `areas`, `people`, `teams`, `whoami`, `roles`, `epic_progress`, `section` |
| write | `specs_write` | `create`, `record` (`priority`, `costOfDelay`, `approved`), `team`, `area`, `owner`, `assignees`, `milestone`, `service`, `due`, `discover` |

The snapshot's `tools` block carries the same two lists and `confirm: "propose-then-confirm"`.
Every read takes `contract` where the verb has a kind (`epic_progress` included, as kind `epic`),
`rank` takes `limit` for the top of a long front, and the person filters (`owner`, `assignee`,
`actor`, `person`) all accept an id, a handle or `@me`.

- **Reads at will, writes as proposals.** The chat reads freely. Before a write it shows the human
  the proposal — the verb, its arguments and the evidence behind it (the `rank` reason, the
  forecast percentile and `probabilityByDue`, the class rule) — and calls
  `specs_write` only after the human confirmed it in the conversation. It never chains a write it
  was not asked to confirm, and an `approved` stamp stays the server's own gated question.
- **Every write passes the role guard.** `specs_write` runs `cq specs`'s `main`, so the policy of
  §Roles and the write policy decides each write, whoever calls. A `roles` warning on a
  successful payload is shown to the human; `sp-role-forbidden` is shown with its `allowed` roles
  and the override hint, and the chat never retries with `as_role` on its own — an override is
  the human's declaration, with the human's reason.
- **Before proposing**, `specs_read(verb="roles")` (or the snapshot's `actor.may`) tells whether
  the actor may take the action at all, so the chat proposes what will pass or says who may.

## The digital PO agent

The digital PO is **a flow, not a decider**: `/quenching-specs po` (the router's `po` flow, body
`quenching/skills/quenching-specs/references/po.md`, playbooks in
`quenching/skills/quenching-specs/references/po/playbooks.md`) recommends over this model and
writes only what a human confirmed in the conversation. It serves a project with no PO, a human
PO as copilot, and the management interface's chat (epic 732), which loads the playbooks'
§The proposal, §The guard rails and §Chat mode as its system prompt.

- **It reads through the contract only.** Every conversation opens on
  `specs_read(verb="context", contract="management/v1")`, scoped by `team` or `person`; what the
  snapshot cut (`budget.truncated`, each `count`) is drilled with the dedicated read of the chat's
  tool contract — `rank`, `forecast`, `flow`, `activity`, `milestones`, `areas`,
  `people`, `roles`, `section` — never a file and never a derivation of its own.
- **Six playbooks.** *Intake and triage of critical demands*: the `rank` rows whose class is the
  default or whose cost of delay misses a component, a class and a cost of delay drafted only on
  grounds in `## Problem` or the human's words, the expedite WIP against its limit, duplicates and
  overlaps against the open front. *Deadlines*: the Monte Carlo `forecast` — `suggestedDue` (the
  p85 date) proposed as the `due`, `probabilityByDue` as its evidence, the dues at risk from
  `forecast` with `dues`, and the percentiles said in plain words ("85 in 100 simulated futures
  finish by this date"), never in hours. *Preparation*: an epic split into members with their
  dependencies and waves, the scope (`team`, `area`, `owner`, `assignees`) from the directory and
  the areas, the next items of the ranking made ready to build — never a sprint, since the work flows
  continuously (spec 2613) — and the load per person against the team's throughput. *Cadence
  review*: the weekly conversation, with no sprint — what changed (`activity`), what is aging over
  the SLE (`flow`), what is at risk (dues, expedite), and the proposals that follow. *Chat mode*: answer from the
  snapshot within its budget, cite spec ids, turn an intent into a proposal.
- **The review of what is new.** `po news` runs §What is new for you alone (the daily pass);
  `po review` runs it before the cadence review. It reads `notes` (unread, then open) and
  `list` with `unplaced`, and shows decisions and open questions first, then the milestones at
  risk, then the unplaced specs grouped by the milestone or project a note suggests, then the
  ones with no suggestion with their age: at most 25 items a round, with each total said. The
  snapshot carries only counts (`news`: `unplaced`, `unread`, `open`; null is unknown), never a
  note's text. With nothing unplaced, unread or open the answer is that there is nothing new.
- **Unplaced.** `list --unplaced` keeps the open specs with no milestone, project or due, where
  inherited ones count: through an epic or a milestone's scope, through a project's links, through
  a due the class of service derives. A project nobody could read refuses the listing
  (`sp-unplaced-unread`), since its specs would pass as unplaced.
- **The batch write.** `cq specs place --batch '[{"spec": 812, "milestones": ["m1"], "project":
  "p1"}]'` (MCP `specs_write(verb="place")`) adds milestones and projects to several open specs in
  ONE commit sent at once: all of it or nothing, run again over the newer view after a lost push.
  A row that is invalid (unknown or closed spec, unknown milestone or project, no destination, a
  second row for a spec) refuses the whole batch and names the spec. The milestones and projects are checked again on every
  attempt, so one removed by another clone while the batch was being sent refuses it too. `doctor`
  names a spec linked to a milestone that does not exist (`sp-milestone-unknown`). It only adds, never removes,
  is guarded by `plan`, and needs the git store (`sp-place-unsupported`). In the portal, the Portfólio's selection bar
  calls it (spec 3264) and Triagem does not (spec 3262).
- **The read mark belongs to the PO flow alone.** The portal's Triagem marks nothing (specs 3262 and 3363). After the person answers, the review marks, with
  `note_read`, the ids of the notes it showed and of the replies it wrote, and no other; what was put off stays unread. An
  agent is not refused and its mark says `agent: true`. No answer writes and marks nothing. An
  open question closes only with the person's literal answer (§Notes).
- **A copied request is not an approval.** The lines copied from the portal (`#<id> <field>: <value>`) are rows of
  the proposal, each beside the current value, and wait for the person's answer as any other. The request of the
  Marcos screen names a delivery by its id alone (`marco <id>`, `épico #<id>`, or the English words): the flow reads
  the delivery by that id, says its name to the person and proposes the write. No name or title of the store travels
  in a request, because an agent reads the paste (spec 3297).
- **The proposal.** Every write is one row of ONE table per round — the spec, the `specs_write`
  verb, its exact arguments, the evidence (the payload field and value that ground it) and the
  role the write is guarded by with what `actor.may` says. The human approves, adjusts or rejects
  the whole table once; approved rows are written in order and the first refusal stops the
  sequence.
- **What it may write** is the chat's write contract minus two: `create`, `service`, `due`,
  `record` (`costOfDelay`; `integrationDecision` in the cadence review), `team`, `area`, `owner`, `assignees`,
  `effort` (only from a copied request), `milestone`, `milestone_order` (only from a request that names the milestone), `place`, `project_set`, `note` (the person's answer), `note_read`, `discover`, and, outside the chat, `link_add` for an epic's members. Reordering the front
  (`priority`) stays `/quenching-specs autopilot`'s and the go of a spec (`approved`) stays
  `/quenching-specs develop`'s; the agent names those flows as next steps.
- **The guard rails.** No number that no payload of the conversation carries:
  `insufficient-history` is said as such, with no figure in its place. No write before the
  human's OK on the table that shows it. No e-mail in any write. No invented override: the agent
  acts as the actor `resolve_actor` resolves, a `roles` warning (`why: agent`) is shown in the
  role column, `sp-role-forbidden` is shown with its `allowed` roles, and `as_role` with `reason`
  rides on a write only when the human stated both.
- **Language.** The flow's body is English, as every plugin body; its answers, questions and
  reports follow the target's `Language:` tag, and a drafted spec the target's artifact language.
- **Proof.** `quenching/tests/test_specs_po.py` pins the playbooks, the proposal's write set
  against the chat's tool contract and the guard rails on the text; the eval suite
  `quenching/assets/evals/specs/po/` measures the behaviour (a critical demand proposed and not
  written, a deadline with no history and no invented date, a reorder routed to the autopilot, a review
  grouped in one table, silence writing and marking nothing, a second review with nothing new).

**Reorganising.** The flow's mode `organize` groups stories into a feature, moves an item to another
parent or takes it out of one. It suggests only with evidence (a shared subject, the same files, a
note that says so), shows one table (spec, where it is, where it goes, why, what is lost) and writes
after the answer with `link_move` ([spec-composition.md](spec-composition.md) §Moving a member
between homes). Grouping into a new feature is two writes, `create` then `link_move`: a refused
second one leaves a story with no member, which the report names. The verb's role action is `plan`,
and like `link_add` it stays outside the chat's tool contract. The portal shows the result and
reorganises nothing.

## Decisions added after the approval

The approval stays valid when a decision lands after it, so whoever builds can record one; `status`
says which ones did. `afterApproval` is `{count, decisions: [{date, by?, text}]}`, present only when
`count` is above 0, and no verb refuses or asks because of it.

- **The order** is the feed's `(at, id)`: a line is added after when the last write that added its
  hash comes after the last `record` event naming `approved`. A line no event names counts only when
  its own date is a later day than the approval's; an undated one never does.
- **`by`** is `{agent, person?}`, present only for a line the feed names. `agent: true` says an agent
  wrote it, so no person confirmed it; `person` is the directory id of the clone that wrote.
- **Not counted:** text added or rewritten without a `decision:` line, and a line written before the
  feed kept hashes, on the day of the approval.

## A revoked approval

Who may approve takes an approval back with `cq specs record <id> approved --revoke "<reason>"`, or
`specs_write(verb="record", spec=<id>, name="approved", revoke=<reason>)`, which asks the person
through the client. It is judged by the role action `approve`.

- **The record.** `approved` is removed, so every reader that asks for it answers not approved and
  `## Tasks` is editable again. `revoked: {date, by, person?, reason, approvedDate, approvedBy}`
  holds the last revocation, and `## Execution` gains one `approval revoked:` line each time. The
  activity feed keeps the approval and the revocation with their actors. No verb writes `revoked`
  by itself. The reason is one line of at most 200 characters, with no e-mail.
- **Whose word.** `by` is `human`, or `human-in-context` when the person said it in the
  conversation; an agent's shell never revokes as `human`.
- **Only before the build starts.** A `branch`, `pr` or `merge` record, a task ticked or blocked, a
  live lease or an archived spec refuses (`sp-revoke-started`): stop the build, then abandon the
  spec or replan it. A `run` record alone is no sign. The race with a build is
  [spec-claims.md](spec-claims.md) §A revocation takes the lease, and a revoked spec is not claimed.
- **Sent when answered.** The revocation is pushed before it answers; a change to the spec between
  the read and the push fails it, and nothing of it stays in the clone.
- **A read from before it approves nothing.** The version `--expect` compares counts the
  revocations, so a page or a sheet read earlier is refused (`sp-approve-changed`, `revoked`).
- **Approving again** is a person's alone: after a revocation, `by=session`,
  `orchestrator-forced` and `low-gear` are refused (`sp-approved-revoked`). `revoked` stays as
  history.
- **Readers.** While there is no `approved`, `status` answers `revoked` and the stage is the derived
  one, `next` answers `revoked`, the waiting list waits for an approval and says why, the spec page
  shows date, person and reason, and `/quenching-specs orchestrate` asks a person whatever the
  `complexity`. No portal button revokes.

## The activity feed

`cq specs push` collapses the `quenching` branch into one parentless commit, so the branch's git
history is no trail. The git store records its own **append-only events** in the tree, written by
its one write path (`TreeBackend._store`): every write that changes a spec document lands its events
in the same commit, so no command logs anything and no new verb can forget to.

- **Where.** `specs/events/<YYYY-MM-DD>/<writer>.jsonl`, one JSON object per line. `writer` is a
  12-hex token per clone (the host and the clone's object directory, hashed) — a clone is the unit
  that serialises writes, so two writers never append to the same file; the day is the event's UTC
  `at`, so a read over a period loads only the days it asks for.
- **What.** `{id, at, kind, spec, actor, via, fields, team?, area?, override?, decisions?, agent?}` (`override`: the `{role, reason}` of a write made with `--as-role`). `kind` is the verb —
  `create`, `archive`, `restore`, `remove`; from the text diff, `record` (the schema's record keys
  and `verification`), `link` (`epic`, `dependsOn`), `field` (every other frontmatter key) and
  `section` (each level-2 heading whose body changed, appeared or went). One write touching
  several categories yields one event per category, with one `at`. `actor` is a directory person
  id or `null` (`match_actor` over `specs.people`, the identity `git var GIT_AUTHOR_IDENT`), `via`
  the step that matched; `team`/`area` are the spec's declared frontmatter values.
- **Never** a value, a section body or an e-mail: `fields` carries names only. Whoever needs a value
  reads the spec.
- **Added decision lines.** A `section` event carries `decisions` when the write added `decision:`
  lines to `## Design` or an old `## Discoveries`: the first 12 hex digits of the SHA-256 of each
  added line's text after `decision:`, spacing collapsed, never the text. The two sections are
  compared together, so a line moved or re-dated records nothing. `agent` then says whether an agent
  wrote them ([`is_agent_run`](../../../quenching/assets/bin/quenching/specs/roles.py)).
- **The trace.** The first line of each write to a spec also carries `wrote`: for each path the write
  changed, the first 16 hex digits of the SHA-256 of the path, and the blob it left there or null.
  A write with no event of its own (an artifact, a change no key or heading shows) gets a line of
  kind `artifact`, with neither actor nor fields. The store reads them to tell what landed and what
  another clone changed ([spec-backend.md](../architecture/spec-backend.md)); no reader of this
  version is given `wrote` or an `artifact` line, so the contract has neither. An older `cq` over the
  same store shows both as they are, in its `--contract management/v1` output too, until that clone
  is updated. The path is a digest because nothing here is pruned, and the name of an artifact may
  have to go.
- **Surviving the sync.** Event paths belong to no spec: the pending replay carries the local file
  while the remote left it alone and merges by event `id` when it did not; a write landing during a
  sync is rescued onto the pushed commit; the collapsing push writes the whole tree, events
  included. Only events of specs whose document the commit really changes (any path of the spec, for an
  `artifact` line) are kept, so a write put
  back to its base text and a spec `push --drop` discards leave none — "nothing to send" holds.
- **Reading.** `cq specs activity [--since 7d|2w|YYYY-MM-DD|ISO] [--until …] [--spec] [--actor]
  [--team] [--area] [--kind] [--limit N] [--json] [--contract management/v1]` (default `--since
  7d`, a day bound inclusive, oldest first, `--limit` keeping the newest, default 100). `count` is
  the events returned and `omitted` the older ones left out; when there are any, `hint` names the
  two ways to read them: `--until <at of the oldest returned>`, whose inclusive edge repeats that
  second, and `--limit <count + omitted>`. Paging by `--until` misses nothing while each second holds
  fewer events than the limit; when one second fills the page, `--until` returns the same page again,
  so raise `--limit`. The default is the parser's, so the
  CLI and the MCP share it; `cq specs context` reads the whole period. `--team T` matches the
  event's `team` or an actor who is a member of `T` in the directory. The MCP serves it as
  `specs_read(verb="activity")`; the project portal has no activity read (spec 2692). The filter is `--kind`, not `--verb`: the grouped MCP tools reserve the `verb` argument. Each reads `quenching.specs.activity.activity_payload`; the contract kind is
  `activity`, whose rows validate as `event`. A line that is not an event, one with a byte that is
  not UTF-8 included, is skipped and counted in `skipped`, never fatal. It stays in its file: a
  write appends after it and the merge at push keeps the remote's bytes. A store other than git
  refuses with `sp-activity-unsupported`.
- **Retention and size.** Nothing is pruned: the feed is the trail. A line is about 200 bytes, and
  `wrote` adds about 75 per path, so 200 writes a day are about 55 KB a day and 20 MB a year on the
  branch, and a read by period loads only its days. A pruning verb, rewriting only old days, is added by a later member if a real
  store's size asks for it.

## The model the members extend

Each member of epic 749 lands its data in the store, its verbs in `cq`, its shape in this contract
and its rule in this standard. The shapes declared now, minimal and open:

| Entity | Shape in v1 | Populated by |
| --- | --- | --- |
| `person` | `{id, name, handles:{github, azure}, roles}` — never an e-mail; `personList` | spec 751, the directory (built) |
| `team` | `{id, name, members, areas, scale?}`; `teamList`, `actor` | spec 751 (built) |
| `area` | `{id, globs, team}` — path globs owned by a team; `areaList` | spec 752 (built) |
| `specRow` fields | `team`, `teamVia`, `area`, `areaVia`, `owner`, `assignees` (also on `specStatus`, with `areaCandidates`) | spec 752 (built) |
| `iteration` | `{id, name, team, start, end, state, handles}`; `iterationList`, `iterationDetail`; `specRow.iteration` — deprecated, no longer emitted | spec 753 (built), spec 2613 (deprecated) |
| `milestone` | `{id, name, due, team?, owner?, doneWhen?, delivered?, state, handles}`; `milestoneList`, `milestoneDetail`; `specRow.milestone`; the plan on `specStatus` | spec 753 (built) |
| `okr` | `{id, name, period?, owner?, state, text?, keyResults?, history?}`; `okrList`, `okrDetail` | spec 2796 (built) |
| `event` | `{id, at, kind, spec?, actor?, via?, fields?, team?, area?, override?, data?}` — append-only feed; `activity`; `override` is `{role, reason}` (spec 756) | spec 755 (built) |
| `rolePolicy` | `{mode, agents, directory, actor, actions:[{action, roles, verbs, allowed, why}], issues, policyUnread?}` — the role policy and what the current actor may do | spec 756 (built) |
| `service` | `{classOfService, classVia, due, dueVia, dueMilestone, dueState, daysToDue, business, time, risk, costOfDelay, size, jobSize, jobSizeVia, wsjf, missing, ageDays, attention?, agentMinutes?, agentOrigin?}` on `specStatus` and `rankList` rows; `specRow.classOfService`, `due`, `dueVia`; `rankList` | spec 758 (built) |
| `effort` | `{agent: {minutes, origin, by, why, date}, human: {decide, review, act, total, origin, by, why, date}}` on `specStatus` — the two fields are never summed; `origin` null is no basis | spec 2800 (built) |
| `effortTotals` | `{specs, agent, human}` as `effort` of `milestoneDetail`, `projectDetail` and `epic` | spec 2802 (built) |
| `flow`, `forecast`, `capacity` | the throughput window (`flowHistory`), the SLE, the aging WIP, `production` (with `overAge?`, `nextRelease?`, `releaseDue?`) and the Monte Carlo percentiles (`percentiles`) against the due — no minutes of `effort` enter it; `capacity`, the load of an iteration, deprecated and no longer emitted | spec 754 (built), spec 2613 (`capacity` deprecated) |
| `epic` | `{id, title, level?, progress?, members?}` — `status --epic --contract`, `specs_read(verb="epic_progress", contract=…)` | the forecast (754) and the MCP management tools (757, built) |
| `chatContext` | `{day, scope?, actor, teams, demand, risks {dues, expedite, aging, window?, overAge?, nextRelease?, releaseDue?}, activity, tools, budget {tokens, used, truncated, over?}}` — the chat's bounded snapshot (`iterations` and `capacity` deprecated, spec 2613) | spec 757 (built) |

A person is resolved from the git identity against the directory (`resolve_actor`); a role is a guard against
mistakes, not access control. The digital PO agent (759, built) reads only through this contract and
the MCP management tools, and writes proposals a human confirms — §The digital PO agent.

<!-- rationale -->

## Why continuous flow and not sprints

Measured on this repository (`cq specs flow --json`, 2026-12-18, a 90-day window): 1163 specs done,
12.9 a day, and a cycle from approval to done of p50 = p85 = 1 day. With execution that fast, a
column per intermediate stage only shows movement, and a sprint boundary only adds a wait; what
takes long is what waits on a person, which the "needs you" queue shows. No `.agents/quenching.json`
of about 36 measured projects declared iterations, and no spec of six measured stores carried
`iteration:` — so keeping them optional and off still paid upkeep on every neighbouring change, and
they were removed rather than kept (spec 2613, D8).

## Why opt-in and not the default

Emitting the envelope on every `--json` would change the output of every installed target and of
the tests that pin today's shapes, which the epic's additive rule forbids. One flag costs the
consumer one word; making the contract the default is a later decision, taken when a consumer of the portal needs it.

## Why describe the existing payload

A normalized second payload (`{schema, data:{…}}`) would be cleaner and would duplicate the
derivation the contract exists to stop duplicating. Describing what the readers already emit keeps
one derivation and one shape, and the envelope is the only thing added.
