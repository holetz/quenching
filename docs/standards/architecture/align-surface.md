---
type: standard
title: Align surface — one align per front, probe first
description: The aligned-front column — one align per local front carrying its content stages, the `security` and `git` pillars declared outside the conductor, the probe-before-inventory rule that makes a no-op align cost a couple of tool calls, the rule that no sweep records itself, and the conductor categories sharing the cycle-authorization contract — `/align` conducts the eight local fronts (`knowledge`, `design`, `components`, `ops`, `proof`, `toolchain`, `delivery`, `opensource`) and the `flows` check over the pillars; none reimplements what it conducts
resource: quenching/skills/quenching-align/SKILL.md, quenching/references/knowledge-align/align.md, quenching/references/design-align/align.md, quenching/references/components-align/align.md, quenching/references/ops-align/align.md, quenching/references/proof-align/align.md, quenching/references/toolchain-align/align.md, quenching/references/delivery-align/align.md, quenching/references/opensource-align/align.md, quenching/references/flows-align/align.md, quenching/references/security-align/status.md, quenching/assets/bin/quenching/design/**, quenching/assets/bin/quenching/git/**, quenching/assets/bin/quenching/toolchain/**, quenching/assets/bin/quenching/delivery/**, quenching/assets/bin/quenching/security/**, quenching/references/align/**, quenching/references/proof-align/**
tags: [architecture, aligns, commands, probe, convergence]
timestamp: 2026-12-27
audience: both
authority: current
source: specs-flow-consolidation, notice-installed-tool-version-drift, 2026-07-28, modularizar-specs-knowledge-components, no-sweep-records-itself, retire-docs-log, spec 3149, spec 3165; lineage in ADR 0004; spec 3219, spec 3216
maintainer: quenching
---

# Align surface — one align per local front, probe first

The shape of the plugin's alignment surface after the fold: **one align per local front**, each
carrying its front's content stages, opened by a probe that makes the no-op case free. The full
behavioral contract every align shares lives in
`quenching/references/align/sweep-doctrine.md`; this standard records the
architectural rule — why the surface has this shape and not the previous one.

## Conductor order and dependency edges

The executable order has one owner: the declaration table in
[`quenching/skills/quenching-align/SKILL.md`](../../../quenching/skills/quenching-align/SKILL.md) under
`## Execution order`. Its rows are named fronts, not ordinals:

| Edge | Meaning |
| --- | --- |
| `knowledge → design` | design consumes product truth and architecture standards from the `/docs/` bundle |
| `design → components` | components follows the product/design surface before rebuilding automation inventory |
| `components → ops` | ops follows the target automation surface and its generated registry |
| `ops → proof` | proof may classify active operations entry points using the ops inventory |
| `proof → toolchain` | toolchain reads the proof gate and tool declarations without taking ownership of proof |
| `toolchain → delivery` | delivery consumes runtime and dependency provenance from the toolchain surface |
| `delivery → opensource` | opensource aggregates the catalog answers the earlier fronts own, after they converged, and writes only its community artifacts |
| `opensource → flows` | flows compares the git, release and specs flows, reading the configuration and the workflows the earlier fronts settle |

The conductor has a separate named `Applicability` stage before those front stages. Each applicable
front then runs as `Front: knowledge`, `Front: design`, `Front: components`, `Front: ops`,
`Front: proof`, `Front: toolchain`, `Front: delivery`, `Front: opensource` and `Front: flows`; absent fronts are `not applicable`, scoped exclusions are `skipped`, and a present
front with no findings is `conformant`. This standard explains the membership and edges; it does not
create a second executable order list.

A clean run reads the skill up to its conformant stop and no further: the authorization, the fronts'
turns, the re-probe, the report and the status flow are in `align/conduct.md`, read only by a run with
work or a `status` run. In the flows front, `§The checks` says what is a finding and `§The remedies`
what is done about one.

**A one-time offer is not drift, and a conformant run still hears it.** The conductor asks a pending
one before it stops, a refusal is kept in `shared.align.declined` as a bare code (`docs-work-area`,
`proof-machine-guard`), and an unattended run says it in one line of its report and records nothing.

## The axis contract

<!-- rules -->

An axis belongs in the plugin's meta-work surface only when its ownership shape is explicit. The
axis must answer one of three different questions:

- **Front:** does a local tree belong to this axis, can a probe find drift in that tree, and can a
  static verifier decide whether it conforms? A front converges that tree toward a canonical shape,
  and earns an align, its front-specific doctor or lint, and a row in the conductor only when those
  three answers are yes.
- **Pillar:** does the axis answer or report live questions about the target repository without
  owning a tree that this plugin converges? A pillar may expose commands and reports, but it does
  not earn an align, doctor, bands contract, or conductor row merely because it has a name.
- **Conducted pillar check:** does a target's live state differ from what quenching recommends, in a
  way existing verbs already answer? It earns a conductor row, an `align.md` and a `status.md` only
  when each of its checks is a read-only verb with a decidable answer and a named remedy. It owns no
  tree, no `cq` route, no doctor and no configuration namespace. `flows` is the one there is: it reads
  the `git` and `specs` pillars, which stay pillars.

The front test is conjunctive: a tree without a drift probe or a decisive verifier is not a front.
A failed front test routes the question to pillar evaluation; it is not an automatic rejection.
The classification is about ownership shape, not implementation status.

### The meta-work boundary

Product code and domain-specific trees are outside the plugin's meta-work front set. Their
convergence belongs to the product or domain owner, even when a plugin command reads or reports
their state. An axis may be admitted as a front or classified as a pillar only after stating its
question, its owned tree (or lack of one), its drift signal, and its verifier or live-answer
evidence.

### The security subject is pillar-shaped

The measured evidence from umbrella 1057 classifies `security` as a pillar-shaped subject. Its
candidate observations are live answers distributed across other owners — workflow permissions,
dependency advisory configuration, secret and ignore patterns, and the existing “never ingest a
secret” hygiene rule — rather than one security-owned local tree with an independent static
verifier. Those observations do not create a security front, align, doctor or bands contract. A
separate read-only security route may report the questions, but it remains outside the conductor.

### A classification is not a namespace

An admitted front or classified pillar name is not evidence that its front, pillar, command, route,
or namespace has been built. Only a separate implementation spec that builds and verifies the
corresponding surface can make that claim. This contract records an admission decision and its
conductor boundary; it does not transfer ownership between toolchain, delivery or security.

## The aligned-front column

| Front | Command |
| --- | --- |
| `/docs/` | `/quenching-align knowledge` |
| `/.specs/` | **none** — see §The specs front lost its align with its backend, below |
| `/.design/` | `/quenching-align design` |
| `.claude/` | `/quenching-align components` |
| `ops` | `/quenching-align ops` |
| `proof` | `/quenching-align proof` |
| `toolchain` | `/quenching-align toolchain` |
| `delivery` | `/quenching-align delivery` |
| `opensource` | `/quenching-align opensource` |
| `security` | **none** — read-only pillar; see §The security subject is pillar-shaped, above |
| `git` | **none** — see §The git pillar has no align, below |
| `flows` | `/quenching-align flows` — a conducted pillar check, over `git` and `specs`; see §The axis contract, above |
| all eight aligned fronts and `flows` | `/align` — conducts them in dependency order, on one nested OK |

The column has eight aligned local fronts (`knowledge`, `design`, `components`, `ops`, `proof`,
`toolchain`, `delivery`, `opensource`), one conducted pillar check (`flows`), one provider-owned axis
with no local tree (`specs`), and two intentionally alignless pillars (`security`, `git`). Each non-front has its own structural reason.

There is no `align-and-update` anywhere. The previous surface was a 2×4 matrix — a structural
align plus a looping content conductor per front — which gave equal billing to conductors that
conducted almost nothing: the specs-front loop reduced to a structural align plus a sweep (its
other stages need fresh human intent per plan), and the skill-front loop converged in one pass by
construction. Each front's align now runs the content stages its front actually has, conditional
on the probe finding work; per-item stages that need fresh human intent are **reported with the
command that closes them, never driven**.

### The specs front lost its align with its backend, and the reason is structural too

The specs front's align existed while the front had a **local** tree to converge: `/.specs/` with
its phased folders, its scaffold and its stray-file sweep. `remover-backend-local-do-plugin`
retired that backend — the canonical documents live in the repository provider, GitHub Issues or
Azure Boards — and the align went with it, because there is no longer a tree of this repo's own for
a probe to find drifted. What survives is read (`/quenching-specs status`, `cq specs doctor`) and
ranking (`/quenching-specs triage`, on the human's own confirmation), neither of which is a
convergence sweep.

The name is deliberately not spelled out anywhere on this page. A three-segment command name is a
citation, and `citation-check.sh --half 2` reads a standard like any other file: writing the
retired name to explain that it is retired would report this page as promising a body that does not
exist. The check's own header carries the same restraint for the same reason.

**This is a different reason from the `git` pillar's, and the difference matters.** `git` never had
a tree; the specs front had one and lost it. So the column below reads **none** for both, and the
two paragraphs are not interchangeable: were a local backend to come back, so would its align.

### The git pillar has no align, and the reason is structural

`git` — the `cq git` axis and its seven `quenching/skills/quenching-git/**` bodies — is a **pillar**, in the sense
[glossary.md](../../glossary.md) already gives the term: an axis `cq` routes. It is not a
**front**: a front is a tree this plugin converges toward a canonical shape (`/docs/` toward
the OKF bundle, `.claude/` toward one file per entry point), and convergence is exactly what
§Probe before the inventory needs a verifier for. `git`
has no tree of its own to converge — `cq git base`, `slugs`, `stale` and `conventions` each answer
a question about the *target* repository's live state (which branch, which marking, which
branches are stale, which conventions apply), and a live answer is not a drifted artifact a probe
could find wrong. This is also why `cq git` ships no `doctor` and no `validate`: inventing one
would be filling a table for a front that does not exist, the same reasoning
[naming/command-surface.md](../naming/command-surface.md) applies to the pillar's
own place in the command taxonomy.

**A repo whose git hygiene has drifted is not this column's problem.** A stale `plan/*` branch or
an orphaned worktree is what `cq git stale` reports and `/quenching-git cleanup` prunes — on the
human's own word, per that command's own doctrine — never something an align sweeps unattended,
because deleting a branch is exactly the kind of irreversible action the align surface otherwise
conducts only through a stage's own gate.

**What `flows` compares is the flow, not the hygiene**: whether a check is required to merge, whether
a guard is on, whether the CI proves one tree twice. Each has an answer and a remedy, and most remedies
take their own yes, because they change how people work or belong to the host.

The two real loops survive where the looping is real: `/quenching-align knowledge` keeps its
internal fixpoint (memory → harness → glossary feed each other), and `/align` keeps the
cross-front pass, because the eight aligned fronts feed each other (the design front's standards,
the components front's registry, the ops front's inventory and registry, the proof front's gate,
the toolchain's runtime evidence and the delivery front's pipeline reachability all form a
dependency chain). The conductor contract — one human OK
authorizing the whole run, nesting one
level, with code-coupled confirmations still surfacing individually — lives in
`align/convergence.md`, shared by every conductor and restated by none. The categories
themselves are this file's own, below.

### The proof front has its own align

The proof front now has a local tree to converge: the target's declared test root, gate, measured
surfaces, fixtures, layers, and CI evidence. `/quenching-align proof` probes `cq proof doctor`
before reading that tree, applies only bounded structural repairs, and reports layer taxonomy,
measurement scope, CI installation, and operations-entry-point coverage to the target owner. Its
floor-deferral rule keeps a new coverage promise from being written while the measured surface is
still changing; `/quenching-align status proof` remains the read-only view.

## The conductor categories

The conductor contract is shared, never owned by a single command. Conductors are told apart by
**what** they conduct, and this surface carries the front conductor only.

| The conductor | What it conducts | The contract |
| --- | --- | --- |
| `/align` | the eight local fronts (`knowledge`, `design`, `components`, `ops`, `proof`, `toolchain`, `delivery`, `opensource`) and then `flows`, in dependency order, on one nested OK | `align/convergence.md` — cited, never restated |

The provider-owned specs front has no conductor row: its commands handle individual lifecycle
stages and retain their own authorization and verification boundaries. The same
conduct-never-reimplement rule binds `/align`, which invokes only the rows listed
above.

## Advice about a target's configuration

A valid configuration can still not fit the project. `cq config check` returns the advice as `review`
rows, and the `flows` check shows them. The rule binds every row added there:

- **Evidence or nothing.** A row carries local numbers and, only where its sample reaches the minimum
  written for it, a proposal. A default never becomes advice by itself, and what was not read is not
  answered.
- **A removal changes no behaviour.** A key is proposed for removal only when its effective value is
  the same without it. Seeded keys, `backend`, machine and private keys, guards, keys of rights and a
  name close to a known one are never proposed for removal.
- **Keys of rights are listed, never proposed.** A key that widens a permission or changes who may do
  what appears apart, with its evidence and no value. No run writes it and no OK of a run covers it.
- **A refusal is remembered** in the versioned key `shared.align.declined`, written only in a run that
  got its OK. It reopens when the proposal differs, when the sample is at least twice the stored one,
  or, for a guard, on the first case it exists for that is newer than any there was then.
- **The read writes nothing**: no fetch, no optional git lock, no cache.

## Probe before the inventory

**Nothing is inventoried until the front's own verifier has said there is work.** Each front
already ships a program that answers "is there work?" with an exit code — `cq knowledge validate`
(`/docs/`), `cq design doctor` (`/.design/`), `cq components doctor`/`lint` (`.claude/`), `cq ops doctor` (`ops`), `cq proof doctor` (`proof`) —
and the align opens by running it, branching on the code:

- **exit 0, nothing found** → report "conformant, nothing to align" and stop. No inventory, no
  plan, no confirmation.
- **exit 0, only report-don't-drive findings** → stop the same way and list each with the command
  that closes it.
- **exit 1 or 2** → run the full inventory and continue: one plan, one OK, apply, re-verify.

The probe and the closing verification are the **same programs run twice**, which is why the rule
costs a couple of tool calls rather than a second contract to maintain — and why it inverted the
old order, where a full read-only inventory was paid before anything knew whether there was work.

**The rule is load-bearing, not an optimization.** An align that is expensive on a clean repo is
an align nobody runs as the repo grows — which is exactly when drift accumulates. A free no-op
case is what permits an align to carry its front's content stages at all, instead of those stages
living in a separate command nobody invokes.

**A stage the probe cannot price is offered, never run to find out.** The standing example is the
whole-bundle glossary sweep in `/quenching-align knowledge`: no cheap signal exists, so it is gated on a free
proxy (doc count against glossary size) and offered with its cost stated, never entered
automatically.

## No sweep records itself

**Every write a sweep makes belongs to the front it is aligning. The report is the only account
of the run itself.** Each align used to close by appending one consolidated line to `/docs/log.md`
— `converged in N passes`, `aligned workspace (N migrated, M renamed)`, `ranked N specs` — and
`/align` added a fifth for the cross-front run. All five are gone, and the rule that replaced
them holds for any sweep added later.

The entry was self-describing, and that is what made it worthless. What a pass did to `/docs/` is
legible **from `/docs/`** and from the repo's own history; a line saying a sweep ran told a reader
nothing the tree and the git log did not already say, and cost a write on every invocation —
including the no-op runs the probe rule exists to make free. A sweep whose clean case costs three
tool calls should not spend a fourth narrating that it found nothing.

It also removed the one thing every align wrote **outside its own front**. The specs front's align
and `/quenching-specs triage` reached into the `/docs/` bundle for a log line and nothing else; with that gone,
the `specs` front writes into `/docs/` at exactly one point — a concluded spec's distillation,
which mints real knowledge rather than a record of activity. The cross-front dependency in
[§The aligned-front column](#the-aligned-front-column) records the dependency: `/docs/` still
goes first, `/.design/` consumes and adds knowledge, and the components front follows both.

The general form: **a command's own account of itself goes in its report, never into the artifact
it maintains.** A store that accumulates entries about the tools that touched it is a second
history competing with git, and the reader who needs it can read git.
