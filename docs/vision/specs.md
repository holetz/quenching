---
type: vision
title: Specs — direction
description: The plan lifecycle a team and its agents run together, with the store on a git branch and one cockpit where a person sees only what waits for them.
resource: quenching/skills/quenching-specs/**, quenching/references/specs-develop/**, quenching/assets/bin/quenching/specs/**
generated: { by: opencode/deepseek-v4.1-flash-free, at: 2026-12-20T13:30:00Z }
audience: both
authority: background
source: quenching
maintainer: quenching
---

# Vision — Specs

## Target state

A team can take an idea from capture to merged, released work without leaving the flow,
and a single person can supervise many agents doing it at once. The spec is the source of
truth: what a change is for, what it must do, how it will be checked. Agents build from it
and record what actually happened against it; a person decides only what needs a person.

The store is plain text on a git branch, readable and diffable like the code it governs,
and the portal is a quiet cockpit over it: what needs the person is visible at a glance,
everything else stays out of the way.

## Pillars

- Capture to conclusion as one identity — the same spec flows through develop, execute
  and conclude, and its `Outcome` reports what was measured.
- Evidence over assertion — a task is checked against the gate and the eval, and numbers
  are recorded as measured, including the misses.
- Decisions recorded where they were made — a `decision:` line in the spec, never a
  sentence lost in a session.
- The cockpit invents nothing — every number in the portal comes from the server, and the
  stage of a spec is derived.

## Non-goals

- Project management that replaces the tracker for work outside a plan lifecycle.
- Inventing priority, due dates or owners on behalf of the team.
- A hosted service: the store and the portal run locally.
