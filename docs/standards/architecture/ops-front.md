---
type: standard
title: Ops front
description: The target repository's current operations surface — one normalized router, its entry-point contract, lifecycle and finding vocabulary, verified by the shipped cq ops route
resource: .agents/quenching.json, quenching/assets/bin/quenching/common/config.py, quenching/assets/bin/quenching/ops/**
tags: [architecture, ops, automation, scripts, contract]
timestamp: 2026-08-31
audience: both
authority: current
source: spec 1065 (task 3.2) — the `ops` namespace and its shared-loader refusal boundary are implemented by the shipped cq ops route
maintainer: quenching
---

# Ops front

<!-- rules -->

The ops front is the operations surface a target repository converges toward. It gives routine
work a predictable outer interface while leaving domain logic in the packages that own it. The
front is both the contract for that surface and the shipped implementation boundary that checks
it.

## Mold adoption

The ops front adopts the common minimum from
[`front-mold.md`](front-mold.md). Its applicability signal is the `ops` namespace in the target's
`.agents/quenching.json`; its read model is `cq ops status`, and its verifier is `cq ops doctor`.
The align and status bodies cite the executor projection at
`quenching/references/front-align/mold.md`, while this front keeps the ops-specific
disposition map in `quenching/references/ops-align/bands.md`.

Ops retains its domain deltas: `opsRoot`, `router` and `registry` ownership, inventory and generated
registry freshness, lifecycle and entry-point reachability, typed exits, output channels and
preview-first write policy. Its `inventory`, `registry` and entry-point commands are extra route
verbs; they do not replace the common `doctor`/`status` floor or change the owners of `op-*`
findings.

## The canonical tree

An adopting repository declares one operations root. `scripts/` is a conventional example, not an
implicit default. The root holds the
normalized entry points and a generated registry; domain packages are grouped by domain, never by
the lifecycle action that happens to call them:

```text
scripts/
├── bootstrap
├── setup
├── update
├── check
├── test
├── deploy
├── registry.md       # generated entry-point inventory
├── <domain>/         # domain packages, not lifecycle folders
│   └── ...
└── _archive/         # entry points whose lifecycle has ended
    └── ...
```

The root may be declared elsewhere when the repository has a reason to do so, but the declaration
must be unambiguous. The generated registry names every reachable entry point, and `_archive/`
keeps retired entry points visible without presenting them as part of the active interface.

## Configuration home

The operations root, canonical router, and optional generated-registry path are owned by the `ops`
namespace in the target repository's `.agents/quenching.json`:

```json
{
  "ops": {
    "opsRoot": "scripts",
    "router": "pyproject.toml",
    "registry": "scripts/registry.md"
  }
}
```

`opsRoot` and `router` are paths relative to the repository root. Both declarations are required;
the optional `registry` path overrides the default `<opsRoot>/README.md` location. The ops tooling
reads all three through the shared configuration loader and refuses with `op-config-missing` when
either required declaration is absent. It never guesses `scripts/` or chooses among multiple
router files.

This repository does not adopt the ops front: it declares neither key, so `cq ops doctor` exits `2`
with `op-config-missing`. That is the expected, inconclusive answer, not a defect; `scripts/verify_repo.sh`
reports it as such and fails only on any other ops outcome.

Root-level `opsRoot`, `router`, or `registry` keys are legacy flat declarations. A configuration
that contains any of them, alone or alongside `ops`, is refused with `sp-config-unscoped` and exit
`2`; the refusal names each key and its destination namespace. The ops front never merges the two
shapes and never treats a flat declaration as an absent `ops` namespace.

## The generated registry

`registry.md` is the generated record of the operations inventory. The generator owns exactly the
block between these delimiters and preserves all text outside it:

```markdown
<!-- quenching-ops-registry-start -->
<!-- quenching-ops-registry-sha256 <64 lowercase hexadecimal digits> -->
...
<!-- quenching-ops-registry-end -->
```

The hash is SHA-256 over the UTF-8 bytes of the canonical JSON object containing `router` and
`entryPoints` from the inventory payload, serialized with sorted keys, compact separators, and no
trailing newline. Every path in that object is relative to the declared operations root, so the
digest is stable across checkouts. `op-registry-stale` compares this digest and the rows against a
fresh inventory; an absent registry is handled by `op-undocumented`, not by `op-registry-stale`.

Non-Python entry points remain registry rows with their path, invocation, and lifecycle. Their
`module` is `null`, their AST-derived fields are empty or false, and the verifier marks the AST
checks not applicable to them. The inventory does not execute or parse their contents.

## One router

An adopting repository declares **exactly one canonical router** for the normalized interface:

- a Python `[project.scripts]` console script;
- a `justfile`; or
- a `Taskfile.yml`.

The router maps the normalized names to the operations that implement them. A convenience wrapper
may call that router — for example, a `justfile` recipe may invoke an installed console command —
but a wrapper is not a second router and must not duplicate domain logic. The chosen declaration is
the source of truth for contributors, the generated registry, and the verifier.

## The entry-point contract

Every active entry point answers to the same seven rules. The `Kind` column is part of the contract:
it distinguishes what a verifier can decide from what the align can report but cannot prove without
running arbitrary target code.

| # | Rule | Kind |
| --- | --- | --- |
| 1 | Every entry point is reachable from the router and named by the generated registry. | checked |
| 2 | Root resolution, `sys.path`, and shared flags come from one bootstrap module. | checked |
| 3 | Exit codes are typed: `0` for success, `1` for findings, and `2` for misuse. | checked |
| 4 | Data goes to `stdout`, diagnostics to `stderr`, and `--json` puts only data on `stdout`. | checked |
| 5 | An entry point that writes outside the repository is preview-first, armed by an explicit flag, and never armed by editing its source. | checked |
| 6 | `--help` carries a usage example. The static description/epilog proxy is checked; the help text itself is prose for the align to report. | prose, with static proxy |
| 7 | Every entry point declares a lifecycle: `active` or `archived`. | checked |

The router is an outer interface, not a second home for implementation. Entry points may compose
domain packages, and the packages may be tested independently, but the normalized names and their
boundary behaviour remain stable.

## Disabled gates are findings

A verification call commented out inside an entry point is a finding, not a configuration. A
repository that wants a check off declares that state explicitly; it does not hide the call behind
`#`. The disabled call has no owner, date, or searchable declaration, so the verifier reports it as
`op-disabled-check`.

`op-disabled-check` is the only heuristic in this vocabulary and therefore ships at severity
`warn`; the other seven codes are structural checks and ship at `error`. The implementation knows
the measured inventory has 61 tracked modules (28 with a `__main__` block), but its target
false-positive rate is not available while the target's configuration blocks task 4.4. The `warn`
default is consequently provisional and makes no claim about a rate that was not measured. When
that measurement is available, any code firing on more than half the inventory must be re-derived
before it is retained as a contract check.

## Why a front and not a pillar

<!-- rationale -->

The distinction is owned by [`align-surface.md`](align-surface.md) §The aligned-front column and
[`align-surface.md`](align-surface.md) §The git pillar has no align, and the reason is structural: a front is a tree this plugin can converge toward and probe, while
the `git` pillar answers live questions about a target repository. The operations surface qualifies
as a front because its tree, router, registry, lifecycle, and entry-point contract give a verifier a
decidable target. It therefore earns its own alignment stages; it is not merely another `cq` axis
that reports the current state of a repository.

## How `op-disabled-check` is detected

The verifier detects a disabled gate with Python's `tokenize` module alongside its AST pass. It
looks for a `COMMENT` token whose text, after the leading `#` is removed, parses as a Python call
expression, and whose indentation places it inside a function the AST has already identified as
part of the entry point's control flow. This pairing catches a call hidden from the AST without
mistaking an explanatory comment for a disabled check. The mechanism is published because the
finding must be reviewable, and it follows the measured target's existing `tokenize` plus AST
technique rather than relying on an unpublished heuristic.

## The shipped implementation

The bundled `cq ops` route implements this contract and keeps the operations surface measurable:

| Surface | Implementation |
| --- | --- |
| Axis and route | `cq ops` exposes `inventory`, `doctor`, `status`, and `registry` under one operations namespace. |
| Inventory | `cq ops inventory` reads the declared root, router, entry points, lifecycle and write-policy facts. |
| Verification | `cq ops doctor --json` runs the static checks and emits typed findings with the contract's exit codes. |
| Registry | `cq ops registry --check` proves freshness; `cq ops registry --write` regenerates only the owned registry block. |
| Reader view | `cq ops status` reports configuration, packages, lifecycle, findings by band and registry freshness without writing. |

The route, inventory model, registry generator and verifier live in the bundled `quenching.ops`
package. The align and status command bodies consume the same route and keep judgment findings in
the report; they do not create a second operations implementation.

## Finding vocabulary

The verifier and the align use these ten codes. Their names are stable so a target can fix a
finding without translating a private vocabulary invented by one implementation:

| Code | Meaning | Severity |
| --- | --- | --- |
| `op-undocumented` | An active entry point exists but is not named by the generated registry. | `error` |
| `op-registry-stale` | The generated registry does not match the entry points reachable from the router. | `error` |
| `op-adhoc-root` | An entry point resolves the repository root through an undeclared path calculation instead of the shared bootstrap module. | `error` |
| `op-untyped-exit` | An entry point returns an untyped or otherwise non-contractual exit status. | `error` |
| `op-unarmed-write` | An operation writes outside the repository without preview-first behaviour and an explicit arming flag. | `error` |
| `op-disabled-check` | A verification call is commented out inside an entry point's control flow. | `warn` |
| `op-orphan` | An entry point is present in the operations tree but is not reachable from the canonical router. | `error` |
| `op-no-router` | The repository has no single declared router for its normalized operations surface. | `error` |
| `op-registry-malformed` | The registry file is unreadable as a registry: its generated zone is duplicated or has unpaired markers, or the file is not valid UTF-8. | `error` |
| `op-unreadable-script` | A Python entry point cannot be read or parsed, so no other check analysed it. A BOM and a coding cookie are read as Python reads them. | `error` |

**What arms a write, and where it lands**, for `op-unarmed-write`. Besides the known flag names, a
`store_true` flag the script tests with `if not args.<flag>:` to return, raise or exit: preview by
default, whatever the flag is called. That guard is silent only over a write it clearly covers: after
it where it stands directly in the module or function, or in a module function called nowhere but in
such places. A guarded script with any other write outside is in the grouped warning, neither an error
nor silent. Each write call is judged by its receiver, and a local name by what its own function, or
an enclosing one, gives it. What lives in the script (`sys.*`, a container or hash it builds, a local
file it opens, a process's pipes, the answer of an HTTP handler) is silent. A client, session, cursor,
connection, volume, spark or HTTP library object, or a remote path, is one `error` per file when the
script has no guard. Anything else, and any file that starts a process through `os`, `subprocess` or
asyncio, since a command line tool can write remotely, is one `warn` for the whole repository with the
count and the paths.
