---
type: project
title: Command catalog
description: The complete command catalog by front — one line each — plus the cq rail's exit-code contract.
resource: quenching/README.md
tags:
  - reference
  - commands
timestamp: 2026-12-26
audience: both
authority: current
source: quenching/README.md §The 61 commands (long rows condensed); command set held in lockstep by test_commands_catalog.py
maintainer: Israel Holetz
---

# Command catalog

All commands, grouped by the front (or pillar) that owns them. Typing a command is
the explicit entry point; Claude also auto-routes to one by its `description`. This page is
derived from the product manual, whose tables a test holds in lockstep with the real surface —
`cq components doctor --json` is the machine authority on the count.

## The cq rail

Every command drives the bundled stdlib CLI rather than touching providers or files ad hoc:

```bash
cq knowledge …   # the OKF bundle: validate, project, …
cq design …      # the DTCG source: build, import, render, …
cq specs …       # the provider-owned specs front
cq components …  # the .claude/ surface: doctor, lint, registry, bridge
cq proof …       # the target-declared verification surface: inventory, doctor, status, ratchet
cq git …         # the git pillar's deterministic queries
cq deploy …      # install the surface in a target repository (top-level, not a front)
```

| Exit code | Meaning |
| --- | --- |
| `0` | ok — nothing to report |
| `1` | findings — named, file-level, actionable |
| `2` | refusal — a precondition failed; nothing was attempted |

All listing commands accept `--json`. The tool resolves per call: bare `cq` on the session
PATH, or `<plugin>/assets/bin/cq` spelled out — the same file either way.

## The knowledge front

Acts on the `/docs/` OKF bundle.

| Command | Does |
| --- | --- |
| `/quenching-knowledge` | The single entry point of the knowledge flows: picks one of the twelve flows (add, define, learn, import, import-memory, glossary-backfill, status, documentation build, plan, produce, review, write) by the flow you name and loads that flow's reference; no alias entry stands for a flow. |
| `/quenching-align knowledge` | Forces `/docs/` into the canonical OKF bundle and pulls in out-of-band content — probe first, ONE confirmed plan, looped to a fixpoint. |
| `/quenching-knowledge status` | The front's only **read-only** view: where the bundle stands, what drifted. Writes nothing. |
| `/quenching-knowledge add` | Inserts ONE concept doc — right home, right type, honest stamp. |
| `/quenching-knowledge learn` | Captures ONE piece of generic understanding into `concepts/`. |
| `/quenching-knowledge define` | Adds or refines ONE entry in the fixed glossary. |
| `/quenching-knowledge glossary-backfill` | Sweeps the whole bundle for terms nobody defined, and backfills them. |
| `/quenching-knowledge import` | Imports an external source — files, folders, URLs — into the bundle as many docs, with provenance. |
| `/quenching-knowledge import-memory` | Drains the project's Claude Code memory into the bundle, then clears it. |

## The specs front

Acts on specs stored on the `quenching` branch, with GitHub or Azure Boards cards. The lifecycle these
commands share is explained in [The spec lifecycle](../documentation/spec-lifecycle.md).

| Command | Does |
| --- | --- |
| `/quenching-specs` | The single entry point of the specs flows: picks `create`, `develop`, `execute`, `conclude`, `triage`, `status`, `findings`, `orchestrate`, `handoff` or `po` by the flow you name or the spec's stage, and loads that flow's reference. No alias entry stands for a flow. |
| `/quenching-specs status` | The front's only **read-only** view: specs by derived stage, the records as history, verifier and provider findings. |
| `/quenching-specs findings` | The one place that asks about findings: groups them by theme, most severe first, asks through the client's question tool with the recommended option first, and records each answer as repair, spec or dismissed. `conclude`, `autopilot` and `align` only count the ones waiting. |
| `/quenching-specs create` | ONE spec, ONE call, ONE closing screen — a sentence becomes `## Problem` and `summary:`; a plan file becomes every section it actually supports. |
| `/quenching-specs develop` | Compose + refine in one pass: takes the spec to a closed ready set, argues with it, ends at the approval close. Records `refined:`; never edits code. |
| `/quenching-specs execute` | Builds `## Tasks` one verified commit at a time — clean tree, inline worktree cut from the base, `verify:` under the spec's policy, code and tick in ONE commit. |
| `/quenching-specs conclude` | Closes a spec out, **merging last**: branch review, emergent `/docs/`, distillation — then the merge, its `merge:` stamp and the archive (`outcome:`). |
| `/quenching-specs improve` | Typed only. Maps relevant improvement opportunities with evidence, settles the owner's decisions, and turns the approved plan into an epic of member specs. |
| `/quenching-specs orchestrate` | Launches the `orchestrator` agent over an epic or a list of specs: waves, at most 3 workers, accepted only on a verifier PASS. |
| `/quenching-specs handoff` | Compacts the current conversation into a handoff stored beside its spec on the `quenching` branch, and closes with the next session's opening prompt. |
| `/quenching-specs autopilot` | Typed only. Unattended improvement — triage, map, epic, orchestrate `autonomous`, correctness review, gate. Runs ONE round by default; `--until-dry` or `--until` repeat rounds (each resumable from a round record, the next in a fresh context), and `--max-launches` (provisional 40) caps the launches of the whole tree. Never forces a widening decision. |
| `/quenching-specs triage` | Ranks the whole front in ONE confirmed table, writing `priority:` per spec and nothing else — merging, never clobbering a human's ranking. |
| `/quenching-specs po` | The digital PO agent: opens on the management snapshot, runs one playbook (critical demands, deadlines from the forecast, preparation per team and person, the weekly review, or a chat) and shows every write as ONE proposal table with its evidence; writes only what the human approved, never `priority` or `approved`. |
| `/quenching-specs board` | Launcher, run only when the request names it, for the project portal (`cq portal serve`): board, epics, Decidir, portfolio, capture, note and approve in the browser, each item opening in one detail panel, over the same backend; its contract is [specs-portal.md](../standards/architecture/specs-portal.md). |

## The design front

Acts on the `/.design/` DTCG source and its generated interoperability, editorial, and internal
adapter artifacts.

| Command | Does |
| --- | --- |
| `/quenching-align design` | Installs or converges the brand pack, arbitrates external DESIGN.md proposals, and rebuilds every projection. |
| `/quenching-align status design` | Reports source validity, generated identity, sidecar/assets, genres, adapters, and optional Impeccable detector state without writing. |

`cq design build` is deterministic and byte-checked; `cq design import` is the explicit route for
folding an Impeccable proposal back into the source. The portable DESIGN.md boundary is lossy by
design, so rich motion, shadows, breakpoints, and snippets remain in DTCG/sidecar data.

## The components front

Acts on the target repository's `.claude/` automation surface.

| Command | Does |
| --- | --- |
| `/quenching-components` | The single entry point of the components flows: picks `rules`, `command-new`, `agent-new`, `hook-new`, `entrypoint-new`, `layer-new`, `genre-new`, `command-eval` or `command-retro` by the flow you name and loads that flow's reference; no alias entry stands for a flow. |
| `/quenching-align components` | Converges `.claude/` onto one file per entry point, audits every body against the writing doctrine, rewrites every description. |
| `/quenching-align status components` | Reports command count, fronts and finding codes for the target automation surface without writing. |
| `/quenching-components command-new` | Mints or edits ONE command — the structural half, including its `description`. |
| `/quenching-components command-eval` | Measures whether a skill, rule, hook, agent or `AGENTS.md` line changes the outcome: with/without runs in separate processes (or a declared downgrade), graded on evidence. |
| `/quenching-components command-retro` | Mines ONE session for what it evidences about ONE command that ran in it — cost, redundancy, bugs. |
| `/quenching-components agent-new` | Mints or edits ONE subagent definition, scoping tools to the narrowest set and pricing its always-on cost. |
| `/quenching-components hook-new` | Wires ONE scoped hook — narrowest scope, cheapest handler. Warns by default; blocks only on the human's word. |
| `/quenching-components rules` | Reads, without writing, the rules for writing ONE piece (skill, subagent, hook, entry point, test layer, genre) plus the target's delta. |
| `/quenching-components genre-new` | Mints ONE editorial genre contract with fields, register, and HTML/Typst/PDF destinations. |
| `/quenching-components entrypoint-new` | Mints ONE Python entry point from the contract, registers it in the declared router, and regenerates the operations registry. |
| `/quenching-components layer-new` | Mints one named layer with its marker, reach, budget, fixture home and collection rule, then proposes test moves for a separate confirmation. |
| the `harness-align` step of `/quenching-align components` | Refactors `AGENTS.md` into a thin pointer over the bundle, so doctrine lives once; legacy `CLAUDE.md` is removed. |

## The ops front

Acts on the target repository's declared operations root and canonical router.

| Command | Does |
| --- | --- |
| `/quenching-align ops` | Probes the operations surface, applies mechanical and structural drift under one plan, and reports judgement findings without driving them. |
| `/quenching-align status ops` | Reports root, router, packages, lifecycle, findings by band, and registry freshness without writing. |

## The proof front

Acts on the target repository's declared verification surface.

| Command | Does |
| --- | --- |
| `/quenching-align proof` | Probes the proof gate, applies bounded repairs under one plan, defers an unsafe floor write, and reports judgement findings without driving them. |
| `/quenching-align status proof` | Reports layers, fixtures, measured roots, floors, CI evidence, and findings by band without writing; it states that the suite was not run. |

## The toolchain front

Acts on the target repository's manifests, locks, language pins and tool configuration.

| Command | Does |
| --- | --- |
| `/quenching-align toolchain` | Probes applicability, inventories the target's toolchain artifacts, applies only mechanical and bounded structural repairs, and reports target-owned build policy. |
| `/quenching-align status toolchain` | Reports applicability, manifests, locks, language pins, tool configuration and `tc-*` findings without writing. |

## The delivery front

Acts on the target repository's provider-equivalent workflows and release shape.

| Command | Does |
| --- | --- |
| `/quenching-align delivery` | Probes provider-equivalent workflows, applies bounded pipeline-shape repairs under one plan, and reports provider and release policy without choosing it. |
| `/quenching-align status delivery` | Reports applicability, workflow inventory, reachability, provenance and `delivery-*` findings without writing or running a pipeline. |

## The opensource front

Acts on the target repository's license, community and governance artifacts, and aggregates every
owner's open source catalog answers.

| Command | Does |
| --- | --- |
| `/quenching-align opensource` | Plans the license, community and governance artifacts on one OK and writes each from a pinned template through `cq opensource apply`, never choosing the owner's answers. |
| `/quenching-align status opensource` | Reports every owner's catalog answers, the baseline level reached and `os-*` findings without writing. |
| the readiness part of `/quenching-align status opensource` | Assesses tree and history before publication and reports blockers, warnings and unmeasured coverage, read-only; never approves publication. |

## The security pillar

Answers read-only repository security questions; it converges no tree and carries no align.

| Command | Does |
| --- | --- |
| `/quenching-align status security` | Reports workflow permissions, secret and ignore coverage, advisory dependency configuration and access ownership without writing repository values. |

## The git pillar

Answers questions about the repository's own git state; converges no tree, so it carries no
align. The specs front hands off to it rather than executing git itself.

| Command | Does |
| --- | --- |
| `/quenching-git` | The single entry point of the git flows: picks `branch`, `commit`, `merge`, `sync`, `conflict-resolve`, `pr-create`, `pr-review` or `pr-status` by the flow you name and loads that flow's reference; no alias entry stands for a flow. |
| `/quenching-git branch` | Takes isolation for a build: a worktree by default and unasked, a plain branch only when the human asks, stating the cost and stamping the `branch:` record. |
| `/quenching-git commit` | Commits what is already staged, under the target's own convention when one is declared. Never `git add -A`. |
| `/quenching-git commit-incremental` | Turns the current worktree's pending changes into cohesive commits with explicit paths and safe stop conditions. |
| `/quenching-git push` | Publishes one branch to an exact remote and refspec after measuring preconditions and receiving confirmation, without force or PR side effects. |
| `/quenching-git revert` | Creates a compensating commit for one known target after showing its effect and requiring an explicit mainline for merges, without rewriting history. |
| `/quenching-git pr-create` | Pushes and opens a pull request, reporting plainly whether a `Closes #<n>` keyword will actually close its issue. |
| `/quenching-git pr-status` | Reports one read-only snapshot of a pull request's provider state, checks, reviews, threads and mergeability, preserving unknown causes. |
| `/quenching-git conflict-resolve` | Finishes a merge or rebase already stopped on a conflict: reads each side's intention in the sources, resolves hunk by hunk keeping both, runs the target's gate, and ends the operation — stopping uncommitted when the gate fails because of the resolution. |
| `/quenching-git merge` | Merges a branch home on one of four strategies — offered, never chosen for the human. |
| `/quenching-git sync` | Rebases a work branch onto the latest base, with `--update-refs` so a stacked branch is not orphaned. |
| `/quenching-git cleanup` | Prunes branches merged or gone and worktrees git registers with no directory on disk — nothing the human did not pick. |
| `/quenching-git release` | Conducts one release by stages the configuration turns on: selects the specs, tests them behind a cost gate and the release window, promotes them by PR, publishes the `## X.Y.Z` changelog entry, the annotated tag and the provider's release (a GitHub Release, or on Azure DevOps the tag and its link), and returns the primary to the integration branch. `cq git release status` says where it stands, so any session resumes it. The merge into the primary asks for its own declaration. Runs only when named. |
| `/quenching-git promote` | The promote stage of a release, alone: under the integration flow, carries the integration branch to the primary by one PR merged under the full CI, then back-merges the primary by PR when it carries what the integration branch lacks; under `shared.git.promotion: selective`, carries only the chosen specs, cherry-picked onto a promotion branch cut from the primary (`cq git inventory`, `cq git promotion-branch`); refuses under the trunk flow. |
| `/quenching-git pr-review` | Works through a PR's unresolved review threads, one confirmation per thread. |

## The flows check

Compares the target's git, release and specs flows with what quenching recommends, over reads that
already exist.

| Command | Does |
| --- | --- |
| `/quenching-align flows` | Reports each difference with its evidence and remedy. A configuration key goes under the one OK; a guard, a rename, a branch rule, a hook or a release asks for its own yes. Edits no workflow. |
| `/quenching-align status flows` | The same table without writing, and what the host did not answer. |

## The root commands

| Command | Does |
| --- | --- |
| `/quenching-align` | The one align spanning the eight local fronts and the `flows` check on ONE confirmation — conducting each front's own align, never reimplementing any. |

**Next:** this repository's own local automation surface (four development commands) is the
[automation registry](automation.md); every term used above resolves in the
[glossary](../glossary.md).
