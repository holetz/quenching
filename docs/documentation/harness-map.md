---
type: documentation
title: The harness map
description: What "harness" means in the field versus in the glossary, and where each of the five harness subsystems — instructions, state, verification, scope, session lifecycle — lives in quenching.
resource: docs/glossary.md
tags:
  - documentation
  - harness
  - architecture
timestamp: 2026-11-29
audience: both
authority: current
source: docs/glossary.md §harness; docs/external/tools/learn-harness-engineering-evaluation.md; docs/standards/workflows/task-execution.md; docs/standards/workflows/spec-claims.md
maintainer: quenching
---

# The harness map

**If you remember one thing, make it this: "harness" names the whole environment around the
model, and quenching's `AGENTS.md` is only its instructions subsystem.**

Most writing on agent engineering, including the course summarised in
[the learn-harness-engineering facts](../external/tools/learn-harness-engineering-evaluation.md),
calls the whole environment around the model the harness and splits it in five subsystems. The
[glossary](../glossary.md) uses the same word, and in quenching's own pages a *harness file* is the
instruction file of a repository (`AGENTS.md`, legacy `CLAUDE.md`). Both uses are right; they name
a whole and one of its parts. The term is not renamed, because installed targets cite it.

## Where each subsystem lives

| Subsystem | In quenching | Read more |
| --- | --- | --- |
| Instructions | `AGENTS.md` as a thin pointer, and the OKF bundle it points into | [The OKF bundle](okf-bundle.md) |
| State | the spec on the `quenching` branch and its `## Handoff`, refreshed so the next run resumes | [The spec lifecycle](spec-lifecycle.md) |
| Verification | each task's `verify:`, the proof of the change and the repository gate | [Task execution](../standards/workflows/task-execution.md) |
| Scope | each task's `files:`, which the verifier compares with the diff | [Task execution](../standards/workflows/task-execution.md) |
| Session lifecycle | worktrees for isolation, claims for the build's reservation, and `conclude` for the close | [Spec claims](../standards/workflows/spec-claims.md) |

The seven fronts in [the operating model](operating-model.md) are a different cut of the same
surface: they say which tree drifts, the subsystems above say which job a piece of the environment
does for the model. Reading a front through a subsystem is the quickest way to place an unfamiliar
command.
