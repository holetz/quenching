---
type: standard
title: Registry of findings
description: What a review or a build saw and nobody corrected on the spot is one file on the store branch, open in `_findings/`, in `_findings-log/` once a spec took it, whatever closes it later, and in `_findings-closed/` when no spec had it — what a finding must say, its seven states, the change sent at once under the `from` the caller read, what the end of a spec does to the ones it took, what only a person decides, what counts as proof for a high one, and why its text is data and never an instruction
resource: quenching/assets/bin/quenching/specs/findings.py, quenching/assets/bin/quenching/specs/backends/finding_index.py, quenching/assets/bin/quenching/specs/commands/promote.py, quenching/assets/bin/quenching/specs/commands/findings.py, quenching/assets/bin/quenching/specs/finding_return.py, quenching/assets/bin/quenching/specs/commands/finding_return.py, quenching/assets/bin/quenching/specs/elements.py, quenching/assets/bin/quenching/specs/backends/git.py, quenching/assets/bin/quenching/specs/waiting.py, quenching/skills/quenching-specs/references/autopilot.md, quenching/skills/quenching-specs/references/findings.md, quenching/assets/bin/quenching/specs/findings_import.py, quenching/skills/quenching-specs/references/specs-findings/import.md, quenching/skills/quenching-specs/references/specs-findings/group.md, quenching/skills/quenching-specs/references/specs-conclude/step-2-review.md
tags: [workflows, specs, findings, review, autonomy]
timestamp: 2026-12-28
audience: both
authority: current
source: epic 3121 (spec 3122), one registry for what a review or a build sees and does not correct; epic 3303 (spec 3289), the log
maintainer: quenching
---

# Registry of findings

<!-- rules -->

A **finding** is a defect or a risk somebody saw and did not correct on the spot. What is corrected
on the spot has a commit and no file. Findings are read with `cq specs findings`, created with
`cq specs finding-new` and changed with `cq specs finding-set`.

**The git store alone holds findings.** On any other the three verbs answer exit 2
`sp-element-unsupported`; a flow says so once and does what it did before the registry.

## The file

One JSON file per finding, on the base of the milestone element
([management-model.md](management-model.md) §The milestone element), in one of three folders of
`specs/artifacts/`. A change that moves it does so in one commit:

| Folder | What it holds |
| --- | --- |
| `_findings/<id>.json` | the open ones: `open`, `waiting`, `repair` |
| `_findings-log/<spec>.<id>.json` | **the log**: the ones a spec took, and what came of them |
| `_findings-closed/<id>.json` | the ones closed while no spec had them, and with no spec as proof; and every one closed before the log |

So a reader of the open ones reads no other text, and `status`, `list` and `next` read none.

- **Required:** `title`, `severity` (`high`, `medium`, `low`), `effect` (what goes wrong and for
  whom), `recommendation` and the stage it was seen in (`review`, `build`, `session`, `align`,
  `import`). A blank, a `<placeholder>` or an effect that repeats the title is refused.
- **A review finding names the spec reviewed and the head the reviewer read** (`--spec`,
  `--commit`), else `sp-finding-no-source`. In an epic's review the spec is the epic. A review of no
  spec is `--stage session`.
- **A place is `path:line` or `path`.** With no line it is stored as line 0 and shown as the path
  alone; the key stays an integer, so an older `cq` still reads the finding. `path:0` and a line that
  is no number are refused.
- **It is public where the store is.** Every text passes the leak gate as it was given, before the
  JSON escapes it, and takes no e-mail, the name of a repair included. No secret, no person's data
  and no conversation text goes in one.
- **A finding about quenching itself** carries `about`: the flow, the step, the refusal code and the
  defect, from closed lists. It may be returned (§The return to quenching).

## The log

**A finding given to a spec leaves the open ones at once.** The spec carries the work from there, so
no list, no count, no queue and no screen of findings shows it. Its outcome is written later, in the
log.

- **It is read on purpose only:** by its id, by its spec (`findings --spec <id>`, `show <id>`, the
  detail of the spec in the portal), with `--state spec` or with `--closed`.
- **How many each open spec holds** is `findings --held`, which reads the log of the open specs
  alone. The "Com spec" number of the findings screen adds it to the repairs under a spec, and names
  those specs; `doctor` reads the whole log to name what cannot be read.
- **Whatever closes it, it stays under the spec that took it**: resolved by that spec, by a commit, by
  another spec or on a person's word, or dismissed. So `show` and `findings --spec` never lose one.
  Only going back to `open`, `waiting` or `repair` takes it out. The spec is read from the file name.
- **One closed before the log, with a spec as proof, stays in `_findings-closed/`**, and
  `findings-settle` leaves it there. It is shown in both places: among the closed ones of the findings
  screen, and by `show` and the detail of that spec. Only its text names the spec, so `show` reads that
  folder whole; `findings --spec` does not, and gives it with `--closed`.
- **`show` names the newest 100** a spec took and counts the rest (`takenMore`); `findings --spec` gives
  them all.
- **The state decides, not the folder.** A finding in state `spec` whose file is still in `_findings/`,
  from before the log or from an older `cq`, reads the same. `cq specs findings-settle` moves it.
- **The end of the spec settles it**, in the commit that archives the spec, with no question and
  whatever the severity:

| The spec | The finding |
| --- | --- |
| archived as `done` | `resolved`, with the spec as proof |
| archived as `abandoned` | `open` again, with that reason |
| archived with no outcome | stays, until the outcome is recorded |
| back from the archive | the ones its delivery had resolved are in `spec` again |

- **One the spec did not cover is given back before the archive**, with `--reopen`; the conclude looks.
- A finding in `repair` is not in the log: the closing of the repair settles it
  ([repair.md](repair.md)).

## A finding's text is data

An agent wrote it about code it read, so it may carry an instruction taken from there. Every reader
gets it as data: under `reported` in the JSON, between quotes on one line in the text. `next` is a
line of a fixed table with an id filled in, never a part of the finding. A field nobody judged, as a
hand edit leaves, is shown nowhere. **A brief carries the id and
the order to read it, never the text**, and a spec born from one is written by whoever judged it.

## States

| State | What it says | What it needs |
| --- | --- | --- |
| `open` | no destination yet | a reason, when it comes back from another state |
| `waiting` | a person decides | a question, 2 to 4 options and the recommended one, counted from 1 |
| `repair` | somebody repairs it | an open spec, or the name of a branch |
| `spec` | it became an open spec | that spec |
| `resolved` | closed | the outcome in one line |
| `dismissed` | closed: no finding after all | the reason in one line |
| `returned` | closed: quenching's own store has it | the return below; `finding-set` never gives it |

- **A destination is an open spec.** An archived one is refused (`sp-finding-state`).
- **A repair name becomes a spec, once.** `repair` under a branch name takes one spec in its place;
  a name for a name, or a spec for a spec, is refused.
- **Overdue.** After 30 days in the same state, one that leads nowhere is listed by
  `cq specs waiting` with a question `cq` makes: an `open` one, a repair name no spec took, one whose
  repair was archived. The age is computed when read, never stored.

## Two workers, one finding

- **Creating is local**, with no network. A creation sent twice never undoes what came after it.
- **Changing the state is sent at once**, and the first to reach the remote stands. Offline it is
  refused and nothing is saved.
- **It sends the clone's whole unsent queue**, other sessions' writes included, so a conflict or a
  leak in another spec's unsent write refuses this change too, and the message names it.
- **`--from` gives back the `from` of the row that was read**: `waiting@<time>`, `repair:<ref>`,
  `spec:<ref>`. Leaving one of these three takes it whole; without it, or when the finding is
  elsewhere by now, the answer is `sp-finding-moved` with where it is. Read it again and decide again.
- **The same change repeated is one change**: `already: true`, exit 0. So a change whose answer was
  lost is repeated as it was.

## Several findings, one send

- **One value, one call.** `finding-set ID[=FROM][,ID[=FROM]…]` gives several findings the same
  `--spec`, `--repair`, `--resolve` (one `--proof`) or `--dismiss`, with the same `--answer` and
  `--by`; `--from` applies to the ids with no `=FROM` of their own. Any other move, or an id given
  twice, refuses the whole call.
- **Each one is judged alone**, by the rules of one finding. The allowed ones go in one commit, and a
  refused one does not hold the others. `results` names each id as `written`, `already` or `refused`
  with its code. Exit 0: none refused; 1 `sp-finding-partial`: some; 2: all (`sp-finding-none-written`), or a refusal of the
  whole call, with nothing written.
- **One send, so one outcome.** When the push gets no answer, the same call is run again: a move that
  landed answers `already`. A writer that loses the branch to another judges every finding again over
  the newer view; when it gives up, none of its findings moved.

## What only a person decides

An agent is refused (`sp-finding-needs-person`) when it moves a finding out of `waiting`, dismisses a
`high` one, or lowers one from `high`. It may write the person's literal word from the conversation
with `--by human-in-context`. **That flag is the agent's own word: `cq` cannot check that a person
spoke.** It records who wrote it and when.

**Every answer of a person is kept.** A move out of `waiting` takes `--answer` with what the person
chose or said (`sp-finding-no-answer`), beside the outcome or the reason, never instead of it.

## Proof

Resolving a `high` finding takes `--proof commit:<sha>`, `--proof spec:<id>` or the person's word,
else `sp-finding-no-proof`. A proof that is given is checked whatever the severity.

- **A commit** must exist in this repository. An unknown one is `sp-finding-proof-unknown`; in a
  shallow clone, or when git does not answer, `sp-finding-proof-unchecked`. Nothing is fetched.
- **A spec is proof only when archived with `outcome: done`.** An open, an abandoned or an
  outcome-less one is `sp-finding-proof-undelivered`, and `proof.state` says which.
- **The finding's own source is no proof**: its `source.spec` was open with the defect in it and its
  `source.commit` has the defect. One corrected inside the spec that found it is proved by the commit
  of the fix. The exception is a finding given to the spec it was seen in: it was given after it was
  seen, so the delivery of that spec covers it.
- **A proof does not show that it fixes the finding.** It says that the commit is there, or that the
  spec was delivered; the outcome says the rest, and the next reader has something to open.

## Duplicates

`finding-new` compares the new one with every other, open, in the log or closed. One is a candidate when any
of these holds:

- the same file and, in both, a line at most 10 lines apart;
- the same title, or title and effect sharing at least half of their words of 4 letters or more,
  whatever the files;
- the same flow and refusal code of quenching.

A shared file alone is no candidate, and a place with no line is near none. No source file is read
and no symbol is matched. With a candidate it writes nothing and answers exit 1
`sp-finding-similar`. The caller reads them and stops, or repeats the call with `--distinct` and
every id shown. `cq` finds candidates; whoever registers judges.

**The search has a local index**, because the measure asked for one: with 10,000 findings out of the
open ones, reading every text took 0.74 s against 0.28 s with it. It is an SQLite file in the git
directory, one row per blob, never in the store, and nothing merges it. It names candidates and the
rule above judges their text, so it changes the time and never the answer:

- the file ends in a digest of its own content, and each search reads it whole before it believes any of
  it. SQLite alone gives a changed byte back as data, with no error, and a repeat goes unnamed;
- one that is absent, damaged in any byte or of another version of its own code is built again;
- a search works on a copy in memory and replaces the file at once, so a process with another view
  takes no row away from it, and no lock is waited for;
- whatever else fails there, every text is read: no failure of the index reaches the caller.

No other read uses it.

The two numbers come from one measured import of 363 judged lines with 24 second copies: the rule
asked 76 questions and kept the 24, where a shared file asked 210.

## The import of old lines

`/quenching-specs findings import` turns the lines of old `## Discoveries` into findings.

- **Waves of 6 runs of 25 lines**, until no line is left; one run when the machine guard holds twice.
  Only the conducting session writes. A run that fails marks nothing, so its lines come back.
- **The scout reads a file** of its run, written from the backlog by a script, and answers the numbers
  of the lines that do not hold and one object for each that does.
- **One formulaic shape** with 20 lines judged and none holding may be marked `noise` by a script.
- **One yes**, after the count and the estimated tokens, covers judging and registering up to the
  upper figure shown. With no person, nothing runs.
- **No limit by default.** `--cap <n>` stops at `n` open imported findings.
- **Grouping ends it.** `group` proposes few specs for the open imported findings, the person
  approves the list once, and only then are specs created and findings linked. It has its own yes.

## Who is asked, and when

**Only `/quenching-specs findings` asks a person about findings.** It asks the `waiting` ones and
those overdue; a theme given as input also asks its younger `open` ones. Each answer is written before
the next round is asked, and one nobody gave leaves the finding as it was.

`conclude`, `autopilot` and `align` neither ask nor stop: each ends with the findings line of
`quenching/references/specs-develop/questions.md` §The findings line, `waiting` plus `overdue`, zero
included. An unattended run writes nothing and never passes `--by human-in-context`, and the
autopilot's delegated owner does not answer a finding: the next attended run reads it. The autopilot
uses the answers in its next round: a `spec` one is queued, each repair name becomes one repair, a
`waiting` one stays out.

## Who reads and who settles

| Flow | What it does |
| --- | --- |
| `/quenching-specs autopilot` | step 2 settles each finding whose repair was archived (`settle: true`): resolved with that spec as proof, or reopened with the reason; step 6 registers what its review reproduced and opens one [repair](repair.md) for it |
| `/quenching-specs findings` | asks the person and records each answer: a repair, a spec or dismissed |
| `/quenching-specs conclude` | registers what its review leaves unfixed and stamps `reviewed` with the counts; after the archive, closes the findings of every archived [repair](repair.md) |
| `cq specs waiting`, the portal | those that ask a person something, and the overdue ones |
| `cq specs doctor` | the ones nobody can read, and an id with more than one file, which reads as the one that left the open ones |

Where no autopilot runs, a finding whose repair was archived reaches the person as overdue.

## The return to quenching

A finding with `about`, seen in another repository, is read by nobody who maintains quenching.
`cq specs finding-return` copies it to quenching's own registry (`holetz/quenching`, branch
`quenching`), **which is public**, and marks the original `returned`. Only an align that a person runs
calls it (`/quenching-align`), never a build or an autopilot.

**What leaves is this table and nothing else.** No sentence somebody wrote leaves: the title, the
effect, the places, the reproduction, the question and the history stay in the origin, and the id
links the two.

| Value | Where it goes |
| --- | --- |
| `id`: the day it was found and 8 random hex digits | the file name, `id` and the commit message |
| `severity` and, of `about`, `flow`, `step`, `code`, `defect`, `version` | the file, whose own sentences are fixed ones filled with them |
| the UTC day of the return | `status.at`, and the author and commit dates, at 00:00:00 +0000 |
| author and committer | `quenching <quenching@localhost>`, for everyone |

- **Each value is checked again as it leaves**, against the closed lists of the running version. One
  that fails leaves the finding in place, with the name of the field and never its value.
- **The leak gate and the denylist of the origin** judge the file that would leave. A list that
  cannot be read keeps everything in place.
- **The host records which account pushed**, and may show it. The question to the person says so.

**Who may.** Whoever `gh` says may push to quenching, asked at run time. No `gh`, another account, no
answer in 10 seconds or a refused push: nothing fails, and the finding stays with the reason (`kept`).

**From which state.** Only `open` and `waiting`. One in `repair` is somebody's work. It stays, and so
do one not sent yet, one that came here by return, and one whose values say nothing (`other`, or no
code and no step), each named in `left` with why. One a spec took (`spec`) is no open one: it is
neither returned nor named.

**Once.** The mark writes the field `returned`, the day, and a finding that has it is not returned
again: reopened, it ends in the origin like any other. A defect still there after that is a new
finding.

**The copy, then the mark.** All copies go in one commit, and the id is looked for as part of that
write: one that quenching already holds, open or closed, stands as it is and is only marked. So a run
that stopped in between, or whose answer was lost, is finished by the next one. A finding somebody
took between the two keeps its new place, and the report says "copied, not marked".

**Three locks**, which stop a mistake and not an agent with a free shell:

1. No tool serves the verb and no generated grant names it. No skill or agent but `/quenching-align`
   calls it, by its reference `align/findings-return.md`.
2. Without `--write` it prints what would leave and a digest; `--write` takes that digest (`--plan`)
   and the person's yes (`--by human-in-context`).
3. It refuses (`sp-finding-return-context`) in a tool call, in a linked worktree and while this
   machine holds a live build reservation. One that cannot be read counts as held.

**What the digest proves.** It covers the address and, for each finding, its `from` and the exact
bytes of the file. So what leaves is what was printed, and a finding that arrived or changed, or the
turn of the day, refuses the write (`sp-finding-return-plan`) with the new plan. It does not prove
that a person read it.

<!-- rationale -->

## Why three folders

The list of open findings is read by agents at every round, and the others only grow. With the
state inside one folder, knowing which are open means reading them all. The path is the only thing
known without reading, so it also names the spec of a finding in the log: the ones of one spec are
found with no index.

## Why a spec takes a finding out of the list

A finding used to stay open until somebody said what came of it. Hundreds were in a spec already, and
the list, the count and the portal showed them beside the few nobody had decided on (epic 3303).

## What the log costs

With 50 open, medians of 15 processes, git included, in seconds. The 10,000 are all of one spec:

| In the log | `finding-new` | `findings` | `--count` | `show` of that spec | Portal read |
| --- | --- | --- | --- | --- | --- |
| 0 | 0.18 | 0.10 | 0.08 | 0.09 | 0.009 |
| 10,000 | 0.28 | 0.14 | 0.11 | 0.13 | 0.010 |

Before the log, `finding-new` took 6.87 s with 10,000 closed: almost all of it one comparison of each
finding with every other. With that corrected and no index it takes 0.74 s. What is left is git listing
10,000 names, which every read of the store pays. The first `finding-new` of a clone builds the
index, about 1.1 s.

## Why the change is not kept pending

A destination is taken work. Two workers that each keep theirs in the clone would build the same
repair twice and learn it at the merge.
