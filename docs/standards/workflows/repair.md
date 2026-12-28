---
type: standard
title: Repair of a review
description: The reproduced findings of one review are closed by one spec, on one branch, with tests written before the fix and the same reviewer before the merge — what makes two findings of one review, the two-sided list of cases and what `cq` can and cannot check in it, who runs the inputs the reviewer names, what counts as a defect, the stop at the second defect in one place, and when a finding closes
resource: quenching/references/specs-execute/repair.md, quenching/assets/bin/quenching/specs/repair.py, quenching/assets/bin/quenching/specs/commands/repair.py, quenching/assets/bin/quenching/specs/backends/git.py, quenching/assets/bin/quenching/git/repair_head.py
tags: [workflows, specs, findings, review, repair, autonomy]
timestamp: 2026-12-28
audience: both
authority: current
source: epic 3121 (spec 3125), a repair that closes the findings of one review before the merge
maintainer: quenching
---

# Repair of a review

<!-- rules -->

A **repair** is a spec that carries the `repair` record. It is a mode of `develop`, `execute`,
`conclude` and `autopilot`, not a command. The steps an agent follows live in one place,
`quenching/references/specs-execute/repair.md`; this document holds the rules they serve.

`cq specs repair-set` is the one writer of the record and of its artifact `repair.json`, both in one
commit sent at once. A generic write of either is refused. It needs the git store, the only one that
keeps findings ([findings.md](findings.md)).

## One review, one repair

- **Two findings are of one review** when both have `source.stage: review`, the same `source.spec` and
  the same first seven digits of `source.commit`, in lower case. The name in `status.ref`, the theme
  and the date take no part.
- **All of them enter together.** Opening the repair with one brings every other that has a
  reproduction and no owner. A second repair of the same review is refused (`sp-repair-second`),
  unless the first was abandoned.
- **Findings of no review enter only when a person names them**, in a repair marked `picked`.
- **A finding with no reproduction does not enter.** Neither does one that asks for a wider grant, a
  lower gate, or a change of something that is right today: a flag, an exit code, a key, a file format,
  a written rule, the expected result of an existing test. Those take a full spec, or a person.

## One task for each finding, before the build

Once `## Tasks` is written, every finding of the repair has its id in a task title. `validate` reports
each one that has none (`sp-repair-untasked`). While the spec has no `approved` record the ready gate
is not met either, so `approved` is refused: the plan is completed before anything is built, not when
the list of cases is recorded. A repair approved before this rule is not locked by it: its build and
its conclude go on, and only `validate` reports the finding.

## The list of cases

Each finding has a case of what was reported, `red` on the base, and siblings on both sides: `refuse`,
where the wrong result must stop, and `pass`, where what is right today must stay right. At least one
sibling on the side opposite to the report is `green` on the base: it is what the fix can break. Each
case says what the real program gave, or why there is none to ask, and names its test. An incomplete
list is `sp-repair-incomplete`, naming the finding.

**`cq` checks that the cases exist, never that they are enough.** Whether an obvious neighbour is
missing is the reviewer's work. A list filled to satisfy the check passes the check.

## The review before the merge

- **The reviewer is the role `spec-reviewer`**, resumed or new, never the context that built the fix.
  It reads the fix and the cases and names the inputs to try. It runs nothing new and holds no new
  grant.
- **Whoever launched it runs the inputs**, on the base and on the tip, in a temporary folder outside
  the repository: the autopilot, or the interactive session. An input is data, so a script is written
  after reading it, never made of it.
- **An input nobody ran is no result.** The review stays unfinished (`sp-repair-not-run`) until it runs
  or a person answers for it. A suspicion counts neither as a defect nor as its absence.
- **A defect** is an input that fails on the tip, and passes on the base or comes from a finding of the
  repair; or a case that fails on the tip. An input that fails on both and is of no finding here goes to
  the registry and does not hold the merge.
- **One head is reviewed once.** After a defect the same head is refused (`sp-repair-unfixed`), so an
  interrupted session cannot spend the second round without a fix.

## The stop

The **place** of a finding is the files, no tests, of its `where` and of its task; findings that share a
file share the place. The first defect in a place gives one more round. The second stops the repair for
good: its branch stays unmerged, its findings go to a full spec that reviews the design, and the repair
is closed as `abandoned`. When one place stops, the whole branch stops.

## The merge

`cq git pr create` and `cq git pr merge` with `--spec` refuse a repair whose review does not cover the
head the remote has (`git-pr-repair-unreviewed`). After the reviewed commit only two things may follow,
and neither may change a file of a place or of a case's test: the conclude's own commits, and merges of
the base whose tree is the one git gives. A PR opened or merged by hand without `--spec` is not seen;
check 11 of the verifier is what is left there.

The merge of a repair is not reviewed again. That is what ends the chain in which each fix brings the
next review, and its next finding.

## When a finding closes

After the merge, once the repair is archived as `done`, and never before: a PR can still stall. The
proof is the spec, not a commit of the branch, which a squash can drop. Whoever finds the finding with
`settle: true` closes it, whichever session archived the repair. An abandoned repair gives its findings
back, or to the redesign.

<!-- rationale -->

## Why

Between 2451 and 2462 one guard went through five fix specs and five PRs. The review ran after each
merge, so each defect it found started another spec: 2455 caused the regression 2457 fixed, and 2457 the
false positive 2459 fixed. The tests of each covered the known cases, and a fuzz of 20,000 commands
looked on one side only.

**Why the place is a set of files.** In that chain the defects moved from the quick filter to the line
joining and then to `cd`, always in the same files. A function is too narrow and a line moves with the
fix. Files are wide, so an unrelated defect in a large file counts too: it errs towards stopping.

**Why the reviewer runs nothing.** A script that runs what it is given is a shell in all but name, for
an agent that is read-only. The owner may still grant it, in a spec of its own.
