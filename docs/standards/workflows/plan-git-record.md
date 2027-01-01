---
type: standard
title: Plan git record contract
description: How a spec records the git facts that cannot be derived later — per-task commit subjects, branch, pull request and merge records, branch marks for conclude discovery, base inference, merge routes, and safe local and remote branch cleanup
resource: quenching/references/git/**, quenching/assets/bin/quenching/session/spec_sessions.py, quenching/assets/bin/quenching/session/active_time.py, quenching/references/specs-execute/execution.md, quenching/references/specs-conclude/auto-discover.md, quenching/assets/bin/quenching/specs/**, quenching/assets/bin/quenching/git/**, quenching/skills/quenching-specs/references/execute.md, quenching/skills/quenching-specs/references/conclude.md, quenching/skills/quenching-git/references/merge.md, quenching/skills/quenching-git/references/pr-create.md
tags: [workflows, specs, git, commits, records]
timestamp: 2026-12-28
audience: both
authority: background
source: abandonar-slug-por-id-nativo, vincular-spec-a-branch-commits-e-pr, spec 2022, spec 2187, spec 2209, spec 2235, spec 2242, spec 2250, spec 2519, spec 2750, spec 2799; branch stamped by adoption too, spec 458 (2026-11-25); history in ADR 0003
maintainer: quenching
---

# Plan git record contract

<!-- rules -->

What links a plan's checkboxes to the commits that implemented them, which git facts are recorded
in the spec, and whose conventions govern the commits themselves. The procedures implementing this
live in `references/git/**` and `.../specs-execute/execution.md`; this
standard is the contract they answer to.

## A record is written before the thing it describes, except the merge

This is the rule the rest of the file follows from. A record pointing at a commit names something
already decided about it, and the task tick is written once that commit exists, so it carries the
subject and sha git recorded.

Two consequences follow:

- **`/quenching-specs execute` ticks the task after its commit succeeds**, in the spec store — one
  task, one commit. A section boundary does not reset, recommit, or rewrite those task commits.
- **`/quenching-git merge` stamps `merge:` after the merge is confirmed**, in the spec store, so
  **nothing is ever committed to the base branch after the merge** and no record claims a merge that
  did not happen. One
  merge carries the code, the emergent docs (written earlier, by `/quenching-specs conclude`, which
  stops before the merge and hands off to this command) and the spec's distillation;
  reverting it reverts the spec's whole footprint.

The merge is the exception because its record is read as proof: `reconcile` archives on it. A run
that stamped first and stopped before merging left an unmerged spec archived as `done` (spec 2535).
The store is the `quenching` ref, so the later write touches neither the base nor the work branch.

## Every record is written where it needs to survive

The order rule above answers *when*; this one answers *where*, and the two are independent. A
record lands in whichever checkout will still exist to carry it forward.

**When there is a merge, that checkout is the branch** — the merge carries it, which is the whole
mechanism the order rule above depends on. **When there is no merge, that checkout is the base's
own** — `/quenching-specs conclude`'s `--outcome abandoned` path never merges, so a record written on the
branch would depend on a branch nobody adopted to still exist. It lands instead in the checkout
already holding `<base>`, located the same way the merge itself locates it below (§The merge runs in
the checkout that already holds the base) — `git worktree list --porcelain`, then `git -C <that
path>`.

This does not contradict "nothing is written after the merge" (§Three frontmatter records carry the
underivable git facts, `merge`). Under `abandoned` there is no merge: "after the merge" is
vacuously satisfied, and there is no reversion property to protect either, because none was ever
earned. A commit into the base checkout under this outcome describes only itself — never something a
merge was supposed to carry.

A spec built **in place** (`branch.work == branch.base`) needs no version of this rule: the checkout
it is already standing in is both the branch and the base, so there is nowhere else a record could
go.

## The task→commit link is the subject for new records

Each completed task line carries a fact about the commit that implements it, in the metadata
grammar `files:` and `verify:` already use:

```markdown
- [x] 3.2 Validate the token
      files: src/auth.py
      verify: pytest tests/auth
      subject: plan/session-tokens: 3.2 Validate the token
```

Written mechanically, never by string surgery, **after** the task has been verified,
self-reviewed and committed: by `cq git commit` itself (§One call commits and ticks), or by
`cq specs task --check <id> --subject <line> --commit <sha>` on a commit that already exists.

The task subject stays attached to the task's own commit throughout the run. It resolves by
substring match with `git log --grep="<the recorded subject>" --fixed-strings` and is not changed
when a section closes.

An incremental commit may omit its subject when the caller can resolve exactly one current spec
and one actionable task. The default subject is then derived from that spec id, task id and task
title under the governing convention; an explicit subject takes precedence. Missing or ambiguous
context refuses rather than guessing from the staged diff, branch recency or task order. The
existing-index, hook and no-rewrite rules remain unchanged.

### One call commits and ticks

`cq git commit --path <p> --spec <id> --task <t>` does, in this order: stage, commit, tick, and with
`--renew` (CLI only) renew the spec's reservation. `--path` stages exactly the named paths, and the
call refuses when the index already holds a staged path outside them. Whatever the tick would refuse
(a spec that does not own the branch, an unknown or already checked task, a member spec's item, a
piped `verify:`, a store that cannot be read or would refuse the write) is refused before anything
is staged.

With `--task`, a warning lists in `paths` each committed path the task's `files:` does not declare;
its `message` counts them and names at most five. It never refuses and never changes the exit code
(specs 3317 and 3323). One rule reads every entry, from the root of the target the command runs in:
it covers itself and what is under it, or only what is under it when it ends in `/`; `*` and `?` stay
in one segment, `**` crosses segments, and any other character is literal. The deploy manifest and
its keys are left out. `refused` lists the paths `task add-files` would not take, when there are any,
and the text output prints both lists, because the remedy names them.

| What failed | Exit | What is left |
| --- | --- | --- |
| a refusal before the commit | 2 | HEAD, the index and the task as they were |
| git or a hook rejects the commit | 1 | HEAD and the task as they were; the index put back byte for byte |
| HEAD moved some other way, or cannot be read (`head-unclear`) | 1 | nothing undone, nothing ticked; the payload says what HEAD was and is and how to look and tick (a rewritten subject under `--spec` carries `sha` and `retry`) |
| the tick (`tick-failed`) | 1 | the commit; the payload carries `sha`, `subject` and `retry`, which only ticks (and renews, under `--renew`) |
| the reservation is another machine's (`not-holder`) | 1 | the commit and the tick |
| anything else that raises (`after-commit-failed`) | 1 | the commit; the message says whether the task was ticked, and `retry` finishes what is missing |

A commit that exists is never made again: the way out of every row after it is in the payload. No
reservation to renew is not a failure, and a git error while renewing is reported in `claim` with
exit 0.

### Legacy commit anchors remain readable

Older documents may carry `commit: <sha>` anchors. They remain supported and are never
backfilled: the sha describes the history that existed when that record was made. A spec write
after a code commit is not a second code commit, because the document lives on the `quenching`
branch, outside the code branch.

Older subject records are supported in the same way:

```markdown
- [x] 3.2 Validate the token
      files: src/auth.py
      verify: pytest tests/auth
      subject: plan/session-tokens: 3.2 Validate the token
```

It resolves by substring match, `git log --grep="<the recorded subject>" --fixed-strings`, and is
still **not a trailer and not a machine-readable anchor bolted into the message** — the subject the
target repo's own convention produced, recorded verbatim. `--subject` and `--commit` remain
accepted together or alone by the same `task --check`; neither is a replacement for the other.

### Where each form can fail

Whether the call committed is read from HEAD before and after, not from `git commit` returning,
and git runs with no environment or configuration of the call's own. Unmoved: nothing was committed
and the index goes back. A commit on the same ref, with the old HEAD as first parent (every parent,
in a merge) and the subject asked for, amended or not, is this call's. When only the subject differs
after a `git commit` that succeeded, a hook rewrote it: a call without a task answers `ok` with
`subjectMatches: false`; with one, the task stays unticked and the message names the call that ticks
it. Anything else is `head-unclear`: another commit, a reset, a checkout, and any move of HEAD under
a `git commit` that refused, whatever its subject. An interrupt after the
commit answers as any other failure and exits 130. Known limit: a concurrent commit with the same
parent and subject cannot be told apart.

A `commit-msg` hook that **replaces** the subject outright breaks a subject-anchored link; substring
matching survives every hook that merely *adds*, which is nearly all of them. `/quenching-specs execute`
compares `git log -1 --format=%s` against what it recorded and **reports a mismatch as a finding,
writing nothing** — a tick carrying a subject no commit holds would claim proof of nothing.
A commit-anchored link has no equivalent subject mismatch, but a `--commit` write that fails (a
refusal, or a local compare-and-swap on the git store's pending ref that kept losing, mid-way through
recording it) must be **reported, never left implicit**: the commit exists either way, and a tick that
silently did not land would claim proof of nothing. On the git store the tick lands in the clone's
pending commit and reaches the specs branch at the next sync point (`cq git push`, `cq git pr create`,
`cq specs push`); until then `cq specs status` lists the spec as pending.

## Three frontmatter records carry the underivable git facts

All three belong to the record vocabulary in [plan-lifecycle.md](plan-lifecycle.md) and pass the
same admission test — a fact no derivation can reproduce:

- **`branch: {base, work}`** — stamped by the isolation that opens the build — `/quenching-specs
  execute`'s inline worktree cut, or the runner's adoption of a linked worktree the harness cut —
  write-once, **once the work ref is resolved** — as a worktree, or as the explicit branch override. `work` is
  derivable while the branch is checked out; `base` is not — **after the merge, git cannot say what the branch was cut from**,
  which is the whole reason the record exists and why it is captured while still true. A later run
  reads the record; a current branch that disagrees with `work` is a finding to report, never a
  value to correct.

  **The one exception is an authorized rebuild.** When a human, or an epic's recorded policy,
  decides to rebuild the branch, `cq specs record <id> branch --supersede "<reason>" --set
  work=<rebuilt>` moves `work` and keeps the previous head in `supersedes` and the reason in
  `reason`, so `cq git pr create --spec` owns the new head and the record says why it changed. It
  is the only way `work` changes after it was stamped: any other record, a missing record or the
  same head refuses, and `supersedes`/`reason` are never set by hand. The verifier's history check
  is unchanged — it audits the branch the worker reports.

  **Work done in place stamped `work` equal to `base`**, where it once stamped nothing; no form of
  the isolation leaves the build on the base now, so the pair survives only in records written
  before that. The pair is
  not the empty statement that silence would be: an absent record and `work == base` are different
  claims — *nobody has decided yet* versus *a human declined isolation* — and only a spec that
  records the second can be told apart from one that was never started.

  **Every branch that is not the repository's base gets this stamped**, including one the plugin
  never cut. A human may check one out by hand before running `execute`; a spec built there with
  nothing stamped leaves `conclude` unable to diff the right range and leaves `git:merge` unable to
  say what it merges into. `base` is then **inferred**
  rather than observed, stopping at the first that answers: the spec's own `branch.base` record,
  when one already exists; the declared `shared.git.integrationBranch`;
  `git symbolic-ref refs/remotes/origin/HEAD`; `git config init.defaultBranch`; then `main`.

  The key comes ahead of `origin/HEAD` so that, with the integration branch as the host's
  default, a clone whose `origin/HEAD` is stale still resolves the integration branch. The
  **primary** — where a release lands — is a separate answer: `shared.git.releaseBranch`, else the
  same chain without the key; under the trunk flow (no key) base and primary are one branch, and a
  primary equal to a declared integration branch refuses `git-flow-collision`
  ([branching.md](../git/branching.md) §The two flows).

  `resolve_flow` in `common/config.py`, proved by `tests/test_specs_parse.py`'s `InferBaseBranch`
  fixture (the trunk) and `tests/test_git_branch_flow.py` (both flows and the two refusals),
  decides only the order; `cq git base` reads the git facts and reports `flow`, `base` and
  `releaseBranch`.

  The inference is shown on the same line as the confirmation,
  before stamping, because the record is write-once and that is the only moment disagreeing with
  it is cheap. **Never `git merge-base` or `--fork-point`** — both answer a commit, not a branch
  name, and a commit ancestral to three branches identifies none of them. The mechanics live in
  `quenching/references/git/isolation.md` §Recording the
  isolation, cited rather than restated.
- **`pr: {number, url, date}`** — stamped by `/quenching-git pr-create` the moment `gh pr create`
  returns, and **write-many** where the other two are write-once: a PR may be closed and reopened,
  or force-pushed to a fresh number, and each is a new fact rather than a falsification of the old
  one — which is why it carries its own `date`. `/quenching-specs conclude` never opens a PR or
  writes this record itself; it stops before either, naming `git:pr:create` as the human's own next
  command.

  When the PR command receives a spec id, its title and description are a deterministic projection
  of the spec: title, non-empty canonical sections, task counts and available branch
  facts, followed by the spec's locator. An absent optional section is omitted, never
  fabricated. The projection is shown before the one confirmation that still gates push and PR
  creation; free-text PR creation continues to require its own title/body input.

  It is distinct from `merge.pr` below, and the distinction is the whole reason it exists. `merge`
  is stamped only once the merge happened; the PR route deliberately stops at the open PR,
  leaving the merge to human review. With only `merge.pr` to write into, that run would have had no
  honest way to record the PR it had just opened — stamping the write-once `merge` for a merge that
  had not been decided would have burned the one write it gets.

- **`merge: {strategy, subject, pr}`** — stamped by `/quenching-git merge`, write-once, **after
  the merge is confirmed**. The strategy is a human choice, offered by that command, and the
  subject names the merge it produced. Under `rebase` and `fast-forward` no merge commit
  exists, so the subject is an explicit none; `cq specs validate` reports a record that gets this
  backwards either way, as `sp-bad-merge`.

  **`pr` names the pull request, and exists only when one was opened first.** Most merges are local
  and carry no `pr:` at all — its absence is never a finding. Where it is present it records a fact
  the base branch's history cannot reproduce: which pull request the merge went through, and
  therefore where the review and the checks still live once the branch is gone.

**Where the host links the merge back to the branch, both records shed the "mandatory" half of
their name.** `cq git base --json` reports `isDefault` alongside the resolved base — whether that
base is the host's own default branch. `Closes #<n>` only populates `closingIssuesReferences` — the fact a caller can read back — when the PR's base is that default; on any other base nothing readable exists to fall back on ([ADR 0003](../../decisions/0003-plan-git-record-history.md) §closingIssuesReferences). The rule this forces:

| `cq git base`'s `isDefault` | `pr:`/`merge:` |
| --- | --- |
| `true` | **read on demand** — `gh pr view`/`git log` already answer the same question the record would, so a caller may skip stamping and read the host directly |
| `false` (a base that is not the host default — an integration branch the host does not default to, or a spec still cut from the primary after the host default moved to `develop`) | **mandatory stamp** — unchanged from above; nothing on the host names the link back |

`/quenching-git pr-create` and `/quenching-git merge` both consult this fact before deciding
whether to stamp; `/quenching-specs conclude` consults it only to decide which of the two to name
in its own handoff. The same rule is assumed, not yet measured, for `azure-boards` ([ADR 0003](../../decisions/0003-plan-git-record-history.md) §azure-boards assumption).

**The record is never the signal.** A human may cut `plan/<id>-<handle>` by hand and stamp nothing, and a
record outlives the branch it names. Anything asking whether a spec is in flight asks git for a
live ref — which is what `cq specs next --front` does, and why that ranking demotes a spec
whose branch is alive but checked out elsewhere.

**`work == base` is the one exception, and it exists because that ref cannot die.** The rule above
is safe only while a live ref means something happened; the base branch is alive in every
repository, always, so a spec built in place would answer *yes, in flight* forever. The liveness
question has to be skipped for that pair and the record read instead — the single case where the
record IS the signal.

<!-- rationale -->

The exception was found when every in-place spec ranked first in `cq specs next` ([ADR 0003](../../decisions/0003-plan-git-record-history.md) §The in-place liveness exception). An expiry condition the sentinel value can never satisfy is not a guard.

## `agentTime` is measured from sessions, and a session has one spec or none

`agentTime` is how long the agent worked building a spec: `total` (the sum of its sessions, in
minutes), `elapsed` (the minutes of the clock they cover), `sessions`, `runtime`, `scope: build` and
`date`. `cq specs agent-time` writes it, from the Claude Code and OpenCode sessions on the machine
that runs it; `conclude` measures its spec, and `--all --write` fills the archived ones in one local
write. It is not `buildCost`, which holds tokens and
whose build-only scope is still never inferred from a prompt.

**The read is scoped and has a time limit.** Of the OpenCode store, only the session trees that hold
a session of this repository are read: attribution goes up and down a tree, never across trees.
Reading the sessions of both runtimes stops after `--time-limit` seconds (300 by default, 0 for none).
Then nothing is measured or written, and `unavailable` says `time-limit`: a partial sum is never
stored as the whole.

**A measure is added to, never swapped.** `bySession` holds one entry per session,
`<key>:<seconds>:<elapsed seconds>:<runtime initial><1 when a wait was not discounted>`, separated by
spaces. The key is a digest of the harness and the session's random id: the store is public, so it
carries no host, user, path or session id. Copies of one transcript under two project folders are one
session, the union of what they hold. `total` and `sessions` sum the entries. `elapsed` sums each
entry's share of the clock: exact while the machine that measures still holds every session counted,
and otherwise it can overcount, when two machines worked at the same minutes or a deleted transcript
overlapped another session. A take-back can leave it lower, as below.

**A recorded session changes only with `--replace`, except to grow.** A plain write adds a session
or grows one, so a second machine adds its own and measuring twice counts nothing twice. It never
lowers or drops one: a session that reads shorter or empty here is kept and reported, and a session
this machine no longer holds stays as it is. The one other exception is a session taken back by
direct evidence, below.

A plain write moves a number only when a builder's time came in, a new session or a longer one.
Each `elapsed` share is then computed over every session the record keeps and this machine reads
whole, the ones no longer attributed to the spec included, so `elapsed` does not pass the clock
those sessions cover.

A record written without `bySession` does not say which sessions it counted, so it is kept.
`--replace` rewrites it only when this machine's sessions, counted as they were then, give its exact
`total`, `elapsed`, `sessions` and `runtime`. Any other is kept and listed with both sides;
`--overwrite <ids>`, on the CLI only, discards the stored numbers of the specs it names, and says for
each id what it discarded or why it was ignored. `conclude` passes neither.

**Active time** is the union of the agent's messages and tool calls. A wait for a person (a question,
a plan approval) and a wait for a subagent, which is counted in the child session, are cut out; a
test or a gate running counts. The pause between a finished answer and the next prompt is in neither,
and an OpenCode message or call that was aborted counts nothing, since its end is when somebody
interrupted it: the call is cut from the message around it too.

**Background jobs are kept apart, never added to the active time.** A shell call that returned
while its command still ran is a job, from the call to the message that delivers its result: on
OpenCode a `shell` call left `running` and the synthetic `shell` message; on Claude Code a result
with `backgroundTaskId` and the `<task-notification>` that carries a `<status>`. `background` is the
minutes of the jobs outside the active time of the spec's sessions, each instant once, so
`elapsed + background` is the clock the sessions read together cover; a job and another machine's
active time at the same minutes can count in both. `backgroundOpen` counts the jobs with no
result. `backgroundBySession` is `<key>:<seconds>:<open>` per session: a session
read no shorter than stored takes the new entry, and one read shorter keeps it unless `--replace`.
`background` is absent, never
zero, while a session of the record was not read for it or only open jobs stand behind a zero. A
record from before gains these fields only when a session read now holds a job. A
wait for a background subagent is not a job: the child session counts it. No job is split by kind.

**A wait for an approval is not discounted, and the record says so.** Neither store records when a
person answered an approval request. `permissionWait` is `not-discounted` when a session may hold
one — on Claude Code, a call a person decided or one with no recorded decision; on OpenCode, which
records no decision, any call of work — and `none` when every call was decided with no person. A
record with no `permissionWait` does not say either way: read its absence as unknown, never as exact.
`specs status` and `show` give the record as stored, without the field; `agent-time` reports
`unknown` for such a record it keeps.

**A session's spec** is what the session did before what it was told, always within one repository.
The evidence is a call that works one spec: its build claim, its worktree (`worktree_acquire` or
`worktree_add` with `spec`) or one of its tasks, by the MCP tool, a Code Mode script or `cq`. A call
that errored is none, and neither is one aimed at another repository (`root=`, `cd`, `--root`, or a
variable with no value in the command): its ids are that repository's. One spec in the evidence is
the session's; **two or more leave the session with no spec**, and its time is never split. Without
evidence, three signals are read:

1. its title, `Build spec <id>`;
2. its first request: `Spec: <id>`, else `plan/<id>`;
3. on Claude Code, the branches it ran on.

Signals that disagree leave the session with no spec, and a child session with neither takes its
parent's.

**A builder works one spec and conducts none.** A verifier and its children have no spec. Neither
has a session that merged or recorded (`specs_write` `record` or `promote`, `pr_merge`, `pr_record`)
for a spec other than its own, or launched a session, at any depth, whose evidence, title or
`Spec:` line names another. A launched session's branches and `plan/<id>` mentions do not count:
they say where it ran or what to leave alone.

A session another spec's record already counts is left there and reported under `elsewhere`, so
none is counted twice; a record written before this rule keeps the sessions it holds, until direct evidence takes one back.

**Direct evidence takes a session back.** A session may be counted by another spec before it did
anything that names its own: it planned first, on an inherited or signalled spec, and built later.
When the measure of a spec reads a session whose own calls work that spec and no other, the session
moves: it enters that record and leaves every record that held it, in one write, reported under
`moved`; a record left with no session is dropped. The order of planning and building does not
matter. It stays where it is when the evidence is inherited or only a signal, names two specs, when
this machine reads it shorter than the holder stored it, or when the record that would take it is
kept. A record that loses a session keeps every other entry as stored, `date` too, and no clock is
read for it: its numbers are the sums of what is left, so a kept session that overlapped the moved
one does not get those minutes back. A dry run and a write list every field they change, old and
new, on every record they write.

A take-back writes two records, and a push can refuse one of them. When that one is dropped
(`cq specs push --drop <id>`), measuring the taking spec again repairs it: a session it already
holds, whose own calls work it and no other, leaves every other record. Until then a dropped
holder write leaves the session counted twice, and a dropped taker write leaves it in neither; that new measure must run on a machine that still
holds the session. The move happens only when the spec that owns the evidence is measured (or `--all`). A removed
OpenCode worktree is recognised by its project id; a removed Claude Code worktree only inside a
checkout still on disk. A store row that is not JSON is passed over and counted under `skipped`.
Only ids and instants leave a session store.

**No session, no measure.** A spec with no session here, or whose store cannot be read, gets no
number and the reason, never a zero. A run of that one spec, the conclude's included, stores the
reason as `agentTime: {reason, date}`: `no-session`, `no-time`, `held-elsewhere`, `time-limit` or
`unreadable-source`. A later measure replaces it. A run with `--all` stores none, so one machine does
not stamp its own gaps on everybody's specs, and a stored measure is never replaced by a reason.

`agent-time --coverage` writes nothing. It counts the `done` specs and the measured ones by builder
and month, with the stored reasons, and lists as `recoverable` those without a measure that this
machine's sessions can still measure, which `--all --write` stores. It reads the sessions under the
same time limit; when it cannot, `recoverable` is null and `unavailable` says why.

## The branch also carries a git-native mark, outside any frontmatter record

Beside `branch:`, `pr:` and `merge:` above, `/quenching-specs execute` writes one more signal that is
**not** a frontmatter record: a recognizable line in the branch's own description —
`quenching-specs: <id1>,<id2>` — rewritten, never duplicated, after every task's commit, and
never written on the base. The mechanism is
`quenching/references/git/isolation.md` §Marking the branch with
the specs it built, owned by `execute`.

`/quenching-specs conclude` reads it to resolve which spec(s) built the branch it is closing when
called with no `--spec`: one valid ID resolves silently, more than one asks, and an ID the marking
names that no longer resolves under `plans/` is dropped as stale rather than trusted. No
valid marking at all falls to measuring the branch's own diff and always asking whether to
materialize a minimal spec before continuing — never a size threshold. The full procedure is
`quenching/references/specs-conclude/auto-discover.md`, owned by
`conclude`.

**Why this is not a fourth frontmatter record.** The three records above answer questions only
the spec itself can honestly hold — a write-once fact this exact spec is the source of. The
branch's mark answers a different question — *which* spec(s), if any, built this ref — asked by a
command that does not yet know the ID, so the answer has to live somewhere reachable **before**
any spec is resolved. Frontmatter lives inside a spec; the spec ID is the key that opens one. The
mark lives on the ref instead, which is the one place a `conclude` without `--spec` can look first.

**Local to the `.git` that wrote it — the same limitation as any git config.** A branch pulled onto
another machine, or a fresh clone, carries no description at all, so this mark never crosses one.
`conclude`'s diff-based fallback exists to cover exactly that gap, not as a general substitute for
the mark.

## The route is a second choice, and it moves when `merge:` is stamped

The **route** — pull request, or local — is which of `/quenching-git pr-create` and
`/quenching-git merge` the human runs, and in which order; `conclude` chooses neither, it only
proves the branch ready and names both by way of §What conclude hands off, below. The route decides
how the merge reaches the base; `git:merge`'s own strategy offer decides what shape it takes once
it does. Three of the four strategies map one-to-one onto a `gh pr merge` flag (`--merge`,
`--squash`, `--rebase`), so the route borrows the strategy vocabulary rather than inventing one.
**`fast-forward` has no `gh` equivalent**, so the PR route makes no sense under it: `cq specs
record` refuses `pr:` set alongside that strategy (`sp-merge-pr-no-route`) and `validate` warns on
one already written.

The route also decides **what confirms** the merge the record is stamped after:

| Route | When `merge:` is stamped | Why not earlier |
| --- | --- | --- |
| local | after the merge command exits 0 and `git branch --merged <base> --list <work>` prints the branch (a squash has only the exit code) | a run that stops in between would record a merge that never happened, and a command can exit 0 with the base unmoved |
| pull request | after the provider reports the PR merged (`cq git pr merge` does it) | the PR can still stall or be closed, and the record is write-once — stamping early would burn the single write |

A run interrupted between the merge and the stamp leaves a merged branch with no record, which
ancestry or the PR still proves; a local squash has neither, so stamp it then. A record over an
unmerged branch is refused, below.

### What `conclude` hands off

`/quenching-specs conclude` proves the branch reviewed, distilled and gate-green, then **names**
the route rather than choosing it: `/quenching-git pr-create` where `gh` resolves the repository,
`/quenching-git merge` either way, in its own next-step block. Neither is invoked from `conclude`
itself — every run reads the named route and runs the command on its own word. The PR route and the
merge route remain separate because human review decides whether and when the branch enters the
base (`quenching/references/align/convergence.md` §The PR route).

## A `done` spec is archived after its merge, never before

`## Outcome` is written before the PR; the archive move follows the merge. The spec store is the
`quenching` ref, read by every session the moment a write is pushed, so an archive written before
the merge publishes a close over a PR that can still stall, fail its checks or be closed — three
times in two repositories (1518, 1028798, 1030888) before this rule.

`cq specs promote --to archive --outcome done` refuses (`sp-not-merged`, exit 2) while the
`branch` record names a work ref distinct from its base and none of these holds: the work tip is an
ancestor of `origin/<base>` and carries commits of its own, a `merge:` record names a strategy the
git does not contradict (below), or the `pr:` record's PR reads merged and proves the work (the squash
case, where ancestry fails; the table below). A branch just cut from
the base, or one that only fast-forwarded to it (`git merge --ff-only`, a `cq git sync` with no
work), is an ancestor of it too, so ancestry counts for a local ref only when its reflog holds an
entry that moved it by commit, cherry-pick or revert; a local ref without one, or with an empty or
expired reflog, falls through to the `pr:` record and otherwise refuses with `<work> has no commits
of its own`. A remote-only ref has no local reflog and is judged by ancestry alone. This is the
same guard the slot reclaim applies — both call `has_own_work` in `quenching/git/slots.py` (specs
2235, 2241). `--force` waives open tasks, a contradicted `merge:` record and a merged PR that does
not prove the work; with neither on record it never reaches this refusal. `--outcome abandoned` has nothing to wait for and is not checked.

**A `merge:` record proves the merge only while the git does not contradict it** (spec 2535). It
stands when any of these holds:

- the work ref or the base is not in the clone, or the git cannot answer;
- the work tip is in `<remote>/<base>` or in the local base (a local merge not pushed yet);
- every commit of the work has a patch-equivalent in the base (`git cherry`);
- a base commit outside the work carries the recorded `subject` (a provider's ` (#n)` aside), or the
  older record's `commit` is in the base. A subject recorded as `X (9)` matches `X (#9)` only when 9 is
  the recorded PR: another number is another work. The recorded PR is asked here too, and a refusal of
  its own (below), or its still being open, wins;
- the `pr:` record's PR reads merged and proves the work, or, with no number there, the one in
  `merge.pr`;
- it is a `squash` with neither `subject` nor `commit`, and no PR answers otherwise: nothing was
  recorded to look for.

Otherwise `promote` refuses and `reconcile` lists the spec as `needs-human`, both naming the ways out:
merge it; `git fetch` a stale base; or, for a merge the git cannot recognise (a squash retitled in the
provider with no `pr:` record), `cq specs promote <id> --to archive --outcome done --force` by a person who
confirmed it. That route releases no slot: free it with `cq git worktree release --path <slot>`, which refuses while a live session holds it.

**An archived spec with no `outcome` receives it from `promote` alone** (spec 2743): `cq specs
promote <id> --outcome done|abandoned` writes that field, without moving the spec or touching another
record, and never replaces one. `done` needs a proven merge: the evidence above, and a `merge:` record
where no work ref distinct from the base is on record. `--force` does not reach it.

**What a merged PR proves** (spec 2542). The PR in `pr:`, or in `merge.pr`, proves the delivery only
when the branch holds no commit of its own beyond the head that merged. A commit the base already has,
itself or a patch-equivalent, is not the branch's own.

| The PR merged, and | `pr:` | `merge.pr` |
| --- | --- | --- |
| the branch is at its head, behind it, or deleted | archives | archives |
| the branch has commits of its own after it | refuses, with the count | refuses, with the count |
| its head is not reported, or not in the clone | archives | refuses, unless the recorded `subject` is in the base |
| the provider names another source branch | refuses | refuses |

The way out of commits left behind is a new PR, whose number replaces the one in `pr:`; `--force` is for a
person who confirmed nothing is missing. A `merge:` record whose branch is gone stands without asking.

**With a task still open, the `reconcile` row never offers `--force`** (spec 2542): it says how many are
open and how each closes (`cq specs task <id> --check <task>`, or `--descope <task> --reason <why>`). An
open member of a composite is named instead, because `cq specs task` refuses it. `promote` called
directly names both what is open and what the recorded merge lacks, before it mentions `--force`.
Once none is open, the next `reconcile` archives the spec or names the ways out above.

**A record that is present and not read whole is a refusal, never an absence.** `unreadable_record` in
`specs/parse/records.py` is the one definition, and it reads the document's lines, because a filled
value may be the last of two copies. A record is unreadable when:

- the parser returned no fields for it, or the key appears twice;
- a field repeats, a map part has no key, or a line beneath it was not read;
- it is indented under a key it does not belong to, or stands outside the fence the parser reads;
- its key is quoted, capitalised or has no colon, or its fields follow it without indentation.

A blank key, `{}` and a comment alone hold nothing and read as absent; a bare date in `approved`,
`refined` or `reviewed` is the older form and stays readable. Text under `|` or `>` is prose and is
never judged.

`promote --outcome done` refuses on an unreadable `branch`, `merge`, `pr`, `approved` or `swept`, and
on a `branch` that names no `work` (`sp-record-unreadable`, exit 2, not waived by `--force`);
`promote --to plans` refuses on an unreadable `branch`, `merge` or `pr`
([plan-lifecycle.md](plan-lifecycle.md) §One active folder);
`reconcile` lists the spec as `needs-human`; `record` neither prints nor overwrites it; `cq git pr
create`, the merge stamp and `delegate` refuse; a composite's member is `unverified`; `find` names it
on a miss; `status` reports it under `promote.unreadable`; and `validate` reports an error. An
unreadable `merge` never closes a spec: the reservation stays with its holder
([spec-claims.md](spec-claims.md) §Choosers). The fix is to correct the line in the spec's document
(spec 2519).

The close is one verb, `cq specs reconcile --write`: it finds every spec of the front whose work is
merged and archives as `done` each one carrying `## Outcome`, through `promote`'s own gate; one
without `## Outcome`, or with a task still open, is reported `needs-human` and never forced. Four
callers run it, so no route to a merge leaves the spec open:

- `/quenching-specs conclude` resumed after the merge (its step 8);
- `/quenching-git merge`, right after its `merge:` stamp;
- the `spec-orchestrator`, right after `cq git pr merge`;
- the open of `/quenching-specs execute`, `orchestrate` and `conclude`, which reconcile whatever
  merged since the last run.

`cq specs next --front` lists the same specs offline as `mergedNotArchived`, so a merged spec left
open is visible before any of those runs.

## The squash caveat, and what rebase no longer costs

The four merge strategies differ in one dimension that matters here — what happens to the commits
the recorded subjects resolve against:

| Strategy | The per-task subjects |
| --- | --- |
| merge commit *(default)* | resolve from the base branch forever |
| fast-forward | unchanged — nothing rewritten, nothing added |
| squash | **resolve only from the branch** — deleting it strands every record |
| rebase | **survive**: the rewrite carries the message, so every record still resolves |

A squash is a common house style and is not argued against — but its consequence is said out loud:
when squash is chosen, `/quenching-git merge` records it in `merge:` and offers **not** to delete
the branch, the only way the archived spec's `subject:` fields stay resolvable. `## Outcome` no
longer names the strategy — it is decided after `conclude` has already written it — so
the branch's own `merge:` record and `git log` are where a later reader resolves which strategy
ran.

**Rebase is no longer the strategy that destroys the record.** Under the sha anchor it rewrote every
recorded commit and left the archived spec pointing at commits that no longer existed — the one
strategy that made the record strictly worse rather than merely narrower. A subject is carried by
the rewrite, so rebase now sits on the same footing as the others. The old warning applies only to
specs still carrying the sha form.

## The merge runs in the checkout that already holds the base — never `git checkout`

A plan's merge is performed **into** the base's checkout, from wherever the run happens to be
standing:

```bash
git worktree list --porcelain                    # which checkout holds <base>
git -C <that path> merge --no-ff plan/<id>-<handle> -m "plan/<id>-<handle>: merge (<strategy>)"
```

`git checkout <base>` is **never** how a plan comes home. From inside a worktree it does not merely
misbehave, it fails outright — `fatal: '<base>' is already used by worktree at …`, exit 128 — so
that form is broken for precisely the isolation this repo recommends. `git -C` is one path rather
than two special cases: from a worktree it names the main checkout, and from the main checkout it
names itself.

**When no checkout holds the base, the run stops without merging.** It names the base it wanted,
says nothing has it checked out, and names the fix — check the base out, or add a worktree of it.
It never manufactures a temporary checkout. This costs nothing, because `merge:` is stamped
only *after* the merge: the run resumes with no record falsified.

## A worktree is removed after a successful merge, and never forced

Isolation that is not cleaned up accumulates: directories beside the repo, each pointing at a
branch already integrated, none of them obviously safe to delete. So once the merge exits 0,
`/quenching-git merge` removes the worktree — run from the base's checkout, because nothing removes the
tree it is standing in:

```bash
git -C <the base's checkout> worktree remove <the worktree path>
```

**`--force` is never passed on this command.** `git worktree remove` refuses a tree holding
modified or untracked files by itself (`contains modified or untracked files`, exit 128), which is
exactly the irreversible case worth fearing — the safety is already git's, so no confirmation
prompt would buy anything a human would not answer "yes" to every time. A clean tree leaves the
disk silently; a refusal is reported with the path and git's own output, and the worktree stays.

Three bounds keep this from being destructive: it runs **only** after a merge verified at exit 0,
it **never** runs for an abandoned plan, and it does **not** delete the branch — that stays the
separate, offered decision it already was.

## A branch is deleted with `-d`, never `-D`

The same shape as the worktree rule above: git's own refusal is the safety, not a prompt this
contract adds on top of it. `git branch -d <ref>` refuses a branch not fully merged into the one it
is deleted from — the one case worth fearing, and git already declines it on its own. `-D` is never
passed, by any command in this front, under any outcome: on a refusal, report git's own output
verbatim and keep the branch.

This is agreed and locked as text, not proven by a run: the order of conclude's steps is pinned by
`quenching/tests/test_specs_conclude_flow_sweep.py` and `test_specs_conclude_retire_worktree.py`,
and no executable check builds an abandoned spec end to end. An executable check that did
once existed and is gone; the claim is therefore the contract's wording, not a measured fact.

## Remote branch cleanup is a reported fact, not an automatic merge record

`cq git stale` may report a fetched `origin/<branch>` whose tip is already reachable from the
resolved base. That `remoteBranches` list is a local observation, not proof that the server is
unchanged, and it is separate from `branch:`, `pr:` and `merge:` records. The default cleanup flow
uses no implicit fetch or remote-prune: a caller that needs newer facts fetches explicitly and
starts a fresh report.

Ancestry alone never makes a branch `merged` in that report: a branch just cut from the base is an
ancestor of it too. A local branch is a `merged` candidate only when it carried commits of its own —
its reflog holds a `commit`, `cherry-pick` or `revert` entry (`slots.has_own_work`, the rule the
slot reclaim and `cq specs promote` apply, so a branch only fast-forwarded to its base has none), or,
with an empty or expired reflog, its tip is off the base's first-parent chain; otherwise it stays in `keptBranches` with `no-own-commits`, and `cq git prune
--branch` refuses it (`git-prune-not-reported`). A remote branch whose tip sits on the first-parent
chain is listed only when the local branch of the same name carried commits of its own; a
remote-tracking reflog starts at a ref that already held the tip, so it proves nothing. `gone` is
only an added reason: a gone branch with commits outside the base stays in `keptBranches` with
`["gone", "unmerged-commits"]`, because `prune` deletes with `branch -d`, which refuses it (spec
2242).

"Merged" is measured against two bases, and a branch is offered only when both hold it: the local
base and the fetched `<remote>/<base>` (never fetched by the report), so nothing is deleted that is
not provably merged on the server (spec 1721). The report names the second base as `remoteBase` with
`remoteBaseState`: `ok`; `unresolved` when the remote is configured but its tracking ref is absent —
every otherwise merged branch stays in `keptBranches` with `remote-base-unresolved` and no remote
branch is listed; or `no-remote`, where the local base alone decides, as in `worktree retire`. A
branch merged only into `<remote>/<base>` — a PR merged through `gh` moves no local ref — stays in
`keptBranches` with `local-base-behind`, so the report shows it instead of hiding it; one merged only
into the local base stays with `not-in-remote-base`. A remote branch is listed only when reachable
from both bases.

`cq git stale --json` is lean by default: the result lists plus `counts` of the rest, with `full: false`. `--full` (`full=true` on the MCP tool) adds the assessed `worktrees`, `heldSlots`, `groups` and the complete `manifest`, which `cleanup` requires. Over 50 000 compact characters `--full` loses, in this order, the `preserved` branch rows of the manifest (`preservedCut` counts them by kind and by block reason), the rows of `staleBranches`, `remoteBranches` and `keptBranches` (`listsCut` counts them by list) and only then the candidate branch rows (`candidatesCut` counts them by kind); `manifestMissing` declares the manifest rows, and every count weighs on the budget. The candidate branch row with the shortest text always stays, so a repeated cleanup always advances. A worktree or slot row, `unrecognized` and `workarea` are never cut. `overBudget: true` means nothing else may fall and the payload still passes the budget, never that it is whole; the counts and the candidate rows then come first, ahead of what the MCP guard truncates at 60 000. The lean JSON carries the three lists uncut. With `--full`, `cq git stale` also assesses registered linked worktrees and prints a complete `manifest`: every
local branch, remote branch and worktree, candidate or preserved, with a stable `id` (derived from
the kind and the exact ref or canonical path), the observed `tip`, its `tipDate` (the tip's committer
date, `git show -s --format=%cI`, never creation or last use; `null` with a named source when
unknown), the reasons, the exact action and a `recommended` flag. The legacy
`staleBranches`/`keptBranches`/`remoteBranches`/`orphanWorktrees` lists keep the shape of their rows. A linked
worktree is a candidate only when inspection succeeded, its HEAD is merged into the base, it holds no
tracked or untracked content and no ignored content outside the regenerable class, is not locked by
another holder (a slot's own free lock never blocks it), is not the main or current checkout or the
base branch, and has no open PR with the PR lookup available.
The ignored content is reported per worktree as `ignored: {regenerable, unrecognized}`: a path the
built-in cache list or `shared.regenerablePaths` covers is regenerable and does not block, while any
other ignored file is unrecognized, is named by path and blocks with `ignored-content-unrecognized`.
That is eligibility, not evidence of inactivity. Homogeneous candidates are summarized in `groups` by scope, kind, reasons and date
provenance, always resolving to the displayed ids. The recommendation is the evidenced subset — for
a worktree, its eligibility — or none when the PR lookup is unavailable, and it never grants
execution.

A worktree slot held under a quenching lock is reported apart, as `kind: slot` in the `manifest`
and with its evidence in `heldSlots`, never as `kind: worktree`. It is a `candidate` with reason
`archived-holder` only with every piece of evidence in favour: the spec its lock names is in
`archive` — or is not archived but its HEAD is no commit of that spec (subject `<branch>: …`, or a semantic one with a task id, which names no spec and so counts as its own), so
a parked spec with no work of its own, whose lock is older than 60 minutes and which has no live claim (the claims are always read from `origin`, the remote `specs next` reads, whatever `--remote` the cleanup got; claims that cannot be read, or a `lease.json` that is absent, corrupt or empty, keep it `preserved`, `claims-unreadable`; a repository with no remote reads its local claims), gives the slot back, with reason `parked-holder` instead of `archived-holder` — its HEAD is contained in the already fetched `<remote>/<base>`, its porcelain is clean,
no ignored content sits outside the regenerable class (`.quenching/handoff/`
excepted, because the release carries it to the main checkout), and `/proc` shows no process with
its cwd inside it. Any missing or contrary fact keeps it `preserved` with a named blocker
(`foreign-lock`, `holder-not-a-spec`, `holder-unknown`, `holder-not-archived`, `holder-recent`, `holder-claimed`, `claims-unreadable`, `base-unresolved`,
`unmerged-head`, `inspection-failed`, `dirty`, `ignored-content-unrecognized`,
`process-lookup-unavailable`, `process-in-slot`, `holder-live`). Its action is `cq git prune --slot <path> --id
<id> --expect-tip <tip> --confirm-inactive`, which judges that slot on facts read then and gives it back
through `cq git worktree release` — detached at the base, re-locked as free under `quenching:
available`, its merged branch deleted with `-d` — and never removes the directory. A slot whose
`HEAD` no branch, remote-tracking branch or tag reaches is freed without that switch, and neither
`release` nor `acquire` moves it until a ref names the commit. A free slot keeps
that pool lock: `git worktree remove` without `-f -f` refuses a locked tree, so a client's own
cleanup never deletes the warm `.venv`. The removal `cq git prune --worktree` performs unlocks a
free slot first, on the facts read then, and puts the pool lock back if the removal fails; a free slot
that already carries no lock is removed as it stands, and a failed removal leaves it unlocked. The release moves every file under the slot's
`.quenching/handoff/` to the same place in the main checkout; a name already taken there gets a
`-<slot>-<n>` suffix, so a handoff is never overwritten and never discarded.

`/quenching-git cleanup` presents concise grouped choices over that manifest, local and remote
decisions kept separate, archived slots as their own decision, and a live worktree or slot needs
the owner's own confirmation that it is inactive.
`cq git prune` judges its own target on facts read at delete time and refuses (exit 2) when the approved `--expect-tip` or
`--id` no longer matches, when a live worktree lacks `--expect-tip` or `--confirm-inactive`, or when
the target is no longer eligible; deletes stay `-d`, no force, and the remote delete keeps its
exact-tip lease. The command presents remote branches together with local branches and orphan worktrees
in one human selection. A selected remote item is deleted only with the exact `git push origin
--delete <branch>` action shown before confirmation. `origin/HEAD`, the resolved base, the current
branch and every remote branch a report read then would not list remain protected; a refusal leaves the
server branch standing. This is a destructive cleanup action, not a consequence that any merge or
PR record derives automatically.

## The target's git conventions win — read if present, never installed

Before the first commit of a run, `/docs/standards/git/` is checked **once**. Anything found there
governs verbatim; partial coverage splits (the target's docs for what they cover, the plugin
defaults for the rest); an `authority: background` git standard still wins over the defaults. The
report states which one governed.

A declared semantic convention — branch `<type>/<id>-<handle>`, subject `<type>(<scope>): <text>` — is read
as spec work by every tool and hook that reads the default (`quenching/assets/bin/quenching/common/workref.py`).

With nothing declared, the plugin's defaults apply — branch `plan/<id>-<handle>`, one commit per task with
the subject `plan/<id>-<handle>: <task-id> <task title>` throughout execution, an optional merge-time
squash chosen by `/quenching-git merge`, `plan/<id>-<handle>: merge (<strategy>)` for a merge, and
`plan/<id>-<handle>: record …` for bookkeeping that remains. That bookkeeping is now only what a
commit genuinely cannot carry ahead of itself — `## Handoff`, which describes the tree *after* the
last commit — and no longer includes a ticked box or a stamped `merge:` record.

**Never install `/docs/standards/git/**` into a target.** A default written into the repo stops
being a default: it converts an offer into a rule the repo now declares, which then wins forever
without anyone having agreed to it. A target that wants its conventions written down routes
through `/quenching-knowledge add`, on its human's word. The same restraint bars inferring house style from
`git log` — a guess that looks deliberate is worse than the stated default.
