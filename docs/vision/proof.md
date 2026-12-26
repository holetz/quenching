---
type: vision
title: Proof — direction
description: Claims about the instruction surface are backed by runs that a fresh reader can reproduce, and a failed one is just as readable as a passing one.
resource: scripts/**, quenching/assets/evals/**, quenching/tests/**
generated: { by: opencode/deepseek-v4.1-flash-free, at: 2026-12-20T13:30:00Z }
audience: both
authority: background
source: quenching
maintainer: quenching
---

# Vision — Proof

## Target state

Every promise the plugin makes about what an agent will do is tested against a run, not
against the wording that asks for it. A change to a directive is measured the same way a
change to code is: the suite compares the new surface against the old, reports the delta
with its noise, and says plainly when a number is missing or a run could not be graded.

A test over instructions checks structure — the shape a flow enforces, the artifacts it
produces — and pins a literal phrase only where the wording itself is the contract. The
gate is quick on the change at hand and complete at the close, and its failure names the
remedy.

## Pillars

- Evals for behavior — with/without arms in isolated runs, graded on quoted evidence, a
  rate reported with its fixture and a delta reported even when it is zero.
- Structure over phrase — a directive test that repairs the cause, never the failing
  string.
- Honest gaps — a step that did not run reports `SKIPPED` or `not measured`, never a
  silent pass.
- A gate that fits the task — the affected selection while building, the branch at the close,
  the whole suite nightly on the integration branch and at the release.

## Non-goals

- Proving the harness or the model itself correct.
- Benchmarking competitors.
- A coverage number chased for its own sake beyond the declared floor.
