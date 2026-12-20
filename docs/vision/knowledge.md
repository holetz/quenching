---
type: vision
title: Knowledge — direction
description: One canonical OKF bundle per repository, always in conformance, with tools that inspect and align it instead of hand-maintained indexes.
resource: quenching/skills/quenching-knowledge/**, quenching/references/knowledge-align/**, quenching/assets/knowledge/**, quenching/assets/bin/quenching/knowledge/**
generated: { by: opencode/deepseek-v4.1-flash-free, at: 2026-12-20T13:30:00Z }
audience: both
authority: background
source: quenching
maintainer: quenching
---

# Vision — Knowledge

## Target state

Every repository keeps one canonical bundle of `/docs/` that is always in conformance: each
concept declares what it is, what it governs and how current it is, and a validator can
say so. The knowledge is the repository's own; the plugin supplies the structure, the
checks and the way to align an existing base into it, and never writes the direction for
the team.

The vision a repository holds is present, segmented by area, and the align asks for it
rather than leaving the folder empty. Standards, glossary and decisions can be traced back
to where they came from, and a retired concept leaves no pointer behind.

## Pillars

- One canonical bundle — documents are organized by what they are, not by where a tool
  once put them.
- Conformance that is checked — the validator names every finding with its remedy, and
  alignment probes before it writes.
- Provenance kept — `source`, `authority` and dates carry what a reader needs to judge
  whether a concept is still true.
- The team's knowledge stays the team's — the align offers structure and never drafts the
  vision or invents a fact.

## Non-goals

- Publishing project documentation as a site; the plugin does not build or host docs.
- A wiki or a CMS: the bundle is Markdown in the repository, reviewed like code.
- Knowledge domains the repository did not declare, such as `mlops` by default.
