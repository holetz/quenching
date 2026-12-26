---
type: standard
title: Spec backend interface
description: The spec store is a git branch holding the canonical documents, with thin tracker cards as a projection written at lifecycle transitions; five document primitives, one ID identity and one refusal boundary keep every backend identical, and the deprecated tracker backends keep their serialisation rules
resource: quenching/assets/bin/quenching/specs/backends/**, quenching/assets/bin/quenching/specs/legacy/**, quenching/assets/bin/quenching/specs/commands/**, quenching/references/specs-develop/spec-driven.md, quenching/assets/bin/quenching/common/leak.py
tags: [architecture, specs, backend, interface, serialization]
timestamp: 2026-12-26
audience: both
authority: current
source: history in ADR 0001, ADR 0006 and ADR 0016; spec 2928 — capture reserves only its number; spec 2097; spec 2123; spec 2138; spec 2586; spec 2613; spec 3135
maintainer: quenching
---


# Spec backend interface

<!-- rules -->

Specs live in a **git store**: the canonical documents on the `quenching` branch of the code
repository's remote, with a thin tracker **card** beside each as a human-facing projection. This
standard is the interface that keeps the conceptual model, the thirteen sections, the frontmatter
records and the derived stages identical across the git store, the deprecated tracker backends
(`github`, `azure-boards`) and the test fake.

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
| `move_spec(info, dest_phase)` | archive the spec and return its new locator |

The eight verbs are shared code layered on those five.

**Artifacts are a capability beside the documents, never a sixth primitive.** A spec can carry a
text that is not its document — the handoff a session writes for the next one — and the store keeps
it under `specs/artifacts/<id>/`. `list_artifacts`, `read_artifact`, `write_artifact` and
`remove_artifact` sit on the base class refusing `sp-artifact-unsupported`, and only the git store
implements them: a tracker keeps the document and grows no tree beside it. Nothing derives a stage,
a gate or an ID from an artifact, which is exactly why it does not join the five — an interface
that accepted it would make every backend pay, in every signature, for a capability three of them
cannot have.

**This is what makes "every backend behaves identically" a property of the code rather than a
promise.** One method per verb reads like the obvious design, and it is the wrong one: each backend
would re-derive stages, gates, records and task state from its own storage, three parsers would be
free to disagree, and the only thing standing between them would be a test suite exercising every
combination. With the document as the contract there is nothing to disagree about — `resolve_one`
picks the spec, `derive_info` derives everything, and both are pure and shared.

A corollary worth stating: **a backend that starts deriving anything is broken**, even if its answer
happens to be right today.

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
git store, the GitHub and Azure Boards trackers, and the memory fake — passes the document through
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
the document. A repository selects the store with `"backend": "git"`; without it, the remote URL
selects a deprecated tracker backend.

`cq specs export` dumps the canonical markdown on demand; nothing reads it back.

A backend named in the configuration but not implemented by the running copy of `cq specs`
**refuses with exit 2** and neither reads nor writes. An unknown or removed backend value never
falls back to another transport: silently writing elsewhere loses work instead of reporting it.

**Specs do not share a code branch.** The `quenching` branch carries documents only, and CI
ignores it. The task-to-commit anchor remains the sha recorded in the document.

## The git store

`"backend": "git"` in `.agents/quenching.json` selects the `git` store whatever provider the
remote URL implies. It keeps the canonical documents on a branch of the code repository's remote,
and the GitHub and Azure Boards backends keep working unchanged beside it.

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
  lease fetches and retries, five attempts at most, then refuses with `sp-git-cas-exhausted`. A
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
  note on anything else and every read mark stay. A conflict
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
- **The pending commit remembers what a push sent.** Before the network call, the push rewrites the
  pending commit with one entry per path it sends, under `specs/.sent/` (`+/<path>` with the blob,
  `-/<path>` for a removal), so a process killed during the push leaves the same note as a lost
  answer. The replay never carries that folder: it does not reach the remote. While the note is
  there, `status` counts those specs as unsent, and a sync fetches before it judges. If the push
  landed, a later write is judged from what was sent, so a text put back to the start is a change
  and is sent, or refused by name when another clone wrote the spec; if it did not land, nothing is
  owed. A push thus keeps the unsent writes in a pending commit with another sha.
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
- **Identity.** Without a tracker, the store owns identity: the counter is read and incremented
  inside the same sync as the document, so concurrent creations never share an ID.
  `create_spec(phase, text, spec_id=...)` accepts an ID that a tracker card already allocated, and
  refuses one the branch already holds.
- **A batch is one write.** `write_specs` replaces N documents in one pending write, checking every
  blob before writing.

### Cards

The card is the thin tracker item beside a git-store spec: a projection a human can read, label
and discuss under. The spec on the branch stays the source of truth.

- **Configuration.** `card: {"provider": "github" | "azure-boards" | "none", "at": "capture"}`
  on the branch or in `.agents/quenching.json`. An absent provider is `github` when the remote is
  GitHub and `none` otherwise.
- **Identity.** With a provider, the card is created first, in one request, and its native number
  is the spec ID. When the store already holds that number (a legacy archived spec), the spec
  takes the counter's next free ID instead, the `card: {number}` record keeps the card's number,
  and the card is rewritten at once to point at that spec; every later transition updates the
  number the record names. A pending spec that conflicts with the remote refuses the creation before the
  card exists; any other refusal after the card was created names it as an orphan to close by hand.
  **A capture reserves its number and sends nothing else.** An id the counter allocates is handed
  out once, so `cq specs new` on the `git` backend fetches the tip and pushes `specs/.next-id`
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
  the thin card after the spec is written. A tracker backend refuses `--card`.
- **Body.** A `<!-- quenching-card -->` marker (never the tracker backends' spec marker), the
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
- **Azure Boards.** Writes use `az boards work-item create|update`, which accept a PAT, and never
  `az rest`. `azurePlacement` (area, iteration, board column, declared state) is applied at
  create and at transitions only, so a tick never undoes a move on the board.
- **A card failure never rolls back the spec.** The spec is synced first (the card first only
  at creation, where there is no spec yet). A card write that fails after the push landed, or a
  card provider the sync cannot resolve, is reported beside the successful result, as
  `cardFailures` entries (`sp-card-failed`, naming the spec) and a warning line, and never turns
  the sync into a failure; the next transition refreshes the card. A capture reports only the
  failures of a sync it made itself: a server keeps the backend between commands, and the failure of
  an earlier push may be solved by now.
- **Migration.** `cq specs migrate --to git` is a dry run unless `--write`. It writes every spec
  under its own ID in one commit (open in `specs/`, closed in `specs/archive/`), copies the
  specs-axis keys into the branch `quenching.json`, and only reads the tracker: its readers
  (`specs/legacy/`) have no write method. A list the branch already holds gains the entries only
  the file declares; a value the branch holds differently stays, is printed, and refuses the write
  (`sp-migrate-data-loss`) without `--accept-loss`. Only the keys under `remove` may leave the
  file, and a person takes them out. It then proves that every spec that moved equals its source modulo locator and
  reports every difference; a spec only the branch holds is listed and stops nothing. The tracker
  backends stay supported, and `cq specs doctor` flags them as deprecated.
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
  no discovery tag. An item that starts with the card's marker is a card.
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
  **The move turns no card on.** A file that declares no card provider gives a branch with
  `card.provider: "none"`, because the card of a moved spec is its old item, which the next
  transition would rewrite. The report prints what turns it on.
  **`cq specs tracker-store` says whether specs are still in a tracker**: exit 1 yes, 0 no, 2 when
  nobody can say, and `{inUse, provider, reason, count}` under `--json`. Any error nobody foresaw is
  exit 2 too (`sp-tracker-store-failed`), by a guard at the entry point that covers imports, arguments
  and printing, so exit 1 always means yes. It opens no spec store. A
  declared key answers alone (`declared`, `git`). With no key, the record on the branch answers no
  (`migrated`); else the tracker the remote implies is read whole, as the migration reads it, which counts the specs the branch lacks
  (`found`, `none`). An item is a spec only when its body starts with the store marker, so a card is
  none. Azure Boards is asked only when `azureStates` and `azurePlacement.areaPath` are declared.
  **One function judges the specs for the dry run and the write, in both directions**: what the
  write refuses, the dry run reports and exits 1. `problems` names every spec that cannot move, with
  its id: unreadable, a frontmatter that never closes, a leak-gate match, an id the branch already
  holds (`--to git`), no `title:`, a reference that does not resolve, or a document or dependency
  count over the destination's limit (to a tracker). The refusal carries the code of the first kind and
  the whole list. `rewritten` names the text the destination converts, CRLF to LF and a local path to
  its short form; it stops nothing, and the equality compares the converted text. Tags compare as a
  set. A `— spec: #<id>` inside a closed code block is neither resolved nor rewritten.
  `cq specs migrate --to azure` moves a `git` store onto Azure Boards the other way. It is a dry
  run unless `--write`, and it refuses a source that is not `git`. It creates every spec through
  the destination's own `create_spec` in dependency order over numeric `dependsOn`, so each
  predecessor link is born with its item, then rewrites a composite's `— spec: #<id>` lines with a
  second write. The destination must list no spec before a write (a tracker create is not
  idempotent). Three preconditions refuse the dry run and the write alike, before anything is
  created: the printed `{"backend": ...}` would have no effect here, because the provider of
  `origin` wins over the declared backend (`sp-migrate-config-no-effect`); the remote does not
  answer the fetch every move makes before reading (`sp-git-fetch-failed`); or an unsent write
  conflicts with the branch (`sp-git-stale-write`, with its `--drop` remedy). Unsent writes with no
  conflict move and are named in `unsent`; an element value they replace on the remote is named in
  `elementConflicts`. After the creations the remote is read again: a
  document, element, artifact or configuration that changed meanwhile is named in
  `changedDuringRun`, and a read that fails in `recheck`; neither is an equal result.
  Nothing is created either when a spec is unreadable, a reference does not resolve
  (missing id, self, cycle, missing member) or a document passes `AZ_DESCRIPTION_MAX`; the
  dry run reports the same conditions. Azure assigns new ids, so the printed id map is the only
  record of the old ones, and prose or other keys naming an old id are not scanned. Each
  `old -> new` pair goes to stderr as it is created. A failure, SIGINT or SIGTERM leaves a report
  that lists every item created (`idMap`, counted in `created`), names the one that may also exist
  (`uncertain`), and prints no backend change; so does any other unproved result. A create that
  ended in a timeout, a 5xx, a broken connection or an unreadable answer may have happened:
  `uncertain` carries the source spec, its title, the command that looks for it and, as
  candidates only, the items with that exact title created since the run began. A request the
  tracker turned down is not uncertain. No delete primitive exists and a run is not resumed. Every spec
  is then read back and compared modulo the native-field keys, and the `.agents/quenching.json`
  change is printed, never applied. The git store is left untouched.
  A tracker holds less than the store. The report counts, by kind in `loss`, what would stay
  behind: spec artifacts, loose handoffs, contributions to key results, `okr` records, notes, read
  marks, activity events (expected in every migration), live claims (a ref on the old id),
  unreadable elements, listed entries an element shadows with other values (printed) and files
  nothing recognises. The elements and every key of the branch's `quenching.json` are not a loss:
  they are printed for the configuration file, the `card` keys alone named as not carried.
  Each printed key replaces the file's, so the block already holds the file's own list entries;
  a value of the file the block says otherwise is printed and counted as a loss. Both directions
  read the repository file and the store's branch only: what only the user or local layer declares
  stays there and is named by key, never by value. Discarded values are printed with tokens and
  e-mails masked. The write refuses while `loss` is not empty (`sp-migrate-data-loss`,
  nothing created) unless `--accept-loss` acknowledges it, and the final report repeats the counts.
  The `okr` record never moves, since its evidence stays in the store. A store holds activity events
  from its first write, so moving one in use takes `--accept-loss`. A store with a finding, open or
  closed, is refused before anything is counted (`sp-migrate-findings`), dry run included, and
  `--accept-loss` does not pass it ([findings.md](../workflows/findings.md)).
  `cq specs migrate --to github` is the same tracker migration onto GitHub Issues, with the same
  contract. Only the destination profile differs: no description ceiling (an oversize body
  spills into part comments), a 50-issue `dependsOn` cap checked before anything is created
  (`sp-migrate-dependency-limit`), and `{"backend": "github"}` as the printed config change. On both
  destinations the equality also compares each spec's `predecessor_links` with its remapped
  numeric `dependsOn`, and a difference fails the proof.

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
  pushes the store and reads the artifact back. When the store refuses — no git store, a tracker
  backend, an offline push — the `.quenching/handoff/` draft is the handoff and the report says it
  stayed local. Either way it prints one direction block: the locator, the command that reads it and
  the prompt that starts the next session. The `## Handoff` section of a spec is a different fact,
  the small event-bound context an executor reads, and the two never replace each other.

## Legacy tracker backends (deprecated)

`github` and `azure-boards` still read and write specs through the five primitives and
`cq specs doctor` flags them with `sp-backend-deprecated`. `cq specs migrate --to git` moves a
repository off them. The rules below hold for any backend that keeps a spec in a tracker item.

- **The whole canonical document is the issue body or work-item description**, and the item has no
  sub-issues and no child work items. A discovery marker in the body (GitHub) or a discovery tag
  (`azurePlacement.discoveryTag`, Azure Boards) makes a spec listable.
- **Reassembly is byte for byte.** A backend reassembles the whole canonical document on read:
  structure it does not model (group headings, prose, blank lines) is structure it carries. The
  check is `==` on the document after store-and-reload, including the CRLF round trip a tracker
  performs, never an assertion about pieces (`tests/test_specs_backends.py`, `HybridSerialization`).
- **A native mapping is valid only when the native value is the same fact as the canonical one, and
  only when something reads it back.** The title passes: it is stored natively, so the document
  carries no `title:` key and no `# <TITLE>` heading, both reassembled on read, and a title the
  tracker would cut is never projected. The capture date fails (`created_at` is when the item was
  made), so `date:` stays in the document on every backend.
- **Ceilings are the backend's problem.** A GitHub body over 65,536 characters spills into
  continuation comments on its own issue, cut on line boundaries and joined on read; a declared part
  the comments no longer hold refuses with `sp-gh-parts-missing` (exit 2). Azure descriptions are
  never split.
- **Rendering derived state is admitted only under four conditions:** it duplicates no canonical
  field, it is recalculated from the document on every write, it costs no request beyond the write
  already made, and deleting it loses nothing. The `spec:*` labels (`derive_labels`,
  `reconcile_label_set`) qualify; label sets are compared as sets, and the `spec:` prefix is
  reserved, so reads exclude it from `tags`.
- **Stored state keys.** `tags` and `assignee` map to labels and assignees on both trackers;
  `start`/`target` map only on Azure Boards; `workItemType` stays in the document on every backend
  and its concrete name is projected once, at creation. Each backend carries forward the prior
  value of a key an ordinary write does not declare, and `System.Tags` also carries the discovery
  tag, which reads exclude and every write re-adds.
- **An explicit empty clears, silence keeps.** A key the write sets to empty leaves the item;
  a key the write does not mention stays as it is. On Azure Boards an empty `assignee` is a `remove` of
  `System.AssignedTo`, sent only when the item has one. `System.IterationPath` follows only the
  static `azurePlacement.iterationPath`: the per-iteration mirror of a spec's `iteration:` left with
  the iterations (spec 2613), so a leftover `iteration:` moves no item.
- **A creation in more than one call never hides the item it made.** What can refuse without the
  item (board field, description ceiling) refuses before the create. A refusal after it names the
  item's id and URL, says it was ALREADY created and what to do before running `new` again, and
  never says nothing was written. On `azure-boards` that is deleting the item on the board. Only on
  `azure-boards`, a create that timed out, answered 5xx or returned no readable id may have made the
  item: the refusal says so and to look for its title first, and a 429 or a 4xx keeps its own refusal.
  `github` gives no such warning. A process killed between
  the two calls leaves the item behind: an accepted limit.
- **Azure placement is declared, never guessed, and reaffirmed on every write** in the same request
  the write already makes (`azurePlacement`: area, iteration, board column, state; `areaPath` has no
  default). Ops are diffed against the item as read, and a field whose read shape differs from its
  write shape (identity, datetime) is normalised first. A rejected op refuses naming the op. The
  organisation and project come from the CLI's own defaults, never from configuration.
- **Branch, PR and commit links.** `github` has no mapping for `branch.work`; a PR body ending in
  `Refs #<issue>` populates the issue's Development panel. `azure-boards` links a branch and a task
  commit as `ArtifactLink` relations (with `attributes.name`) only when
  `azurePlacement.repository` is declared, in a separate request that never rolls the document
  back, and never links a `github` PR.
- **`dependsOn` is the predecessor link.** `azure-boards` mirrors a spec's numeric `dependsOn` ids
  as `System.LinkTypes.Dependency-Reverse` relations on its work item (never its own id, never a
  slug). The links are diffed by id, not by position, and only when `dependsOn` changed in the
  write, then ride the document's own patch, so the revision test guards both and nothing is
  half-written. Other relations are never touched. `github` mirrors the same ids as native
  issue dependencies: one `blocked_by` relation per id, through the REST
  `issues/{number}/dependencies/blocked_by` endpoints, diffed by issue number and written only
  when `dependsOn` changed. GitHub cannot carry the relations and the body in one request, so
  they are written before the body patch, which makes a retry converge. A spec over the 50-issue
  cap refuses with `sp-gh-dependency-limit` before any request. On both backends
  `predecessor_links` reads the relations back.
- **A direct read by ID reuses the listing the process already holds.** A cold read fetches one
  item; a read after a listing in the same process takes the row from that listing, never a request
  per spec. Both paths hand the same document to the one shared derivation.
- **`list --lean` is an index, not the front.** It returns the verified set without bodies and is
  eventually consistent; the full listing is authoritative.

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
paid for again on every command — measured on `azure-boards`, resolving the organisation, the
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
GitHub and Azure transports' strict offline fixtures and the fake, and every field must match
except the provider locator and the document text echoed back.

Two backends sharing nothing but the interface is the only arrangement in which a command that
reaches around the interface to a repository path shows up immediately, with no provider fixture to stage.

The check earns its place on history rather than on argument: it catches the fake or a provider
fixture deriving a spec's date differently from the canonical document. The same document must
have the same date and stage everywhere.

The fake is deliberately **not selectable from configuration**. A store that forgets on exit must
never be somewhere real work can land.

## What this standard does not yet cover

The interface and the equality are proved for the git store, the two tracker backends and the memory
fake. A backend is proved by the documents it will actually be given, not by the ones written to
exercise it: run real specs through store-and-reload, including those over any ceiling. A write is
idempotent only if the value the tool produces is byte-identical to the value the store keeps;
that cannot be established offline and needs an end-to-end run. `azure-boards` `create_spec` is not
atomic between creating the work item and patching its board column.

A finding that an implementation cannot satisfy some rule above is a reason to revisit this
document, not to work around it quietly. Evidence and measurements: [ADR 0001](../../decisions/0001-spec-backend-measurements.md),
[ADR 0006](../../decisions/0006-specs-move-to-a-git-store-with-thin-cards.md).
