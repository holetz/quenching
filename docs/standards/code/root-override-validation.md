---
type: standard
title: Specs commands must not accept a repository-root override
description: Specs are kept on the quenching branch, so no root override redirects them to a second store; the repository file cannot select another one, a tracker it still names is refused, and diagnostics report the same fact without inventing a local tree
resource: quenching/assets/bin/quenching/common/config.py, quenching/assets/bin/quenching/specs/backends/__init__.py, quenching/assets/bin/quenching/specs/commands/doctor.py
tags: [code, cli, validation, provider-selection, findings, refusals]
timestamp: 2026-12-26
audience: both
authority: current
source: remover-backend-local-do-plugin (task 4.3) — the repository-root validation contract was retired with the local specs store; spec 3119 — the git branch became the only store
maintainer: quenching
---

# Specs commands must not accept a repository-root override

<!-- rules -->

**The store and repository paths are different facts.** Specs live on the `quenching` branch of the
repository's `origin`, whatever its host. `--root` names which repository a command acts on; no
`--root`, `SPECS_ROOT`, or equivalent path may redirect a spec command to a second store.

## What the repository file may declare

`store_declaration` (`common/config.py`) is the one reader of `backend`, and every caller asks it:

- `git`, or no key, opens the git store;
- `github` or `azure-boards` refuses with `sp-store-tracker-retired`, exit 2, and names
  `cq specs migrate --to git` as the remedy;
- any other name is an unknown store, and refuses.

<!-- rationale -->

A declared store that nobody opens must never be treated as an empty front, silently mapped to the
git store, or used to create a directory: the specs it holds would look lost, and be captured again.

## One refusal boundary, one diagnostic shape

The declaration is judged at the store-opening boundary (`open_backend`) used by every read and
write. The refusal carries a stable shape:

```python
{
    "code": "sp-store-tracker-retired",
    "exit": 2,
    "backend": tracker,
    "message": "...",
    "remedy": "...",
}
```

The message and remedy are built beside the predicate and reused by every caller. A second call
site must not compose its own wording, because the first divergence makes the same configuration
look like two different failures.

`doctor` is the exception to the exit behavior: it always completes its report. It emits the same
condition as a finding with the remedy, rather than refusing, so a health command can show all
configuration findings in one pass. Commands that read or write a spec refuse before any provider
operation.

## What is forbidden

The shared specs layer must not:

- search upward for a repository specs directory;
- derive a locator by joining a configured root to a filename;
- create, migrate, or validate a repository specs tree;
- treat an empty tracker response as evidence that no spec was ever kept there.

The locator returned in JSON is display data. Consumers may show it, but must not compose a new
path from it or use it as a filesystem destination.

## The neighbouring surface rule

The components front has its own root contract (`SKILLS_ROOT`) and its own commands. A future
change to that front may reuse the general shape — one predicate, one refusal at the read/write
boundary, and a finding for a diagnostic — but must not copy the specs store rule or make the
two fronts share a path resolver.
