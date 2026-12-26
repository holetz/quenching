---
type: how-to
title: Drive a spec from idea to merge
description: Carry one unit of work through the spec lifecycle — capture, refine, build task by task, close with the merge last.
resource: quenching/README.md
tags:
  - how-to
  - specs
timestamp: 2026-08-28
audience: human
authority: current
source: quenching/README.md §The specs flow; command bodies under quenching/skills/quenching-specs/
maintainer: Israel Holetz
---

# Drive a spec from idea to merge

*Audience: implementer · Store: the `quenching` branch, with a GitHub or Azure Boards card*

One sentence of intent becomes one canonical document on the `quenching` branch, and that document
carries the work to a merged branch — every human judgment recorded in its frontmatter, every
task one verified commit. This recipe drives a single spec end to end; each stage names the
command that owns it, and what it writes.

```mermaid
flowchart LR
    A[create] -->|"summary: + sections"| B[develop]
    B -->|"approved: {date, by}"| C[execute]
    C -->|"one task = one commit"| D[conclude]
    D -->|"merge is the LAST action"| E([merged])
```

!!! note "Before you start"
    The specs live on the `quenching` branch, selected with `"backend": "git"` in
    `.agents/quenching.json` (or the legacy `.claude/quenching.json`; the project's own
    `subjects`/`tagCatalog` may live on the branch).
    A tracker card is optional (`card`). Missing remote access, or a missing `gh`/`az` binary or
    auth for the card, is a named refusal (exit 2) on the first operation, never mid-build. The
    `github` and `azure-boards` backends still work but are deprecated: `doctor` flags them and
    `cq specs migrate --to git` moves a repository off them.

## 1. Capture — `/quenching-specs create`

Give it a sentence, or a whole Claude Code plan file. Effort is proportional to input — a
sentence becomes `## Problem` and `summary:`, a plan file becomes every section it actually
supports, mapped and never invented. One closing screen shows what was resolved (subject, type,
tags, `complexity`) for you to correct or accept, then offers to hand straight into `develop`.

## 2. Refine and approve — `/quenching-specs develop`

Two operations in one pass, both derived: **compose** takes the spec to a closed ready set of
sections, and **refine** argues with it — questions grouped by dependency, each with an inline
recommendation. The pass ends at the approval close, recommending approve, refine, or refine
with the premortem, against the spec's own signals. The OK to build is a stamp you can point
to: `approved: {date, by}` in the spec's frontmatter, where `by` is `human-in-context` (your go, read from the conversation), `human` (a go the client confirmed), `session` (the simple path's own stamp) or `orchestrator-forced` (historical
`low-gear` stays readable).

??? note "Where does 'ready' live?"
    Nowhere — and that is the point. `ready` is a **derived** stage, computed from the document
    and its records; frontmatter records only human judgments (`priority`, `refined`,
    `approved`, `branch`, `reviewed`, `merge`, `outcome`). See
    [The spec lifecycle](../documentation/spec-lifecycle.md) for the full record vocabulary.

## 3. Build — `/quenching-specs execute`

Requires a clean tree; when it starts from the base branch it offers isolation inline — a real
git branch or worktree, recorded as `branch: {base, work}`. Then the loop, task by task:
write → run the task's `verify:` under the spec's declared policy → four-item diff self-review
→ tick the box **with the subject of the commit it is about to make**, so code and tick land in
ONE commit. Progress is visible from any session:

```bash
cq specs next --front --table    # the ranked front, one Summary line per spec
```

A finding that does not belong to the current task is one `cq specs finding-new` in the registry, not a
detour. The command stops at the last commit — closing is a different decision.

## 4. Close — `/quenching-specs conclude`

Closing is where the plugin is most opinionated: **nothing is committed to the
base after the merge.** On the work branch, in order: the whole-branch review
(`reviewed:`), the durable knowledge the work earned — written into `/docs/standards/`,
honestly authority-graded — the archive with `outcome: done` (open boxes refuse unless forced)
or `abandoned` (always allowed), one distillation pass, and any release obligations your standards
attach to the merge. Only then the merge itself, by the route you chose: local, or a pull
request. The `merge: {strategy, subject, pr}` stamp follows it, in the spec store: nothing lands on
the base after the merge.

!!! success "You should end with"
    - the spec archived on the `quenching` branch with `outcome: done`, its card closed;
    - one merged branch whose per-task subjects resolve on the base;
    - any durable rule the work proved, sitting in `/docs/standards/` — not in a wiki.

## Working with more than one spec

There is no batch or queue conductor. Each spec remains its own unit of work: capture or refine it
with the command that owns that stage, then execute and conclude it independently. Keep the
spec document, branch and per-task commits for each spec separate so their decisions remain
traceable.

**Next:** the reasoning behind records-versus-derived-state is in
[The spec lifecycle](../documentation/spec-lifecycle.md); every command's one-line contract is in
the [command catalog](../project/commands.md).
