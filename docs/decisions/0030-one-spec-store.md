---
type: decision
title: The git branch is the only spec store, and the tracker card is off unless declared
description: Why a repository that still keeps specs in GitHub Issues or Azure Boards is refused instead of served, what an undeclared store does, why the card became opt-in, and when the reader of the old stores leaves
resource: quenching/assets/bin/quenching/specs/**
tags: [decision, architecture, specs, configuration]
timestamp: 2026-12-26
audience: both
authority: current
source: epic 3118 (specs 3129, 3130, 3131 and 3119)
maintainer: quenching
---

# 0030 — The git branch is the only spec store

Accepted on 2026-12-26. Amends [ADR 0006](0006-specs-move-to-a-git-store-with-thin-cards.md), which kept the
`github` and `azure-boards` backends supported and deprecated, and turned the card on by default on GitHub.
The rules live in [spec-backend](../standards/architecture/spec-backend.md).

Amended by [ADR 0032](0032-postgres-is-a-second-spec-store.md): a repository has one store, and it may be
git or Postgres.

## Context

- The remote used to choose the store when the configuration named none. A repository that lost its file, or
  the key, was served by another store, with another policy. Specs 3095, 3098 and 3105 each added a guard
  against a write that landed there.
- Both tracker adapters carried a whole write half that the git store never used, and every change to the
  document had to be proved in four places.
- The card was on by default wherever `origin` was on GitHub, so a repository got issues that nobody asked for.

## Decision

- **Every repository keeps its specs on the `quenching` branch of `origin`**, on any host. `"backend": "git"`
  is accepted and changes nothing.
- **A configuration that names a tracker is refused**, never ignored: ignoring it would show an empty store to
  somebody whose specs are in the tracker. The refusal names `cq specs migrate --to git`.
- **A configuration that names nothing is asked about once**, in the tracker of the host, only while the branch
  does not exist. No answer lets reads go on with a warning and refuses every write.
- **The guards against a tracker nobody declared leave**, because no write goes to one. What keeps the policy of
  an open git store after its file is gone stays.
- **The card is off unless `specs.card.provider` is declared.** A person decides whether to keep the cards a
  repository already has; an upgrade action asks.

## When the old reader leaves

`specs/legacy/` reads the old items and has no write method. It stays for the whole major version that carries
this decision and is deleted in the next one, together with `cq specs tracker-store`,
`cq specs migrate --to git` and the upgrade action that runs it. A repository still on a tracker then migrates
with a version of this major before it upgrades.

## Consequences

- A repository on a tracker store stops at the first spec command after the upgrade, until it migrates.
- A repository that relied on the default card gets no new card, and the ones it has stop following their spec.
- A policy that only the configuration file declares does not outlive that file in a new process. Declared on
  the branch, it does.
- A repository whose users cannot push the `quenching` branch keeps its writes in the clone, and nobody else
  sees them. There is no second store to fall back to.
