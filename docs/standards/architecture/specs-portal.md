---
type: standard
title: The specs portal reads one store and widens nothing without a decision
description: The project portal (cq portal serve, and its alias cq specs serve) reads only the specs store of the current project through the verbs the specs pillar lends, mounts the core's panels behind loopback, token, Host/Origin, read-only and CSP gates, takes panels of the project only from a host, under a versioned contract, renders every node through Preact and htm with no HTML sink, shows the line the task grammar does not read, and redeploys the surface with every change
resource: quenching/assets/portal/**, quenching/assets/bin/quenching/portal/**, quenching/assets/bin/quenching/specs/store_loan.py, quenching/assets/bin/quenching/specs/commands/serve.py, quenching/assets/bin/quenching/specs/directory.py, quenching/assets/bin/quenching/common/loopback.py, quenching/assets/bin/quenching/common/lent.py, quenching/assets/bin/quenching/common/brand.py, quenching/assets/bin/quenching/common/language.py
tags: [architecture, portal, specs, security, ux]
timestamp: 2027-01-01
audience: both
authority: current
source: specs 1769, 1812, 1814–1816, 2127, 2139–2140, 2142, 1020213, 2160, 744, 2546, 2554, 2558, 2572–2573, 2576, 2578, 2613, 2691–2695, 2744, 2753, 2760, 2790, 2795, 2803, 2941–2942, 2994, 3027–3028, 3031, 3035, 3078–3079, 3128, 3250, 3261–3262, 3266, 3274/3276/3362/3380; epics 1768/1810, D1-A (2026-10-30), 732-D4
maintainer: quenching
---

# The specs portal reads one store and widens nothing without a decision

<!-- rules -->

`cq portal serve` is the project portal: the shell of panels ported from bricksmith over the store of
the current project (§The project portal). `cq specs serve` is its alias (spec 2695): the same server
with the same options, over the root `cq specs` resolved. The old portal of `cq specs serve` (its
`/api/*` routes, the `ui/` page, `--sessions`, `--chat` and the `specs.chat` keys) was removed by spec
2695; [ADR 0028](../../decisions/0028-aposentar-o-portal-antigo.md) records the switch. This standard
is the contract any change to `quenching/portal/**` or `assets/portal/**` is reviewed against. It
describes what exists and fixes the limits.

## Read scope

The portal reads exactly what `open_backend` reads, through the same layer the CLI uses: every read
and write is a `cq specs` verb run in process (`store_loan.verb`). Nothing else is read: no
`~/.claude`, no session, no other file tree, and no process is started. A change that needs data
outside the store is not a portal change until a human decides it. What an extension reads is the host's
own decision (§The extension contract): the core gives its panels no store.

One exception, decided by a person (spec 3035): the address of `origin`, to link a done task to its commit page. The
loan reads it with the store's own `origin_url` (`commit_pages`), and the panel gets only an `https` base rebuilt
from the owner, project and repository names (`remote.commit_base`), never the remote's text, so no user or password
of it leaves the server. Only a host that names itself counts (github.com, Azure DevOps); any other, an SSH alias
included, gets none, and so does a spec of another repository. Nothing asks the remote whether the commit is there.

`quenching/portal/` never imports `specs`: the store is lent to it. `cq` declares the loan in its
`LOANS` table (`portal.store` from `quenching.specs.store_loan`, under both `LOANS["portal"]` and
`LOANS["specs"]`, so `cq specs serve` finds it too) and registers it at dispatch, through
`quenching.common.lent.lend`, only when the module carrying the `specs` package is enabled; the
server calls `borrow(STORE)`, which imports the lender only then, and refuses (`portal-no-store`,
exit 2) when nothing is lent. A new cross-pillar capability takes the same route, never a direct import.

## The network stays off the read path

No page waits on the network (spec 2753). `cq portal serve` turns three things on through the loan's
`serve_in_background`; the CLI and the MCP server keep asking inline.

- **Fetch.** Only a person brings the store up to date: "Atualizar", at the right of the top bar, posts
  `/api/refresh`, which fetches the store branch, the reservations and the foreign stores in use
  (`store_loan.refresh`) and waits for them; the page reads its screen again when it answers. No timer, in the
  server or in the page, fetches or reads anything. One refresh runs at a time and who asks meanwhile waits
  for that one; it holds no lock a read needs, so navigation goes on over what is held. The server runs one
  refresh by itself, when it starts, and a page that opened before its end waits for it and reads again. The
  git backend's `fetch_on_read` is off and `claims.keep` answers the snapshot held, however old. The new
  snapshot is taken first and only then replaces the old one, a failed fetch keeps what is held and the
  button says why, and a claim write of this process still invalidates at once. The first page reads the last
  local mirror; only a clone with no local copy of the store fetches before serving. A page is as old as
  "Atualizado há …" says, and a write still carries its version check (409).
- **PR states of epic members.** A `merge:` record naming the member's PR answers `MERGED` with no
  lookup. The rest are asked on background threads (`defer_lookups`) and answered from memory:
  `MERGED` is final, an open or failed answer is asked again after 10 minutes. Until the first answer
  the member is unverified, and the page says how many PRs are still being asked. Waiting is not a failed read:
  while first lookups are pending and none failed, unread specs do not mark the portfolio summary partial.
  `/api/shell` says `checking` (pending, or ended during that read), and the page asks `GET /api/checked`, held
  for up to 25 s until no first lookup is pending, then reads again once. It is the end of the read the person
  asked for, like the page that waits for the start-up refresh: no timer, and nothing is fetched. At most three are
  asked at a time, so a provider CLI does not take the CPU from the page. A `MERGED` answer is also kept for
  the next run of this machine under the user's cache root (`specs/merged_prs.py`, keyed by the repository):
  it only spares a lookup of the portal, and no write rests on it. A `CLOSED` answer is kept there too, and the
  next run shows it while it asks again, since a closed PR can be reopened.
- **One state per page** (spec 2994). A panel read, and the whole of `/api/shell`, runs inside
  `store_loan.one_read`: the first verb resolves the store's tip, the reservations and the remote, and the
  others answer from the same ones. The next page resolves them again. A write never runs inside it.
- **Repeated reads.** `store_loan.verb` keeps the answer of a read verb (`activity`, `findings`, `flow`, `forecast`, `list`, `milestones`,
  `notes`, `okrs`,
  `projects`, `rank`, `schedule`, `section`, `show`, `status`, `waiting`, never with `--write` or stdin) while the store's refs, the day, the
  live reservations and the `.agents/quenching*.json` mtimes stand (a `notes`
  answer is also kept per reader, below). An answer that asked for a PR state also falls when a PR answer
  changes; the others stand, and the same state answered again changes nothing. One that asked for a PR still
  open, or whose lookup failed, also falls once that answer is 10 minutes old: the next read asks again in the
  background and shows the answer held meanwhile. A
  backend without `index_signature` is never cached, and no write ever comes from memory.
- **Derived once.** A change of the store drops every kept answer, so the next read runs its verbs again, but
  not the parse of the store: while a read verb runs, the git backend keeps the derivation of each document by
  its blob (`keep_derived`) and derives only the ones whose blob changed. A write and the CLI derive every
  document they judge. The replay of the clone's pending writes is kept for the pair of commits it came from,
  and the parser of `cq specs` is built once per process.
- **Made once per content** (spec 2994). What a verb makes from the whole store (the scope of the milestones,
  the departures, the feed by spec) goes through `SpecBackend.kept`, whose key is the content it was made
  from: the phase and blob of each document, the blobs of the feed, the configuration. New content is a new
  key, so there is nothing to invalidate, and a fetch in the middle of a page cannot leave old content under
  the new tip. Like `keep_derived`, it is on only while a read verb runs, and who gets it never edits it.
- **No consolidated file of the specs.** Parsing 1,226 specs costs about 2 s, and reading the parsed result
  back 0.5 s, so a consolidated file would save little. On the store branch every write would rewrite it: two
  machines would conflict on it, and two versions of `cq` would disagree on its fields (`spec-backend.md`:
  a cache lives outside the repository).
- **Members of another repository** (spec 2774). A kept answer also holds the signature of each
  foreign store the read opened, and no request fetches such a store after its first read. A refresh renews
  the mirrors an answer needed since the previous one, each repository on its own thread, and waits at most
  25 s for them. A renewal still running after that over a mirror older than 60 s answers `unreadable`, as
  does one that failed, never `missing`. A repository no epic names any more is not renewed.
- **`QUENCHING_SPECS_NO_FETCH`** stops the refresh of the portal's own store and of the foreign
  mirrors. It does not cover the reservations, which a refresh still fetches.

## The first paint and the way back

- `GET /api/frame` answers what `/api/shell` answers with nothing counted (no summary, inbox or events): it
  runs no verb and takes no lock, so the navigation is drawn while the store is read for the first time.
- After printing its URL the server derives the whole store on a thread (`store_loan.warm`), ahead of the first page.
- A screen already seen opens with the data the page holds and is checked by a conditional GET: a 304 changes
  nothing on screen, and a refusal or a server that does not answer replaces the data and is said. Two
  readers of one path share the request in progress; a write starts a new one. A screen that was already read keeps
  its data when a reread fails, and says so (§A read that failed or came back incomplete).
- While a write is being sent the shell asks `GET /api/send`, the state of the sending alone, each second.

Measured on a throwaway git store of 250 open specs, 10 epics and 80 archived members, with a
provider that takes 1 s per call: first `/api/shell` 0.9 s, board under 0.1 s, one move 0.4 s. On a copy of
this repository's store (1,950 specs, 320 open, 10 epics, 311 writes pending) right after a change:
`/api/shell` 0.8 s, board 0.6 s and one spec 0.3 s, against 11.0 s, 7.4 s and 6.6 s before the derivation
and the replay were kept; a screen already seen is drawn in under 0.1 s, a board of 310 cards included.
On a copy of a consumer's store (1,226 specs, 27 milestones, 10 areas, 62 PRs to ask of Azure DevOps), from
the start of the process to the answer over HTTP: the board 5.0 to 6.2 s against 171.9 s before spec 2994, on
the same machine at the same load (about 9 on 12 threads), and 1.5 s after one spec changed. With the machine
at three times its capacity the same start took 12 to 18 s: the time is CPU, not the network.

The portal is the interface of configuration and board: the Configuração panel edits every key of
the registry, in every layer the key takes, and the settings an extension declares, with a review of the lines that change
before anything is written, through the writer of `cq config set`. The portal runs on demand from the CLI; nothing
starts it by itself, and no daemon or service keeps it alive.

## A read that failed or came back incomplete

No screen shows old or partial data as if it were current and whole (spec 3027), and no failed read takes an open screen
down (spec 3069).

- **A refusal is said in a sentence of the portal, never in its own words** (spec 3150). `panel.shown_reason` is the one
  filter: `Refused` passes every message through it, so the role guard, a verb, an exception of the store and a panel
  that forgets are all hidden alike. A sentence written with `tr` stays; any other text is printed on the portal's
  terminal and the screen gets the one sentence of its code, which says what to correct and ends "o detalhe está no
  terminal do portal"; a code with no sentence gets the general one. Of `extra` only what the page acts on stays
  (`created`, `changed`, `conflicts`, `plan`, `unknown` and the role's fields). Words quenching wrote for a code with a
  sentence are shown: the roles that may act, named in the role refusal, and the `remedy`, through `shown_error`. The
  words of a project's own panel or host go as written. A panel's own `storeRead` never leaves the server, which says
  its own. `tests/test_portal_no_leak.py` sends every write of the server's table with a remote that does not answer and
  holds each to the code of the refusal it must reach.
- **A reread that fails keeps the screen.** `ResourceView` draws `Stale` above it: "Pode estar desatualizado", the time
  of the last good read, the reason and "Tentar de novo". A screen that draws its data without `ResourceView` places
  `Stale` itself. A notice of the page says the same of the counts of the shell, and a refresh that failed keeps its
  reason in another (`role="alert"`). A first read that fails is still an error.
- **An open screen outlives the frame.** Once the shell drew the screen of a panel, a summary that comes back failed, or
  a panel that stopped being set up, is a notice above it: what failed, since when, why and "Tentar de novo". The panel
  that was not open yet says "indisponível" in its place. A first `/api/shell` that fails keeps the navigation and the
  screen opened over `/api/frame`, and the bell says that the notices were not read.
- **One "Tentar de novo" asks for everything that failed.** `useResource` keeps the reads of the page that stand failed;
  the button of `Stale`, of `ResourceView` or of the frame reads all of them and the frame again. The button of the frame
  also moves the `tick`, so an extension's screen that reads by itself is told. No write is sent again.
- **A refresh, good or failed, takes no text being typed**, its focus or its cursor. A form about an item of a list keeps
  the item it was opened for: the row of Esperando stays, marked as out of the queue, and the reply to a note is drawn
  outside the list (`NoteReply`). What the text answers does not change either: a change asked of a spec is still one when
  the spec was approved meanwhile, and the reason for a date stays with its milestone. A row that changes place gives the
  focus back (`useKeptFocus`). Leaving the screen, or a tab of it, still drops the text.
- **What was not read is named where it would be**, with the reason and "Ler de novo" (`NotRead`), never as empty and
  never as zero. `spec` asks its sections in one call and, only when that is refused, one by one: it answers `unread`,
  `{heading: reason}`, and the rest of the page. With a section unread, `version` is null and `can_approve` false:
  nobody approves a text the screen did not show.
  `epic` does the same with the sections it quotes. A feature that does not open has `unread`, why, and no stories; one of
  its sections is named in its `unread_sections`. The health names the feature, and each count of stories without it reads
  "ao menos N", in the label and the title of its bar too. An epic whose own `status` is refused is still an error.
  The home number of the epics' progress is a floor over the epics read, names how many were not, and draws no bar.
- **An epic that cannot be read is named on the board** (`epics_unread`: `id`, `title`, `reason`). The specs the store's
  index (`composites`) puts under it keep its name, without the wave. A board filtered by an epic not read whole
  (refused, or with a member line the grammar does not read) answers `partial`, and its counts read "ao menos N"; a
  floor of zero is "não se sabe". The label of a column (`aria-label`) says the count the column shows.
- **A GET cut by the network is asked once more**, after 200 ms, whether the request or the body was cut. An answer,
  even a 500, is not asked again, and a write never is: the first one may have reached the server. This is no timer:
  nothing is read that a person or a screen did not ask for.

## What the portal writes leaves the clone

A panel write is followed by a push of the store's pending writes (spec 2876), so what is said on the portal reaches
other clones without `cq specs push`.

- **Behind the answer.** `server.py` calls the loan's `send_soon` after the write; the click is answered at once.
  Writes within `SEND_DELAY` (1.5 s) leave in one push, and one push runs at a time. The sender opens a store
  instance of its own, so no read waits on the network; a concurrent `cq specs push` or an agent's is settled by the
  store itself (compare-and-swap on the pending ref, `--force-with-lease` with retry).
- **Only the store branch**, never a code branch. The push adds no permission: it carries what was already written
  under the role policy. A read-only portal and a clone with no `origin` send nothing and say nothing.
- **A failure loses nothing.** The writes stay pending; `/api/shell` carries `unsent` (`{sending, since, code,
  message}`) and the shell says they are only in this clone, why in one line, and offers to try again
  (`POST /api/send`, same token, Origin, content type and read-only gates). What is pending is read from the store,
  so it survives a restart; the reason of the last failure lives in the process.
- **The portal's git asks nobody** (`common.git.unattended`): every request (`Portal.handle`), the background push
  and every refresh run with no
  terminal prompt, no askpass, no interactive credential manager and ssh in batch mode over the person's own ssh
  command. A credential helper or an ssh agent that answers alone keeps working.
- **What the banner says.** How many writes wait, "Enviando ao remoto…" once a push runs past `SLOW_AFTER` (5 s), and
  the cause by `code` (`sp-portal-auth`, `sp-portal-refused` for a hook), never the remote's text.
  `without_credentials` masks a token in a URL query.
- A server start sends nothing by itself.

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
`inbox` (`InboxItem`s), `today` (`Event`s, what the store recorded today), named `reads` and named
`writes`. A `Summary` may carry `metrics` (`Metric`: a number with its label, words and source), which
the home screen shows. A panel also names its `icon` and, when it is more than one entry of the side
navigation, its `links` (`view`, `title`, `icon`). A write is an `Action` naming one action of
the role policy (`specs/roles.py` `ACTIONS`), or an empty action for a write the policy does not
cover (the Configuração and Deploy panels below); an extension's names its own actions. A read or write refuses by raising `Refused(status,
code, message, extra)`, whose `extra` fields (`remedy`, `plan`, `conflicts`) are merged into the error body. `portal/panels/__init__.py` lists the core's panels; each must pass `check`, or the
server refuses to start. A summary that raises is that panel's `unknown` state with the exception's
name, never the shell's failure.

**The Configuração and Deploy panels.** Both sit in the `settings` section and move the pages of the
old portal onto the panel model (spec 2694). Their payloads are the old portal's, moved to
`quenching/portal/settings_data.py` and `deploy_data.py`. Neither write is covered
by the role policy (`Action(run, action="")`), as before: the token, `Origin` and `--read-only` guard
them. Screens `shell/screens/configuracao.js` and `deploy.js` import only the kit and, in `configuracao/`, the modules of the
first.

- `configuracao` (`#/configuracao`): the read `schema[?category=&key=]` is the carrier of `cq config schema
  --values` (an unknown category is `404 cq-config-category-unknown`), and `guide` answers the groups, sections, parts,
  editors and words of the keys in the portal's language, those of the extensions after them. **The screen writes with
  `apply`** `{changes: [{key, layer, action, value}], confirm, versions}`, in the layers `user`, `project`, `branch` and
  `local`. Without `confirm: true` it judges every change, writes nothing and answers `errors`, one per refused change, and
  `files`, one per layer that moves, each with its path, its `version` and the lines of the diff; a private value of a
  versioned file is masked there. With it, one error refuses the whole set, `versions` must repeat the ones the review
  showed (`409 sp-settings-version-missing`), and a layer that moved since is `409 cq-config-changed` with nothing
  written. The branch is written first, because it is the write a remote can refuse; a layer that fails after another was
  written answers `409` with `changed`, the layers already on disk. The older write `set` takes `{key,
  layer, action, value, confirm, expected}`: only `project` and `local` layers (`sp-settings-bad-layer`), `set` or
  `unset`, run as `cq config set|unset` in process; without `confirm: true` it answers the preview
  (`dryRun`, `previous`, `value`, `path`) and writes nothing; with it and `expected` (the `previous` the screen
  showed) the key is written, and a layer holding another value by then is `409 cq-config-changed` (below). Registry
  refusals keep their code (`cq-config-key-unknown`, `cq-config-value-invalid`, `cq-config-scope-project`, `cq-config-scope-private`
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
- `ajuda` (`#/ajuda/<page>[/<section>]`): the read `content` answers the whole help in the portal's language, and the screen
  searches what it already read. The pages are data in `quenching/portal/help/`: `pages.json` holds what does not depend on
  the language (the order, the group, the module, the links to other pages and to settings) and `pt-BR.json` and `en.json`
  hold the words. Text between backquotes is code; no markup is read. **A page never names what does not exist**:
  `test_portal_help.py` compares the commands, the flows, the fronts, the settings and the modules the pages name with what
  is shipped, and the two languages piece by piece. Every vertical has a page, which says whether its module is in the
  deploy manifest of the project.
- Both writes run under the portal's lock and a process-wide stdout lock (`settings_data.STDIO_LOCK`),
  because the verbs print to the captured stdout.

**A list never writes on its own change** (spec 3279). A closed native list changes on an arrow or a typed letter, so
a list whose choice writes, or adds a line to the request over Triagem, is chosen and then applied with its button
(`ApplyPick`, `js/kit.js`): the bulk "Responsável" and "Time" of the Portfólio and "Ligar a um marco" of the detail
panel. A list that only filters, groups or fills a form a button saves acts at once.

**A write names what the screen showed** (spec 2941; first promised by 2578, lost when spec 2695 removed the old
portal and its test). A write that states what a person read, or replaces a value they saw, sends that value back
and is refused with `409`, nothing written, when the store says something else. The comparison is made inside the
verb that writes, on the document it writes, never on an earlier read.

- **Approval.** The reads answer `version`: the spec id, the title and one `section_version` per filled section,
  without `## Execution` and without `## Discoveries`, where the `blocked:` lines are. One function (`approval_version`) makes it on every side, from the STORED bodies the
  answer was built from, never from a text trimmed for the screen. Only the detail of a spec approves (spec 3155), so
  only `spec` answers it: a spec waiting for approval in `decide` or in the home queue carries neither the `approve`
  action nor a version, and its row is the link "Ler e aprovar" to that detail, whose button opens the tab "Documento", where the approval is. `approve` takes `{spec, version}` and runs
  `record <id> approved --expect=<version>`: `409 sp-approve-changed` names what changed in `changed`,
  `409 sp-approve-version-missing` is a call without one, `422` a wrong shape. A record, event or note alone refuses
  nothing. The detail reloads and the person approves the current text.
- **Effort.** `effort?id=` answers `version` over the fixed values (an estimate moves with the history and is left
  out); the write takes it and runs `effort --expect`: `409 sp-effort-changed` or `sp-effort-version-missing`.
- **Configuration.** The confirmation of `apply` takes `versions`, one per file the review showed, and that of `set`
  takes `expected`: `409 cq-config-changed` or `sp-settings-version-missing`.
- **Epic team.** `epic-team` takes `shown`, the team the table showed for each chosen epic (empty: none):
  `409 sp-team-changed` or `sp-team-shown-missing`. Every choice is compared before the first write, and each write
  runs `team <id> <team> --expect=<shown>`. A second approval of an approved spec is `409 sp-record-write-once`,
  saying who approved it and when.
- Approval, effort and epic team fetch the store first, so another clone's change is seen; a remote that does not answer
  refuses the write. A write that lost to another process in between is judged again, up to three times.
- The command line without `--expect` compares nothing: there is no screen whose read it could answer for.

**Routes.**

- `GET /` — the shell page, with the token; the `?nonce=` trade as below.
- `GET /screens/<id>.css`, `GET /extensions/<name>/<file>` — what an extension declared; need the token.
- `GET /static/<file>` — the shell's assets under `quenching/assets/portal/shell/`; no token.
- `GET /screens/<id>.js` — `shell/screens/<id>.js`, only for a mounted panel that declares a screen; no token.
- `GET /api/frame` — the same shell with nothing counted (§The first paint and the way back).
- `POST /api/refresh` — brings the store up to date and waits; no write, so `--read-only` and the role policy do not
  refuse it, and the token, `Origin` and `application/json` do. `storeRead` in the answer says the remote did not answer.
- `GET /api/send` — `unsent` alone; `POST /api/send` tries the sending again.
- `GET /api/search` — `items` and `unread`, what the panels list for the search and what was not searched (§The
  extension contract); asked when the palette opens.
- `GET /api/shell` — `project`, `root`, `sections`, `refreshing`, `refreshedAt` (ms, null before the first), `read_only`, every panel's
  declaration with its `summary`, `inbox`, the items of every available panel, `cards`, `today`, the 7 newest
  events of the day, `brand` (`name`, and `logo`, a path or empty), `store`, the backend's name, and `user` (§The
  user; `GET /api/frame` carries it too, without the person of the directory).
- `GET /brand/logo` and `GET /brand/brand.css` — what §The brand describes; both need the token.
- `GET /api/panels/<id>/<read>` — the panel's read, with the query string (last value per key).
- `POST /api/panels/<id>/<write>` — the panel's write on a JSON object body; before it runs, the role
  policy of its action (`guard_action(..., agent=False)`), a person's rule even where the server runs inside an
  agent, since the agent's rule is never stricter; its refusal is a 403 carrying the
  policy's code (`sp-role-forbidden`) and whose warning rides on the answer as `roles`. A write with no role action skips that
  check and keeps every other gate.

**A button the role refuses is not offered** (spec 3028). `GET /api/frame`, `GET /api/shell` and every panel read
carry `denied`, `{"<panel>/<write>": "<who may>"}`, while the policy refuses this person a write: the server asks the
same `guard` the write asks, once per action, and a write that checks a further action names it in `Action(also=…)`
(`child-new`: `capture` and `plan`). A warning is no refusal, a write with no role action is never listed, and a
read-only portal asks nothing; with nothing refused the key is absent. The answer carries role names only, never who
is reading. A screen hides the listed buttons, says which role may (`may` and `RoleNote`, `js/kit.js`), and the inbox
drops the action of a listed write. The refusal of the write stays the protection.

`/api/shell` and every panel read carry an `ETag` hashed over the body and answer a matching
`If-None-Match` with a bodyless 304, on which the kit reuses the held data. An unknown panel, read, write or route is a 404
(`sp-portal-not-found`); a root that vanished is a 410 (`sp-portal-root-missing`).

**Gates.** The codes of §Security guarantees: loopback
only (`sp-serve-host`); the token in the `qtoken` cookie or the `X-Quenching-Token` header, never in a
URL (`sp-portal-token`); the printed URL holds a one-use nonce that `GET /?nonce=` trades for the
cookie; `Host` must name the bound address (`sp-portal-bad-host`); `Origin`, when sent, must be this
server and every POST sends it (`sp-portal-bad-origin`); writes need the media type `application/json` itself, whatever its parameters say (415),
at most `MAX_BODY` bytes (413, and the connection closes: what was not read would be taken for the next request),
a JSON object nested at most `MAX_DEPTH` deep holding only UTF-8 text (400), a text field of another type being
`400 sp-portal-bad-type`, and are refused `403 sp-read-only` under
`--read-only` or a read-only store before the body is read. Every page, asset and screen carries
`Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';
img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, `nosniff`, `no-referrer`
and `no-store`.

**Shell.** `shell/index.html` (`lang` is the portal's language, no inline script or style) loads `portal.css`, then
`/brand/brand.css`, and the module `js/shell.js`. §The frame and the components describes what it draws.
The palette (`Ctrl+K` or `/`, arrows and Enter, focus trapped) finds the screens and, from the board read,
the open specs and the epics. A typed query shows 12 results and, when more matched, says "Mostrando 12 de M".
When the board was not read, or the panel `tarefas` is unavailable, it says "As specs não foram buscadas" with the
reason, never "Nada encontrado". Routes are hashes, `#/<panel>/<view>`; the theme (`portal-theme`) and the
folded navigation groups (`portal-nav-closed`) persist in `localStorage`; each panel's screen is imported
from its `screen` URL. A screen imports `/static/js/kit.js`, which re-exports Preact and htm and carries
the API client, `useResource`, the icons, the components and the states, and nothing else but the modules
of its own folder, by absolute path (`/static/screens/<id>/…`). Data is rendered as text by Preact; no
module of the shell uses `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `dangerouslySetInnerHTML`, `eval`
or `new Function`.

**Tarefas.** The panel `tarefas` (`portal/panels/tarefas.py`, section `work`, spec 2692, ported from
bricksmith's `panels/tasks.py`) reads and writes through `store_loan.verb(root, argv, stdin)`, which
runs `cq specs <verb> --json` in this process, one verb at a time and on streams of its own (§A host that answers for
other people); so each read answers what the verb answers and a refusal keeps the verb's `code` (an unknown id
404, a lost race 409, read-only or role 403, any other 422). Reads: `board` (the open specs of
`cq specs list --full` in the order of `cq specs rank`, as stage columns and as `lanes`, filtered by `q` and by what
`offers` holds (§The project portal, The filter bar); a lane is a step that groups derived stages: Capturada (`captured`), Desenho
(`proposed`, `designed`, `ready`), Execução (`approved`, `executing`), Revisão (a build with `reviewed` or
`pr`) and Concluída (the delivered specs the board's rule still holds, §Concluded specs, from the activity feed, the
10 newest with their detail; absent on a store with no feed and under a filter). Each card carries its epic, tasks, team, person,
age and whether it waits for a person; a spec with a blocked task, or a task line the grammar does not read (`malformedTasks`, spec 2563),
stands in the `blocked` column, keeps its lane, and its card carries the lines in `malformed`; each card says in `reason`,
from the fields of its `rank` row, why it stands where it does; `version` hashes the `(id, rank)`
pairs), `spec?id=` (`status`, `section` and `show`: sections with their markdown, tasks, old notes of a `blocked` or older spec,
`decision:` lines of `## Design` and `## Discoveries` (blocked or older specs), the count of open findings with `cq specs findings --spec <id>` and the findings the spec took, records, branch, PR, the `trail` of steps with the dates its records hold, its epic, its
place in the ranking and what it depends on and what waits for it, from the schedule's edges), `epics` (the open declared epics), `epic?id=` (the `composition` of `cq specs status`:
waves, members, features with their stories and the stories of none, `after` edges, progress, critical path and `malformedTasks`; an epic whose only member
line is unread is a 422 `sp-portal-not-epic` naming that line) and `decide` (what `cq specs waiting`
lists, with its groups per person; §Effort on the screens) and `findings` (§The findings screen). `spec` carries
`malformedTasks` only when the spec has such a line, and the screen lists them. Writes, each with its role-policy action (`specs/roles.py` `PORTAL_ACTIONS`):
`capture` (`capture`; `new`, with `--subject`
when the store declares subjects, the board answering `subjects` and `default_subject` and an
undeclared one being 422, the problem on its stdin and keeping its indentation: one write, so a refused text
creates nothing), `note` (`capture`;
a `decision:` text is `discover <id> -- <text>`, any other one is a PO note, `note --subject=risk|decision`) and `approve` (`approve`; `422 sp-portal-not-ready` unless the ready gate
holds, then `record <id> approved` with `by: human`, only over what the screen showed, as below). Where the server runs inside an agent, `approve` answers
`403 sp-portal-agent-approve` before any read or write, the reads say `can_approve: false` with `approve_how` and
the screen says how a person approves: the portal they open themselves, or
`cq specs record <id> approved --set=by=human`. Nothing in a request chooses the author. Known limit: a process that
clears or denies its own agent markers before serving is not detected. A spec id must be digits or `owner/repo#digits`
before it becomes an argument. The screen (`screens/tarefas.js` and `screens/tarefas/`) has the views
Board (opens on **Fila**, one list of the open specs in rank order, each with its position and the reason of it; the other
groupings are by step, feature, milestone, team, person and complexity, and the choice persists in `localStorage` as
`portal-board-group`; `Sem pessoa` and `Sem complexidade` come last. The position is the spec's place in the whole ranking
of open specs, epics left out, the same number on the board under any filter and in the spec's detail: the server counts it.
A filter nothing matches says so and offers to clear it, speaking only of what was read when the read is incomplete.
The portal shows the order and never changes it (spec 3263): the autopilot writes it. The filter bar and a footer whose counts filter, except the count of decisions, which links to Esperando) and
Esperando; a spec and an epic have no view and open in the detail panel (§The project portal, The detail panel); `epics` redirects to the Portfólio, and `new` is the board with the capture open. The markdown renderer builds nodes, tables included, and keeps
only http(s), `#` and relative links. What both panels derive from a verb's answer (step, epic, wave name,
age) lives in `portal/panels/reading.py`.

**The filter bar (spec 3326).** The Board, the Portfólio and the Gantt draw one bar, `FilterBar` of `js/filters.js`,
whose table holds the label, the order and the "all" text of each filter once: `q` (title or #id), `project`, `team`,
`owner`, `type`, `epic`, `milestone`, `tag`, `health` and `done`. A screen says which it accepts and passes the options;
one with nothing to choose is not drawn, except `owner`, which is always there with "Todos": when everything was read and
there is no declared person and no spec with an owner, a disabled line of its list says "nenhum responsável declarado".

- **The address holds the choice**, by the ids of the store, beside the open item:
  `#/portfolio?team=x&owner=y&d=spec:12`. Only `js/address.js` reads and writes that query, and its `passes` is the one
  test of a row. A change replaces the entry of the history, so Back leaves the screen. Between two entries of one screen
  with the item open in either, the filters in force win: closing the panel never brings an old choice back.
- **A line needs one spec that passes every filter**, the one that picks the group of the mode included: a feature stays
  by itself or by one story of its that passes all of them (spec 3334).
- **What can be chosen is one answer**: `offers`, of `portal/panels/offers.py`, from every row the read brings, concluded
  ones included, and the directory (projects, teams, people, types and milestones), whatever the other filters are. The
  epics are the open ones, and the type of an epic is offered on the Portfólio alone, where an epic is a row. A value it
  does not hold filters nothing, on the server too, and the bar says "não encontrado aqui". One the screen or the mode
  does not take says "não se aplica aqui". Both stay in the address until the person takes them out.
- **"Não encontrado aqui" is said only when everything was read** (spec 3334). One question answers it for all the lists,
  `read_whole` of `reading.py` over `offers.READS`, the milestones the page holds and what the screen adds in `also`: a read that is refused, that says
  `storeRead` or that names something it could not read makes `offers.unread` true. Every value that is missing then stays
  in force, on the server and on the screen, and the bar says "não lido aqui". A new source of a list goes into those
  reads, never into a flag of its own. A project in force that cannot be resolved refuses, and "não há projeto" is said
  only when the projects were read whole.
- **The way between screens.** "Ver no Gantt" and "Ver no Portfólio" carry the whole choice, never the open item. The
  menu keeps the filters of the screen that is open and opens another one clean.
- `done` is in the address only when the person chose, as `1` or `0`; without it the default is of each screen.
- Every filter that is on is a chip with its way out, at any width. Under 700 px of its own width the bar folds into one
  button that counts them. "Limpar" takes all out.
- The Achados keep their own address, and Marcos its one control. Acompanhamento offers its own six filters, kept in the
  same address.

**The detail panel (spec 3261).** A story, feature, epic, milestone and project open in one panel, at the right of the
mounted screen, and there is no other view of one. The shell hosts it (`js/panel.js`, bodies in `js/detail.js`), so the
screen behind keeps its filters and scroll. The open item is in the query of the hash, `#/<panel>/<view>?d=<kind>:<id>`, beside the filters, with
`kind` one of `spec`, `milestone` and `project`; a feature and an epic are specs, and the read says the level. Every
link to an item is built by `detailHref(kind, id)` of the kit, or `itemHref(href)` over an address the server gave.
`#/tarefas/spec:<id>` opens the Board and `#/tarefas/epic:<id>` the Portfólio, each with the panel. The panel closes,
never collapses, on its button, on `Escape` and on Back, and gives the focus back. Its width moves by mouse, touch and
arrow keys, from 360 px to what leaves 600 px to the screen (960 at most), and is kept in the cookie
`portal-detail-width`: the number of pixels only, `SameSite=Strict`, on the portal's path. Up to 1100 px wide it covers
the content, with no divider, and a dialog opened from it stays above it. The tables behind it follow the width of their
container, not of the window. "Trocar" and "Definir" write through the existing verbs, after asking the role policy, and
`owner` and `due` take `--expect`: a stale panel writes nothing. `--read-only` offers none, and a host the ones it opened.

**O grafo de um épico** (spec 3031), no fim da aba "Features e stories" do detalhe. O grafo tem uma onda por coluna: a largura do nó vai de 210 a 150 px conforme o
espaço, e só abaixo disso ele rola, com um aviso. Uma aresta corre nos vãos, em faixa própria, e nunca cruza um nó que não
é ponta dela; a crítica liga dois membros seguidos do caminho crítico, com o dobro da espessura e em `--accent-ink`, que
fica em 4,5:1 ou mais sobre o cartão nos dois temas e com qualquer cor de marca, e o nome do nó diz "no caminho crítico".
Cada nó com spec é um link com nome, e o que o
teclado alcança entra inteiro na parte visível. Qualquer membro abre na sua linha "Depende de" e "Libera", tirados do
`after` do épico e das features e do `dependsOn` do cronograma; uma feature responde pelas suas stories.

**A saúde de um épico é uma regra só** (`reading.health`), com a mesma palavra e o mesmo motivo no detalhe do épico e no
Portfólio. Conta membros, stories e releases em aberto, nesta ordem: `late` (data vencida, spec escorregando ou prazo do
épico vencido), `risk` (fim planejado depois do prazo do épico, ou spec bloqueada), `unread` (nada disso, mas algo não foi
lido: spec de outro store, linha do épico ou datas; a tela diz "Não julgada"; as stories de uma feature que não abriu, só
no detalhe do épico, porque o Portfólio as conta pelo cronograma), `on-time` (há data) e `undated`. O que não foi lido entra
no motivo sob qualquer palavra.

O prazo julgado é o que a tela mostra para o épico: o dele ou, sem um, o do marco que ele serve. O fim planejado de um
membro é o `end` dele, senão o `target`; um fim no próprio dia do prazo está dentro. O motivo diz os specs, as duas datas
e, quando o prazo vem de um marco, o nome do marco (o id quando ele não tem nome); com o prazo vencido a palavra é `late` e
o motivo ainda diz o que foi planejado para depois dele. Um épico sem data nenhuma não muda. Os marcos são lidos uma vez
por página, qualquer que seja o número de épicos: a leitura que a página já faz, senão uma só.

**As tarefas de uma spec** (spec 3030), na aba "Tasks" do detalhe. Cada tarefa feita mostra o sha curto do commit que o store
guarda, com o link para a página do commit quando o `origin` é GitHub ou Azure DevOps (spec 3035, §Read scope);
em outro host o sha fica como texto. As abas seguem o padrão do
WAI-ARIA (setas, Home, End; só a aba escolhida na ordem do Tab). O detalhe nomeia toda seção por escrever,
as que faltam para a spec ficar pronta primeiro; numa spec concluída, só essas.
The panels read the level, never `workItemType`: a spec with `level: epic` is an epic and is no card on the
board; every other spec is a card that says `Story` or `Feature`, with the features and epics that list it
(the `composites` of `cq specs schedule --all`, each with its level). A story with no feature reads
`Sem feature` when an epic lists it and `Avulsa` when nothing does. Filtering the board by an epic keeps its
members and the stories of the features among them.

**Início e Portfólio.** The panel `inicio` (`portal/panels/inicio.py`, section `overview`, order 0, spec 2693,
ported from bricksmith's `panels/home.py`) has no read of its own: its screen reads `/api/shell` for the
`metrics` of every panel, for what happened today and for the single queue, the shell's `inbox` merged from every available panel and sorted by state, heaviest
first, then oldest (`Portal.shell`). An item's primary action is a POST to a write of the panel that owns it, so it
passes the same token, Origin, `--read-only` and role policy as any write. There is no role filter and no failure
list: `InboxItem` has no `role` and no panel emits one. The panel `portfolio` (`portal/panels/portfolio.py`, section
`work`, order 20, ported from `panels/portfolio.py`) reads through `store_loan.verb`: `portfolio`
(one list, `rows`, of every open epic, feature, story and release, in the order of the table, each with its `level`, its
`parent` and `also`, the one table described below; and `indicators`, the metric cards described below, from `cq specs flow` read at
most every 10 minutes, each left out when the store has too little history) and `gantt?epic=&zoom=` (the bars, the edges, the critical path,
the milestones with their scope and every spec a row can name, from `cq specs schedule --all`, because the default
selection keeps only specs with an edge of their own). A planned date is the schedule's own `start`, `target` or
`end`, never derived, and the critical path, the slip and the forecast are read from the plan alone. Apart from it,
the Gantt gives each item a **recorded** span (spec 3252), what the store already holds of its time and never a guess:
an open spec that has not started is `waiting` from its capture to today; a started one (approved, or with a `branch`,
`pr`, `reviewed`, `run`, `buildCost`, `agentTime` or `swept` record) runs from its approval, else the first dated one
of those records, else its capture, to today; an archived one ends on its last `archive` event, else `reviewed.date`,
else `pr.date`, and with none only the start is drawn and said so. A recorded date one day after the reader's today is
a writer whose day already turned: it is drawn as today, and the text keeps the recorded date; one further ahead is wrong
and counts as not recorded. A line draws the plan when it has one, else the
recorded span; the legend (§The Gantt legend), the line text, the tooltip and the table say planned, recorded or
waiting, so the pattern and colour never carry it alone. The bar of a team, epic or milestone covers its lines and names each kind; the load
view counts planned and recorded work, never what waits (§The load view of the Gantt). Recorded dates stretch the axis at most 12 weeks before
today: an earlier bar starts at the edge with a mark and its text gives the real start. Where today does not fit, the
timeline opens scrolled to it. `zoom` is `week` or `month` (else `422 sp-portal-bad-input`). The Gantt (`screens/portfolio/gantt.js`, no echarts) is HTML rows with
measures set as style objects, in four modes: by milestone (its stories), by epic and by team (features, plus the
stories outside one) and load (§The load view of the Gantt). "Mostrar concluídas" shows or hides the concluded
lines (§Concluded specs). The filter that names what the groups of a mode are (milestone, epic or team) picks the group;
every other one picks lines, and a group stays while it holds a chosen line, a hidden concluded one of a milestone or an
epic included. A feature is chosen when it or one of its stories is, and a human step by the specs it holds. The bar, the
counts and the date of a group are of the whole group, whatever is chosen. By epic, a line that only
concluded epics hold is drawn under the nearest open epic above them (`under`), where the walk stops at an abandoned one, and
enters no bar, count or date of that epic (spec 3401). The health is not applied here: the read has
none (spec 3326). A
milestone's date is a diamond. Bars are not dragged. The same bars are repeated as a table, which writes the
dependencies, the critical path and the slip. With no milestone declared it opens by epic.

**The one table of the Portfólio (spec 3264).** Epics, features and stories are rows of one table, with an icon per
level. A record appears once. Its `parent` is the feature that lists it, else the epic; a release and a round of the
autopilot are no home, as `organises_work` says. With two homes it sits under the first in the order, and `also` names
the other. Siblings follow the order of `cq specs rank`, and a parent with no place of its own takes that of its first
open child. A child is the same row as a root plus a mark of nesting. Every row has the same cells: title with icon and
tags, team, owner, progress (stories of an epic or a feature, tasks of a story), state (the health of an epic, the step
of the others), next milestone and due. A row has no button and none moves: the portal shows the order and never changes it (spec 3263), the
autopilot writes it. Epics open folded when there are more than 20 root rows,
and the fold is kept per row. A filter that matches a child shows its parents too, marked as context and out of the
count, and opens them. The project filter does the same on the server (`context: true`).

**Filtering and grouping (specs 3157, 3264, 3326).** The filter bar filters the rows of all three levels, health
(epics have one) included, and its health counts follow the other choices. "Sem responsável" is an option when somebody is
named and an open spec has nobody. "Agrupar" applies to the root rows, and their children
follow them: by team, by milestone, or by "Trimestre" when a root has a date of its own (`due_is` is `epic`), read from
the text of `due` with no time zone. The groups of quarters come earliest first, then "Sem data própria" and "Não
lidos". A choice whose option is gone after a reload is not applied.

**The selection bar (spec 3264).** Selected rows are changed by one bar, with the change of owner, of team, and two
multiple-choice lists, milestones and projects. `owner` and `epic-team` run one verb per spec, only over the value the
screen showed (`--expect`; a moved one is `409 sp-owner-changed` or `sp-team-changed`), and a later failure names what
was already recorded. `place` adds the whole selection (up to 100) to every chosen milestone and project in ONE `place`
call, one commit, all or none. Taking a spec out of one is done on the spec. `epic-new` and `epic-link` left the portal:
an epic is created with the agent. "Nova story" opens the capture dialog of the Board, `js/capture.js`, which the kit
re-exports.

**The metric cards (spec 3264).** Each card draws its weekly series as a small SVG whose values are its text, the last
point equal to the number shown, or says "sem histórico" with fewer than 8 weeks of data. A help button in the top
right corner, outside the card's link, says how the number is counted. The series are `series` of `cq specs flow`;
"Espera por decisão" keeps no past readiness, so each earlier point counts the specs between `refined` and approval.

**Acompanhamento (spec 3365).** What is blocked now and what was delivered in a period, the first item of the Specs
menu. It is the panel `entregas` (`panels/entregas.py`), so `#/entregas`, the address of the screen it replaced, opens
it. It only reads: one read, `entregas[?period=7|14|30|week|month][&owner=&team=&milestone=&project=&type=&epic=]`,
answers the page, so every number comes from the rows the page lists; a filter value no list offers is ignored.

- **Blocks** are the open and proposed human steps and the blocked open specs none of them holds, the oldest first, one
  with no date last: what is missing, who unblocks it, since when, what it holds and the nearest milestone.
- **A delivery** is a spec archived as delivered that lists no member (an epic, a release and a feature with stories are
  containers), on the day `closings` derives, the one Portfólio reads. An abandoned spec is never one; a done spec with
  no closing day is counted apart and said. Where the feed cannot be read the page says so and shows no number.
- **The previous period has the same length**: the days just before; the same weekdays of the week before; the same days
  of the month before, or the days just before the 1st where that month is shorter. The week starts on Monday.
- **The numbers.** Time until delivery is the calendar days from the spec's date to its closing day (median and 85%,
  nearest rank); a correction is the type `bug`, `defect` or `hotfix`. The requests of the period follow only the team
  and type filters. Teams are ordered by count and people by name: the page ranks nobody, and opens on the teams.
- **The release card and column** show only where some spec of the store has a `released` record.
- "Copiar resumo" copies the period, the numbers and the blocks as text. Every chart has its values in text.

**Marcos (spec 3266).** The panel's read `marcos[?id=]` (`panels/marcos.py`; an unknown id is `404
sp-unknown-milestone`) answers every milestone as a row **ordered by date, always**, those with no date last: date,
situation with forecast, owner, progress, what is missing, impediments and the projects that link it. The impediments
count of a row is what is blocked: its steps nobody has closed and the blocked stories none of those steps holds (as
`steps.held_specs` answers, through a composite too), so one block on someone outside counts once; never the order
between specs (specs 3275 and 3294). Acompanhamento lists the steps and, of the blocked stories, those no step holds; the detail lists keep
both the story and the step. With no id it
chooses no milestone. The screen is a table with that fixed order, with no order number; the portal writes no order
and the screen says that the autopilot writes the order of the specs (spec 3263). Delivered milestones are hidden by a
filter that is on by default, and one with no date is marked.
`#/portfolio/marcos/<id>` addresses one milestone (the shell passes the third segment of the hash to the screen as
`item`), whose detail is the side panel: the motive, impediments, history, stories, effort, notes and what it shares with other
milestones live there and the screen keeps none of them. The panel shows two groups: "Bloqueado", the stories
`impediments` answers as `blocked` and the open and proposed human steps (each with who follows it up and, when said,
whom it depends on), and "Ordem entre specs", the stories another one waits for (`dependency`). A blocked story with
no step shows its reason in the Tasks of its own detail and asks for no "depends on". Closed steps show apart, with their result. The scope and the counts are `cq specs milestones <id>` and nothing recomputes them: the Marcos
screen, the Gantt, the board filter, the portfolio and the spec view read the same verb. The forecast of a milestone on
a screen is the queue's (spec 3274): the `before` side of `cq specs forecast --what-if "" --seed 1`, which judges each
milestone at the place of its last spec in the `rank` order, so the work ahead of it is counted. One read answers all
the milestones of a page, and none is made when no milestone needs a date (open, dated, with stories left and no
doubt about them); `forecast --milestone` keeps its own question, the stories of one milestone as if everybody worked
on them, and no screen asks it. One seed, so two screens agree; with too little history, a refused read or a milestone
the answer does not carry, no date and no chance are written. The Marcos screen says once that the forecasts assume the
team pulls the specs in the order of the ranking, and the milestone panel says it beside the date. The situation is `Entregue` (delivered, or nothing left), `Atrasado` (the date passed), `Em risco` (a blocked
story, or a forecast off track), `No prazo` (a forecast on track) and otherwise no seal. "Executar o que está pronto"
shows `/quenching-specs orchestrate <ids>` to copy: the portal starts no process. Today, for the situation and for the
"hoje" line of the Gantt, is the local day of the machine that serves the portal (`common/dates.py`, spec 3153), not the
browser's and not UTC; `cq specs forecast`, `milestones` and `rank` take the same day (spec 3196). The day of a
finding's last change and of an OKR contribution is that local day too, sent by the panel beside the stamp (spec
3301). Changing a date
requires the reason, written as `milestone-set --why`.

Below the table, Marcos has two sections that write nothing (spec 3364). "Datas que mudaram desde" reads
`date-changes?since=` — the `due` entries of each milestone's `history` on or after the chosen local day, from the list
alone. "E se a prioridade mudar" reads `simulate?milestone=[&ahead=1][&add=N]`: `forecast --what-if` with the screen's
seed (`order=` with the milestone first and the other declared orders kept, `add:M=N`), shows who misses the date and
gives the PO request to copy, naming the milestone by its id alone. An epic row of Portfólio says what its milestones
say of it (situation, forecast and, with none, why and the PO request to copy) through `marcos.epic_outlook`, over what
the page already read: no store read is added.

**Projeto (spec 2790).** The read `projeto[?id=]` (`panels/projetos.py`, an unknown id is `404 sp-unknown-project`;
by default the first active project) takes the progress from `cq specs projects <id>`, the totals of each milestone
from `cq specs milestones <id>` and, from the one `projects <id>` read, which milestones each spec serves. The screen
(`#/portfolio/projeto/<id>`) is a timeline built on the milestones: each is a diamond on its date with the stories
still missing under it, a count of those outside the project, a group "Sem marco" and the project's epics and
features. Only a spec with a date of the schedule draws a bar. A milestone carries only "Entregue" or "Atrasado", the
situations that need no forecast. The listings (Portfólio, Board and Gantt) take `project=<id>` and keep the specs the
project reaches.

**Managing projects (spec 3255).** Every write is `project-set` or `place`, under `plan`; a hosted portal writes
them only where the host opened `plan`. The Projeto screen lists the projects and creates, edits, pauses, concludes, reactivates,
links, unlinks and removes them; its reads are `projects` and `project-form`, and its writes `project-new`,
`project-edit`, `project-link` and `project-remove`. The board selects cards (checkbox and bar, as `epic-team`) or
opens one card's dialog, and the spec detail has the same
dialog: they read `project-holding?specs=` only when opened
and write `project-link` of the Tarefas panel. The dialogs live in `/static/js/projects.js`, which the kit re-exports, so the screens still import only the kit. A link that would change
nothing is not written: a spec the project already reaches by itself, an epic or a feature is answered in `already`,
one reached only through a dependency or a milestone is linked, and taking out a spec with no link of its own is
answered in `kept`. A capture under the project filter takes `project`, a checkbox checked for an active project.
In the dialog of a spec, or of several, a project that every one of them holds only by inheritance is listed under
"Herdados" and is not offered in the select (spec 3301).

**Creating inside a project (spec 3266).** With an active project selected, the Projeto screen offers "Nova story", the
kit's capture dialog with the project fixed (its read answers `subjects` and `default_subject`), and "Novo marco"; a
paused or concluded project offers neither and says why. `milestone-new` takes `project`: `prioritize`, to create, and
`plan`, to link, are both checked, with the project, before anything is created; then come two writes, and a refused
link says that the milestone exists and stays outside the project, as the capture does.

**Writes of these screens**, each refused under `--read-only` and passing the role policy of its action:
`milestone-new` and `milestone-date` (`milestone-set`, `prioritize`; `milestone-date` takes `why`). The date is
compared inside the store write, on every retry over a newer view (`milestone-set --expect-due`), so a write that lost the race writes nothing (`sp-portal-date-changed`; the
screen sends `was`, the date it showed), `milestone-owner`
(`milestone-set --owner`, `prioritize`: a declared person or "" for none, compared with `was`, the owner shown, by
`--expect-owner`; a moved one is `409 sp-portal-owner-changed`), the project writes (`project-set --expect`, the name, goal, owner and state
the form showed, `none` on creation or `exists` on a link; a project changed or taken meanwhile is `409`, one removed
meanwhile is `404 sp-project-removed`, and nothing is written;
`project-set --remove-project` refuses `sp-project-linked` while the project links anything), `milestone-link` (`milestone <spec> --add`,
`plan`; the Tarefas panel has it too), `place` (`place --batch`, `plan`), `owner` and `epic-team` (the selected specs,
one `owner` or `team` verb each, `scope`) and
`child-new` (Tarefas: a story, or a feature with its first story, listed by the parent; `capture`, and the `plan` role
is checked before anything is created, because it links). A feature is a spec that lists members, so none is created
empty. A write of several verbs is not atomic: what can be checked is checked before the first one (both specs of a
feature pass `new --check`, the checks of `new` that writes nothing; a chosen spec that is not open), and a later
failure says what was already recorded. Where specs were created, the answer lists them in `created` and the form
keeps the typed text but does not send it again.

**Sending a creation form again (spec 2960).** Each creation dialog (`capture`, `child-new`,
`project-new`, `milestone-new`) makes a
`form_key` when it opens and sends it in the body. The server keeps, in memory and under the write lock, what the first
write of a `(panel, write, form_key)` answered: the same body answers it again and creates nothing, a different body is
`409 sp-portal-key-reused` naming the specs in `created`, and a refusal that wrote nothing is not kept. The last 256
forms are held, and the text of their answers up to 16 MB in all: a form whose text went is still not written again
(§A host that answers for other people). A restarted portal knows none. Text is never compared across keys, so two forms
with the same text are two specs. A leak refusal of these writes names the form's field and the kind of content, never the content;
a capture with no `subject` where the store declares subjects and no default is `422 sp-no-subject`, said in the
screen's words.

**Sending a note form again (spec 3154).** The forms that add text on the spec screen, in the decision queue and in the
reply dialog (`tarefas/note`, `revisao/message`) send a `form_key` too, kept as above. The key belongs to the body being
sent, not to the opened form: the same body carries the same key, a changed one a new key, and a success drops it, so the
same text written again on purpose is written again. When the answer is lost, the form keeps the text and says that it is
not known whether it was written, and that sending the same text again does not write it twice while the portal is
running. A form whose write refuses what already exists, such as a new objective, sends no key.

**OKRs (spec 2798).** The panel `okrs` (`panels/okrs.py`, screen `shell/screens/okrs.js`, section Trabalho after the
Board; `#/okrs` and `#/okrs/<id>`) shows each objective with its period and key results, the closed ones last. **It does
no arithmetic:** totals, the number of specs, what is left out and the bar positions (`totals.progress`) are what `cq
specs okrs` answered ([management-model.md](../workflows/management-model.md) §The contribution of a spec). A measure
draws two bars from the baseline to the target, never stacked: `medido` solid and `estimado` hatched, each with its
number in words, so colour is never the only difference. A participation lists the specs with the step of each. A key
result with no spec, a pending measurement and each contribution left out (`noEvidence`, `outOfRange`, `otherUnit`,
`abandoned`) show a warning with the reason; an objective or an `okr.json` that does not read is named. The detail lists
the contributions (spec, value, origin, evidence, date), 50 at a time with the total, the specs of one epic together so
a gain counted twice shows. An empty store explains what an objective is and offers the first one. The spec detail has a
card with the key results the spec contributes to (only where `status` says the store holds an objective).

Its writes: `objective` (create or edit, `okr-set`) and `result` (one key result, `okr-set --kr`), both `prioritize`;
`contribution` (correct or retire with a reason, `okr-link --motive`), `assign`. Each sends the `version` the screen
read (`--expect`), compared inside the store write: a different one is `409 sp-okr-changed`, nothing is written and the
screen reloads. The e-mail and leak barriers are the verbs'. The short form in a dialog, `FormDialog`, is part of the
kit (`js/kit.js`): `{title, fields: [{name, label, type?, options?, value?, optional?, hint?}], action, onClose,
onSubmit(values), note?}`; a throw from `onSubmit` stays in the dialog, and a `hint(value)` answering `invalid` holds
the button.

**Numbers are read as the page's language writes them, never guessed** (`js/numbers.js`, and the same rule in the
panel). In pt-BR the dot groups thousands and the comma is the decimal: `1.500` is one thousand five hundred and `1.5`
is refused. In English the two change places. The field says how the number was understood before saving, and is
prefilled with no grouping, so what opens reads back
the same. An edit sends only what changed and the panel checks no length of its own, so a record the CLI accepts stays
editable. **No dialog closes as success when nothing was written:** an unchanged edit is `422
sp-portal-nothing-new`, and a cleared field of a contribution `422 sp-portal-cleared`, naming it. After a retirement
the focus goes to the key result's heading.

**Level, type and milestones on listings.** Board, Gantt, portfolio, epic and spec details write the type as a seal (the
catalogue `name`, else a readable word), the milestones as `name · dd.mm` and the level (a board card says it only
when it is no story). The board groups by queue, step, feature, milestone, team, person or complexity, where a spec of two milestones appears
under both and the total counts it once, and filters by the bar. The spec
view says which due holds (the nearest milestone's when `dueVia` is `milestone`), why each milestone holds the spec
and who waits for it. The epic view shows the stories per team (naming a person whose hours of this week, over every story in hand, pass their weekly load), opens
features into their stories with the stories of no feature apart, and has a panel per feature with its words,
acceptance criteria, dependencies and the story that waits for a person. The side navigation is Portfólio, Projeto,
Marcos, Gantt and Board, with "Nova story" on top. A block with no data in the store is not drawn.

**Triagem (specs 3363, 2795 and 3262) is where a tech lead or the PO settles what work waits for.** The panel is
`revisao` (`panels/revisao.py`, section `work`, order 3, right after Solicitações): the id and the address `#/revisao`
keep the old name, so links written to them keep opening it. It has two writes, the triage of a request and the reply
to a note, and keeps no rule of its own about what is open or who closes a question. Its reads are the verbs' answers:
`items`, `options` (what an accept offers), `notes[?since=&subject=&author=&spec=&milestone=&project=]` (`notes`,
unread first) and `cited?kind=&id=` (one spec, milestone or project, shown beside the note). `items` answers three
lists, one per tab:

- **Solicitações:** the pending requests that are `requested` or `waiting-information`, the newest first, each with
  Aceitar (type, team, owner, optional milestone), Pedir informação and Abandonar (reason mandatory). An asked one
  stays; an accepted or abandoned one leaves. The request panel opened over `#/revisao` offers the same three.
- **Perguntas e decisões:** the open `question` and `decision` notes, the question a triage asked included, and each
  item of `## Open Decisions` of an open spec (`openDecisions` of the full row of `list`), each saying where it comes
  from. A `- none` item and a `decision:` line are not listed. A note is answered there by `message`; an item of
  `## Open Decisions` changes the design of its spec, so its button shows `/quenching-specs develop <id>` to copy.
  `#/revisao/perguntas` opens this tab.
- **Dados faltantes:** the open stories and features lacking `dates` (no bar on the Gantt), `place` (neither
  milestone nor due) or `owner`. A missing `effort` is shown and filtered, and lists no spec by itself, since almost
  none records it. "Completar" opens the detail panel. `#/revisao/lugar` opens this tab.

Each tab groups by owner, team, type, milestone or project: a spec of several is in each group and the tab counts it
once. A notes change that asks for nothing is not on the page; it stays in the notes of its item, which the spec view,
the chosen milestone and the project show from `notes` (`NotesCard` of the kit), and the PO flow reads and marks it.
The page links to the table of Solicitações and not to the PO help, which Ajuda keeps. A detail panel opened over it
still turns a change into a request to copy (below): only the triage is written there. The summary counts the pending
requests and the open questions and decisions, never missing data, and the home queue holds one item for them.

**A triage that refuses writes nothing and keeps the dialog.** The panel's `triage` (role `triage`) runs `cq specs
triage`; a request another person already decided is a `409` (`sp-request-decided`), so a stale page acts on nothing.
The dialog keeps what was typed and the row stays until the next read. `--read-only` refuses it, and so does a host
that did not open `triage`.

**One question counts once** (spec 2876). An open question or decision note is in Decidir and in Triagem; each
screen lists its own. The sums do not repeat it: the summary's `overlap` says how many of its `waiting` another panel
counts, the navigation group adds `waiting - overlap`, and the home item of Triagem counts only what Decidir does not
list. In Decidir and on the spec detail, the actions of an item that carries a note ("Nota", "Registrar a decisão")
answer that note through `message` instead of writing a discovery, and a person's answer also marks it read.

Refusals of the verbs are shown in the portal's language by their `code` (`REFUSALS` in the kit); an unknown code shows
the verb's text.

- **The reader is who runs the server.** It listens on loopback only, so the verbs resolve the reader as the CLI
  does (`QUENCHING_ACTOR`, else the git identity); nothing on the page chooses it. `store_loan.verb` keys a kept
  `notes` answer by that identity, so one person is never answered from another's. With no `specs.people` the reading
  is shared and the screen says so; with people and no match it says nothing can be marked.
- **The portal marks nothing.** A note stops being unread when the PO flow marks it (`note-read`), after the person
  answers: the portal has no write that marks, on any screen, so nobody marks a note the PO flow never handled.
- **A reply** is `message` (`note`, role `capture`), refused under `--read-only`: it serves Triagem, Esperando você
  and the notes card of the detail panel. An answer given in the portal is a person's note, marks its own question as
  read and closes it, unless the server itself runs inside an agent (`store_loan.agent_run`): then it is an agent's
  note, closes nothing and the screen says so. The page never sends `by`. The text passes the verb's e-mail and leak
  barriers.
- A write of a notes card or of Esperando você dispatches `portal:changed`, and the shell reads `/api/shell` again at
  once.
- The write `note` of the Tarefas panel, the box the screens call "Descoberta", records a PO note on the spec
  (`note --subject=risk`, 600 characters). The same form with `decision: ` calls `discover`, which writes to
  `## Design`; with "mudança pedida: " it is a note with subject `decision`. A store without notes shows its
  refusal. The count of open findings, and the ones the spec took, are read by `show` each time, never stored.

**Vendored libraries.** `shell/vendor/` holds `htm-preact-standalone.module.js` (htm 3.1.1, bundling
Preact), `htm.LICENSE` and `preact.LICENSE`, copied from bricksmith, each pinned by `sha256` in
`vendor/manifest.json`; `test_portal_shell.py` recomputes every hash and refuses a file the manifest
does not name. echarts is not vendored.

A bind that fails (port busy, forbidden or out of range) is the refusal `sp-serve-bind`, exit 2, with
`host`, `port`, the reason and the way out, under `cq portal serve` and its alias
(`quenching/common/loopback.py`'s `bind_refusal`).

### The load view of the Gantt

Load is per **person**, in hours of human execution, against that person's weekly load (spec 3267): a person in
several teams has one row holding all their effort, and nothing ranks or totals people.

- **What counts.** Stories only, each for its owner, else for its first assignee, matched by directory id and never
  by name. Each brings the `load` of its full row ([management model](/docs/standards/workflows/management-model.md)
  §The load of a spec): the recorded human attention, else the default, marked "estimado" with how many specs.
- **When.** The period is the bar the Gantt draws (plan, else record). The minutes are split evenly over the
  calendar weeks it covers; a week outside the axis still takes its share. A concluded spec counts nothing. A spec
  that waits or has no date, and one with no person, are counted apart, each with the list of them.
- **The limit** is the person's `weeklyHours`, else `specs.weeklyHours`, 30 by default. There is no choice of unit
  or limit on the screen.
- **Filters choose rows.** A filter of team picks who belongs to the team in the directory; any other picks who has a
  spec it chooses, and of a team the directory does not declare that same spec has to be. None cuts the load of a row,
  and the screen says so. The read gives it in `load: {people, teams, specs}`, which no filter narrows: `chosen`
  marks what the project picks, and the screen applies the others.

### The Gantt legend

The legend is built from what the rows drawn hold, by one function (`drawnIn` with `Legend`, `gantt.js`) that the
Projeto screen also uses: the states and the kinds of bar, the milestone and human step marks and the cut mark, of
the rows on the screen only, so a collapsed group names what its own line draws. The load colours appear only in
the load view, and only the tones of its cells.

### Concluded specs

A concluded spec (archived now) stays on a screen while either of two rules holds it, one function for the board step,
the home count and the Gantt (`portal/panels/reading.py`, `Window.holds`), each screen with its own keys
([plugin-configuration.md](../workflows/plugin-configuration.md)):

- **days**: concluded on the local day `today - doneDays` or later; `doneDays: 0` turns the rule off;
- **not released**: `keepUnreleased`, delivered (never abandoned), no `released` record, and concluded on or after the
  latest `released.date` of the store. The day counts because `released` holds no time: what shipped that day carries
  the record, so what was concluded that day without one did not ship. A store with no `released` date holds nothing
  by this rule, and specs older than the latest release never come back by it.

A spec reopened by a release by stages is open, not concluded. The board's step, its header and the home count name the
rule in force, and say why they are empty when none is. The read is the activity feed and the rows already listed,
nothing per spec.

On the Gantt a line is concluded when its spec is archived, whatever its pull request says, unless it is proven
unmerged: one merged, not read or with no pull request recorded is concluded, and one shown still says its state
("Não lida"). A feature with a story still open is not concluded. `shared.portal.gantt.showDone` is the starting state of "Mostrar
concluídas", which shows or hides them for the visit; shown, the two rules above apply with the Gantt's keys.
Marcos, Épicos, Times and the table follow it; Carga counts open work only, never a concluded line. Human steps are no
specs: Marcos hides the closed ones with the concluded specs, Épicos and Times show them all. A hidden line still counts in the
progress of its epic, feature or milestone, and an epic whose lines are all hidden keeps its row.

### The findings screen

"Achados" stands beside Board in the menu (spec 3254): the list at `#/tarefas/achados`, one finding at
`#/tarefas/finding:<id>`. It reads and never writes. What waits for a person, in the queue, the notices and Home, opens
the finding; the page of a spec links to the list filtered by that spec.

- **A finding a spec took is not here** ([findings.md](../workflows/findings.md) §The log), not even among the closed ones:
  the detail of that spec names it under "Decisões e descobertas", with its state and a link to its page, the newest 100
  and how many more. One closed before the log, with a spec as proof, is in both: under "Mostrar fechados" and in that
  detail.
- **One read.** `findings` is `cq specs findings` as it answers, with `--closed` only when the closed ones are asked for
  and `<id>` for one. State, age, overdue, settle, order and next step are the verb's. The screen filters and counts the
  rows it has; only asking for the closed ones reads again. The filters stand in the address
  (`#/tarefas/achados/<query>`), a query the screen alone decodes, once, so a reload, "back" and a saved link bring back
  what was typed. Changing one replaces the address, with no history entry, and moves neither focus nor scroll.
- **Who may see** is the rule of the portal's other reads: the token on loopback, a `Caller` under a host.
- **A finding's text is data** ([findings.md](../workflows/findings.md) §A finding's text is data). Title, effect,
  recommendation, question, options, answer, outcome, reason, author and reproduction come quoted on one line, every
  character a reader obeys written as its escape. A path of the code is unquoted text with its line, escaped alike.
  Nothing of a finding is markdown, markup, a link, a process or a link to a code host. The one command with a copy
  button is `next`, which the verb builds from a fixed table.
- **What is missing has a sentence:** a store that keeps no findings, an unreadable finding (the counts become floors),
  an id the store does not have, an empty registry and an empty filter.

### The Solicitações screen

`#/solicitacoes` (panel `solicitacoes`, menu entry right after Acompanhamento, before Triagem) is where anyone asks for work and reads what
became of every request (spec 3362).

- **The page** is one form and one table. The form is the verb `request`: the write `send`, an `Action` with an empty
  action, since no role covers asking. `--read-only` refuses it, and so does a host that answers for other people and
  does not open `request` (§A host opens writes of the core by name). The types and
  subjects are the configuration's, and "Não sei" is a subject left out. The desired date stays information: an accept
  never turns it into `due`.
- **The table** is every request, of everyone, newest first: the pending ones `list` answers under `requests`, and the
  accepted ones, archived included, whose row carries `request`. Nothing on the screen decides a situation.
- **A send never writes twice.** It goes with the form key of its own text (`useSendKey`): a lost answer keeps the text
  typed and the key, and the server replays the first answer.
- **The detail only reads.** It is the shared panel. While the address is `#/solicitacoes` (`consulting`,
  `js/address.js`) `may` answers no and the panel draws no action bar, "Esperando você", decision or role note, for any
  item opened from it, a milestone or a project included. A pending request (abandoned included) draws what the person
  wrote, its progress and the reason; an accepted one draws the spec with the progress above its facts.
- A control added to the detail panel is guarded by `may`, or by `consulting` when `may` is not its guard.

## The extension contract

A project adds panels to the portal through a **host**: a program of its own that puts the
`.agents/quenching/assets/bin` of its repository on `sys.path` and imports `quenching.portal.host` (spec 3078).
**Only a host passes panels.** `cq portal serve` imports no code of the project and has no option and no
configuration key for it. The core stays on the standard library and holds no code of any platform.

**The version.** `CONTRACT` (`portal/extension.py`, repeated by `js/kit.js`) is `<major>.<minor>`, apart from the version
of quenching: the major moves when something an extension uses is taken away or changes, the minor when something is
added. An `Extension` names the one it was written for, and mounts when the major is the same and its minor is not
newer; anything else refuses to start (`sp-portal-contract`) and says which side to update. The contract is what
`quenching.portal.host` exports, the attributes of `Panel` and the exports of the kit that `test_portal_extension.py`
lists; the rest may change in any version. `Panel.search` and `Panel.card` are asked only of an extension that declares
1.2 or later, by the version read once at load, and a missing or unreadable version counts as the oldest: under an older
one, a method of the panel with either name is its own and is never called. The core's panels are asked whatever an
extension declares.

| Declared | Rule |
| --- | --- |
| `Extension(name, contract, panels, sections, files)` | a name, section or file that cannot be placed refuses the start (`sp-portal-extension`) |
| `Section(id, title, order)` | drawn between Specs and Suporte; the ids of the core's three are taken |
| a panel | a `Panel`, or a function returning one, so a failed import takes down that panel alone. The core's ids stay reserved even where the host left that panel out, and the core's panels come first in a shared section |
| `Panel.screen`, `Panel.style` | absolute paths, served at `/screens/<id>.js` and `.css`; the style holds only while the screen is open |
| `Extension.files` | the `.js` and `.css` its screens share, served at `/extensions/<name>/<file>` |
| a write | `Action(run, "<extension>:<name>")`; a role-policy action, in `action` or `also`, is judged by the policy |
| `Panel.renew(ctx)` | "Atualizar" was clicked, and the store was already fetched: drop what is kept between reads, within the same deadline as the summaries |
| `PortalContext.language`, `Words`; `LANGUAGE`, `words` of the kit | since 1.1, optional: the language the portal answers in, and the extension's own words in it (§The language) |
| `Summary.partial`, `Summary.unset`, `NotSetUp` | the count is a floor ("3+", "?"); nobody set the panel up here, which is no fault |
| `Panel.search(ctx)` → `Search(items, unread)` | since 1.2, optional: `SearchItem(panel, id, title, href, text, kind)` for the palette, from what the panel already holds and never by a new read of its source; `unread` names the kinds it has not read |
| `Panel.card(ctx)` → `Card(title, rows, unread)` or None | since 1.2, optional: one card of Home, of `CardRow(text, state, href, detail)` with a state of `STATES`; the shell draws it, and no markup or action comes from the panel |
| `InboxItem.unread` | since 1.2, optional: the item is something that was not read |
| `Extension.settings`, `Extension.setting_sections`; `Setting`, `SettingField`, `SettingsSection`, `setting_values` | since 1.3, optional: the settings the extension declares and how it reads them (below) |
| `Extension.help`; `Help`, `HelpGroup`, `HelpPage`, `HelpSection`, `HelpEntry` | since 1.4, optional: the pages the extension adds to the help (below) |

**Files are served by an exact table** of the declared paths, never by joining a request to a folder, with the CSP of
every asset. A path is judged by the file it leads to, at the start and at each request, so a link cannot serve
something else under a `.js` name. They are the project's code, so on loopback they need the token, as the brand does.

**One panel never breaks the portal.** A declaration is read once, at the start. A panel that does not load, breaks the
contract or repeats an id is mounted as a placeholder with its reason: the rule it breaks, in fixed words, or the type of
the error. What a panel answers is checked before it joins the page, and a list is read up to `MAX_ITEMS` (200) items;
a longer one says that it was cut. The page and stderr never carry the message of an error, a declared value or the
path of a file, which may quote a credential; stderr adds the line of code that raised it, and a stderr that cannot be
written fails no answer. `sys.exit` and a cancelled task are failures like any other, or they would end the event loop
or the task of the host; a `KeyboardInterrupt` goes on to the host. A `Refused` that cannot be sent, by its status or by
what it carries, is a 500. A screen that throws is replaced by its reason; the menu and the others stand.

**The search, the card and what was not read** (contract 1.2). `GET /api/search` answers `{items, unread}`, each
`unread` as `{panel, what, why}`; `/api/shell` carries `cards`. A search or a card that raises, hangs or returns what is
not its type costs only itself: the panel is named (in `unread`, or in the card's own `unread`), and the core's items
and cards and the same panel's summary and lists are answered whole. A search is cut at `MAX_ITEMS` items and a card at
`MAX_ROWS` (8) rows, and each says so. An unread item is listed after the ones that wait, carries no action, enters no
count and leaves its panel's summary `partial`, which is how the bell, the menu and Home say that it was not read; the
panel leaves it out of `Summary.waiting`, and the bell does not list it. The core lists its objectives and milestones in
the search, gives the card of the next milestones, and emits no unread item. An extension written for 1.1 mounts and
answers as before.

**The settings of an extension** (contract 1.3). An extension declares its settings, and the Configuração screen edits
them beside the core's, under the extension's name, with the same layers, review and refusals.

- `Setting(key, type, title, text, section, part, scopes, default, …)`: the type is `boolean`, `integer`, `number`,
  `string`, `prose`, `command`, `color`, `list`, `enum`, `choices` or `table`, and a `table` names its columns with
  `SettingField`. `SettingsSection(id, title, text, order)` is one entry of the menu, and `part` a block inside it.
- **`scopes` are the layers that take the setting, the weakest first**, out of `user`, `project` and `local`: a board the
  team shares declares `("project",)`, and a preference of the person adds the other two. The screen shows no layer a
  setting does not take. The store branch is not one of them: it holds only the `specs` namespace.
- The value lives in `extensions.<name>.<key>`. The extension reads it with `setting_values(root, extension)`, which
  answers the default where no layer declares a value that fits; the screen shows a value that does not fit in the
  layer that holds it, and never as the one in force.
- A declaration that breaks a rule (a repeated key, a section with no setting, a default that does not fit) refuses the
  start with `sp-portal-extension`, naming the setting and the rule; settings under a contract older than 1.3 refuse it
  with `sp-portal-contract`.

An extension written for 1.2 mounts and answers as before.

**The help of an extension** (contract 1.4). `Extension.help` is a `Help`, or a function returning one, and the Ajuda
screen shows its pages before the core's, in the same menu, search and glossary.

- `Help(pages, groups, terms, questions, starts, notes)`. A `HelpPage(id, title, summary, sections, …)` is made of
  `HelpSection(title, blocks)`, and a block is a dict with one key: `p`, `note` or `code` (a text), `ul` or `ol` (texts),
  `table` (`{head, rows}`) or `commands` (rows of command, what it does and how to ask). `notes` maps the id of a page of
  the core to what this project does differently there.
- An id is the extension's own: page `queue` of `acme` is served as `acme.queue`, with a dot, which no id holds. In `see` and in an entry's `page`, an id
  of the extension wins over one of the core. `settings` names the setting sections the extension declares.
- **It is asked once for each language, when the portal starts**, with `Words` answering in that language. What it says
  about the project is what was true at that moment.
- **A piece that breaks a rule is left out alone**: the rest is shown, the screen says that part of the help of that
  extension is missing, and stderr names the piece by its place in the list and the rule, never by a declared value. A link to a page or to a
  section of settings that does not exist counts as a missing part. A function that fails
  costs only that extension's help. Help under a contract older than 1.4 refuses the start with `sp-portal-contract`.

An extension written for 1.3 mounts and answers as before. The panel id `ajuda` was free until 1.4: a panel with that id
from an older extension keeps it, and the core's help is not mounted in that portal.

**What hangs is bounded where the core asks, not where a screen does.** The summary, the lists, the card, the search and
`renew` of a panel run outside the portal's lock, on threads of the core, under one deadline for all the panels
(`GUEST_WAIT`, 5 s). The card and the search are each a question of their own, asked only of a panel that declares it.
One that
does not answer is said so, and the same caller waits for the same question instead of asking again. A caller whose
credential is new on each request is never the same, so the threads are counted too, for each question apart: a panel
holds at most 8 for one person and 64 in all (`MAX_THREADS_EACH`, `MAX_THREADS_ALL`), and over that it is not asked. A named read or write of a
panel has no deadline: it holds the thread the host called `Portal.handle` on, and a write holds the next writes of that panel.

**This contains failures, not malice.** An extension's Python has the power of the host's process, and its modules the
power of the page. Who passes an extension answers for its code.

## A host that answers for other people

There are two ways in, and a portal with neither, or with both, refuses to run (`sp-portal-no-gate`).

- **`serve`** is the portal of `cq portal serve` with the extensions: loopback, token, one reader, every gate of
  §Security guarantees.
- **`embed`** takes `caller`, a function the host gives. It is asked on every request, static files included, and its
  answer replaces the token, `Host` and `Origin` checks. **The host proves who is calling, and checks the `Origin` of
  a request that changes something:** a session in a cookie or a proxy is otherwise open to another site (a host that declares its
  `origin` has every `POST` checked against it by the core). The core
  still needs `application/json` and keeps the size, shape and CSP rules. The host owns the socket and calls
  `Portal.handle`, a function of the request, on a worker thread, beside routes of its own.

**A header that cannot be read refuses the request.** Python's parser stops at a line that is no header, and drops the ones
after it, a name the proxy added among them. `host.respond`, and so the loopback server, answers
`400 sp-portal-bad-header` before anybody is asked who is calling. `Portal.handle` gets a mapping and cannot see it: a
host with a server of its own refuses such a request itself. Only the header lines are judged: a multipart request is
answered by its content type (415 on a write), and reaches a host's own upload handler given to `host.respond`.

**A bare LF or a bare CR in the headers is refused while they are read.** Python ends a line at either one and leaves no
trace of it. With a bare LF, `X-A: 1\nX-Who: ana\n\n` adds a header and then ends them all, so the name the proxy adds
last is never read, and setting it always does not help. With a bare CR, `X-A: 1\rX-Who: ana` adds a header too. The
core's own server reads the raw lines and refuses both (`400 sp-portal-bad-header`), and so does a host whose handler
has `host.StrictHeaders` before `BaseHTTPRequestHandler` in its bases. Without it `host.respond` gets the headers
already read and cannot see a bare LF. Of a bare CR it sees only one that ends the headers, by what is left after them,
and not even that one when the closing boundary of a multipart type follows it. **So a host with writes open writes
only where the check ran**: `StrictHeaders` marks the headers it read, `host.respond` hands the mark to `handle`, and a
write of a panel, an extension's too, is refused without it (`403 sp-portal-unchecked-headers`), which is what a handler
without the base, with the two bases the other way round, or that calls `handle` itself gets. A host with no write of
the core open goes on as before: with a server of another kind it refuses those lines there, or stands behind a proxy
that does.

**A repeated header is the host's to settle.** `Portal.handle` takes one value for each name and refuses a name given in
two spellings (`400 sp-portal-repeated-header`). `host.respond` joins the values of a repeated header, so a name that a
proxy added after the browser's own matches nobody. A host with a server of its own joins or refuses them too, before it
trusts one.

**The default is deny.** No `Caller` is a 401 (`sp-portal-no-caller`); a function that raises is a 500 and lets nobody in.
A `Caller` has an `id`, `actions` (none by default), `person` (the id in `specs.people`, given only by a host that knows
it: it matches that id exactly, and never a handle, so a login that equals somebody's handle is not taken for them) and
`credential`, for the host's own panels, which the core never
shows or logs and keeps only as told below. An extension's write needs all its actions in `Caller.actions`
(`403 sp-portal-not-allowed`), so one that names none is given to nobody; `denied` tells the screens.

**An action of the core in `Caller.actions` is refused** (`500 sp-portal-core-action`), for every request of that caller:
`actions` is of the extensions' writes alone. Writes of the core are a choice of their own, below.

**Without a choice of the host the work screens only read** (`403 sp-read-only`). The refusal is made twice: by the
server, for every write of a core panel and `POST /api/send`, and under the store, where `store_loan.acting` turns on
the transport's read-only guard for that request. Configuração and Deploy change the installation and are never served
(`sp-portal-core`); `core` chooses among the others; the files of a screen that is not mounted are not served either. No
answer names where the project is on disk.

### A host opens writes of the core by name

A host names what it opens in `embed(..., writes=[…], origin=…)` and, in each `Caller.writes`, which of them that person
has (spec 3380, [ADR 0033](../../decisions/0033-a-host-may-open-writes.md)). The names are the actions of the role
policy and `request` (spec 3366), and each opens the writes that `Action` declares with it, in the panels:

| Name | What it opens |
| --- | --- |
| `capture` | create a story, a note, a question or a decision, a message of a request |
| `prioritize` | dates, milestones, objectives and their results |
| `approve` | approve a spec, so that agents may build it |
| `plan` | link a spec to an epic, a milestone or a project, and edit projects |
| `scope` | owner and team; the team of an accept is of `triage` |
| `assign` | effort and contribution |
| `triage` | accept, ask about or abandon a request |
| `request` | send a request, `solicitacoes/send`, and nothing else |

Nothing is open by default and there is no name for all of them. A write that names no action and no name it is opened
by (`Action.opens`) is open to nobody under a host.

**`request` is no action of the role policy**, which covers asking nowhere: `rolePolicy` takes no `request`, and on a
machine nothing guards it. Under a host any role of `specs.people` takes it, and who is not there or has none asks for
nothing (`403 sp-role-no-person`), so no request is recorded as `unknown`. The requester is the directory id of the
person the host named. The text is public input that enters a store agents read: it is kept as a quote in a pending
request, which every write but its triage refuses, and is data until somebody accepts it. The core limits the size of
each field and not the number of requests, which is the host's to limit.

**Four answers have to be yes**, and each is asked on every request, before anything runs:

1. **The store commits at once.** Over the branch a write waits in the clone to be sent, for everybody together: a host
   that opens one there does not start (`sp-portal-writes-store`).
2. **The host opened it** (`403 sp-portal-not-opened`).
3. **The caller has it** (`403 sp-portal-not-allowed`). A caller with none of the opened names gets a portal that only
   reads.
4. **The role of `Caller.person` takes it**, and any role takes `request`. For the person of a host `roles.guard_action` is access control, not the
   guard against mistakes it is on a machine: it reads the policy as `enforce` whatever its `mode` and `agents`, and
   refuses an empty directory, a person who is not in it or has no role (`sp-role-no-person`), a policy that cannot be
   read and any other role asked for (`sp-role-bad-override`).

A write needs all of its names: its `action`, every `also`, and the one of `when` if the body has that field (a capture
that also links a project needs `plan`). A triage that sends `owner` needs `scope` too, and one that sends `milestone`
needs `plan` too. One that sends `team` needs `triage` alone: where the project declares teams an accept has to name one,
and choosing it is what a triage is. `revisao/triage` refuses an item that is out of triage (`409`), whose team is changed
by the writes of `scope`.

**The store opens for the verbs of the route and no other.** `Action.runs` lists them (`link add` and `record approved`
by two words) and `store_loan.writing` lifts the read-only guard for those alone, in that request. A core write that
lists none writes nothing under a host, and a verb outside the list is stopped by the store itself. A new write of a
core panel declares its `runs`; the tests read the table from the panels.

**`origin` is required as soon as one write is open** (`sp-portal-origin`), and every `POST` is checked against it
(`403 sp-portal-bad-origin`), absent included.

**The author is the person the host named**, in the event (`via: host`), in a note and in the history of an element.
Nothing in the body, no variable of the process and no login of the database says who it is.

**A race is judged again once**, by the kind `stale` of the refusal. A part that somebody else changed after the page
read it is a `409` that says who wrote last to that spec and when.

**What keeps working from before.** `rank` is accepted in both `writes` and grants nothing, and so are `name` and
`specs.hostWrites`, of which `cq specs doctor` warns `sp-host-writes-no-effect`: writes open in the code of the host,
never in a file of the repository. Any other name is refused (`sp-portal-writes`, `sp-portal-core-write`).

### A host with no clone

Over Postgres `root` may be a folder with `.agents/` and no `.git`. `embed(..., database=…)` is a function the host
gives: it answers `{user, password, host, rootCert}` at each new login, in place of the credential of the user layer,
with no request in hand. What it answers is kept, shown and logged nowhere. Without `host` the password goes to this
machine alone. Over the branch it refuses the start (`sp-store-invalid`).

What needs the code (the pages of the commits, the diffs, the branches, the worktrees) is said once, on the page of a
spec, and a machine with no git raises nothing. The write of another person shows at the next request: the `revision`
of the store is the signature of what is kept.

**Nothing kept between requests passes from one person to another.** What an extension's panel answered (the answered
forms, the summaries being computed) passes only between requests whose id, person, actions and credential are all the
same (`Portal._who`), because the panel saw them all. Of a credential in text only a digest under a key of this process is
kept, and a panel that has not answered yet still holds the caller it was given; an object is the same only as itself, and
one that cannot be told apart (a mapping) is never the same twice, so a host that gives one, or a token renewed between
two sends, loses the protection of a form sent twice. The answers of the verbs are at most 512 and 64 MB.
Every kept answer of a verb is keyed by the id and the person (`store_loan.acting`): a verb sees neither
the actions nor the credential, and none has to be proved free of who asked. The reader of the notes is the caller's `person`, and with none nobody: the identity of the process answers
nothing. With no `specs.people` the reading of the notes is shared, as it is on every surface. New state of
the portal or of the loan that depends on who asks is keyed the same way.

**A form that was written is not written again to save memory.** The core keeps two things of it, apart. The record (the
caller, the key, a digest of the body, the status and, in up to 200 bytes, the specs it created) has a ceiling by count:
each person's last 32 and 1024 of them all, 256 on loopback. The text of the answer, counted in the bytes that are sent, has a ceiling by size:
2 MB for each person and 16 MB in all. The oldest goes first in both, and only a record that goes lets its form run again.
An answer over the ceiling by itself is given once, is not kept and drops nobody else's. The same form sent again after its
text went gets the first status, the specs it created and a sentence, under the code `sp-portal-answer-dropped`: a 200 with
that code has none of the panel's own fields, so a screen that sends a `form_key` and reads them checks it. An answer that
cannot be sent as JSON leaves only its failure, and the form still ran once. A form still running is in neither.

**A verb answers on streams of its own.** The specs pillar prints through `common.output` (`say`, `stdout`, `stderr`,
`stdin`), which the loan points at its own buffers for the thread of the request (`own_streams`). It never changes `sys`,
so a thread of the host that calls `redirect_stdout` meanwhile takes no answer and breaks none; a test refuses a bare
`print` or `sys.stdout` in the pillar. Only the Configuração and Deploy panels still redirect the streams of the process,
under one lock: a loopback host that redirects them too, in another thread, can lose or mix the text of those two
panels. They are never served to other people.

## Effort on the screens

The portal computes no effort of its own (spec 2803): each number is what a verb answers, and the agent's
minutes and the human attention are never added, on any screen. A side with nothing based reads "sem
base", never zero. The words say what a number is: **medido** (the agent's measured time of a concluded
spec), **registrado** (attention someone recorded; attention is never measured), **fixado** (with who and
why) and **estimado** (the history's range, with its method, its sample and its warnings, shown verbatim).

**Asked after the screen.** No screen read carries effort. The card and the totals are separate reads,
each with its own loading, empty and failed states, so a first load is not slower:

| Where | Panel read | Verb |
| --- | --- | --- |
| one spec | `tarefas/effort?id=` | `cq specs effort <id>` |
| an epic | `tarefas/effort-epic?id=` | `cq specs status --epic <id> --effort` |
| a milestone | `portfolio/effort-milestone?id=` | `cq specs milestones <id>` |
| a project | `portfolio/effort-project?id=` | `cq specs projects <id>` |

**Estimated against measured.** A concluded spec is compared with the range as it stood before the build,
never with one recomputed knowing the result: `effort` answers `concluded: {measured, before, times}`,
`before` being the history of what had finished before the day the spec was written (the backtest's
`capture` cut). Where that was not enough, `before.p50` is null and the screen says there is no
comparison. A value someone fixed is shown beside it and left out of the comparison: its date cannot show
it preceded the result. An abandoned spec shows fixed values only.

**Fixing a value.** `tarefas/effort` (write, action `assign`) runs `cq specs effort` with the bands and a
reason. It is a person's write unless the server itself runs inside an agent (`store_loan.agent_run`): then it
takes the verb's agent path whole — `via`/`by` as the CLI records an agent, the basis an agent's minutes need, and a
refusal (`sp-effort-pinned`) over a value a person fixed, shown in the dialog. The dialog says so before the write,
and nothing in a request chooses who wrote.

**Esperando.** The `decide` view carries the groups of `cq specs waiting`: per person, with the attention
their specs ask and how many have no basis; with no `specs.people`, one list with the same minutes. No view
holds a history per person, and none ranks people: the minutes say what waits for someone, never what
someone produced.

## The frame and the components

The visual system is the shell's `portal.css`: one set of tokens, the frame's (`--chrome-*`) equal in both
themes and the rest changing with `data-theme`. There is no font file and no external font.

| Piece | Rule |
| --- | --- |
| Frame | graphite `#272525` in both themes; the content is a panel with a 10 px radius and 8 px of margin at the right and the bottom |
| Top bar | 48 px at every width: brand, search that opens the palette and, at the right, the read-only mark (only when so), the age of the last refresh, "Atualizar", notices (the `inbox`), theme and the user; up to 720 px, the menu button first, the search and the refresh as icons and the refresh state as a dot (its text stays for a screen reader) |
| Side navigation | 212 px, an icon per entry, groups that fold and remember it, a count only where something waits; it ends with its screens |
| Text | 13 px body, 12 px and 11 px support, 28 px screen title, 24 and 30 px numbers with tabular figures; 4.5:1 or more on every surface, tested per theme |
| Accent | `--primary`: the main action, what waits for a person, the selected tab and the running part of a bar; never a link or a plain count |
| State | a word or a number always comes with the color |

The kit exports what a screen is made of: `Page` (breadcrumb, title, actions), `Card`, `Kpi`, `SegBar`,
`Progress`, `Pill` (a state), `Tag` (a type), `StepPill`, `Segmented`, `Select`, `SearchField`, `Icon` and the
states (`Loading` as a skeleton, `Empty`, `ErrorState`, `Offline`, `Stale`, `NotRead`, each naming the problem and the way out). A
new screen composes these before it adds a class.

**A bar says its counts as exact unless told otherwise.** `SegBar` writes the count of each part in its `aria-label` and
`title`. Over a partial read the screen passes `label`, or `barLabel` to `Kpi` (optional), with the words the screen
shows. `barLabel` is outside the listed contract, and so are three exports that came with spec 3069: `retryFailed`,
`useKeptFocus` and `NoteReply`. `NoteItem`, not listed either, now needs `onReply(note)` where a note can be answered:
who shows the list draws `NoteReply` outside it.

**A narrow screen folds the menu.** Up to 720 px, where the navigation no longer fits beside the content, it is
closed behind a button of the top bar (`aria-expanded`, `aria-controls`) and opens in the flow, above the content.
Choosing a screen closes it and moves the focus to `main`; `Escape` closes it and gives the focus back to the button,
unless the key belongs to an open dialog.

**No screen ends in a footer and no card names its source.** A panel's `source` and `cli`, and the `source` of a
card's number, stay in the contract and in `/api/shell`; neither the frame nor `Kpi` draws them. A command to copy
inside a screen stays with its question, and Sobre keeps the details of the project. Whether the portal writes is said
only when it does not, by the mark of the top bar. A `value` of `Kpi` that is a floor ("ao menos 57") draws the words
small, so the number stays inside its card.

### The user

`user` is `{name, person}`, whom the portal is open as. On loopback `name` is `GIT_AUTHOR_NAME`, else
`git config user.name` as git resolves it for the repository (includes and `GIT_CONFIG_*`), never a name git would
guess from the system account: empty, the page says there is no identity and how to set one. It is read as the
server starts and again after a refresh, not on each request. `person` is the directory's, matched as
`cq specs whoami` does. Under a host `name` is the caller's `person`, by the directory's name when it has one; a
caller with no person has no `user`, and git is never asked. No e-mail reaches the page: a name that holds one keeps
what comes before the `@`.

The top bar draws the user at every width as one round button with one letter, of the person's name else of `name`,
by code point, upper case, skipping leading characters that draw nothing; with an empty `name`, or none that draws, a
neutral icon. Its accessible name says who the user is. It opens a menu that is a list of rows (the name, the person of
the directory, or that git has no name and how to set it); a new detail is a new row. A top-bar menu closes when a
click or the focus goes outside it, so only one is open, and on `Escape`, which gives the focus back to its button.

**Nothing widens the page.** `scrollWidth <= innerWidth` holds on every route; a wide block (table, code,
Gantt, board) scrolls inside itself. A route change goes back to the top and moves the focus to `main`
without drawing an outline on it.

## The brand

`shared.portal.brand.{logo,name,accent}` ([plugin-configuration.md](../workflows/plugin-configuration.md)) is
read by `quenching/common/brand.py` on each request, so a change needs no restart.

- `GET /brand/logo` serves the one declared file and ignores anything the request asks for. The file is an
  `.svg` or `.png` by extension and by content, up to 256 KB, whose real path stays inside the repository (a
  symlink that leaves it is refused). It goes out with the page's CSP plus `sandbox` and with `nosniff`, and
  the page shows it through `<img>`, which runs no script of an SVG.
- `GET /brand/brand.css` is generated from the accent, because the CSP forbids inline style. The color is
  matched against `#rrggbb` again here, whatever wrote the file. The text over it is the first of white,
  graphite and black that reaches 4.5:1; the tints of each theme are derived from it the same way.
- A refused value falls back (the name instead of the logo, the default blue) and `cq doctor` says why.
- No brand of any organization ships in the payload: a team's logo lives in that team's repository.

## The language

The core speaks pt-BR or English, whole: the shell, the kit, every screen, the sentences the panels build in Python and
the server's refusals to a person, with their plurals, dates and numbers. The clock stays on 24 hours.

**Who chooses.** `shared.portal.language` (`pt-BR` or `en`) of the project, read by `quenching/common/language.py` on
each request; with none, pt-BR. `embed` and `serve` take `language`, which wins over it. A value the project declares
and the portal does not speak leaves it in pt-BR, and `cq doctor` and a notice on the page say so; one a host gives
refuses the start (`sp-portal-language`).

**A page keeps the language it was drawn in.** The server writes it in `<html lang>`, the kit sends it back in
`x-quenching-language`, and the answers follow the page until it is loaded again. When the project's language changes,
the page says so and offers to reload.

**The pt-BR sentence is the key of the English one.** It stays in the code, inside `tr` (or `trn`, which takes the
singular, the plural and the count), and `shell/lang/en.json` is the one catalogue of Python (`portal/words.py`) and of
the shell (`js/words.js`). A page in pt-BR asks for no catalogue.

- A sentence with a value is one entry with a named place (`{n}`), never pieces joined, so each language keeps its order.
  A sentence whose words change with the count is two entries.
- Two meanings, or two numbers, that pt-BR writes alike and English does not are two keys, told apart by what follows
  `@@`, which is never shown: `Início` is "Home" and `Início@@start` is "Start".
- **A sentence is said when it is answered, never before.** The language belongs to the request: a project changes it with
  the portal running, a page keeps its own, and two portals may share a process, so no default set at the start would be
  right. What the start finds (a panel that does not mount) is kept as data and put in words at each answer; a thread
  works in the context of the request that started it; and a refusal kept with a form is told again only to a page of
  its language.
- A list a person reads is sorted with `order` or `byText`: by its letters in English, whatever the case and the accents. In
  pt-BR it keeps the code-point order it had, where an accented initial comes after `z`.
- In Python a table of the module is read before any request: it marks its words with `noted`, and who uses it calls `tr`.
- `test_portal_language.py` refuses a sentence with no entry, an entry with no sentence, a different set of places, and a
  text drawn or accented that is in no entry. It also reads the answers of an English portal with a panel that does not
  mount, one that fails in its thread, one that does not answer in time and a form sent again.

**What is not translated.** What a person wrote; the names of commands, keys and files; and the text a verb of `cq`
answers, which the portal shows as it came. So are the refusals of the server that were always in English, which a
program reads (a bad route, token, header or body; a field that is required, too long or no valid id; a bad call of
Configuração or Deploy), and stderr.

**An extension's words are its own.** `ctx.language` in Python and `LANGUAGE` in the kit say the language, and `Words` and
`words` say its sentences in it from tables the extension brings; one with no words is shown as it was written, and said
once on stderr or on the console. The title, source and links of its panels are read once, at the start, before there is
a page, so they stay in one language; `Words` said there answers in the portal's language of that moment. An extension of contract 1.0 mounts and answers as before.

## Security guarantees

Kept as `quenching/portal/server.py` documents them in its docstring:

These are the gates of a portal with a token. §A host that answers for other people says which of them a host replaces.

- Loopback only; a non-loopback `--host` is refused before a socket opens, and so is a host's `serve` (`sp-serve-host`).
- A random per-run token on every `/api/` call and for the page itself, carried by the `qtoken`
  cookie (`HttpOnly; SameSite=Strict; Path=/`) or the `X-Quenching-Token` header, and never
  accepted in a URL (`sp-portal-token`). The URL the portal prints and `--open` hands to the browser
  holds only a random one-use nonce: `GET /?nonce=` trades it once for the cookie with a 200 that
  sets it and carries a minimal page with `<meta http-equiv="refresh" content="0; url=/">`, never a
  303: some webviews drop the `Strict` cookie on the request that follows a redirect. A used or
  wrong nonce is a 401. The token never reaches the argv, the history or any script of `shell/`.
- `Host` must name the bound loopback address (`sp-portal-bad-host`); `Origin`, when sent, must be
  this server, and every POST must send it (`sp-portal-bad-origin`). Either one sent twice is refused with the same
  code (403), even with one value repeated: no value is chosen.
- Writes need `application/json`, are bounded by `MAX_BODY`, and are refused server-side under
  `--read-only` or a read-only store (`403 sp-read-only`); each write passes the role policy of its
  action.
- A refusal or conflict is an HTTP error carrying the verb's `code`, never a success.
- `cq specs serve` sets `GIT_TERMINAL_PROMPT=0` before it starts the server, so a write that
  reaches git never waits behind a credential prompt.

Every page, asset, screen and JSON answer, a refusal included, carries the CSP of §The project portal, plus `no-store`,
`nosniff` and `no-referrer`. No inline script or style, no CDN, no build.

## No innerHTML

Every module of `shell/` renders through Preact and htm, which create nodes; spec text is never
parsed as markup, and the markdown renderer of the Tarefas screen builds nodes too. A change that
introduces `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `dangerouslySetInnerHTML`,
`document.write`, `eval` or `new Function` is refused (`test_portal_shell.py`).

## Accessibility and responsive rules

- `shell/index.html` declares the portal's language in `lang` and loads one stylesheet and one module; no inline
  style or script.
- The palette is a dialog: `Ctrl+K` or `/` opens it, arrows and Enter choose, focus is trapped and
  returned.
- The side navigation names each entry with its waiting count, a fold button says whether its group is
  open, and the Gantt repeats its bars as a table.
- A dialog traps the focus, closes on `Escape` and gives the focus back.
- `prefers-reduced-motion` turns every animation off.

## Regeneration

Every change to `quenching/portal/**` or `assets/portal/**` regenerates the deployed surface, then passes `bash scripts/verify_repo.sh`; the gate's `deployed surface lockstep` check
refuses a stale install:

```bash
python3 quenching/assets/bin/cq deploy --target . --write
```

<!-- rationale -->
The portal is the one surface that both reads the store and writes it from a browser. Its
protection is the sum of the guarantees above, so a widening of any one (a route, a read source, a
grant, an inline script) is a security decision, not a UI detail. Fixing the limits in a document
gives each later change something to be checked against instead of deciding scope on its own.
