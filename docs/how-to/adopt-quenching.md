---
type: how-to
title: Adopt quenching in a repository
description: Exercise the full convergence workflow on a disposable repository copy — probe, one plan, one OK per front — while preserving the target's existing files.
resource: quenching/README.md
tags:
  - how-to
  - align
timestamp: 2026-12-26
audience: human
authority: current
source: quenching/README.md §The seven fronts, the non-converging axes, and the one align per front; command bodies under quenching/skills/{quenching-knowledge,quenching-components,quenching-design,quenching-ops,quenching-proof,quenching-toolchain,quenching-delivery,quenching-align}/; spec 2160
maintainer: Israel Holetz
---

# Adopt quenching in a repository

*Audience: implementer · One OK per front · Use a disposable copy while studying the workflow*

This page describes the adoption-shaped workflow as a study. It is not evidence that the plugin is
production-ready or that its declared read-only views provide process isolation. Copy the target
first if you are learning the method or testing a change.

## Deploy the surface

quenching is installed into the target repository with `cq deploy`
([ADR 0017](../decisions/0017-install-only-by-deploy.md)). From a clone of the source repository:

```bash
python3 quenching/assets/bin/cq deploy --target <repo> --write
```

Or from a release tag through `uvx`:

```bash
uvx --from "git+https://github.com/holetz/quenching@<tag>#subdirectory=quenching" \
  cq deploy --target . --modules core --write
```

`<tag>` is a release tag such as `7.0.0` (list them with
`git ls-remote --tags https://github.com/holetz/quenching`); a literal `<tag>` fails with
`Git operation failed`. To upgrade an installed target, drop `--modules`: the recorded manifest
keeps its modules, while `--modules core` narrows a wider install and deletes the rest.

`--modules` takes `core` (default), `all` or a comma list; `--harness` takes `claude`,
`codex`, `opencode` or `none` (default: all three); `--runtime uvx` writes a pinned shim instead of vendoring the runtime. The
target keeps `AGENTS.md` and `.agents/` as its source; `.agents/quenching/`, the generated skills in `.agents/skills/` and their `.claude/skills/`
projection are generated, and every command is `/quenching-<vertical> <flow>`
(`/quenching-specs create`). Deploy is installation, not alignment: run `/quenching-align knowledge` or `/quenching-align` after it. To upgrade, run the
same deploy from a newer checkout or tag; `--check` reports drift. See
[deploy-mode.md](../standards/architecture/deploy-mode.md).

### If the repository already has `.claude/commands/`

Deploy refuses (exit 2) a repository that still holds `.claude/commands/` or `.claude/references/`,
the old layout, and writes nothing. The refusal ends with `remedy:` and the exact lines to paste; run
them, then run the same deploy again. They amount to this, from the same clone:

```bash
git -C <repo> add -- .claude/commands/<name>.md        # one path per file git does not track yet
python3 quenching/assets/bin/cq components migrate --target <repo>           # the plan; exit 1 means there is something to move
python3 quenching/assets/bin/cq components migrate --target <repo> --write
```

With `uvx`, replace `cq deploy` with `cq components migrate --target .` in the install command. Your
commands are kept: `.claude/commands/<name>.md` becomes `.agents/skills/<name>/SKILL.md`, still
`/<name>`, and a nested `/db:create` becomes `/db-create`. The move is staged, not committed. What the migration
does not move (`opsx/`, a file that is not `.md`) and what it cannot decide (a `CLAUDE.md` and an
`AGENTS.md` with different text) is named in the refusal, for you to settle first.

Pasting does not settle a file git ignores, such as a `.env` under `.claude/references/`: the migration
moves only what git tracks, and the remedy never stages an ignored file. The refusal names each one;
you track it in git yourself, if it holds nothing secret, or move it out of `.claude/`.

## Uninstall or reverse

Re-run deploy with a narrower `--modules` or `--harness` to drop part of the surface. To remove all
of it, see the plan first, then apply it:

```bash
.agents/quenching/bin/cq deploy --target . --remove          # the plan; exit 1 means there is something to remove
.agents/quenching/bin/cq deploy --target . --remove --write
```

The `uvx … cq deploy --target . --remove` form of the install command does the same. Never delete the
files by hand: the hooks in `.claude/settings.json` and the `quenching` server in `.mcp.json`,
`.codex/config.toml` and `opencode.json` would stay and point at nothing. `--remove` takes those out
and keeps your own entries.

What stays belongs to the repository: `/docs/`, your own skills, `.agents/quenching.json` (or the
legacy `.claude/quenching.json`), `AGENTS.md`, which still describes quenching until you edit it, and
any deployed file you edited, which the output names as `kept`. If this clone activated the shipped
git hooks, `git config core.hooksPath` prints `.agents/quenching/assets/githooks`: run
`git config --unset core.hooksPath`, or git silently skips your own `.git/hooks`.

If you need to undo an alignment, review the target's commits
and use its normal Git revert workflow. Removing the surface is not a rollback of data it already
wrote. For an upgrade regression, deploy the previous release tag again.

You have a real repository — a README that grew sideways, notes in three places, a `.claude/`
folder of one-off commands — and you want it on the canonical shape without losing anything it
already has. That is exactly what the aligns are for: **convergence over accommodation**, but
never convergence over your objection.

Every align runs the same loop:

```mermaid
flowchart LR
    A([probe]) -->|clean| Z([stop — a couple of tool calls])
    A -->|findings| B[read-only inventory]
    B --> C[ONE consolidated plan]
    C -->|your OK| D[apply]
    C -. declined .-> Z2([nothing written])
    D --> E[verify with the front's validator]
```

## Decide: one front, or the aligned set

| You want | Run | It converges |
| --- | --- | --- |
| Just the knowledge base | `/quenching-align knowledge` | `/docs/` into the OKF bundle, pulling in out-of-band content |
| Just the automation surface | `/quenching-align components` | `.claude/` onto one file per entry point, bodies audited |
| Just the design source | `/quenching-align design` | `/.design/` source, projections, and genres |
| Just the operations surface | `/quenching-align ops` | the declared root, router, registry and bounded structural drift |
| Just the verification surface | `/quenching-align proof` | the declared test gate, fixtures, layers and bounded structural drift |
| Just the toolchain surface | `/quenching-align toolchain` | manifests, locks, pins and tool configuration |
| Just the delivery surface | `/quenching-align delivery` | workflows, reachability, provenance and release shape |
| The whole repository | `/quenching-align` | all eight local aligned fronts and the `flows` check, dependency order, one nested OK |

!!! tip "Recommendation"
    Default to `/quenching-align` for the study target. The fronts feed each other — a spec's
    distillation is glossary work for the knowledge front; the design front's standards feed its
    projections; the automation front's registry is a listing the knowledge front indexes; the
    operations registry feeds the proof front's entry-point check; and proof resources can feed
    documentation listings. The conductor loops across these edges until nothing changes anywhere.
    Authorization nests one level: each front align inherits your OK and never re-asks, while a
    code-coupled rename and an irreversible close still gate on their own.

## Run it

1. Start from a **clean working tree** — the plan you are about to approve should be the only
   diff you end up reviewing.
2. Type `/quenching-align`. The probe runs each applicable front's own verifier first
   (`cq knowledge validate`, `cq design doctor`, `cq components doctor`/`lint`, `cq ops doctor`,
   `cq proof doctor`, `cq toolchain doctor`, `cq delivery doctor`); a clean front stops without ceremony. `ops` and `proof` are applicable
   when `.agents/quenching.json` (or the legacy `.claude/quenching.json`) declares `ops.opsRoot` or `proof.proofRoot`, or when their fixed conventional-root
   probes find an entry point or test module. Otherwise the report says *not applicable* and
   offers the declaration path without inventing a plan.
3. Read the ONE plan per drifted front. It names every move: which stray docs fold into which
   `/docs/` home, which `.claude/` files collapse onto one entry point, what
   `AGENTS.md` keeps versus what moves into the bundle.
4. Give (or decline) the OK. Anything whose blast radius reaches **product code** confirms on
   its own even inside the conducted run — one blanket OK never covers a code-coupled rename.

## What the operations and proof fronts add

The operations front reads `ops.opsRoot` and `ops.router` from `.agents/quenching.json` (or the legacy `.claude/quenching.json`), then probes before
it inventories. It may regenerate a stale registry and make bounded structural repairs; it never
arms a write-capable entry point, chooses an undeclared router, or drives judgement findings.
`/quenching-align status ops` is the read-only report, and `/quenching-components entrypoint-new` is the gated
minting path for one new Python entry point.

The proof front follows the same probe-first boundary over `proof.proofRoot`. It can make bounded gate
and fixture repairs, but it does not invent layers, choose the measured surface, install CI, run
the target suite, or raise a deferred floor. `/quenching-align status proof` reports those facts without
writing, while `/quenching-components layer-new` creates one named layer only after its own confirmation
and separately confirms any test migration.

When an applicable root exists without a declaration, treat that as adoption work: declare the
root and router in the target repository, then run the owning front align. A present but clean
front is **conformant**; a front excluded by scope or blocked by an earlier hard failure is
**skipped**; absence of both a declaration and a conventional signal is **not applicable**.

## What the knowledge front does beyond structure

The `docs` front is the one align with a real internal loop. After the structural pass it
offers, each on its own evidence: draining the project's Claude Code memory into the bundle,
thinning `AGENTS.md` into a thin pointer over `/docs/`, and backfilling the glossary —
looping to a fixpoint until a pass changes nothing.

??? note "What 'converged' looks like on disk"
    The same tree in every adopted repository (a repo without data simply gets no `catalog/`):
    a root `/docs/index.md` with `okf_version: "0.2"`, a fixed `glossary.md`, and the
    homes `standards/`, `concepts/`, `external/`, `documentation/`, `vision/`, `catalog/`.
    The full anatomy is in [The OKF bundle](../documentation/okf-bundle.md).

## Verify

```bash
cq=.agents/quenching/bin/cq
python3 $cq knowledge validate docs          # 0 error(s) is the gate, once /quenching-align knowledge created docs/
python3 $cq components doctor --json         # "ok": true
python3 $cq components lint --json           # zero error findings
```

The last two fronts answer only where they apply:

```bash
python3 $cq --root . ops doctor --json       # exit 0 is a clean operations front
python3 $cq --root . proof doctor --json     # exit 0 is a clean proof front
```

The default install (`core`) carries neither module, so there both exit 2 and say `not enabled`, with
the command that adds the module; that is not a failed adoption. With the module installed:

- `ops doctor` exits 2 until `.agents/quenching.json` declares `ops.opsRoot` and `ops.router`;
- `proof doctor` reads `proof.proofRoot`, `tests` by default, and exits 2 when that folder does not exist;
- exit 1 lists findings, such as no CI that runs the tests, for `/quenching-align ops` or
  `/quenching-align proof` to close.

Re-running an align after a green verify is cheap by design: the probe finds nothing and stops.

**Next:** with the shape in place, put real work through it —
[drive a spec from idea to merge](drive-a-spec.md).
