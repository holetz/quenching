---
type: standard
title: Spec backend interface
description: A repository has one spec store, by default a git branch holding the canonical documents with an optional tracker card beside each, written at lifecycle transitions; how a repository that still names a tracker is refused, the Postgres store it may declare instead, what refuses a store that moved, five document primitives, one ID identity and one refusal boundary, and what the reader of an old tracker store relies on until it leaves
resource: quenching/assets/bin/quenching/specs/backends/**, quenching/assets/bin/quenching/specs/legacy/**, quenching/assets/bin/quenching/specs/commands/**, quenching/references/specs-develop/spec-driven.md, quenching/assets/bin/quenching/common/leak.py
tags: [architecture, specs, backend, interface, serialization]
timestamp: 2027-01-02
audience: both
authority: current
source: history in ADR 0001, ADR 0006 and ADR 0016; spec 2928; spec 2097; spec 2123; spec 2138; spec 2586; spec 2613; spec 3135; spec 3130; spec 3205; spec 3131 (ADR 0030); spec 3143; spec 3374; specs 3375/3376/3381/3382/3407/3378/3379/3419
maintainer: quenching
---


# Spec backend interface

<!-- rules -->

A repository has **one spec store**. By default it is the **git store**: the canonical documents on the
`quenching` branch of the code repository's remote, and, where the repository declares it, a thin
tracker **card** beside each as a human-facing projection. A repository may declare the **Postgres
store** instead (§A Postgres store). This standard is the interface that keeps the conceptual model, the thirteen sections, the frontmatter records and the derived
stages identical in every store and in the test fake.

## The interface is the document, not the verbs

The CLI exposes its read and write verbs — `list`, `status`, `show`, `section`, `task`,
`discover`, `promote`, `validate` — and **a backend implements none of them.** It implements five
primitives over the canonical markdown document:

| Primitive | Answers |
| --- | --- |
| `list_specs(phase=None)` | which specs exist, as descriptors |
| `read_spec(spec_id)` | the document for one spec, plus everything derived from it |
| `write_spec(info, text)` | replace one spec's whole document |
| `create_spec(phase, text)` | store a new document and return its locator |
| `move_spec(info, dest_phase, text=None)` | archive the spec and return its new locator; with `text`, what it says from then on, in the same write |

The eight verbs are shared code layered on those five.

**Artifacts are a capability beside the documents, never a sixth primitive.** A spec can carry a
text that is not its document — the handoff a session writes for the next one — and the store keeps
it under `specs/artifacts/<id>/`. `list_artifacts`, `read_artifact`, `write_artifact` and
`remove_artifact` sit on the base class refusing `sp-artifact-unsupported`, and every store of ours
answers them; the reader of an old tracker store does not. Nothing derives a stage, a gate or an ID from an artifact, which is exactly why it
does not join the five.

**This is what makes "every backend behaves identically" a property of the code rather than a
promise.** One method per verb reads like the obvious design, and it is the wrong one: each backend
would re-derive stages, gates, records and task state from its own storage, three parsers would be
free to disagree, and the only thing standing between them would be a test suite exercising every
combination. With the document as the contract there is nothing to disagree about — `resolve_one`
picks the spec, `derive_info` derives everything, and both are pure and shared.

A corollary worth stating: **a backend that starts deriving anything is broken**, even if its answer
happens to be right today.

## What a store has to answer

**The rules of the store are written once, in `TreeBackend` (`specs/backends/tree.py`)**: specs,
artifacts, elements, findings, repairs, notes, configuration, and the events of a write. To a rule the
store is a set of paths, each holding one text. A transport inherits from it and answers how those paths
are read and how a change lands. Three do: `GitBackend`, `PostgresBackend`, and the fake `MemoryBackend`.

| Name | Answers |
| --- | --- |
| `_view()` | a snapshot of the state this process works on, its unsent writes included |
| `_held()`, `_fresh(spec_id)` | a snapshot of what it has with nobody asked (`held_config`), and of what everybody sees now (`read_spec_fetched`, `fetch_now`); both default to `_view()` |
| a `Snapshot` | `paths(prefix, deep)`, `version(path)`, and in one batch each `texts(paths)`, `raws(paths)` for the bytes of a log, and `readable(paths)`, with None for one nobody can read. It never changes under its reader, and remembers what was read |
| `_land(apply, message, sync)` | runs `apply(snapshot)` and makes its changes the store's, all or none, again when another writer came first; refuses a race it lost for good. Without `sync` the write may wait in this clone |
| `_merge(path, read, mine, current, stated)` | the text to write when the document moved after it was read, `stated` being the sections the write says, changed or not; None, the default, refuses the write |
| `_stale(…)` | the refusal of a document that moved and that `_merge` could not join |
| `_lean_rows(snapshot)` | where the rows of a lean listing are kept; the default is the cache of this machine |
| `_reserve()` | the next id, unique for every clone, or 0 when `_land` allocates it with the document |
| `_writer()`, `_signature()` | the token of who writes, and the name and e-mail this machine signs with |
| `read_sections(headings, phase)` | `{id: {heading: text}}`; the default reads the documents, and a store that holds sections apart overrides it |
| `commits_at_once` | whether a write is everybody's when it answers: false on git, true on Postgres and the fake. Where it is true, `promote` gives `move_spec` the outcome, so the two are one write |

- **Ask by prefix and depth.** The open specs are one level under `specs/`, which is also the prefix of
  everything else, so a prefix alone brings every path to find a few.
- **`version` is the git blob id of the text, on every store**, calculated with no git. It names the
  content and is no counter: the cache of the listing, the index of the findings and the events of a
  write are keyed by it.
- **The guards stay above the transport.** `_store` checks the write lock and the names, and records the
  events, before it calls `_land`; each rule passes its text through the leak guard. A transport
  overrides `_land`, never `_store`.
- **Ask a store what it holds, never what it is called.** `holds_elements` says whether it has what
  stands beside the documents. `test_specs_store_seam.py` lists, with a reason each, the files that may
  import from `backends.git` or compare with the name of a store, and refuses any other.
- **The configuration is asked of the store the repository's file declares** (`declared_store`), never
  through `open_backend`: that one may ask a tracker, which loads the configuration again.
- **Who acts on a refusal asks its kind, never a code.** `BackendRefusal.kind` and `refusal_kind(payload)`
  (`common/refusal.py`, one table for every store) answer `stale` (what was read moved: read again),
  `unanswered` (nobody knows whether it was written), `unreachable` (nothing was written) or `refused`.
- **Every store runs the same cases.** `quenching/tests/_store_cases.py` is the one list, and a new store
  joins `test_specs_store_equality.py`.

**What stays git's alone**: cards after a push, `cq specs push`, the read-only mirror of a sibling
repository, the finding sent to another repository, and the branch name `cq git` protects.

## A Postgres store

`PostgresBackend` (`specs/backends/postgres.py`) keeps in a database what the branch keeps. Its shape is
`assets/specs/postgres/`, and its transport is an open `psql`
([ADR 0031](../../decisions/0031-postgres-transport.md)). A repository declares it with
`"backend": "postgres"` ([ADR 0032](../../decisions/0032-postgres-is-a-second-spec-store.md)); how a
person sets one up is [keep the specs in Postgres](../../how-to/keep-specs-in-postgres.md).

**Where and who.** The repository file says where the database is (`specs.store.postgres`), the person's
own layer how to log in (`specs.credential.postgres`), with the password read from a named variable at the
call ([plugin-configuration.md](../workflows/plugin-configuration.md) §The Postgres store), or a token of
the Databricks CLI asked for at the login (the source `databricks`, for Lakebase: the same store with
another login). `prepare`,
not the daily work, may propose `repository` from `origin`. The password goes to `psql` in its environment
and is in no argument, refusal, cache file or config view, and only to a host the person wrote beside the
credential (`sp-credential-host`, refused before any connection).

**The shape has a number**, one file for each step in `assets/specs/postgres/`, and each step adds its row to
`quenching.shape`, naming the oldest `cq` that can still write with it:

| The database is | Reads | Writes |
| --- | --- | --- |
| not prepared | refused `sp-pg-unprepared`, naming `prepare` | refused |
| older than this `cq` | go on | refused `sp-pg-shape-old`, naming `prepare` |
| newer, and this `cq` is still accepted | go on | go on |
| newer, and this `cq` is too old | refused `sp-pg-cq-too-old`, naming the version to install | refused |

`cq specs database status` reads: the address with no secret, who is connected, the shape and what is
missing. `prepare` prints the SQL it would run; `--write` runs it, each step in its own transaction, so a
step that fails leaves the previous shape working, and registers the repository with the `origin` it saw.
`--grant <role>` gives the daily role read and write on the rows and nothing on the shape; a step that adds a
table needs it given again. Both are CLI
only, as `rebuild` is: no agent grant reaches them. `--reader <role>` gives a role the views alone. The configuration of the specs axis stays in the store, as the
branch's `quenching.json` does, so the same keys win over the file.

**Renewing and waking a connection.** These hold for the source `databricks` alone; a password login
behaves as described below.

- A token is checked at login only, so an open connection goes on. A new login asks for another token when
  less than five minutes are left, by the wall clock, and again after the database turned one away.
- A database that suspends when idle closes its connections. Connecting is repeated while it wakes, with a
  growing pause, and no new attempt starts after 15 s; the refusal (`sp-pg-unreachable`) gives the time
  waited and says to run the command again.
- A connection is not repeated, nor said to have slept, where `psql` names the cause for certain: a login turned
  away (TLS, certificate, `sslmode`), a host name that does not resolve (a temporary resolver failure still is
  repeated) or a `psql` built with no SSL (`sp-pg-client`). Any other failure to reach the server is repeated.
- Nothing was sent while connecting, so repeating it repeats no statement. A statement sent is repeated only
  when it is a read, or a write whose id the database says it does not have.

**Closing an idle connection.** The open `psql` is closed once `specs.store.postgres.idleSeconds` passed with
no request, counted from the end of the last answer ([ADR 0034](../../decisions/0034-an-idle-postgres-connection-is-closed.md)).
It is 60 with the source `databricks` and 0, which keeps it open, with any other login.

- The closing takes the lock of the statements: it cuts no statement and no login. Its timer is a daemon, so no
  exit waits for it, starts only where the time is above 0, and raises and prints nothing.
- The next request connects as the first one did. A write is sent once: the transport knows the connection is
  closed before it sends, so the closing is never `sp-pg-unanswered`.
- With no request, `cq` sends the database no statement on a schedule.

**The program that gets the secret.** `psql` and `databricks` are searched in the absolute entries of PATH
alone (`common/tools.py` `on_path`): a relative or empty entry, and on Windows the current folder, may be a
clone that holds a program of that name. A program whose real path is in the repository, or in that of the
folder where `cq` runs, is passed over too, and so is one in any checkout of the same clone: the main checkout
and the linked worktrees. With none left, `psql` is refused as `sp-pg-client`. A claim whose
answer was lost and whose row cannot be read again is `sp-pg-unanswered`, never "nothing was written".

**With the database out of reach.** Connecting waits 5 s, and one command does not try again, the login of
`databricks` apart.

| Command | Answer |
| --- | --- |
| a `cq specs` verb whose answer is what the store holds, or that writes it: specs, findings, notes, claims, `teams`, `people`, `areas`, `milestones` and the like | refused with the code of the reason (`sp-pg-*`, `sp-store-*`, `sp-credential-*`), with the way out |
| `cq git push`, `pr create`, `pr merge` | refused before the code is published: a stamp or a card would be lost |
| `cq git state`, `cq git conventions`, `cq config check`, `cq config show`, `cq specs config` | answers from the files, and says in one line that the configuration of the store was not read |
| a hook or a guard | never opens the database |

A refused read never turns into an empty configuration, which would switch off a card or a gate in silence.
The notice comes from the store the file names: a branch that `doctor` opened beside a Postgres store says
nothing for it.

**What is the truth and what is derived.** Every table has the repository in its key.

| Table | One row for | |
| --- | --- | --- |
| `repository` | a repository: its `state`, its `revision` (one more at every write) and the next id | truth |
| `spec`: `phase`, `version`, `head` | a spec; `head` is the text before the first section | truth |
| `spec_section` | a section, by heading and which repeat of it this is: its position and its text, heading line included | truth |
| `store_file` | any other file the rules know by a path | truth |
| `store_log` | a line of the feed, the notes or the read marks | truth |
| `store_write` | a write by its id, and what became of it, for seven days | bookkeeping |
| `claim` | the reservation of one spec (§Claims on a Postgres store) | truth |
| `spec`: the other columns; `spec_task` | what the document declares, and its tasks and items | derived |
| `spec_link`, `finding`, `element`, `event` | a member or `dependsOn`, a finding's file, an element's file, a line of the feed | derived |

- **The parts are the document.** `head` and the sections in order are its bytes, and there is no second copy.
  They are cut by the splitter of the document (`section_spans`), never by another reading of the markdown.
- **A derived column is written with its document, by the code that derives a spec, and never by SQL.**
  `derived_by` is the fingerprint of that code (`lean_cache.PRINT`). A `cq` with another fingerprint
  ignores the columns, derives the row in the cache of its machine, and never rewrites them on a read. A
  column holds what the document declares; what depends on the configuration or on another spec is
  calculated on read.
- **The other derived rows are written the same way**, by `quenching.store_write` in the transaction of the
  write. **Who may rely on them** is the views of `quenching_v1`
  ([spec-store-views.md](../data-modeling/spec-store-views.md)); `cq` reads none of `spec_link`, `finding`,
  `element` or `event`. Each source keeps the `derived_by` of the code that derived it, and
  `cq specs database rebuild --write` derives every row again, in batches, from documents it only reads;
  `doctor` asks for it (`sp-pg-derived-stale`). The step that adds them refuses an older writer, which
  would leave a row behind with nothing to show it.
- **A listing reads no document.** The rows come in one statement, with the sections `read_sections` asks for.

**How a write lands.** One write is one call of `quenching.store_write(repository, id, read, changes)`, one
transaction that lands everything or nothing, and it is everybody's when it answers.

- **A write is compared with all it read.** `_Judged` remembers it: each document and file by its version,
  and the whole `revision` once something was listed. What moved makes `apply` run again over a new
  snapshot: five attempts, and up to 10 s while others win. A log only grows, so nobody waits for another's
  line. An id is reserved before its document, and an unused one is skipped.
- **Two writers of different sections of a spec both land**, joined by `merge_documents`. The same section, a
  change of what comes before the sections on either side, and a join that would be cut back into other
  sections refuse with `sp-pg-stale-write`, which names the spec and the section.
  A section the command states (`info[STATED]`) counts as changed even when its words did not. The blank
  lines at a section's end are nobody's. A new section goes after the nearest one before it that stands; with
  none, it goes first when nothing is there, and refuses when something is.
- **The text a write was read at is kept apart from the command's** (`info[BASE]`), on every store: a join
  starts from it and the leak gate judges against it, so a command that edits `info["text"]` hides nothing.
- **A snapshot is of one `revision`.** A read that sees two starts again.
- **What git checks when it sends is checked in the write**: a spec that newly cites a milestone nobody
  declares refuses (`sp-milestone-gone`).
- **An answer that was lost is asked for**, by the id of the write (`quenching.store_asked`), under the lock a
  write takes. A write that never arrived is recorded void there, so it can never land late; then `cq` sends
  it again with a new id. With no answer again the refusal is `sp-pg-unanswered`: read the store first,
  since running the command again is a new write.
- **Every name is written with its schema, and nothing outlives a transaction**: no session lock, no
  `LISTEN`, no `search_path`. So a pooler in transaction mode serves it.

| Code | Kind | When |
| --- | --- | --- |
| `sp-pg-client` | refused | there is no `psql`, or it is older than 16 |
| `sp-pg-unreachable` | unreachable | the server did not answer or takes no work; nothing is queued, and nothing falls back to git |
| `sp-pg-denied` | refused | the login, the statement or the repository was turned away, or its `state` takes no write |
| `sp-pg-unprepared`, `sp-pg-shape-old`, `sp-pg-cq-too-old` | refused | the shape, as in the table above |
| `sp-pg-stale-write` | stale | what was read moved and does not join |
| `sp-pg-unanswered` | unanswered | nobody knows whether the write landed |
| `sp-pg-nul` | refused | a text holds a NUL character, which Postgres cannot keep |

<!-- rationale -->

The lock of a write is the row of the repository. With 20 processes writing at once (2027-01-01), a whole call
took 8 ms in the median and 86 to 95 ms at p95, against 37 to 54 ms at p95 with a repository for each, so the wait
for the others was about 45 ms. Title and `## Problem` of 2,400 specs came in 167 ms with the login. The tests
need a server: [how to give them one](../../how-to/set-up-a-machine-for-the-test-suite.md).

<!-- rules -->

<!-- rules -->

## Claims on a Postgres store

A claim lives in the store that holds the spec. `claims.open_store` is the one door: the claim refs of
git, or a row of `quenching.claim` per repository and spec. It answers `read`, `read_all`, `swap`,
`drop_others` and `now` (and `heads`), a lease being a value; who holds, who may take and what is expired
are written once, over both. A repository file that is gone or unreadable while `HEAD` names Postgres
gives no claim on git.

- **`swap` is the compare-and-swap** on the row's `version`, new at every write, so a row deleted and made
  again never matches an older read. It refuses under the read-only lock, on a shape older than this
  `cq` and on a repository whose `state` is not `open`. An answer that was lost is believed only when the
  row says the write is there; otherwise the refusal is `sp-pg-unanswered`.
- **The database's clock writes and judges the times**, with none of the two minutes of tolerance git
  keeps between machines. A lease read before goes back with its own moments.
- **`scope` is `store`**, beside `remote` and `local`. A revocation of an approval takes `remote` or `store`.
- **The daily role needs the table.** A database at an older shape takes `prepare --write`, and `--grant`
  again for that role. Shape step 2 names `14.4.1` as the oldest writer, so a `cq` that would claim on git
  refs writes nothing there.

**A sync point has nothing to send.** `cq specs push` and the sync at the end of `cq git push`, `pr create`
and `pr merge` answer that every write is already saved, and the handoff says `saved`. No `refs/quenching/claims/`
or `refs/quenching/pending/` ref is written. A verb that acts on the code and then stamps a spec opens the
store first, and refuses before acting when it does not answer.

**A card follows the write.** There is no push, so the process that wrote writes the card once the
transaction landed, by the same facts as on git (`cards.lifecycle_key`); the composites that list a member
come from the task rows, and what the card says is read again, so the later of two writers leaves the
newest. A new spec gets its card after it is written, and records its number. **Only the card a spec's
`card` record names, of the declared provider, is written**: a number of this database says nothing of the
tracker's. Before an item is rewritten its body has to begin with the mark of a card, unless this command just
adopted it: anyone who writes the database chooses that number. A failure is a warning and `cardFailures` beside the success, and never undoes the write. The
card points at `cq specs show <id>`.

## Several repositories in one database

A database holds the specs of several repositories, each with its own ids, configuration, claims and
history. **The database is the boundary of access**: who connects reads every repository in it, so a
repository that needs its own uses another database. `prepare` refuses to add a repository beside others
without `--share` (`sp-pg-shared`, which names them), and one that differs from another in case alone
(`sp-pg-repository-case`). The database holds the second rule itself, by a unique index on the lower-cased
name (step 4 of the shape), so two `prepare` at the same moment cannot both win. A database that already
holds such a pair is refused and not changed, until a person renames all but one.

**A repository is its declared name**, `specs.store.postgres.repository`, which is the key of every row.
Nothing is derived from `origin` while working. A write takes the name once for the whole call, and every
row it touches takes it from there: a change has no place to name another repository.

**A copied file is caught by the `origin`.** `prepare` keeps the identity of the `origin` it saw: host and
path, lower-cased, with no user, credential, query, port or `.git`, after `insteadOf`, so ssh and https are
one and no token reaches a shared database. The forms of Azure Repos are one too, and a relative local
path is read from the clone.

| The clone's `origin` | Reads | Writes |
| --- | --- | --- |
| the same identity, or the database kept none | go on | go on |
| none | go on, with a warning | go on |
| the same path on another host, or below a prefix between http(s) and ssh | go on, with a warning | go on |
| any other | go on, with a warning | refused `sp-pg-repository-origin`, claims and `rebuild` included |

**Only the path tells two repositories apart.** A server answers by more than one address
(`ssh.github.com` on 443, `www`, an ssh alias), and no list of host names is kept. A path that ends in the
other by whole parts, with two or more in common, is the same path when one address is http or https and
the other is ssh: a server serves https below a prefix (`/scm/acme/hh`) and ssh without it. With one
transport on both sides a longer path is another repository, as a nested group is. A fork on the same host
has another path. An address of Azure Repos, told by its host alone (`dev.azure.com`, `ssh.dev.azure.com`,
any `visualstudio.com`), is compared whole, and so are a local path and a `file:` address, with a host in it
or not. Two different repositories with one path on two
hosts, in one database, therefore get the warning and not a refusal: give one of them another name.

Two ways out of the refusal: register this clone under its own name (`prepare --share`), or accept the new address.

**A rename is a person's.** `cq specs database rename-repository <old> <new>` shows the rows it moves, the
`origin` it will keep and the specs of the database that cite `<old>#…`, which are not edited; `--write`
applies it in one transaction that copies every row to the new name and removes the old one, under the
lock of a write. The same name twice keeps the `origin` of this clone. It takes the login that prepares:
the daily role may not add a row of `repository`. Each clone then writes the new name in its file.

## A store that moved, and a file that is gone

**A store that moved, or is being filled, is refused.** On git the state is `moved.json` at the root of the
branch (`{"state": …}`); on Postgres it is `repository.state`. Any state but `open` refuses
(`sp-store-moved`), and so does one this `cq` does not know or cannot read. It is judged where the store
opens and on each tip a sync fetches. A clone that did not fetch writes on top of what it has; the sync
that would put those writes over the mark refuses, and they stay in the clone.

**A missing file is not a choice of git.** With `.agents/quenching.json` gone from the working tree while
`HEAD` names another store, every spec command refuses `sp-store-config-lost`, naming the file to restore.
`cq specs doctor` gives the refusal as an error, and
`cq git preflight --probe-claims` writes no probe on `origin` then. A process that already holds a store open
goes on writing there, and while the file is gone or cannot be read it answers the configuration and the
role policy from that store too; the writes the policy guards are refused while the file is there and cannot
be read. A file that can be read decides. `cq specs doctor` also warns of a `quenching` branch with no mark beside a Postgres store
(`sp-store-branch-unmarked`).

**A clone remembers that it used Postgres** (`common/store_mark.py`). The clone is marked when the Postgres
store the repository's file names opened, which is when the database answered a first read, and after a move to
Postgres. Reading the file is not using it: `cq config show`, a login that is missing, a host that is refused
and a database that does not answer write nothing, so a branch that only tries Postgres leaves a clone on git
as it was. A process that stays open follows the same rule. The mark is a file under `quenching-postgres/` in
the common folder of git, so every worktree shares it and git versions nothing. It stands for the folder of the
configuration inside the checkout, whose path it holds and hashes into its name: a part of a monorepo is not
taken for the whole. A submodule where a command ran keeps one too.

With that mark, the `quenching` branch opens only when the file says `"backend": "git"`, which also takes the
mark away. Any other file (gone, unreadable, a legacy one read in its place, one that names no store or a
tracker) refuses `sp-store-was-postgres`, on an old code branch too. A lost file whose version in `HEAD` names
another store keeps `sp-store-config-lost`. The message names the file from the top of the repository. A folder
of marks that is there and cannot be read counts as a mark; one that is not there is none. `move-store` writes the mark when the specs arrive in Postgres and
takes it away when they return to git; its way to Postgres is open to a marked clone, and gives the file its name back.

- The rule is `store_mark.refusal`, asked by `open_git_backend`. Code that reaches the branch of the own
  repository without it (the sender of the portal, the migration, the preflight, the claims) asks it by name.
- With no mark nothing changes: a clone that never used Postgres reads the git store, and two
  clones of one repository may answer differently.
- A store that a process holds open is not asked again.

Neither guard of `.specs/` lets a hand write that folder where the store is git or Postgres.

## Moving between stores

`cq specs move-store --to postgres|git` takes everything the store holds (specs, artifacts, findings,
logs, configuration, id counter) to the other one, under the same ids. It is a dry run unless `--write`,
and a person's verb: no MCP tool serves it. It goes through three methods every store shares:
`read_whole`, `judge` (what the destination cannot take) and `put_once`.

| Step | What happens | If it stops here |
| --- | --- | --- |
| 1 | the repository's file is known to be writable; the source is read whole, with its version | nothing changed |
| 2 | the destination takes all of it in one write, marked `receiving` | the source is in force; the next run replaces the copy |
| 3 | it is read back and compared, every byte of every path | the same |
| 4 | the source is marked `moved`, only while it is at the version of step 1 | both refuse and name the command that finishes |
| 5 | the destination opens | the file names the source, which refuses and names the new store |
| 6 | the file names it, the key inserted where there was none | — |

- **The file is read again right before step 6**, and only `backend` changes, so a key set while the
  specs were copied stays. Only the file read before step 1 is written, and only while it still names the store
  and gives the host, port, database and `repository` the move used. A file that is gone by then, cannot be
  read, names another store, database or repository, or is read in no longer because another one appeared is
  not written:
  the move says so with the line to put in it (`sp-move-config-not-set`), and the next run ends it.
- **There are never two open stores with specs.** Between 4 and 5 there is none. The next run reads from
  the two marks where the last one stopped.
- **The cut is never replayed.** `put_once` is one push with a lease on the tip that was read, or one
  transaction that compares `state` and `revision`. An ordinary write goes again over a newer tip, which
  would put the mark over somebody's new spec. A cut that fails copies again once, and then refuses
  (`sp-move-busy`), naming what changed.
- **The mark says what was left.** `moved.json` holds the state, the kind of the other store, the date and the
  blob id of each path; on Postgres it is a file of a closed store, beside `repository.state`. It never
  holds an address. Blob ids are worked out by the move, because a repository with another hash names its
  own blobs otherwise.
- **The destination is empty, a stopped run, or the store the specs came from as it was left.** Any other
  refuses (`sp-move-destination-used`, `sp-move-late-writes`), so going back is the same command.
- **"The same source" is a token, not the ids.** The first move makes it and every later one between the
  two stores reuses it: it is `move` in both marks, and the open store keeps it in a `moved.json` that says
  `open`. A store left `moved`, one being filled from a source that already keeps a token, and an open one
  the source says its specs went to are taken only with that token. One case has none to compare: a first
  move that stopped before the cut left nothing on the source, so its copy is taken by the kind of store it
  says it came from.
- **The counter is raised when it is not above every id.** The branch works its next number out from its
  specs; the database gives the one it holds.
- **Unsent writes (`sp-move-unsent`) and a live claim (`sp-move-claimed`) refuse**, and are asked again just
  before the cut. So does a text the destination cannot give back (`sp-move-unheld`): on Postgres a NUL
  character, a document that is not UTF-8, or a log whose last line has no end.

**A process that was open during the move** (an MCP server) writes nothing on the store that was
left. Its next command is refused (`sp-store-moved`), and the one after opens the store its repository's file
names by then, without a restart. On git a read in the first second may still answer from the tip this
process had (`TIP_MEMO_S`); a write asks again. In another clone that read the branch in the
last seconds, a write may still be accepted: it waits in that clone, the branch never takes it, and
`--carry` does.

**`--carry` takes to the database what another clone had not sent.** The rules are those of a sync
(`waiting_over`, over `_replay`): a write over an unchanged document lands, log lines are added once, and one
over a changed document stays in the clone with the command that prints its text (exit 1).

**A `cq` of 14.4.0 or older does not know the mark** and can still write to the branch. Nothing here
prevents it: the report says so, and `cq specs doctor` names what differs from the list in the mark
(`sp-store-late-writes`).

*(A bare copy of this repository's store, 3,650 files and 40.4 MB, went to Postgres 18.6 on the same machine in
31 s and back in 8 s on 2027-01-01, with the rows of the views, and the branch had the same git tree.)*

## The shared layer never derives a repository path from provider configuration

The corollary above has an inverse, and it is the one that was missing: **the shared layer never
derives a path from provider configuration.** The configured provider and placement are connection
parameters, not repository addresses. The component that knows where a document is, is the
backend that stored it.

Three defects had that single cause, and each looked like its own bug until they were put side by
side:

| The shared code asked | It answered | Because |
| --- | --- | --- |
| is the provider placement valid? (`promote`) | a tracker-side refusal or a provider locator | shared code tried to answer a provider question with a repository path |
| is the provider configured? (`doctor`) | a provider health finding | shared code inspected a store it does not own |
| where do the specs live? (`--json` payloads) | a provider locator or `null` | shared code emitted a repository path that may not exist |

The three fixes are the same fix, applied where each answer belongs:

- **Provider questions stay inside the provider.** Placement, existence, and lifecycle transitions
  are answered by the selected implementation and become `BackendRefusal` values at the CLI edge.
- **A diagnostic stays read-only.** `doctor` checks provider configuration and transport health;
  it never creates a provider object or invents a repository store to make the check pass.
- **A payload states which world it is in.** One helper emits the provider name and a locator when
  one exists, otherwise `null`; consumers display it and never compose a repository path from it.

**One helper and not ten corrections**, for the same reason the interface is five primitives and not
eight verbs: a rule enforced at each site is a rule the next site is added without. Ten emit sites
carried the same wrong answer because each wrote its own copy of it.

## Every store write passes the leak guard

**No backend writes a text the leak gate refuses.** Every write primitive of every backend — the
git store and the memory fake — passes the document through
the shared guard (`quenching/common/leak.py`) before the first byte is stored:

1. **Normalize first.** An absolute path with a known relative form is rewritten: under the
   repository root it becomes relative, under `$HOME` it becomes `~/…`, and a session scratchpad
   becomes `<scratchpad>/…`.
2. **Then refuse.** What still matches a generic pattern, a path pattern or the private denylist
   refuses with `sp-leak` (exit 2), the label and the line, and nothing is written.
3. **Only new lines are judged.** With the document the write replaces, a line it already held is
   not judged again, so a spec that predates the guard stays writable while what the write adds is
   still refused.

**The names a person chooses are judged like the text**: an artifact's name and the id of a
milestone, project, objective or step reach the store's tree and the commit subject. The refusal
(`sp-leak`) masks the name, and a name the store already holds is not judged again. The commit
subject a sync sends masks whatever an operation name matches, since it also lists writes undone
or removed since.

The guard uses the denylist when it exists and the generic patterns always; unlike the hooks of
[`security-pillar.md`](security-pillar.md) §The leak gate, it requires the denylist only in a
repository that declares one (`shared.denylistFile`): there a list that cannot be read refuses the
write. In the git store the `user.email` that signs the store commit is judged too. The guard runs
before the commit is built, because the store pushes with `--no-verify` and no `pre-push` hook ever sees it.

**With `shared.denylistFile` declared, the sync judges the pending names and texts again before it sends them**
(`cq specs push`, and the sync at the end of `cq git push`, `pr create` and `pr merge`). A pending
write is the whole clone's: another worker may have made it without the list. Lines the remote
already holds in the same spec are not judged. A hit refuses with `sp-leak`, naming the spec, the label
and the line, sends nothing and keeps every write pending. It lists what a drop
would delete, as a conflict does, and names the way out of each kind:
`cq specs push --drop <id>` for a spec's writes and the notes on it, `cq specs artifact rm` for an
artifact of no spec. A pending note on a milestone, project, objective or step has no command that
discards it, and the message says so. Without the key the sync judges nothing again.

**A `cq specs` write in which the guard replaced local paths says so.** Its JSON carries `masked`, the
number of excerpts replaced in the document as it was stored, which may include text already there
and its copies in the history, and stderr one `warning:` line; neither repeats what was replaced. A
write with nothing replaced prints neither.

`cq specs scrub` applies the same patterns to the documents already stored. It writes nothing by
default; `--apply` writes only the path normalization and never removes a denylist or generic hit,
which has no relative form and is a human's edit.

<!-- rationale -->

The guard lives in the primitives, not in a proxy around `open_backend`, so type checks on the
opened backend keep working. Requiring the denylist here would refuse every write of every
repository the plugin is installed in.

<!-- rules -->

## The spec ID is the spec identity

**The ID is the same fact as the spec's identity, and the store owns it.** With a card it is the
tracker's native number (GitHub issue number, Azure work-item ID); without one it is the counter on
the branch. `cq specs` accepts that exact ID and resolves it directly. The document does not mirror
the ID, invent a filename for it or resolve a title or fuzzy alias. A missing ID is `sp-unknown-id`,
never a guess.

The locator is a different fact: it says where the document lives, the ID says which document it
is. A transition may change the locator (archiving moves the file) and must not change the identity.
The shared layer derives stages and state from the canonical text; it never manufactures another key
or lists the front to find a document whose ID it was given.

## The git store is the source of truth

The canonical document on the branch is the only authoritative copy of a spec. A card, a `spec:*`
label, a board column and a cached listing are projections that can be discarded and rebuilt from
the document.

`cq specs export` dumps the canonical markdown on demand; nothing reads it back.

**This is the store of a repository that declares none.** `"backend": "git"` is accepted and changes
nothing. What the root `backend` of `.agents/quenching.json` says is read in one place,
`common.config.store_declaration`:

| `backend` | What a spec command does |
| --- | --- |
| `git` | opens the branch |
| `postgres` | opens the database of `specs.store.postgres`, and nothing else |
| `github`, `azure-boards` | refuses `sp-store-tracker-retired`, exit 2, reads included; `cq specs migrate --to git` moves the specs, and where another clone already moved them, setting the key to `git` is enough |
| another value | refuses `sp-config-unknown-backend` (`sp-backend-removed` for `files`), exit 2 |
| absent, and this clone or `origin` has the branch | opens the branch |
| absent, no branch, and the tracker of the host holds specs | refuses `sp-store-tracker-retired` |
| absent, no branch, and the tracker holds none, or the host has no tracker | opens the branch; the first write creates it |
| absent, no branch, and the tracker gave no answer | reads go on with a warning on stderr; every write refuses `sp-store-tracker-unknown` |

The tracker is asked for 20 s at most, and a process keeps the answer for 60 s. Azure Boards is asked only
when `azureStates` and `azurePlacement.areaPath` are declared. The question is never answered as an empty
store: silently writing elsewhere loses work instead of reporting it. In the refused state `specs migrate`,
`specs tracker-store`, `specs doctor`, `specs config`, `config` and `cq doctor` still run, `cq git push`
sends the code and reports the store sync as refused, and a `cq git` verb that stamps a spec refuses
before it acts.

`cq specs doctor` also asks the tracker beside an open branch and names the specs the branch lacks
(`sp-tracker-specs-left`, a warning; silent when the tracker does not answer). No other verb pays for that
question.

**Specs do not share a code branch.** The `quenching` branch carries documents only, and CI
ignores it. The task-to-commit anchor remains the sha recorded in the document.

## The git store

The store keeps the canonical documents on a branch of the code repository's remote, whatever host that
is. A repository with no `origin` refuses `sp-git-no-remote` where a remote is needed.

- **Layout.** The branch is `quenching`, on remote `origin`. `specs/<id>.md` holds an open spec and
  `specs/archive/<id>.md` an archived one. Each file is the canonical document, byte for byte, so
  `derive_info` reads it unchanged. The phase is the directory and never a frontmatter fact, so
  archiving moves the file without editing its text. `specs/artifacts/<id>/<name>` holds the text a
  spec carries beside its document, and `specs/artifacts/_handoffs/<name>` one attached to no spec;
  an artifact keeps its path when the document is archived, because a locator a previous session
  printed must still resolve. `specs/.next-id` is the ID counter and
  `quenching.json` at the branch root holds the specs-axis configuration under its `specs`
  namespace. The locator is `quenching:<path>`.
- **Configuration.** With the git store selected, each specs-axis key the branch declares
  (`subjects`, `tagCatalog`, `workItemTypes`, `azurePlacement`, `azureColumns`, `azureStates`,
  `artifactLanguage`, `card`, `cardAt`) replaces the same key from `.agents/quenching.json`.
  Everything that describes the code tree stays in `.agents/quenching.json`.
- **Reads never check out.** A process fetches the branch into its remote-tracking ref at most
  once, and not at all while the clone's fetch stamp is fresh. The stamp is a file of the clone's
  common git directory, shared by its worktrees; it stays under `${XDG_CACHE_HOME:-~/.cache}/quenching/git/`
  only where that directory is absent or not writable. With no local ref of the store the stamp is
  not trusted and the read fetches: a clone made again at the same path holds no policy. It then reads with `git ls-tree` and one
  `git cat-file --batch`. A read is therefore as fresh as the last fetch. A reader that must not
  touch the target's `.git` fetches into a bare mirror of its own and cannot write.
- **Writes accumulate locally.** A write builds ONE pending commit with a throwaway
  `GIT_INDEX_FILE` and moves `refs/quenching/pending/<branch>` with
  `git update-ref <ref> <new> <old>`, so the local ref is the compare-and-swap. The ref lives in the
  common `.git`, so every worktree of a clone shares it, and it is never pushed. Its parent is the
  remote tip it is based on and its message accumulates the operations
  (`[skip ci] specs: write 12; archive 12`); each write replaces it, so the ref never grows a
  history either. A write never fetches: it builds on the remote-tracking ref as the last fetch
  left it, so a long-lived process writes offline. A write that brings every local change back to
  its base text leaves an empty pending commit, which `status` reports as nothing pending and the
  next sync retires without pushing. The leak guard and the identity check run before that commit,
  and `_store` stays the one path that moves the pending ref or the branch.
- **Local writers wait their turn.** A local write holds an advisory lock on `quenching-write.turn`
  in the common git directory (`common/turn.py`) around its read, its commit and its
  compare-and-swap, so the writers of one clone and its worktrees queue instead of losing to each
  other. The lock is a courtesy and the compare-and-swap stays the guard: a writer that cannot take
  it (no lock support, or 10 s passed, or the thread's deadline) writes all the same, and the
  operating system drops the lock of a process that died. A sync does not take it; in a partial clone a
  git command under it can fetch from the remote, and its Windows form (`msvcrt`) has no test run.
- **Reads see their own writes.** A read lays the pending commit over the remote tip, also under
  `QUENCHING_SPECS_NO_FETCH`. When a fetch brought a new tip, the read replays the pending changes
  onto it **in memory** and never moves the ref; only a write persists the replay. A conflict is
  judged per spec ID (`specs/<id>.md` and `specs/archive/<id>.md` are one spec, together with
  everything under `specs/artifacts/<id>/`): the read keeps the local document and the sync refuses.
  `specs/.next-id` takes the larger value. A read-only mirror
  ignores the pending ref.
- **A sync is one parentless commit.** `archive`/`restore`, `import`, `configure`,
  `cq specs push [--drop <id>...]` and the end of `cq git push`, `cq git pr create` and
  `cq git pr merge` (GitHub and Azure) send the store. Each attempt re-reads the pending ref,
  fetches the tip T, replays onto it, runs the sync operation, and pushes ONE parentless commit
  with `--force-with-lease=refs/heads/<branch>:<T>` (an empty lease when the branch does not exist
  yet). The branch therefore always holds a single commit, and the lease is the compare-and-swap.
  A sync carries every pending change of the clone, not only the spec that triggered it. A stale
  lease fetches and retries: five attempts, and more while the branch keeps moving (other writers
  are winning) and 10 s have not passed; then it refuses with `sp-git-cas-exhausted`. A
  sync that would leave the remote tree unchanged pushes nothing, unless `cq specs push` collapses
  a branch holding more than one commit.
- **A dispute for the ref retries like a stale lease.** Another writer holding or moving the branch
  answers `[remote rejected]` with `failed to update ref` or `cannot lock ref` (git 2.50 also
  `incorrect old value provided`, `reference already exists`). Only the reason on the porcelain
  status line counts, never what a hook prints. It takes no append, and runs within the same
  attempts and time limit; a lock that stays ends in `sp-git-push-failed` (or `sp-git-deadline`)
  with git's message.
- **A remote that refuses the rewrite receives a fast-forward.** On any other `[remote rejected]`
  (no force-push right, a protected branch) the same tree is pushed as a child of T, and the result
  says `history: appended`; a tree equal to T's is never appended, so a refused collapse with
  nothing pending is a no-op. The next sync by a writer allowed to rewrite collapses the branch
  again, as it does a plain fast-forward pushed by an older runtime.
- **A conflict refuses at the sync, never at the write.** A spec changed both locally and on the
  remote since the pending base refuses with `sp-git-stale-write`, naming each spec with its local
  and remote blob, and keeps the pending ref. It lists each write `cq specs push --drop <id>`
  deletes with its `git cat-file -p <blob>` command, and the drop answers the same list. The drop
  takes the unsent notes whose target is that spec too, by their lines: a note the remote holds, a
  note on anything else and every read mark stay. The drop also answers what the branch keeps of
  those specs (`kept`): the document of each, and every dropped path the branch still holds, each
  with its `git cat-file -p` command. When the feed records no write of another clone for a
  conflicting spec that changed on the branch, the refusal says that the change is this clone's own
  unanswered push and names the path the branch holds (`specs/archive/<id>.md` after a move). A
  conflict
  seen on a cached tip is judged again on a fresh fetch, once, before the sync refuses. While a
  conflict holds the pending commit on its old base, a local write to a spec the remote changed
  refuses naming that spec and the conflicting ones. A document whose blob differs from the one
  the caller read refuses the write the same way, and nothing is written. Writes to different
  specs from two clones therefore both land.
- **What another clone changed, and what already landed, are read from the feed.** The branch keeps
  no history, so no commit answers either question; the activity lines do, since each write sends its
  own beside the text ([management-model.md](../workflows/management-model.md) §The activity feed).
  A line of another clone for that spec, absent from the pending base, means the spec changed, also
  when its text came back to the start: with different texts, the sync refuses. A line of this
  clone's own that the remote holds means that write landed: it is not sent again, and what the
  remote holds of it stands. Its `wrote` moves the base of the spec on to the text that landed, so a
  later unsent write is judged against that text. Two sides with the same text in every path of a
  spec never conflict. A line of an older `cq`, which has no `wrote`, settles nothing.
  Only a write and a sync ask, with one `cat-file`, when there is an unsent write to a spec and the
  remote moved. A read (`doctor` and `migrate` included) never asks, so it may show this clone's own
  text over what the remote holds until the next write or sync; a write refused over it leaves the
  pending ref settled, and reading again shows the remote's text. A loose artifact belongs to no
  spec, and its last sync stands.
- **The protection holds once every clone runs a version that has it (spec 3135).** Until then, a
  clone on an older `cq` leaves no trace of an artifact it wrote, so one it puts back can still be
  undone by a push of any clone; and its own pushes undo what another clone put back, sections and
  records included. Only the clones that already run it are protected from each other.
- **A push with no answer asks the remote once.** One fetch, of at most 10 s: a branch at the pushed
  commit, or holding all it changed or every feed line it added, is a success. A branch where it
  was is `sp-git-push-failed`, "nothing was written". Otherwise it is `sp-git-push-unanswered`:
  whether it was written is not known, what was unsent is kept, and the next sync sends only what
  did not land. A write sent at once (an element, the configuration, an archive move) is not kept:
  read the store before repeating it. A capture reserves another number instead.
- **One move over several findings is one write sent at once.** `finding-set` with several ids builds
  one commit and pushes it once, so the accepted moves land together or not at all. A push with no
  answer names the ids, and the same call settles them: a move that landed answers `already`
  ([findings.md](/docs/standards/workflows/findings.md) §Several findings, one send).
- **The pending commit remembers what a push sent.** Before the network call, the push rewrites the
  pending commit with one entry per path it sends, under `specs/.sent/` (`+/<path>` with the blob,
  `-/<path>` for a removal), so a process killed during the push leaves the same note as a lost
  answer. The replay never carries that folder: it does not reach the remote. While the note is
  there, `status` counts those specs as unsent, and a sync fetches before it judges. If the push
  landed, a later write is judged from what was sent, so a text put back to the start is a change
  and is sent, or refused by name when another clone wrote the spec; if it did not land, nothing is
  owed. A push thus keeps the unsent writes in a pending commit with another sha.
- **A phase refusal says when it may be stale.** While the note holds a spec, `promote` answering
  `sp-same-phase` or `sp-terminal-phase` for it says that the answer comes from this clone's own
  copy, that the branch may hold the spec in the other phase, and to run `cq specs push` and
  repeat (`unconfirmed: true` in the payload). Code and exit stay. The note also survives a push
  refused outright, so the message says "not confirmed", never that it landed. A move sent with no
  pending write before it leaves no note.
- **Closing a sync.** The tracking ref moves from the tip the sync read to the pushed commit by
  compare-and-swap, so a newer tip another process fetched meanwhile stays. The pending ref is
  deleted by compare-and-swap against the pending commit the sync sent. A write that replaced it
  meanwhile is carried onto the pushed commit instead, so it survives to the next sync: only the
  specs that write changed against its own parent and that differ from what was sent, never the
  remote's drift between the two bases. A sent spec that write put back to its base text counts
  too, since only a sync deletes the pending ref and a write keeps it even when empty. When the
  pushed commit changed such a spec under that write, the new pending commit's parent keeps the
  document the write read, so the next sync refuses it as a conflict instead of overwriting the
  remote. When that text is the same again, both also leave out the feed file that says another
  clone changed it, for the same reason.
  Known limit: if a second sync from the same clone, or a fetch followed by a write, rebases a late
  write onto the pushed commit before the first sync's close runs, a late write back to the base
  text reads as remote drift and is lost. It takes three overlapping processes within milliseconds.
- **A pending ref that does not close.** The push stands: it answers `unclosed`
  (`sp-git-pending-unclosed`, with the ref and git's reason) and says it on stderr. After five
  losses the close goes on only while the ref keeps changing, within the push's deadline, and a
  push that needed that sends again what was written meanwhile. A `.lock` is named for a person to
  delete, never removed. The next push of writes the remote already holds only clears the ref.
- **A ref held by a `.lock` file.** A fetch the answering remote did not explain
  (`sp-git-fetch-failed`) and a local write that lost every compare-and-swap
  (`sp-git-cas-exhausted`) name the `<ref>.lock` standing beside the ref, when there is one: its
  path, its age and the command that removes it (`lock`, `ageSeconds`, `remove`). The store never
  removes it and never guesses its owner.
- **Visibility.** `cq specs status` reports how many specs hold unsent local writes, and since
  when, and names the standalone artifacts among them, which belong to no spec. Other clones and
  the board see a change only at the next sync point. `/handoff` is one: it pushes as its last act,
  because a handoff left in the pending ref is lost on a reboot or on another machine.
- **Identity.** Without a card, the store owns identity: the counter is read and incremented
  inside the same sync as the document, so concurrent creations never share an ID.
  `create_spec(phase, text, spec_id=...)` accepts an ID that a tracker card already allocated, and
  refuses one the branch already holds.
- **A batch is one write.** `write_specs` replaces N documents in one pending write, checking every
  blob before writing.

### Cards

The card is the thin tracker item beside a git-store spec: a projection a human can read, label
and discuss under. The spec on the branch stays the source of truth.

- **Configuration.** `card: {"provider": "github" | "azure-boards" | "none", "at": "capture"}`
  on the branch or in `.agents/quenching.json`. **The card is off unless `provider` is declared**:
  absent, or a value outside the three, is `none`. `cq specs doctor` warns `sp-card-undeclared` when
  `origin` is on GitHub, neither the repository file nor the branch declares it, and some spec has a
  `card` record.
- **Identity.** With a provider, the card is created first, in one request, and its native number
  is the spec ID. When the store already holds that number (a legacy archived spec), the spec
  takes the counter's next free ID instead, the `card: {number}` record keeps the card's number,
  and the card is rewritten at once to point at that spec; every later transition updates the
  number the record names. A pending spec that conflicts with the remote refuses the creation before the
  card exists; any other refusal after the card was created names it as an orphan to close by hand.
  **A capture reserves its number and sends nothing else.** An id the counter allocates is handed
  out once, so `cq specs new` fetches the tip and pushes `specs/.next-id`
  alone, under a leased commit whose message carries only that number and a nonce, allocating above
  every id the tip and the clone's pending commit hold. The document (title, text, events) stays in
  the pending commit for the sync, and a pending conflict does not block the capture. Each network
  step waits 10 s, and a push that gets no answer asks for the next number, once: a skipped number,
  never a spec sent twice. One limit of 30 s covers the whole `specs new`, the configuration read
  included: every network command waits no longer than what is left of it, and the local write
  happens either way. With the remote unreachable, without an answer again, or with the 30 s spent,
  the capture is kept and the answer says the spec is saved on this machine, its id provisional
  (`idProvisional`), and why: two clones offline can still take the same id, which the push refuses
  with both blobs, overwriting nothing. A network command of the store that hits its limit, or is
  interrupted, also ends the processes git started (`taskkill /T` on Windows); a process that
  detached itself, such as an ssh ControlMaster, is left running.
  A fetch that fails while the remote answers and has the branch lost the tracking ref to another
  writer of the same `.git`: it is repeated with a short jittered wait for up to 5 s, inside the
  creation's limit, so contention does not leave a creation provisional. A ref that cannot be
  written at all (a stale `.lock` file, a read-only `.git`) refuses at that bound with git's reason.
  A creation whose card gave the id, or a repository with no remote, is a local write.
  `cq specs new --card <n>` adopts an existing issue or work item instead: its
  text becomes `## Problem` when the spec has none, `<n>` is the ID, and the item is rewritten to
  the thin card after the spec is written.
- **Body.** A `<!-- quenching-card -->` marker (never the marker of a spec kept in a tracker), the
  title, the summary or the first paragraph of `## Problem`, `Tasks n/N`, phase and stage, and the
  location of the spec file on the branch. The `spec:*` labels come from `derive_labels` and
  `reconcile_label_set`, and the item closes and reopens with the phase.
- **Written only on lifecycle transitions, at the sync.** The facts that justify a write are the
  title, the tags, the derived `spec:*` labels, the board state and the phase. For each spec in
  the diff between the remote tip and the pushed commit, the card layer compares them before and
  after, and a plain section edit or a task tick that changes none of them makes no card request.
  A local write never reaches the tracker. The first tick is a transition, because it moves the
  stage to `executing`. One spec whose facts changed is one request per sync, however many local
  writes changed it, and progress and summary ride along without causing a write.
- **A composite's card follows its members.** A spec moved when it starts or stops being live
  (`in-progress`, `ready`, `unmerged`) or done between the two tips. A push that moves one also
  asks each open composite that holds it, when the lane derived at the new tip differs from the
  one derived at the previous tip; a changed composite is asked for that difference too. A lane
  that stays is no request, so the card's member lines and count refresh at its next one. Only
  the direct holder can differ, because a member's status comes from its own document. Holders are
  found by one `git grep` of the open documents, run only when a spec moved, and no document is
  read beyond them and the members their state needs. A failed search is a card failure that names
  each moved spec.
- **Azure Boards.** Writes use `az boards work-item create|update`, which accept a PAT, and never
  `az rest`. `azurePlacement` (area, iteration, board column, declared state) is applied at
  create and at transitions only, so a tick never undoes a move on the board.
- **A card failure never rolls back the spec.** The spec is synced first (the card first only
  at creation, where there is no spec yet). A card write that fails after the push landed, or a
  card provider the sync cannot resolve, is reported beside the successful result, as
  `cardFailures` entries (`sp-card-failed`, naming the spec) and a warning line, and never turns
  the sync into a failure; nothing retries it, and the next transition refreshes the card (a
  composite's, its next lane change or own transition). A capture reports only the
  failures of a sync it made itself: a server keeps the backend between commands, and the failure of
  an earlier push may be solved by now.
- **Migration.** `cq specs migrate --to git` is a dry run unless `--write`. It writes every spec
  under its own ID in one commit (open in `specs/`, closed in `specs/archive/`), copies the
  specs-axis keys into the branch `quenching.json`, and only reads the tracker: its readers
  (`specs/legacy/`) have no write method. A list the branch already holds gains the entries only
  the file declares; a value the branch holds differently stays, is printed, and refuses the write
  (`sp-migrate-data-loss`) without `--accept-loss`. Only the keys under `remove` may leave the
  file, and a person takes them out. It then proves that every spec that moved equals its source modulo locator and
  reports every difference; a spec only the branch holds is listed and stops nothing.
  **The old store is read whole, or nothing moves.** An answer that is empty where JSON is expected
  is exit 2 (`sp-gh-empty-listing`, `sp-az-empty-listing`). **One rule reads every field**: it is
  absent in the way the host documents, or well formed; anything else is exit 2, naming the item and
  the field (`sp-gh-item-unreadable`, `sp-az-item-unreadable`). An item the Azure tag query named
  that comes back without the tag is unreadable too. Two listings must agree
  (`sp-gh-listing-mismatch`, `sp-az-listing-mismatch`). On GitHub they are the REST and the GraphQL
  one, by number and state, closed issues included. What both leave out is held against the open count
  of the repository, read just before them: fewer open issues than it says is `sp-gh-short-listing`,
  and no count is `sp-gh-count-unread`. That count has no pull request in it, and an issue opened after it
  is no fault. GitHub's counter lags a close by some minutes, so one closed just now refuses too, and
  the message says to run again in a few minutes. On Azure they are the query of the discovery tag
  and one of the whole area, whose items are all read. An ordinary item with
  no text stops nothing: it is a lost spec only when the other listing holds its text or a tag says a
  spec was there.
  **A marker out of its place refuses.** An item whose text holds the hidden marker of a spec and does
  not start with it (a blank line, a BOM or a note above it) is `sp-gh-item-unreadable` or
  `sp-az-item-unreadable`, naming every such item and what to do. A quotation stops nothing when it is
  code (a fenced or indented block, or a span between backticks) and the item has no `spec:` label and
  no discovery tag, and the report of the migration names each item that only quotes it. An item that
  starts with the card's marker is a card.
  **What the hosts cannot tell is not caught**, and the last lines of the report say it, beside the
  count and the IDs that moved. On Azure: an assignee or a date that was lost, because a field with no
  value is left out of the answer; an ID that both queries omit. On GitHub: a spec whose text a person
  emptied and that has no `spec:` label, which reads as an ordinary empty issue; a closed spec that
  both listings omit, because the count covers open issues only. On both: a spec put whole in a code
  block, with no label and no tag, which reads as a quotation.
  The parts of a split body are matched by index and total (`sp-gh-parts-missing`).
  A tracker where no spec is found refuses (`sp-migrate-empty-source`): a person who knows it is empty
  sets `backend` to `git` by hand.
  **The key is set last.** After the proof, the remote is asked for the tip of the branch again; when
  it is not the commit that was compared, the run is exit 1, `sp-migrate-branch-moved`, and the key
  stays. Then `--write` sets `backend` to `git` in the repository file,
  when that key names the tracker just read, and changes nothing else in it. A file it cannot write
  is exit 1, `sp-migrate-config-not-set`. A key nobody declared stays undeclared.
  Once the key is set, the move is finished. Only the printing comes after it: a printout that fails (a
  full disk, a closed pipe) does not undo the move, its code is not 0, and `cq specs tracker-store`
  confirms the move with exit 0.
  **The same commit carries `.migration.json`**: the provider, the repository or project, the date and
  a hash per spec. A run that stopped is run again: before the push nothing exists on either side,
  after it the rerun only finishes the key. A rerun compares each spec by that record: the same text
  is left alone; one edited only on the branch keeps the branch's text and is listed
  (`keptOnBranch`); one edited in the tracker after it moved, or one the record does not know with
  another text, refuses `sp-git-id-taken` by name; an id the branch lacks is imported. `--from
  github|azure-boards` reads a tracker the key does not name, for a git store whose tracker still
  holds specs.
  **The move turns no card on.** A file that declares no card provider leaves the key absent, which is
  off. The card of a moved spec would be its old item, which the next transition rewrites; the report
  says so and prints what turns it on.
  **`cq specs tracker-store` says whether specs are still in a tracker**: exit 1 yes, 0 no, 2 when
  nobody can say, and `{inUse, provider, reason, count}` under `--json`. Any error nobody foresaw is
  exit 2 too (`sp-tracker-store-failed`), by a guard at the entry point that covers imports, arguments
  and printing, so exit 1 always means yes. It opens no spec store. A
  declared key answers alone (`declared`, `git`). With no key, the record on the branch answers no
  (`migrated`); else the tracker the remote implies is read whole, as the migration reads it, which counts the specs the branch lacks
  (`found`, `none`). A no that nothing proves for every clone is exit 2 (`sp-clone-unsure`:
  [upgrade-actions.md](upgrade-actions.md) §The proofs of a no). An item is a spec only when its body starts with the store marker, so a card is
  none. Azure Boards is asked only when `azureStates` and `azurePlacement.areaPath` are declared.
  **One function judges the specs for the dry run and the write**: what the write refuses, the dry
  run reports and exits 1. `problems` names every spec that cannot move, with its id: unreadable, a
  frontmatter that never closes, a leak-gate match, or an id the branch already holds. The refusal
  carries the code of the first kind and the whole list. `rewritten` names the text the destination
  converts, a local path to its short form; it stops nothing, and the equality compares the
  converted text. The repository file and the branch are what the move reads: what only the user or
  local layer declares stays there and is named by key, never by value. Discarded values are
  printed with tokens and e-mails masked.
  **There is no move from the git store onto a tracker.** `cq specs export` writes the documents to
  disk.

### Artifacts

An **artifact** is a text that belongs to a spec and is not the spec. The handoff a session writes
for the next one is the first user; the point of putting it on the branch is that the next session
reads it from the store, on any machine, instead of from a temporary file only one machine has.

**What it costs is its own bytes, and no history.** A 4,812-byte handoff took the `specs/` tree of a
fresh store from 3,054 to 7,866 bytes; the push replaces the parentless commit rather than appending
to it, so the branch keeps one commit and the superseded objects wait for `gc`. An artifact is
therefore cheap to write and never cheap to hide: it is visible in `git ls-tree` beside the spec.

- **Text only, one path segment, 1 MiB.** A name is `^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$` — no `/`,
  no `..` — and a name the pattern refuses is `sp-artifact-name` before anything is hashed. The
  owner is a spec ID, or `_handoffs` for an artifact attached to no spec: the two cannot collide,
  because an ID is digits. Writing the same name replaces it, which is how a later handoff of the
  same session supersedes the earlier one. A body over 1 MiB of UTF-8 is `sp-artifact-too-large`.
- **The body never travels in an argument.** `cq specs artifact write` reads it from stdin or
  `--from <path>`, so a handoff never lands in a shell history or a process listing. An empty stdin is a missing
  source and refuses `sp-artifact-empty` with nothing written; an empty file named by `--from` is
  stored. The MCP tool requires `from_path`, because a call has no stdin. Bytes that are
  not UTF-8 are `sp-artifact-binary`, refused by the CLI before the store is touched; a blob a human
  committed by hand that is not UTF-8 refuses on read with the same code rather than a traceback.
  The write passes the same leak guard as the document.
- **The spec owns its prefix.** `specs/artifacts/<id>/` belongs to spec `<id>` exactly as its two
  documents do, and the union of those paths is what `_replay`, `_store_local`, `_store_sync`,
  `_close` and `_late` judge: a spec changed on both sides conflicts whether the change is its
  document or an artifact under it. An artifact-only write is a pending write like any other — it
  enters the pending ref, cancels the previous sync's retirement of it, is carried onto the pushed
  commit by a late write, and `pending_state` reports it (`artifacts`, beside `specs`) so that
  `cq specs push` sends it instead of reporting nothing pending.
- **Reading never decodes artifacts in bulk.** `preload` loads the documents `_index` recognises and
  nothing else, so `list --lean`, the portal header and MCP never pay for the handoffs beside them.
- **Archive does not move them.** The ID is the identity; `specs/artifacts/<id>/` stays where it is
  when `specs/<id>.md` becomes `specs/archive/<id>.md`, or a locator already printed would stop
  resolving.
- **The verbs.** `cq specs artifact list [--spec <id>]`, `read --name <n> [--out <path>]`,
  `write --name <n> [--spec <id>] [--from <path>]` and `rm --name <n> [--spec <id>]`, all with
  `--json`. A backend without the capability refuses `sp-artifact-unsupported` (exit 2), and the
  read-only reader admits `list` and `read` while refusing `write` and `rm`.
- **The handoff closes the loop.** `/handoff` resolves the spec (an explicit ID, otherwise
  `cq specs find` over the current branch, otherwise none), writes the artifact through this door,
  pushes the store and reads the artifact back. When the store refuses or the
  push is offline, the `.quenching/handoff/` draft is the handoff and the report says it
  stayed local. Either way it prints one direction block: the locator, the command that reads it and
  the prompt that starts the next session. The `## Handoff` section of a spec is a different fact,
  the small event-bound context an executor reads, and the two never replace each other.

## What the reader of an old tracker store relies on

Up to version 12 a spec could live in an issue or a work item. Nothing writes one any more. The readers in
`specs/legacy/` have no write method and serve `cq specs migrate --to git`, `cq specs tracker-store`, the
question an undeclared key asks and `cq specs doctor`. They leave in the next major version
([ADR 0030](../../decisions/0030-one-spec-store.md)).

- **An item is a spec when its body starts with the store marker.** The whole canonical document is the
  issue body or the work item description; a discovery tag (`azurePlacement.discoveryTag`) lists it on
  Azure Boards. A card has another marker and is never taken for a spec.
- **Reassembly is byte for byte.** Structure the reader does not model (group headings, prose, blank
  lines) is structure it carries. The check is `==` on the whole document, the CRLF of a tracker included,
  never an assertion about pieces.
- **The title is native.** The stored body carries no `title:` key and no `# <TITLE>` heading; both are put
  back on read. The capture date is the document's `date:`, never the date the item was created.
- **A GitHub body over 65,536 characters continues in comments** of its own issue. A declared part the
  comments no longer hold refuses `sp-gh-parts-missing` (exit 2). Azure descriptions were never split.
- **`spec:*` labels and the discovery tag are the store's**, so a read leaves them out of `tags`.
- **Dependencies are read from the document.** The native relation only mirrored `dependsOn`.

## Granular reading is about context, not I/O

`show` returns an **index** by default — the thirteen headings with their state, and the task ids.
One task comes back on request; the whole document only under `--full`, which refuses to combine
with a selector. Section **bodies** are `section`'s, which already reads N headings in one call and
resolves a `--moment` to its declared set: two ways to ask for a heading would be two spellings of
the same measured answer, and they would drift.

The cost this addresses is the **agent's context**, not disk or network. An agent handed all thirteen
sections in order to edit one pays for the other twelve on every call. Whether the backend had to
fetch the whole document to answer is an implementation detail — a local cache inside `cq specs` is
free to exist and is **not** a store: it is not authoritative, nothing outside the CLI reads it, and
the backend remains the source of truth.

**A cache may cross processes, under one added condition: it may only ever narrow a read, never
authorise a write.** Every CLI invocation is a new process, so a cache that lives only in memory is
paid for again on every command — measured on Azure Boards, resolving the organisation, the
project name and the team's board column field cost 3,8s of an 8,5s write, all of it re-derivation
of answers the previous process already had. The three conditions above still hold when the answer
outlives the process; what changes is that a wrong entry now survives the process that wrote it.

So the reader re-validates rather than trusting the hit: a remembered provider ID is used to fetch
**one** item instead of the whole front, and the identity that comes back is
compared against what was asked for. A mismatch falls through to the full listing. Nothing is ever
written on the strength of a cached answer alone, which is what keeps the store the source of
truth rather than the cache.

Two placement rules follow. The cache lives **outside the repository**, because one in the tree is
committed, travels to another machine and to another checkout, and a stale entry there points at a
recreated work item while looking exactly like a hit. And it is **keyed by the identity it answers
for** — organisation, project, and whatever else scopes the answer — so two projects never read
each other's.

## The fake is how "identical" stays true

A memory-backed fake used only by tests — no disk, no network, no fixture — is not a convenience.
It is the other side of an equality the test suite asserts: a canonical case list runs against the
git store and the fake, and every field must match except the locator and the document text echoed
back.

Two backends sharing nothing but the interface is the only arrangement in which a command that
reaches around the interface to a repository path shows up immediately.

The check earns its place on history rather than on argument: it catches the fake or the
store deriving a spec's date differently from the canonical document. The same document must
have the same date and stage everywhere.

The fake is deliberately **not selectable from configuration**. A store that forgets on exit must
never be somewhere real work can land.

## What this standard does not yet cover

The interface and the equality are proved for the git store and the memory fake. A backend is proved by the documents it will actually be given, not by the ones written to
exercise it: run real specs through store-and-reload, including those over any ceiling. A write is
idempotent only if the value the tool produces is byte-identical to the value the store keeps;
that cannot be established offline and needs an end-to-end run. Creating an Azure Boards card is not
atomic between creating the work item and patching its board column.

A finding that an implementation cannot satisfy some rule above is a reason to revisit this
document, not to work around it quietly. Evidence and measurements: [ADR 0001](../../decisions/0001-spec-backend-measurements.md),
[ADR 0006](../../decisions/0006-specs-move-to-a-git-store-with-thin-cards.md),
[ADR 0030](../../decisions/0030-one-spec-store.md).
