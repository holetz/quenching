---
type: external
title: learn-harness-engineering — what "harness" means in the course
description: Facts about the walkinglabs/learn-harness-engineering course relevant to quenching — it uses harness for the whole environment around the model and splits it into five subsystems (instructions, state, verification, scope, session lifecycle), the sense the glossary's file-only definition did not cover
resource: docs/documentation/harness-map.md
tags: [harness, harness-engineering, course, vocabulary, evaluation]
timestamp: 2026-11-29
audience: both
authority: background
source: spec 764, 2026-11-29, README of walkinglabs/learn-harness-engineering as read in the session of 2026-11-29; the repository was not re-read when this page was written
maintainer: quenching
---

# learn-harness-engineering — what "harness" means in the course

Facts about the walkinglabs/learn-harness-engineering course, read as a vocabulary source for
quenching. External facts, not our contract. **Provenance:** its `README.md`, evaluated in the
session of 2026-11-29; reconfirm the primary source before building on any row.

## What the course calls a harness

The course, like the Anthropic and OpenAI articles it sits beside, uses **harness** for the whole
environment around the model, not for one instruction file. Its `README.md` splits that environment
into five subsystems: instructions, state, verification, scope and session lifecycle.

The course also treats removing one component at a time as the test of whether it still earns its
place (a lesson 02 and lesson 12 theme, per spec 763's inputs).

## What it means for quenching

| Subsystem | Where it lives in quenching |
| --- | --- |
| Instructions | `AGENTS.md` and the OKF bundle under `/docs/` |
| State | specs and their `## Handoff` |
| Verification | each task's `verify:`, the proof and the repository gate |
| Scope | each task's `files:` and the verifier |
| Session lifecycle | worktrees, claims and `conclude` |

The glossary keeps both senses of the word and does not rename either; the explanation is in
[the harness map](../../documentation/harness-map.md).

## Cautions

- A course README is an argument for a vocabulary, not evidence about quenching; the mapping above
  is quenching's own and is checked in the harness map, not here.
