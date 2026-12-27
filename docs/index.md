---
okf_version: "0.2"
---

# Every repository, the same shape

**quenching** is a command surface for teams that build with AI agents, deployed into a repository for Claude Code and OpenCode. Point it at a repository and its knowledge, its plans, its
design source, automation, operations and verification each converge onto one canonical, verifiable structure — probed first, planned
once, changed only on your OK.

In metallurgy, *quenching* is the rapid cooling that fixes a metal's structure and makes it hard.
quenching does that to a repository: whatever loose shape your knowledge base, your plans and
your `.claude/` automation have today, one pass fixes each of them into a canonical structure —
and keeps it hard against drift, because every front ships a verifier that can prove the shape
before anyone touches a file.

## Choose your path

- **Get it running** — from install to your first verified alignment, in a handful of commands:
  [the getting-started tutorial](tutorials/getting-started.md).
- **Do a task** — adopt quenching in a repo, drive one spec to merge, publish a docs site:
  [the how-to guides](how-to/index.md).
- **Understand why** — the eight local fronts, the OKF bundle, the DTCG design source, and the provider-owned spec lifecycle:
  [the explanations](documentation/index.md).
- **Look it up** — the complete command catalog, release history and local automation registry:
  [this project's reference](project/index.md), the [changelog](project/changelog.md), and the
  [glossary](glossary.md).

## Core and non-core fronts

The **core** is `knowledge`, `specs`, `git` and `components`: these are maintained actively. The
`design`, `ops`, `proof`, `toolchain`, `delivery` and `security` fronts are **non-core** — arguments of
`/quenching-align`, not skills of their own (`security` through `status` only), with reduced
maintenance (defect fixes, no new features).
One recorded exception (spec 1638, 2026-10-14): `security`, `delivery`, `toolchain` and `proof`
answer, read-only in their `status`, the open source catalog controls routed to them.

## The problem

A repository that grows with AI agents accumulates drift across its knowledge, spec plans,
design, automation, operations and verification surfaces. Knowledge
scatters across READMEs, wikis and chat threads, so every session re-derives what the last one
already learned. Plans live in prose nobody can verify, so "done" is an opinion. And the
`/.design/` accumulates duplicated or stale visual values, while the `.claude/` automation surface grows one ad-hoc command at a time, until no two repositories —
and no two commands — look alike.

Each kind of drift makes the next one worse: an agent without durable knowledge writes vaguer
plans, and vaguer plans produce automation nobody dares to reorganize.

## The solution

quenching acts on seven local surfaces where that drift lives, with **the same interface on each**:
each local front has exactly ONE `align` command that probes first — a clean front costs a couple of
tool calls and stops there — then presents one consolidated plan and waits for one OK before
writing anything.

| Surface | What converges | The one align |
| --- | --- | --- |
| `/docs/` | a canonical **OKF bundle** — standards, concepts, glossary, and this site | `/quenching-align knowledge` |
| Specs | a plan cycle stored on the **`quenching` branch**, with GitHub or Azure Boards cards | cycle and status commands |
| `/.design/` | one DTCG source projected to portable Impeccable and editorial media artifacts | `/quenching-align design` |
| `.claude/` | one file per entry point, every description audited | `/quenching-align components` |
| `ops` | a declared operations root, its entry-point inventory, registry and lifecycle/write policy | `/quenching-align ops` |
| `proof` | test layers, fixture ownership, gate evidence, measured surfaces and the coverage floor | `/quenching-align proof` |
| `toolchain` | manifests, locks, language pins and tool configuration | `/quenching-align toolchain` |
| `delivery` | provider-equivalent workflows, reachability, provenance and release shape | `/quenching-align delivery` |
| `security` | read-only workflow, secret, dependency and access questions | *(none, by design)* |
| *(git)* | nothing — a pillar that answers questions, converges no tree | *(none, by design)* |

One more command, `/quenching-align`, conducts the seven local aligned fronts in dependency order on a single
OK. Read [the operating model](documentation/operating-model.md) and you know the whole surface.

## Quick start

```bash
python3 quenching/assets/bin/cq deploy --target <repo> --write   # from a clone: install into <repo>
python3 <repo>/.agents/quenching/bin/cq --version                        # the deployed CLI answers
```

Then, inside the session, ask for a read-only status before you change anything:

```text
/quenching-knowledge status
```

The full path — install, probe, first alignment — is the
[getting-started tutorial](tutorials/getting-started.md).

## This page is also the bundle's front door

Everything above and below it lives in one **Open Knowledge Format (OKF v0.2)** bundle rooted at
`/docs/`. Each **home** has a fixed name and a single purpose, so anyone moving between
repositories that adopt this method finds the **same tree in the same place**. This `index.md` is
that bundle's reserved listing — the only one carrying frontmatter, and only `okf_version`. Folder
names and frontmatter keys are canonical English kebab-case; the language of authored prose is
owned by [standards/agents/communication.md](standards/agents/communication.md), and ephemeral file
destinations by [standards/agents/ephemeral-writes.md](standards/agents/ephemeral-writes.md).

### Homes

* [standards/](standards/index.md) — how **WE** do it (current contracts/conventions), by subject; agreed-but-unproven rules sit here as `authority: background`
* [vision/](vision/index.md) — direction segmented by area, no deadline
* [tutorials/](tutorials/index.md) — learning-oriented pages, the Diátaxis tutorial quadrant
* [how-to/](how-to/index.md) — task recipes for a reader with a goal
* [documentation/](documentation/index.md) — why the product works the way it does (the Diátaxis explanation quadrant)
* [project/](project/index.md) — the manual for *this* repository: its commands, its automation, its layout
* [concepts/](concepts/index.md) — generic knowledge we hold (domain concepts, explanations, learnings); ships the fixed [glossary.md](glossary.md) term lookup
* [external/](external/index.md) — facts about what **WE CONSUME** (external, background)
* [catalog/](catalog/index.md) — our **data** / domain (`system/catalog/schema/table`)

### Boundaries (memorable summary)

- `standards/` = "how **WE** do it (current/active)"; an agreed-but-unproven rule sits here as `authority: background` (its history lives in `decisions/`).
- `concepts/` = "generic **understanding** we hold" (concepts/explanations; non-binding).
- `external/` = "facts about what **WE CONSUME** (external, background)".
- `catalog/` = "our **data** / domain".
- `tutorials/` `how-to/` `documentation/` `project/` = the **reader-facing** quadrants; a published page belongs here, internal team understanding in `concepts/`, a current contract in `standards/`.
- The **task inbox** lives in the spec store (the `quenching` branch, `cq specs list`), **outside** this bundle (quenching-managed).
- `patterns` **is not a silo** — it dissolves into `standards/architecture/`.

**Resolving a term.** Unfamiliar repo word, acronym, or codename? Look it up in the glossary
first — [glossary.md](glossary.md), the A–Z lookup (one entry per term, linked to its full doc
when one exists): `grep -i '<term>' docs/glossary.md`.

The full contract (homes, types, migration doctrine, conformance) lives in the `quenching`
skills' `references/`.

## TL;DR for agents

- Contract: eight local fronts (`knowledge`, `design`, `components`, `ops`, `proof`, `toolchain`,
  `delivery`, `opensource`) plus the `specs` flow, a `git` pillar and `flows`, the check over both; ONE align per local front, probe-first;
  `/quenching-align` conducts the eight aligned fronts and `flows` on one OK.
- Rails: `cq` CLI — `cq knowledge`, `cq specs`, `cq design`, `cq components`, `cq ops`, `cq proof`, `cq toolchain`, `cq delivery`, `cq git`; uniform `--json`;
  exit codes `0` ok · `1` findings · `2` refusal.
- Invariants: nothing is written before a human OK; blast radius reaching product code
  confirms on its own; a probe that finds nothing ends the run.
- Canonical anchors: [#the-problem](#the-problem), [#the-solution](#the-solution),
  [#quick-start](#quick-start); command catalog at [project/commands.md](project/commands.md).
