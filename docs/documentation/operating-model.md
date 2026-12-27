---
type: documentation
title: The operating model
description: The map the whole plugin fits on — eight local fronts, the specs axis, the read-only security and git pillars, and conductor-shaped commands that never reimplement what they conduct.
resource: quenching/README.md
tags:
  - documentation
  - architecture
timestamp: 2026-12-26
audience: both
authority: current
source: quenching/README.md §The seven fronts, the non-converging axes, and the one align per front, §The 58 commands; docs/standards/architecture/align-surface.md §Conductor order and dependency edges
maintainer: Israel Holetz
---

# The operating model

**If you remember one thing, make it this: every local front has exactly ONE align, and every align
probes before it plans.** The rest of the plugin's command surface hangs off that
sentence.

A repository has eight local surfaces where drift accumulates, and quenching gives each one a
*front*: a namespace of commands. The `specs` axis has no local tree, while
`security` and `git` are **pillars** rather than fronts — they answer live questions without
owning a tree that an align converges. `flows` is the check over `git` and `specs`: it compares how the
target branches, checks, releases and tracks work with what quenching recommends, and owns no tree
either.

```mermaid
flowchart TD
    ALL["/quenching-align — one OK, eight local fronts"]
    ALL -->|conducts first| K["knowledge front<br/>/docs/ OKF bundle"]
    K -->|dependency| D["design front<br/>/.design/ DTCG source"]
    D -->|dependency| C["components front<br/>.claude/ surface"]
    C -->|dependency| O["ops front<br/>operations surface"]
    O -->|dependency| P["proof front<br/>verification surface"]
    P -->|dependency| T["toolchain front<br/>manifests · locks · pins"]
    T -->|dependency| V["delivery front<br/>workflow · release reachability"]
    V -->|dependency| L["opensource front<br/>license · community"]
    L -->|dependency| W["flows check<br/>git · release · specs"]
    S["specs axis<br/>quenching branch · optional tracker cards"]
    K -.->|"distillation → glossary work"| S
    C -.->|"registry → bundle listing"| K
    O -.->|"inventory → proof coverage"| P
    O -.->|"registry → bundle listing"| K
    P -.->|"gate evidence → bundle listing"| K
    T -.->|"runtime evidence"| V
    X["security pillar — read-only questions"] -.->|"audits evidence"| T
    X -.->|"audits permissions"| V
    G["git pillar — no align, no tree"] ---|serves isolation & merges| S
```

| Node | Namespace | Converges | Deep dive |
| --- | --- | --- | --- |
| knowledge front | `/quenching-knowledge-*` | the `/docs/` OKF bundle | [The OKF bundle](okf-bundle.md) |
| specs axis | `/quenching-specs-*` | specs on the `quenching` branch; no local tree | [The spec lifecycle](spec-lifecycle.md) |
| design front | `/quenching-align design` | the `/.design/` DTCG source and projections | [command catalog](../project/commands.md#the-design-front) |
| components front | `/quenching-components-*` | the `.claude/` automation surface | [command catalog](../project/commands.md#the-components-front) |
| ops front | `/quenching-align ops` | the target repository's operations surface | [command catalog](../project/commands.md#the-ops-front) |
| proof front | `/quenching-align proof` | the target repository's verification surface | [command catalog](../project/commands.md#the-proof-front) |
| toolchain front | `/quenching-align toolchain` | the target repository's manifests, locks, pins and tool configuration | [toolchain align](../../quenching/references/toolchain-align/align.md) |
| delivery front | `/quenching-align delivery` | the target repository's workflow and release reachability | [delivery align](../../quenching/references/delivery-align/align.md) |
| security pillar | `/quenching-align status security` | nothing — read-only security questions | [security status](../../quenching/references/security-align/status.md) |
| git pillar | `/quenching-git-*` | nothing — answers, never converges | [command catalog](../project/commands.md#the-git-pillar) |

## Probe-first: the interface

Every local align opens by running its front's own verifier — `cq knowledge validate`,
`cq design doctor`, `cq components doctor`/`lint`, `cq ops doctor`, `cq proof doctor`,
`cq toolchain doctor`, `cq delivery doctor` — and **stops when it finds nothing**: no
inventory, no plan, no confirmation, a couple of tool calls total. Only a drifted front pays
for the full loop: one read-only inventory → ONE consolidated plan → one OK → apply → verify.

This is why re-running an align is always safe and nearly free, and why the status commands
(`/quenching-knowledge status`, `/quenching-align status design`, `/quenching-specs status`,
`/quenching-align status toolchain`, `/quenching-align status delivery`, `/quenching-align status security`) are
honest dry runs: they report in the same finding vocabulary the align would act on.

## Conductors conduct; they never reimplement

The conductor-shaped commands are bound by the same rule — **every write is made by the command
that owns it**:

- `/quenching-align` conducts the eight local fronts, then `flows`, in dependency order on one OK. Authorization
  nests one level: each front align inherits the OK and never re-asks — while anything touching
  product code, every irreversible close and most changes of `flows` still gate on their own.
- The `specs` axis has no conductor: capture, definition, execution and close are
  separate commands, each with its own authorization and verification contract.

## Why one interface everywhere

The bet is compounding familiarity. Learn the loop once — probe, inventory, one plan, one OK,
apply, verify — and you can predict every command you have not read yet: what it will show you
before it writes, when it will stop and ask, and what proves it worked. For an agent the same
predictability is machine-checkable: uniform `--json`, exit codes `0` ok · `1` findings ·
`2` refusal, and findings always named with the command that owns the fix.

## TL;DR for agents

!!! abstract "TL;DR for agents"
    - Map: local fronts `knowledge` · `design` · `components` · `ops` · `proof` · `toolchain` · `delivery`, plus
      `specs`; `security` and `git` are pillars with no align; `/quenching-align` conducts the seven
      local fronts; the specs axis has no conductor.
    - Interface: probe (front verifier) → read-only inventory → ONE plan → one OK → apply →
      verify; clean probe ⇒ stop.
    - Ownership: conductors never write; every write belongs to the owning command; product-code
      blast radius and irreversible closes always confirm individually.

**Next:** the tree those aligns install is [The OKF bundle](okf-bundle.md); the front with the
richest lifecycle is [The spec lifecycle](spec-lifecycle.md).
