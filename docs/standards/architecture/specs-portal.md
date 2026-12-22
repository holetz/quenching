---
type: standard
title: The specs portal reads one store and widens nothing without a decision
description: The local spec portal (cq specs serve) reads only the specs store open_backend reads, exposes a fixed set of GET and POST routes plus, under --chat, a read-only claude -p chat polled by job, keeps its loopback, token, Host/Origin and CSP guarantees, builds every node with textContent, carries the design system's tokens verbatim in a delimited block pinned by test, reuses cockpit UX patterns but never its code, shows the spec-runner's run record on the card, and redeploys the surface with every change
resource: quenching/assets/bin/quenching/specs/portal.py, quenching/assets/bin/quenching/specs/chat.py, quenching/assets/portal/**, quenching/assets/bin/quenching/portal/**, quenching/assets/bin/quenching/specs/store_loan.py, quenching/assets/bin/quenching/common/loopback.py, quenching/assets/bin/quenching/common/lent.py, quenching/assets/bin/quenching/session/portal.py
tags: [architecture, portal, specs, security, ux]
timestamp: 2026-12-21
audience: both
authority: current
source: specs 1769, 1812, 1814, 1815, 1816, 2127, 2139, 2140, 2142, 1020213, 2160, 744, 2546, 2554, 2558, 2572, 2573, 2576, 2578, 2613 and 2691–2692; owner decisions B-O1–B-O4 of epics 1768 and 1810, D1 A of 2026-10-30 and D4 of epic 732
maintainer: quenching
---

# The specs portal reads one store and widens nothing without a decision

<!-- rules -->

`cq specs serve` is a local portal over the specs store, and `cq portal serve` is the project
portal: the shell of panels ported from bricksmith over the store of the current project (§The project
portal). During epic 2689 the two coexist; the routes, interface and UX sections below describe
`cq specs serve` until its retirement. This standard is the contract any change
to `portal.py` or `assets/portal/**` is reviewed against. It describes what exists and fixes the
limits; it does not prescribe layout.

## Read scope

The portal reads exactly what `open_backend` reads, through the same layer the CLI uses. Nothing
else is read: no `~/.claude`, no other file tree, no `gh` call on a read (`derive_epic` runs without
`pr_states`). A change that needs data outside the store is not a portal change until a human
decides it.

The one exception is the live Claude Code sessions, and only when the portal was started with
`--sessions` (off by default). Then, and only on `GET /api/sessions`, it reads
`<claude root>/sessions/*.json` (`QUENCHING_CLAUDE_ROOT`, else `~/.claude`) and the tail of each
live session's transcript, through `quenching.session.live.read_live`, keeping only the sessions
whose `cwd` lies inside a worktree of this repository (`quenching.session.worktrees.list_worktrees`).
It never opens a `*.key` file and never returns `messagingSocketPath`, a `pid`, a `tool_result` or
a raw tool `input`. Without the flag, nothing under `~/.claude` is read and the reader is not
lent; the session code is loaded with the rest at start (§A deploy under an open portal), and
loading reads nothing. `specs/portal.py` never imports `quenching.session`: the reader is lent to it.
`cq` declares the loan in its `LOANS` table (`specs` borrows `specs.portal.sessions` from
`quenching.session.portal`) and registers it at dispatch, through `quenching.common.lent.lend`,
only when the module carrying the session package is enabled; the portal calls
`borrow(SESSIONS)`, which imports the lender only then. A new cross-pillar capability takes the
same route, never a direct import: the `portal` pillar borrows only `portal.store`
(`quenching.specs.store_loan`) under `LOANS["portal"]`, and `cq portal serve` refuses
(`portal-no-store`, exit 2) when it is not lent. Where the session package
is absent, nothing is lent and `--sessions` is refused (`sp-portal-sessions-unavailable`) before a
socket opens.

The second exception is the chat, and only when the portal was started with `--chat` (off by
default). Then `POST /api/chat` starts one child process, `claude -p`, whose `cwd` is a worktree of
this project; that process reads files of that worktree with `Read`, `Grep` and `Glob` and nothing
else (§Security guarantees). The portal itself still reads only the store: it reads the child's
stdout, never the files the child opened. `specs/portal.py` imports `quenching.specs.chat`, which
imports only the standard library, so the reader copy keeps carrying only `common` and `specs`.
Without the flag no process is started and both chat routes are a 404.

## The one interface

`cq specs serve`, opened in the browser (`--open`, or the printed URL), is the only interface of
configuration and board until epic 2689 moves its panels to `cq portal serve` (§The project portal):
the board, the ranking, Decidir, epics, Gantt and sessions live in the page,
and the **Configuração** page (`#/settings`, §The new interface) edits every key of the registry
through `POST /api/settings`, which runs `cq config set|unset` in process with a preview and a
confirmation. No other editor exists, and `cq config set` stays the only writer behind it. The
portal runs on demand from the CLI; nothing starts it by itself, and no daemon or service keeps it
alive.

## The project portal

`cq portal serve [--host] [--port] [--read-only] [--open] [--json]` serves the repository holding the
current directory (`find_repo_root`). It reads the store in process through the module `cq` lends
as `portal.store` (`specs/store_loan.py`: `open_store`, `writes_blocked`, `guard`), so
`quenching/portal/` never imports `specs`. There is no registry, no project selector, no `/p/<name>`
prefix, no `/api/events` stream and no discovery file: the multi-project central server, `cq portal
add|remove|list|recent|info|bench`, `projects.json`, `recent.json` and `portal.json` were removed by
spec 2691.

**Panels.** A panel (`quenching/portal/panel.py`, ported from bricksmith's `panel.py`) declares `id`,
`title`, `section` (one of `overview`, `work`, `settings`, shown as Início, Trabalho and
Configuração), `order`, whether it has a screen, its `source` and its equivalent `cli`; it answers
`summary` (a `Summary` whose `state` is one of `ok`, `unknown`, `running`, `attention`, `critical`),
`inbox` (`InboxItem`s), named `reads` and named `writes`. A write is an `Action` naming one action of
the role policy (`specs/roles.py` `ACTIONS`), or an empty action for a write the policy does not
cover (the Configuração and Deploy panels below). A read or write refuses by raising `Refused(status,
code, message, extra)`, whose `extra` fields (`remedy`, `plan`, `conflicts`) are merged into the error body. `portal/panels/__init__.py` lists the mounted panels; each must pass `check`, or the
server refuses to start. A summary that raises is that panel's `unknown` state with the exception's
name, never the shell's failure.

**The Configuração and Deploy panels.** Both sit in the `settings` section and move the pages of the
old portal onto the panel model (spec 2694). Their payloads are the old portal's, moved to
`quenching/portal/settings_data.py` and `deploy_data.py`; `specs/portal_settings.py` and
`portal_modules.py` re-export them until epic 2689 removes the old portal. Neither write is covered
by the role policy (`Action(run, action="")`), as before: the token, `Origin` and `--read-only` guard
them. Screens `shell/screens/configuracao.js` and `deploy.js` import only the kit and render pt-BR text.

- `configuracao` (`#/configuracao`): the read `schema[?category=&key=]` is the carrier of `cq config schema
  --values` (an unknown category is `404 cq-config-category-unknown`). The write `set` takes `{key,
  layer, action, value, confirm}`: only `project` and `local` layers (`sp-settings-bad-layer`), `set` or
  `unset`, run as `cq config set|unset` in process; without `confirm: true` it answers the preview
  (`dryRun`, `previous`, `value`, `path`) and writes nothing, with it the key is written. Registry
  refusals keep their code (`cq-config-key-unknown`, `cq-config-value-invalid`, `cq-config-scope-project`
  are 400, the rest 409) and their `remedy`. The summary is `ok` with the key count.
- `deploy` (`#/deploy`): the read `modules` lists the registry's owning modules, the installed set and
  versions, and `compatible`; the read `plan[?modules=a,b]` is the carrier of `cq deploy --json` plus
  `planId` (the sha256 of its canonical fields) and `versionJump` (an unknown module is `400
  sp-deploy-bad-modules`). The write `apply` takes `{modules, planId}`, recomputes the plan and refuses
  `409 sp-deploy-plan-changed` (the new plan in the body `plan`), `409 ct-deploy-unowned` for conflicts,
  `400 sp-deploy-bad-plan` without a `planId` and `409 sp-deploy-busy` while another deploy runs; it
  runs `cq deploy --write` and never `--force`, `--allow-regress`, `--prune-legacy` or `--remove`. The
  portal has no hot-reload notice: after a deploy the screen tells the person to restart `cq portal
  serve`. The summary is `attention` (and an inbox item) without a deploy or with an update,
  `critical` when the installed major differs, `ok` otherwise.
- Both writes run under the portal's lock and a process-wide stdout lock (`settings_data.STDIO_LOCK`),
  because the verbs print to the captured stdout.

**Routes.**

- `GET /` — the shell page, with the token; the `?nonce=` trade as below.
- `GET /static/<file>` — the shell's assets under `quenching/assets/portal/shell/`; no token.
- `GET /screens/<id>.js` — `shell/screens/<id>.js`, only for a mounted panel that declares a screen; no token.
- `GET /api/shell` — `project`, `root`, `sections`, `refresh_seconds`, `read_only`, every panel's
  declaration with its `summary`, and `inbox`, the items of every available panel.
- `GET /api/panels/<id>/<read>` — the panel's read, with the query string (last value per key).
- `POST /api/panels/<id>/<write>` — the panel's write on a JSON object body; before it runs, the role
  policy of its action (`guard_action(..., agent=False)`), whose refusal is a 403 carrying the
  policy's code (`sp-role-forbidden`) and whose warning rides on the answer as `roles`. A write with no role action skips that
  check and keeps every other gate.

`/api/shell` and every panel read carry an `ETag` hashed over the body and answer a matching
`If-None-Match` with a bodyless 304; the shell polls `/api/shell` every `refresh_seconds` (30) and
the kit reuses the held data on a 304. An unknown panel, read, write or route is a 404
(`sp-portal-not-found`); a root that vanished is a 410 (`sp-portal-root-missing`).

**Gates.** The same as `cq specs serve` and with the same codes (§Security guarantees): loopback
only (`sp-serve-host`); the token in the `qtoken` cookie or the `X-Quenching-Token` header, never in a
URL (`sp-portal-token`); the printed URL holds a one-use nonce that `GET /?nonce=` trades for the
cookie; `Host` must name the bound address (`sp-portal-bad-host`); `Origin`, when sent, must be this
server and every POST sends it (`sp-portal-bad-origin`); writes need `application/json` (415),
at most `MAX_BODY` bytes (413), a JSON object (400), and are refused `403 sp-read-only` under
`--read-only` or a read-only store before the body is read. Every page, asset and screen carries
`Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';
img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, `nosniff`, `no-referrer`
and `no-store`.

**Shell.** `shell/index.html` (`lang="pt-BR"`, no inline script or style) loads `portal.css` and the
module `js/shell.js`: side navigation grouped by section with each panel's state and waiting count,
the top bar (project, freshness, Atualizar, Ir para… `Ctrl K`, theme), the palette (`Ctrl+K` or `/`,
arrows and Enter, focus trapped), hash routes `#/<panel>/<view>`, light and dark themes persisted in
`localStorage` (`portal-theme`), and each panel's screen imported from its `screen` URL. A screen
imports `/static/js/kit.js`, which re-exports Preact and htm and carries the API client, `useResource`
and the states library, and nothing else but the modules of its own folder, by absolute path
(`/static/screens/<id>/…`). Data is rendered as text by Preact; no module of the shell uses `innerHTML`,
`outerHTML`, `insertAdjacentHTML`, `dangerouslySetInnerHTML`, `eval` or `new Function`.

**Tarefas.** The panel `tarefas` (`portal/panels/tarefas.py`, section `work`, spec 2692, ported from
bricksmith's `panels/tasks.py`) reads and writes through `store_loan.verb(root, argv, stdin)`, which
runs `cq specs <verb> --json` in this process under one lock on the process's stdio, as the MCP server
does; so each read answers what the verb answers and a refusal keeps the verb's `code` (an unknown id
404, a lost race 409, read-only or role 403, any other 422). Reads: `board` (the open specs of
`cq specs list --full` in the order of `cq specs rank`, as stage columns, filtered by `epic`, `tag` and
`q`; a spec with a blocked task stands in the `blocked` column; `version` hashes the `(id, rank)`
pairs), `spec?id=` (`status`, `section` and `show`: sections with their markdown, tasks, discoveries,
`decision:` lines, records, branch and PR), `epics`, `epic?id=` (the `composition` of `cq specs status`:
waves, members, `after` edges, progress, critical path) and `decide` (ready specs without `approved`,
and blocked ones). Writes, each with its role-policy action (`specs/roles.py` `PORTAL_ACTIONS`):
`rank` (`prioritize`; `spec`, one of `before`/`after`, and the board `version`, a stale one being
`409 sp-portal-board-changed`; it writes `record <id> priority --set level=<n>` only where the level
changes), `capture` (`capture`; `new` then `section Problem --write`), `note` (`capture`;
`discover <id> -- <text>`) and `approve` (`approve`; `422 sp-portal-not-ready` unless the ready gate
holds, then `record <id> approved` with `by: human`). A spec id must be digits or `owner/repo#digits`
before it becomes an argument. The screen (`screens/tarefas.js` and `screens/tarefas/`) has the views
Board, Épicos (an SVG graph of the waves, the critical path drawn thicker) and Decidir, plus one spec;
its markdown renderer builds nodes and keeps only http(s), `#` and relative links. The palette searches
panels only, so there is no search read: the board's `q` filter finds a spec, and the activity feed
stays `cq specs activity`.

**Início e Portfólio.** The panel `inicio` (`portal/panels/inicio.py`, section `overview`, order 0, spec 2693,
ported from bricksmith's `panels/home.py`) has no read of its own: its screen reads `/api/shell` for one card per
panel and for the single queue, the shell's `inbox` merged from every available panel and sorted by state, heaviest
first, then oldest (`Portal.shell`). An item's primary action is a POST to a write of the panel that owns it, so it
passes the same token, Origin, `--read-only` and role policy as any write. There is no role filter and no failure
list: `InboxItem` has no `role` and no panel emits one. The panel `portfolio` (`portal/panels/portfolio.py`, section
`work`, order 20, ported from `panels/portfolio.py`) is read-only and reads through `store_loan.verb`: `portfolio`
(one row per open epic from `cq specs list --full` and the `composition` of `cq specs status <epic>`: waves with
done, blocked and total, the stage mix, the open members that are blocked or slipping with the reason, the dates of
its dated members and the progress; an epic that cannot be read is its own row with the error) and `gantt?epic=&zoom=`
(the bars, the edges, the critical path and the open specs without a date, from `cq specs schedule --all`, because
the default selection keeps only specs with an edge of their own). A date is the schedule's own `start`, `target` or
`end`, never derived: a spec with only a target is a milestone, one with no date is listed apart, and the critical
path and the slip are the schedule's. `zoom` is `week` or `month` (else `422 sp-portal-bad-input`). There is no tag
filter, because neither `list` nor `status` carries a spec's tags. The Gantt is SVG drawn by `screens/portfolio/gantt.js`
(no echarts), the critical path is outlined and marked in words, and the same bars are repeated as a table.

**Vendored libraries.** `shell/vendor/` holds `htm-preact-standalone.module.js` (htm 3.1.1, bundling
Preact), `htm.LICENSE` and `preact.LICENSE`, copied from bricksmith, each pinned by `sha256` in
`vendor/manifest.json`; `test_portal_shell.py` recomputes every hash and refuses a file the manifest
does not name. echarts is not vendored.

A bind that fails (port busy, forbidden or out of range) is the refusal `sp-serve-bind`, exit 2, with
`host`, `port`, the reason and the way out, under `cq portal serve`, `cq specs serve` and
`cq specs sync serve` (`quenching/common/loopback.py`'s `bind_refusal`).

## Routes

GET: `/api/config`, `/api/specs`, `/api/specs/<id>`, `/api/search`, `/api/epics`, `/api/human`, `/api/schedule`, `/api/settings`, `/api/modules`, `/api/deploy-plan`, `/api/docs`; static assets
under `/`. With `--sessions` only, also `GET /api/sessions`; without the flag it is a 404
(`sp-portal-not-found`) like any unknown route, and `/api/config` reports `sessions: false`. POST: `/api/capture`, `/api/section`, `/api/approve`, `/api/reorder`,
`/api/discovery`, `/api/push`, `/api/settings` (§The settings route), each delegating to the CLI's own verb so CAS and refusals are the
terminal's, and `/api/deploy`, delegating to `cq deploy`'s own `main` (§The deploy route).

The read payloads the page consumes are fixed field by field:

- `GET /api/specs` answers `{ok, fetchedAt, ttlSeconds, count, specs[], stages[], columns[],
  board}`. A spec row carries `id, title, phase, stage, date, summary, priority, rank, complexity,
  progress{checked, blocked, total}, subject, tags, assignee, run, column, needsYou`, and a
  `concluido` row also `delivery`, `releaseVersion` and `concludedOn`; nothing else reaches the
  page. `column` and `needsYou` are the board's projection (§The board, spec 2613); `stage` stays
  the derived stage, which the pills and the Gantt still read. `board` is `{day, concludedSince,
  concludedRecent, recentDays, leadTimeP85}`, computed once per snapshot by `forecast.py`'s own
  `departures` and `production`; `leadTimeP85` is a number of days or the literal
  `insufficient-history`, never a number drawn below the floor. Without `contract`
  the answer also carries `signature`, the refs' signature of the index it was read from (null when
  the backend keeps none), which the page compares with the one in `hello`.
- `GET /api/specs/<id>` answers `{spec, sections, tasks, records, timeline, ready, executeCommand}`.
  `sections` are `{heading, state, body, version}` with `state` in `filled|empty|absent`; `tasks` carry
  `checked, blocked, reason, verify, commit`; `ready` is `{ok, missing[]}`.
- **The section version.** `version` is a digest of one section's text as it is stored: without the
  blank lines around it, with the first line's indentation and with its paths normalized as the store
  writes them (`absent` for a section that does not exist). The rule is one function, `section_text`
  (`parse/text.py`), which every section write of the CLI, the MCP server and the portal uses too, so
  a change of indentation alone is written. Every text print of a section uses it as well, so what
  `cq specs section` prints can be written back and the section's text stays the same. The
  first line's indentation goes only where that line is grammar: a `### ` heading or a task line in
  `## Tasks`, the `### N.` of a block in `## Handoff`. Any other first line stays as written. `POST /api/section`
  takes it back as `version` and refuses `409 sp-section-changed`, writing nothing, when the stored section is another; the refusal carries `section`, `current` (the stored
  text) and its `version`. The check runs on the read the write itself splices into, so the store's
  compare-and-swap covers a change made after it. Another section's change never refuses, and a text
  equal to the stored one passes and is not written: the answer says `action: "unchanged"` and no byte
  of the spec moves. The answers of `/api/section` and `/api/discovery` carry `section`, `body` (the text left),
  `previous` and `version`, so one page's successive writes follow one another. A body with no
  `version` is written unchecked; one that is not a string, or beside a comma-separated `heading`, is
  `400 sp-portal-bad-input`. `cq specs section --write` takes no version.
- **The order saved.** `POST /api/reorder` takes `order`, the id list that becomes levels 1..N, and
  `levels`, for each id of `order` what the page read as its priority: the level, else the criticality,
  else an empty string. When one of them is another now, or a spec of the list was archived, it refuses
  `409 sp-reorder-changed` and writes none of the levels. The refusal carries `changed` (`{id, read, current, archived}`)
  and `current`, the open specs in the stored order (`{id, title, level}`). The check and the write run
  under the project's lock, on refs read again at that moment. When another process writes one of the
  documents in between, the git store refuses the whole batch and the server reads and checks again, up to
  three times, so only a changed priority refuses. A change of a section, or of a spec outside `order`,
  never does, and an order already stored passes with `written: 0`. A good answer carries the `levels` it
  left. A body without `levels` comes from a page opened before the update: `409
  sp-reorder-levels-missing`, in Portuguese because that page shows it as it comes, and nothing is
  written. A store without a batch write (GitHub, Azure Boards) answers reads from a listing in memory,
  so each save reads that listing once more (`relist`) and checks it before the first write. What changes
  after that, during the write, stops it there with the store's own refusal: the earlier levels stay
  written, the answer says how many (`written`, `pending`, `levels`), the page shows both numbers, and
  saving again writes the rest.
- **The approval.** `POST /api/approve` takes `spec`, `title` and `versions`, the version of each section
  with text that the page showed. When the title or one of those sections is another now, or a section
  the page did not show has text, it refuses `409 sp-approve-changed` and stamps nothing. The refusal
  carries `title` and `changed` (`{section, current, version}`, both empty when the section lost its
  text). What the page does not show (a priority, the card, another record, a section created empty)
  never refuses. The check and the `ready` gate run on the read the stamp is written over, after the same
  fresh read as the order's: refs read again, or the listing read once more (`relist`). When another
  process writes the document in between, the git store refuses and the server reads and checks again, up
  to three times; GitHub and Azure Boards answer with the store's own refusal, and nothing is stamped. A
  body without `versions` comes from a page opened before the update: `409 sp-approve-versions-missing`,
  in Portuguese like the order's. `cq specs record` takes no version.
- `GET /api/epics` answers `{supported, epics[]}`. The route keeps its historical name; a row is
  one composite — any spec whose `## Tasks` names a member — and carries `id, title, level, items[],
  groups[], cycle, criticalPath, children[], done, total`; an item carries `{label, title, spec,
  after, group, groupTitle, waitingOn, status}`. `level` is the derived `story|feature|epic`.
  Dependencies and the critical path are the server's `derive_epic`, never the page's.
- `GET /api/human` answers `{fetchedAt, count, epicMembers[], blocked[], awaitingApproval[],
  awaitingMerge[]}`; `awaitingMerge` is an open spec carrying a `pr` record or `reviewed`, and
  `count` covers all four queues. The queues and a spec row's `needsYou` come from ONE function
  (`_queues`), so the Decidir view and the board's counter never disagree on a card.
  The rows carry ids and reasons, not dates; the page reads age from the matching spec row.
  It walks only the `plans` phase, so an archived spec is never in `blocked[]`: a blocked card
  carries its written reason only while the spec is open, and falls back to `(sem motivo escrito)`
  once it is archived. That is a limit of the payload, not a rendering bug.
- `GET /api/config` answers `{writable, readOnlyReason, ttlSeconds, stages[], columns[], headings[],
  sessions, chat, chatBudgetUsd}`; `columns` is `["backlog", "andamento", "concluido"]`.

- `GET /api/settings[?category=<id>&key=<prefix>]` answers the payload of `cq config schema --values` (`categories[]`, `keys[]` with their pt-BR copy, `values{key: {value, source, path}}`, `layerPaths`), built by the same `config.schema_payload`; an unknown category is a 404 `cq-config-category-unknown`, and a `key` prefix matching nothing is a 404 `cq-config-key-unknown`. It is read-only: the Configuração page (`ui/settings.js`, its own script and `settings.css`, called by `ui.js` for the `#/settings` route) has no POST route behind it, and writing configuration stays in `cq config set`.
- `GET /api/modules` answers `{ok, target, source, version, installedVersion, compatible, deployed, modules[], installed[], command}`: the registry's owning modules (`name`, `short`, `installed`, `core`, `packages`, `skills`), the version the target's deploy manifest records against the source's, `compatible` (`null` with no manifest, else whether the two major parts match, decision D14 of epic 732), and the `cq deploy` command a human runs from a terminal. `GET /api/deploy-plan[?modules=<name,name>]` answers the payload of `cq deploy --json` (`changes`, `conflicts`, `warnings`, `written: false`), built by `deploy.cli.deploy_plan` over the target for the chosen registry names (absent: what the manifest recorded; an unknown name is `400 sp-deploy-bad-modules`), plus `planId` and `versionJump` (§The deploy route). The Módulos page (`ui/deploy.js`, called by `ui.js` for `#/modules`) writes through `POST /api/deploy`; a project whose `compatible` is `false` is marked in the switcher and on every page, with the way to update it there.
- `GET /api/docs` answers `{ok, target, links[], commands[]}`: the navigation links (`id`, `label`, `path`, `exists`, and `url` when the link is absent — the manual `quenching/README.md`, `docs/index.md` and `docs/standards/workflows/plugin-configuration.md`; each link resolves through an ordered list of candidate paths, so the configuration standard is also found at its deployed copy `.agents/quenching/references/specs-align/plugin-configuration.md`, and a link with no candidate on disk and a published copy carries that page as an `https` `url`, which the tab shows as "versão publicada" — the deploy ships neither the manual nor `docs/`, so an installed target never reads those two as plain "ausente"), and the command catalog read from the installed skills' `SKILL.md` frontmatter under `.claude/skills` and `.agents/skills` (`name`, `flows` parsed from a `Run one X flow: a, b.` description, `description`). Read-only and built by `specs/portal_docs.py`: no file's content is served and no POST route exists; the Guia page (`ui/guide.js`) shows the catalog, and the paths only.
- `GET /api/schedule` answers `{ok, fetchedAt, cycle, nodes, criticalPath}` as `cq specs schedule`
  derives it over the snapshot, each node carrying the portal's `stage`; the Gantt page (`#/gantt`)
  only draws it, as SVG built with `createElementNS`, and recomputes no date. It is read-only:
  write-back from the Gantt (dates, dependencies) needs new POST routes and awaits a human decision.
- With `--chat` only: `POST /api/chat` (`{question, worktree?}`) answers `202 {job, worktree}`,
  and `GET /api/chat/<job>?after=<n>` answers `{status, events[n:], next, costUsd, error}`, where
  `status` is `running`, `done`, `failed` or `timeout`. Without the flag both are a 404 and
  `/api/config` reports `chat: false` (`chatBudgetUsd` carries the ceiling when it is on). The
  POST goes through the token, `Origin`, `application/json` and `MAX_BODY` gates but not through
  `writes_enabled`: it writes nothing to the store, so `--read-only` does not turn it off; `--chat`
  is what turns it on. A `question` is a non-empty string of at most 4000 characters (else `400
  sp-portal-bad-input`); a `worktree`, compared by `realpath`, must be one of the project's
  worktrees, and an absent one means the root (else `400 sp-portal-chat-worktree`); one job at a
  time per project (`409 sp-portal-chat-busy`); an unknown job is `404 sp-portal-chat-unknown-job`.
  The page polls every 1.5 s; there is no streaming and no WebSocket.
- `POST /api/push` is the explicit publish gesture (decision D1 A, 30/10/2026): it delegates to
  `cmd_push` with `drop: None`, so it sends every pending local write in one push of the store
  branch, exactly like `cq specs push`, and never exposes `--drop`. It answers `{ok, sent, message}`
  and is refused under `--read-only` like any store write. `GET /api/specs` carries `pending`
  (`{count, specs, since, supported}`) from the backend's `pending_state()`, because the page
  already polls that route; `supported` is false when the backend has no pending state (a tracker or
  a read-only mirror) and the button is hidden. The page shows the count and the "Enviar" button,
  disables it while the push runs, and reports failures as a visible notice (`cardFailures`
  included) instead of failing silently.
- A push holding writes that would overwrite a newer remote is refused whole with `409
  sp-git-stale-write`, carrying the conflicting `ids` and the remedy text: run `cq specs push` in a
  terminal to rebase, or `cq specs push --drop <id>` for the named specs. The portal never resolves a
  stale write on its own and never offers `--drop`.
- No new POST route enters without a human decision; `/api/chat` (epic 1810), `/api/push`
  (D1 A, 30/10/2026), `/api/deploy` (D4 of epic 732, 29/11/2026) and `/api/settings` (D4, 30/11/2026) are the four decided. Reading more is a GET over the same store.
- A GET request starts no process beyond the read the store backend already makes (on the git backend, `git` reading the `quenching` branch), and never calls `gh`.
- A POST request writes to the store through the CLI's own verb. On the git backend a write lands in the clone's local pending commit and reaches the remote only at the next sync point; a capture is a local write too, so every route, `/api/capture` included, stays local until a code push, a PR, `cq specs push` or `POST /api/push`. `cmd_serve` starts with `GIT_TERMINAL_PROMPT=0`, so a push without usable credentials fails with an error instead of blocking the server on a prompt. Every write route goes through the backend's write path, and with a card provider configured (`card: {provider: github}`) that path reaches `gh`: it creates the card on capture (`cmd_new` → `resolve_card_client`) and, through `_card_transitions` in the git backend at the sync, updates it when the `lifecycle_key` changed between the remote tip and the pushed commit (title, board state, phase, labels or tags). Which routes trigger it follows from that mechanism, not from a list. This describes what exists; it grants nothing new.
- The portal's reads see the clone's pending writes: the backend's one-second tip memo holds the pending ref beside the remote tip, so a write made by another process of the clone is read once that memo and the portal's own snapshot TTL expire.
- `GET /api/specs` rows carry `run`: the spec's `run` record (`state`, `verifier`, `date`), rebuilt field by field, or null. The `quenching:spec-runner` writes it through `cq specs record` at the end of its step (spec 1774, decision A: the orchestrator holds no write grant); `NOTE` and `TOKENS` never reach the store or the page. The card shows it as a chip and the drawer's records timeline lists it. It is a read of the same store: no route, no process.
- A `/api/` call to a portal whose project is gone is `410 sp-portal-root-missing`, reads included:
  this is what `cq specs serve` answers when the folder disappears, or is recreated empty, while it
  runs. `Portal` records at start the nearest folder at or above the root holding `.git` or a
  configuration file, and refuses while that marker is absent (a repository needs its `.git` back). A
  root nothing marked at start is served while the folder exists, so `.git` is never required of it.
- Static assets are read-only: any non-GET/HEAD method on them is a 405.
- `GET /api/sessions` returns `generatedAt`, `windowMinutes` and, per session, exactly
  `sessionId`, `cwd`, `worktree` (`{path, branch, main}` or null), `state`, `status`,
  `statusSince`, `lastEvent`, `pendingQuestion` (the question texts of an unanswered
  `AskUserQuestion`, or `plan` for `ExitPlanMode`), `subagents[{agentType, start, end, active}]`
  and `activity` (60 per-minute counts). A session with a pending question in a repository
  other than the portal's, found in one of these folders, stays in the list with `pendingQuestion`
  null and `questionOmitted: true`, which the Sessões view says in words; no other row carries the
  field. Every row is rebuilt field by field, so a field Claude Code adds tomorrow never reaches the
  page. It starts no process: the liveness check is a signal 0, and worktrees are read from the git
  directory, not through `git`. A path that is not UTF-8 is answered with its bytes as `\udcXX`
  escapes, and never as an error.

## The deploy route

`POST /api/deploy` (decision D4 of epic 732, spec 744) writes `cq deploy --write` over the
project's root, and only the plan the human saw:

- `GET /api/deploy-plan` names each plan with `planId`, the sha256 of the canonical JSON of its
  `version`, `installedVersion`, `modules`, `profiles`, `harnesses`, `runtime`, `changes` and
  `conflicts` (`warnings` stay out: they carry probes of the environment), and carries
  `versionJump: {from, to, major}`, `major` true when the major parts differ.
- The POST takes `{modules, planId}`. It recomputes the plan for those modules and refuses `409
  sp-deploy-plan-changed`, carrying the new `plan`, when the `planId` does not match; a missing
  `planId` is `400 sp-deploy-bad-plan` and an unknown module `400 sp-deploy-bad-modules`. A plan with
  conflicts is refused `409 ct-deploy-unowned` before any write.
- One deploy at a time per process (`portal_modules._DEPLOY_LOCK`, taken without waiting): under
  `cq portal serve` every project lives in one process, so a second deploy of any project is `409
  sp-deploy-busy`. The deploy runs outside the project's `Portal.lock`, so the board keeps reading.
- It runs `deploy.cli.main(["--target", <root>, "--modules", <plan modules>, "--write", "--json"])`
  in process, its stdout captured under `_STDIO_LOCK`; exit 0 answers 200 with the deploy's payload
  plus `planId` and `versionJump`, any refusal (`ct-deploy-edited`, `ct-deploy-regress`, …) is a 409
  carrying the deploy's own `code` and `remedy`. `--force`, `--allow-regress`, `--prune-legacy` and
  `--remove` are never passed: those stay in the terminal.
- It keeps every POST gate (token, `Origin`, `application/json`, `MAX_BODY`) and `writes_enabled`,
  so `--read-only` refuses it with `403 sp-read-only`. It never commits or pushes what the deploy
  wrote.

## A deploy under an open portal

A `cq deploy`, or a `git pull` in the checkout the server runs from, rewrites the code a running
portal loaded. Both servers behave the same (`specs/portal_runtime.py`), and neither restarts itself:

- **Everything is loaded at start.** `pin` imports every module a route may ask for later, so no
  request mixes two versions and no write stops halfway on an import. A lazy import a route reaches
  belongs to a package in `PACKAGES`.
- **The change is seen by metadata.** `changed` compares the date and size of the loaded files, never
  their content, at most once a second, and stops looking after the first difference. A deploy that
  changes no code gives no notice.
- **Every API answer says so**, in the header `X-Quenching-Restart` with the command to run. Status and body stay as they were, and
  without a deploy there is no header. The page shows a banner and redraws nothing.
- **What reads the surface from disk is refused** with `409 sp-portal-restart`, carrying `restart`:
  `/api/modules`, `/api/deploy-plan` and `/api/deploy`. The deploy is checked again after its tree is
  built and before the first byte (`main(before_write=)`), so it writes whole or not at all.
- **Every other route keeps working**, spec writes included, with the code in memory: a text being
  edited can still be saved before the restart.

No route drops the connection on an exception: `respond`, which both servers use, answers
`500 sp-portal-failed` with its name, or `409 sp-portal-restart` when the code moved or an import
failed, and prints the traceback to stderr. A `Content-Length` that is not a size is
`400 sp-portal-bad-length`.

## The settings route

`POST /api/settings` (decision D4 of epic 732, spec 569) runs `cq config set|unset` in process
(`portal_settings.write_payload`), so the registry's validation, the scope rule and the layer files
are the CLI's own:

- The body is `{key, layer, action, value, confirm}`: `layer` is `project` or `local` (`400
  sp-settings-bad-layer` otherwise; `user` and `branch` stay in the terminal), `action` is `set`
  (default, `value` required) or `unset`.
- Without `confirm: true` the answer is the preview, the CLI's payload with `dryRun: true` and
  `previous`, `value`, `path` and `changed`, and nothing is written, not even `.git/info/exclude`.
  With it the key is written, and the layer file is the only thing that moves.
- A request the human can fix is `400` (`cq-config-key-unknown`, `cq-config-value-invalid`,
  `cq-config-scope-project`); a state conflict (`cq-config-unparseable`,
  `cq-config-provider-not-file`) is `409`, and the unreadable file is left as it was.
- It keeps every POST gate and `writes_enabled`, so `--read-only` is `403 sp-read-only`, and it
  never commits or pushes the file it wrote.

## Security guarantees

Kept as `portal.py` documents them in its docstring:

- Loopback only; a non-loopback `--host` is refused before a socket opens.
- A random per-run token on every `/api/` call and for the page itself (under `cq portal serve`,
  one token and one cookie for the whole server and every project behind it), carried by the `qtoken`
  cookie (`HttpOnly; SameSite=Strict; Path=/`) or the `X-Quenching-Token` header, and never
  accepted in a URL (`?token=` is refused). The URL the portal prints and `--open` hands to the
  browser holds only a random one-use nonce: `GET /?nonce=` trades it once for the cookie with a
  200 that sets it and carries a minimal page with `<meta http-equiv="refresh" content="0; url=/">`
  (with `?p=` when a project was asked for), never a 303: some webviews drop
  the `Strict` cookie on the request that follows a redirect. A used or wrong nonce is a 401. The token never reaches the argv, the history
  or any script of `ui/`.
- `Host` must name the bound loopback address; `Origin`, when sent, must be this server, and
  every POST must send it (a POST without `Origin` is refused with `sp-portal-bad-origin`).
- Writes need `application/json`, are bounded by `MAX_BODY`, and are refused server-side under
  `--read-only` or a read-only backend.
- A refusal or conflict is an HTTP error carrying the CLI's `code`, never a success.
- The chat child runs a fixed argv (`quenching.specs.chat.chat_argv`): `claude -p --model sonnet
  --output-format stream-json --verbose --tools Read,Grep,Glob --strict-mcp-config
  --no-session-persistence --disable-slash-commands --permission-mode dontAsk --setting-sources
  project --max-budget-usd <ceiling> --settings <deny file>`. The question enters through stdin,
  never the argv. Any tool beyond `Read`/`Grep`/`Glob` (Bash, writes, web, MCP, sub-agents) is
  outside what epic 1810 authorized.
- The deny file is a temporary `0600` file, deleted when the job ends, carrying `disableAllHooks:
  true` and `permissions.deny` of `Read(~/.ssh/**)`, `Read(~/.config/**)`, `Read(**/*.key)` and
  `Read(**/.env)`; Claude Code applies `Read` rules to `Grep` and `Glob` as well, so no separate
  rule is written for them.
- The ceiling is `--chat-budget-usd` (default `0.50`), passed as `--max-budget-usd`; a value ≤ 0 is
  refused before a socket opens (`sp-portal-chat-budget`), and so is `--chat` without `claude` on
  `PATH` (`sp-portal-chat-unavailable`). A fixed `CHAT_TIMEOUT_SECONDS = 300` kills the process and
  ends the job as `timeout`.
- What a poll exposes is rebuilt field by field from each `stream-json` line: the assistant's text,
  the **name** of each tool used, and from the final `result` its text, `costUsd` and `isError`.
  Never a `tool_result`, never a tool `input`, never the raw line; a line that is not JSON is
  dropped. A job keeps at most 500 events and 200 000 characters, and a portal keeps the 20 most
  recent jobs in memory only; nothing persists across restarts.

Static assets carry this CSP: `default-src 'none'; script-src 'self'; style-src 'self';
connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors
'none'`, plus `no-store`, `nosniff` and `no-referrer`. No inline script or style, no CDN, no build.

## The new interface

The interface of the portal (epic 732, member M5) is served by the same server under `/ui/`
(`assets/portal/ui/`: `index.html`, `ui.css`, `icons.js`, `vlist.js`, `markdown.js`, `ui.js`, `deploy.js`, `deploy.css`, `write.js`, `detail.js`, `sessions.js`, `write.css`, `guide.js`, `guide.css`, `settings.js`, `settings.css`, `switcher.js`, `switcher.css`). It is the only interface: `/`, `/index.html`, `/ui` and `/ui/` all
answer with `ui/index.html` (the page itself needs the cookie; the nonce redirect keeps `?p=<project>`), and the old page (`app.js`, `app.css`, `index.html` and the settings, modules and docs tabs of the portal root) was retired in epic 732, member M12. Its security and token-parity tests live in `test_portal_ui_next.py`. It needs no server code: `_static` serves any file under the
assets root, and the
data routes keep their token, so a page opened without the cookie reads a 401 and says so.

- **`ui.js` stays read-only.** It calls only GET routes (`projects`, `specs`, `specs/<id>`, `human`, `epics`,
  `schedule`, `events`); no POST, no token in script, no storage. Every write lives in a script of its own
  (the Módulos page, the project switcher, the write pages and the detail actions below), each sending only its own verbs.
- **Extra views.** A script loaded before `ui.js` registers `window.QUIViews[<name>]`; for a hash
  route `ui.js` does not own, it calls that view with `(route, {h, api, base})`, so the view's own
  writes stay in its own file and `ui.js` stays free of `POST`.
- **Módulos page.** `ui/deploy.js` (and `ui/deploy.css`, which reads only variables `ui.css`
  declares) registers `modules` (`#/modules`): checkboxes over `GET /api/modules` (`quenching-specs`
  fixed), the installed version against the app's with the incompatible mark of `compatible:
  false`, "Ver plano" reading `GET /api/deploy-plan?modules=`, and "Confirmar e aplicar", enabled
  only for a plan with changes and no conflicts, sending `POST /api/deploy` with its `planId`
  (§The deploy route). A `sp-deploy-plan-changed` repaints the new plan for a second confirmation;
  any other refusal is shown with its message and remedy. It is the only file of `ui/` that sends a
  POST, and only to `deploy`.
- **Project switcher.** `ui/switcher.js` (loaded after `ui.js`, with `switcher.css`, which reads only
  variables `ui.css` declares) opens on Ctrl+K / ⌘K or the sidebar button: a search over name, path and
  worktree branch, the recent projects first, worktrees grouped under their repository with `slot`
  and `locked`, and an "Adicionar pasta" field (a path, in the app and in the browser alike).
  Choosing a project calls `window.QUI.switchProject`, which `ui.js` exposes and which changes the open
  project in place and announces `quenching:project`; the switcher then sends `POST /api/recent`. It
  is the second file of `ui/` that sends a POST, and only to `recent` and `projects`. The default
  project is `?p=`, else the latest used, else the first.
- **Configuração page.** `ui/settings.js` (and `ui/settings.css`) registers `settings`
  (`#/settings`): the keys of `GET /api/settings` by category with their effective value and source,
  and, for an editable key, a layer (`project`, or `local` when the key's scope allows it), the
  value, "Ver prévia" (a `POST /api/settings` without `confirm`), and "Confirmar e gravar", enabled
  only after a preview that changes something and sending the same body with `confirm: true`
  (§The settings route). A refusal is shown with its message and remedy.
- **Write pages (M7).** `ui/write.js` registers `capture` (`#/capture`: title, problem and size →
  `POST /api/capture`), `reorder` (`#/reorder`: the ranking with up/down buttons, "Salvar ordem" sends
  the whole id list and the priorities read to `POST /api/reorder`; refused, the moved order stays in the
  list, and below it the page shows what changed, the stored order and two buttons, one that writes the
  person's order over it and one that takes the stored order) and `push` (`#/push`: the pending writes of `GET /api/specs`
  and "Enviar" → `POST /api/push`, never with `drop`, so a stale write is shown as a refusal). An accepted
  `push` or `capture` that answers `cardFailures` says the spec was stored and its card was not updated,
  with each `message` as text; that warning survives the redraw the write causes, until the person closes
  it or writes again on that page. Each page
  reads `GET /api/config` and, when `writable` is false, shows `readOnlyReason` and disables its buttons.
- **Detail actions (M7).** `ui/detail.js` registers `detailActions(spec, {h, api, base})`, which `ui.js`
  calls at the end of the detail and appends: a section write (`POST /api/section`), a discovery
  (`POST /api/discovery`) and, for a `captured` or `ready` spec, "Aprovar" (`POST /api/approve`). The
  field opens with the stored text of the chosen section, empty when the section does not exist, and
  changes with the choice. Unsaved text is kept per section until the page is left: the section list
  marks it "(não gravado)", and it holds the automatic redraw even when its section is not the one
  in the field. A form that replaces stored text always shows that text first. The
  section goes with the version the page read (§Routes, the section version). On `sp-section-changed`
  the typed text stays, the stored one is shown below it, and only the button "Gravar no lugar do
  atual" writes over it: "Gravar seção" keeps sending the version first read, so a repeated click is
  refused again. A discovery moves the page's version only when its `previous` is the one held and its
  `body` continues the text held, and then its line enters the field or the draft too, so saving
  Discoveries afterwards keeps it. "Aprovar" sends what the page showed (§Routes, the approval). On
  `sp-approve-changed` the page shows the current text of what changed and, below it, the button "Aprovar
  o texto atual"; "Aprovar" keeps sending what was first shown, so a repeated click is refused again.
  Typed text stays in the field, and approving the current text does not let a draft be written over it. The
  script never says who approved: the server checks the `ready` gate (`sp-portal-not-ready` lists what is
  missing) and stamps `by=human`.
- **Sessões and Chat (M7).** `ui/sessions.js` registers `sessions` (`#/sessions`, `GET /api/sessions`)
  and `chat` (`#/chat`, `POST /api/chat` plus `GET /api/chat/<job>?after=` polling), each only when
  `GET /api/config` reports `sessions` or `chat` on, else it says the server was not started with the flag.
  The chat is read-only (Read, Grep, Glob); the server holds the cost ceiling and one job at a time.
- **Guia page (M10).** `ui/guide.js` (and `ui/guide.css`, which reads only variables `ui.css` declares)
  registers `guide` (`#/guide` and `#/guide/<screen>`): offline help made of the script's own prose
  (first steps, the lifecycle with an SVG diagram, what each screen does, shortcuts, troubleshooting,
  a short glossary) and the command catalog read from `GET /api/docs` (`commands`, derived from the
  descriptions of the skills the deploy installed), filtered client-side by name, flow and description.
  It is read-only: its only call is `api("docs")`, with no POST, no network beyond the portal and no
  storage. Every screen has a `?` link (`#help`) that `ui.js` points to `#/guide/<view>` on each route,
  and the `?` key (outside text fields) follows it; the guide scrolls to that screen's section and
  highlights it. The README and the glossary are not installed by the deploy, so their content is a
  curated summary in the script, never a runtime read.
- **Side menu.** Navigation is a left sidebar (Quadro, Ranking, Decidir with its count, Épicos,
  Gantt, Capturar, Reordenar, Enviar, Sessões, Chat, Módulos, Guia) with the project and the connection state; routes are hash routes (`#/board`, `#/list`,
  `#/spec/<id>`, `#/human`, `#/epics`, `#/gantt`, `#/capture`, `#/reorder`, `#/push`, `#/sessions`, `#/chat`, `#/modules`, `#/guide`). The project is `?p=<name>`, else the latest
  used, else the first of `/api/projects`; with no such route (a one-project portal) the base is empty.
- **Spec detail markdown.** `#/spec/<id>` renders each filled section through `markdown.js`
  (`QMarkdown.render(src, h)`): the safe subset of the design system's `Markdown` component, built
  node by node with the shell's `h()`, links only `http(s)`, an underscore inside a word literal.
- **Virtual lists.** `vlist.js` exposes the pure `range({count, rowHeight, scrollTop, viewport,
  overscan})` and `mount(el, {count, rowHeight, render})`: a scroll container, a spacer of
  `count × rowHeight` and a window moved by `transform`, so only the visible rows plus the overscan
  exist in the DOM. The ranking, every board column, the three human queues and the Gantt rows use
  fixed row heights through it; the Gantt draws, from the server's `schedule`, only the rows in the
  viewport.
- **Live.** It subscribes to `GET /api/events`, which only the central server (removed by spec 2691)
  answered; under `cq specs serve` the stream errors and the page lives on the 30 s reread below. A
  `change` of the open project rereads the lists, `hello` marks the
  connection live, an error marks it offline and falls back to a 30 s reread. The next `hello`
  stops that timer and rereads once, for what changed while the stream was down. Any other `hello`
  rereads only when its signature for the open project is not the `signature` of the page's own read:
  a change between that read and the stream's start sends no event.
- **Only a visible tab holds the stream.** A browser opens six HTTP/1.1 connections per server for all
  its tabs and every project together, and each stream holds one. A tab that becomes hidden closes its stream and its 30 s
  timer, and one opened in the background connects when it is first seen. Back in front, the tab opens
  one stream and, on its `hello` or its error (`cq specs serve` has no `/api/events`), rereads once. It
  redraws only when the signature moved, when there is none to compare, in `#/sessions`, or over an
  error; otherwise the screen stays as it was. An automatic redraw gives each list its scroll back. The
  chat does not use the stream: its short polls go on in a hidden tab. The limit left is six visible windows
  of the same browser: the sixth loads and its requests wait until one of them is hidden or closed.
- **An automatic redraw never discards an edit.** The data is reread, but the page waits while a field
  of `main` has the focus or a value other than the one it was drawn with, or while an element
  carries `data-unsaved` (an edit that is not a field, such as the moved rows of `#/reorder`) or
  `data-keep` (what a redraw would erase and leaving may drop: a refused approval, the chat's answer,
  the deploy plan on display, an approval or a push with no answer yet). The
  page says it is paused and checks again every 5 s. A page that keeps a field filled after saving
  sets its `data-saved` to the value sent, and clears a field only if it still holds that value:
  what was typed while the request ran is a new draft. When two draws overlap, only the latest
  enters the page.
- **Leaving asks before it discards a draft.** With unsaved text, another screen and another project
  ask through `confirm`, and reload and close through `beforeunload`, in the browser's own words.
  Staying keeps the screen, the text and the address. A draft is a text field whose value is not the
  clean one above, or an element with `data-unsaved`; a field only focused, a choice in a list, a
  checkbox and a search ask nothing. A page that keeps sent text on the screen sets its `data-sent`
  to it, which silences the question without releasing the automatic redraw. No draft is stored.
- **Side menu.** Three sections, each a `role="group"` named by its title (Specs: Quadro, Ranking, Decidir with its counter, Épicos, Gantt; Ações: Capturar, Reordenar, Enviar; Agentes: Sessões, Chat), and a footer fixed outside the scrolling area (Módulos, Configuração, Guia and the "ao vivo" indicator). Every item has one icon of the design-system set (`icons.js`, same paths as `ICONS` in `design-system/build.py`, drawn by `createElementNS`) and a label that is always visible. The current item is in ink, not accent: heat is only the Decidir counter when it is above zero. The counter is the server's `human.count`.
- **Same rules as before.** Nodes are built with `createElement`/`createElementNS`; an inline style
  is set through CSSOM (`el.style`), never as an attribute, because the CSP forbids it; `ui.css`
  carries the design system's token block, which `test_portal_ui_next.py` compares with `tokens.json`.

## No innerHTML

Every script of `ui/` creates every node with `createElement` and `textContent`; spec text is never parsed as
markup. A change that introduces `innerHTML`, `insertAdjacentHTML` or `document.write` is refused.

## The stylesheet carries the design system's tokens verbatim

`ui/ui.css` holds the design system's values between `/* ── tokens: generated from
design-system/tokens.json ── */` and `/* ── end tokens ── */`, in three layers: the light block
(`:root, :root[data-theme="light"]`), the dark block, and the `@media (prefers-color-scheme: dark)`
copy the `auto` theme needs, which must agree with the dark block value for value. No value in that
block is hand-invented: a new token starts in `design-system/tokens.json`, the block follows it, and
no script in this repository regenerates it.

`test_portal_ui_next.py` (`TokenBlock`) is what holds the two together. It reads `tokens.json` itself — never the
compiled `design-system/tokens.css`, so the check does not depend on `build.py` running inside the
gate — and refuses a drifted value, a theme layer that disagrees, and any `var(--x)` the file reads
without declaring. `[data-density="compact"]` rescales `space-*` and `step-*` in the stylesheet
because `tokens.json` publishes no compact scale; inventing one there would be new design.

## UX patterns

Accepted, taken as patterns from the cockpit of 2026-10-13 and from Linear, GitHub Projects,
Jira, Trello and Plane/Focalboard, and never as their code (the cockpit has no licence): a hero
counter of what waits for the human, state pills, a detail drawer, the count in the title and
favicon, and a notice when the data changes. Browser notification is opt-in by the human, off by
default, and uses no Claude permission, so it is not a grant.

The shell has a top bar (brand, seven destinations, search/palette, theme, help, capture), a
pulse row of six counts, banners for read-only and connection state, and a status bar with
connection, freshness, pause, refresh and the notification centre. The board remains the entry
page; the decision queue carries a badge and never replaces it. Theme is `auto|light|dark` and
density is `comfortable|compact`, both stored under `q2.*` and both left usable when storage is
unavailable. The icon surface is CSS shapes and inline SVG of the brand, not a library.

### The board

The board is **continuous flow** (spec 2613): three columns, always drawn, and no lane per stage —
when agents build, a spec crosses the middle in about a day, and what waits is the human.

- **Backlog** — every open spec not being built: captured, in development, ready and approved,
  in the Ranking's order. **Em andamento** — only what is being built: derived `executing`, or an
  open spec with a `pr` record or `reviewed` waiting for its merge. **Concluído** — archived
  `done`, newest first, the last 30 days by default with a "ver todas" toggle; an abandoned spec is
  not on the board.
- **Every card carries its stage as a badge** (capturada, em desenvolvimento, pronta, aprovada, em
  execução, aguardando conclusão, PR aberto, bloqueada), and a Concluído card its delivery
  (`delivery`): "em develop" before the promote stamps `released`, "em produção" after it, "release
  X.Y.Z" once `/release` wrote `released.version`.
- **"Precisa de você" is a badge, never a column**: a card with `needsYou` (a pending approval, a
  blocked task, an open member of a "decidir com o humano" epic, a PR waiting for its merge). The
  header counts them and the counter is the one-click filter (`aria-pressed`); it carries no WIP
  limit and turns no colour. Beside it, the specs concluded in the last 7 days and the lead time
  p85 to production, or "histórico insuficiente".
- **Cards never drag between columns**: the column is derived, so reorder is the ranking view's
  job, with buttons as the keyboard alternative and one commit per reorder.

The six groupings, the facets and the twelve saved views that spec 2130 documented here were never
built in `ui.js`; this section replaces them rather than describing a board the page does not draw.

The detail is one builder used by both the drawer (`<dialog>`, focus returned to the opener) and
the full page. It shows the nine definition sections in order, the markdown subset below, a
table of tasks with filters for all/open/done/blocked and the reason, verify and commit of each,
the records timeline and the neighbour links. The drawer opens immediately with a loading state
and fills when the read lands; the page shows the same loading line on navigation. Markdown is
built node by node: headings, lists, task boxes, code, quotes, tables, rules, links (only
`http(s)` survives `safeHref`), bold, italic and strike.

The composition view draws one panel per composite with a progress ring, its derived level, a
health label derived from `cycle`, `criticalPath` and stage counts, the next step, the wave groups
(collapsible) and the member rows. The Gantt (`#/gantt`) draws the server's `schedule`: SVG built with
`createElementNS`, three zooms (`day`, `week`, `month`), a “Hoje” control, dependency and critical
path toggles, a legend, a `<caption>` table with the same data, and no date arithmetic beyond
placing the given `earliestStart`/`earliestFinish`. Its state lives in the URL
(`zoom`, `deps`, `crit`).

The live layer treats the store as slow and fallible. Lists are read with `If-None-Match`; a 304
keeps the snapshot. The connection has four honest states (`connecting`, `live`, `unstable`,
`offline`) derived from the last success and the TTL, and an offline banner says since when.
Auto-refresh can be paused, the interval follows the last load (8 s to 60 s), and a hidden tab or
an open dialog does not poll. Scroll and focus survive a poll through `data-fkey` and
`preventScroll`. The first paint is a skeleton, not a blank page; a failed read says so and
offers “Tentar de novo”; a route change paints a loading line instead of leaving the previous
screen looking like the new one. Three independent reads (specs, epics, human) run in parallel,
so one slow endpoint does not hide the other two.

Keyboard is first class: `Ctrl/Cmd+K` opens the palette (combobox/listbox with
`aria-activedescendant`), `/` searches, `?` opens the shortcut map, `g b|l|d|e|g|s` navigates,
`j/k` moves the cursor, `Enter` opens the drawer, `Ctrl/Cmd+Enter` the page, `a` approves with
confirmation, `t` cycles the theme and `Esc` closes. A field, a contenteditable or an open
dialog owns the keyboard first.

## Accessibility and responsive rules

- Every interactive target is at least 24 px; focus is visible and never removed.
- The page has one `<h1>`, landmarks (`header`, `nav`, `main`, `footer`), a skip link, `lang="pt-BR"`
  and a single `<script>`/`<link>`; no inline style or script. Every `id` is unique across the page
  (`test_portal_ui_next.py` pins it): a trigger and the dialog it opens
  are the pair that collided once, when the help button and the help `<dialog>` both took `#help`.
- Live regions are used sparingly: connection and loading announce, the event list does not.
- Dialogs are native `<dialog>` with a title, focus trap and focus return; the palette and the
  help are dialogs too.
- From 320 px to 1800 px the shell reflows: the nav scrolls horizontally on small screens, the
  board scrolls with snap points, tables live inside `.table-wrap`, and motion is suppressed under
  `prefers-reduced-motion`.

## Regeneration

Every change to `portal.py` or `assets/portal/**` regenerates the deployed surface, then passes `bash scripts/verify_repo.sh`; the gate's `deployed surface lockstep` check
refuses a stale install:

```bash
python3 quenching/assets/bin/cq deploy --target . --write
```

<!-- rationale -->
The portal is the one surface that both reads the store and writes it from a browser. Its
protection is the sum of the guarantees above, so a widening of any one (a route, a read source, a
grant, an inline script) is a security decision, not a UI detail. Fixing the limits in a document
gives each later change something to be checked against instead of deciding scope on its own.
