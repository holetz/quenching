---
type: decision
title: The portal is a core that a project extends in place, and quenching does not become a Python package
description: Why the project portal will accept panels and screens from the project it serves under a versioned contract, why the extension loads the core from the target's own .agents/quenching instead of an installed package, and why a host may serve it remotely while cq portal serve stays on loopback
resource: quenching/assets/bin/quenching/portal/**, quenching/assets/portal/**, quenching/pyproject.toml
tags: [decision, architecture, portal, deploy, distribution]
timestamp: 2026-12-25
audience: both
authority: current
source: specs 3078, 3079 and 3080 (bricksmith epic 697); spec 3379 for the Databricks CLI login
maintainer: quenching
---

# 0029 — The portal is a core that a project extends in place

Accepted on 2026-12-25 and not built yet: specs 3078, 3079 and 3080 own the work. Until they land,
[specs-portal.md](../standards/architecture/specs-portal.md) stays the contract, with its fixed set of
panels.

Amended on 2027-01-01 by [ADR 0033](0033-a-host-may-open-writes.md): a remote person's write is confirmed by a store that
commits at once, not by a push, and the role policy is access control there.

## Context

- Epic 2689 ported the portal from bricksmith on 2026-12-21. Four days later the two had drifted: the
  `kit.js` files share 78 of about 570 lines, and each repository had open specs to copy the other's
  improvements (epic 3034 here, epic 684 there).
- bricksmith keeps its copy because the portal here takes no panel from outside, and it needs screens
  about Databricks.
- A probe loaded the 12.0.0 core from a target's `.agents/quenching` into that project's interpreter,
  with one extra panel. The board and the panel's read answered. A section of its own was refused, and
  its screen was a 404, because screens are served only from the shell's assets.
- `quenching/pyproject.toml` already builds a wheel, `quenching-mcp`. It carries the `cq` and
  `quenching-mcp` commands, not an importable `quenching` package.

## Decision

- **quenching owns the portal core**: the panel contract, the shell, the kit and the work screens.
- **A project extends it in place.** A host in the project loads the core from the target's own
  `.agents/quenching` and passes its panels, sections, screens and styles.
- **The contract has its own version**, apart from the version of quenching. An extension names the one it
  needs, and a mismatch refuses with the way out.
- **quenching does not become a library package.** `cq deploy` stays the only way into a repository
  ([ADR 0017](0017-install-only-by-deploy.md)), and the wheel stays what it is.
- **`cq portal serve` stays local**: loopback, one reader, one project.
- **A host may serve the core to more than one person**, as bricksmith does in a Databricks App, which its
  owner needs. The host answers for the person: on each request it gives who is calling and which actions they
  may take, and it replaces the loopback checks with its own. The core refuses to run without one or the other.
- **A remote person writes as themselves** (spec 3080). The caller is the author, a write is denied unless the
  host and the role policy allow it, and it is confirmed only after the push; a write that could not be pushed
  is taken back. Until then a remote host gets the work screens read-only.
- A remote host leaves out Configuration and Deploy, which change the installation. No Databricks or Docker
  code enters quenching.

## Why not a package

- Skills, agents and hooks are files of the target repository, so the deploy would remain and the package
  would be a second channel.
- A package in the environment and the copy in `.agents/quenching` could have different versions and write
  the same store.
- The hooks run with `python3 -I`, outside the project's environment, and would not see it.
- What it would give is a portal in a project without quenching, which nobody needs, and lighter upgrades
  (the last two changed 353 and 586 files in bricksmith), which does not pay for the rest.

## Consequences

- Loading code of the project widens what the portal runs, so spec 3078 changes `specs-portal.md` and
  passes a security review.
- The panel and kit contract becomes public: a change that breaks an extension raises its version.
- The interface needs a second language, English, because an extension may be in English (spec 3079).
- What the core keeps between requests (kept answers, the answered forms, the reader of the notes) has to be
  separated by person, because today it assumes one.
- The role policy is a guard against mistakes, not access control: it allows a write when it does not know the
  person. For a remote person the host's answer is the gate, and the policy can only take away from it.
- What would reopen this: a consumer with no quenching in its repository.

## Reading: a login through the Databricks CLI (spec 3379)

The Databricks code this decision keeps out of quenching is that of a portal host: its SDK, its identity,
its deployment. The credential `databricks` of the Postgres store calls a command-line tool the person has
already logged in to, for a token, as `gh` and `az` are called for theirs. It adds no SDK and no
dependency, and is no such code.
