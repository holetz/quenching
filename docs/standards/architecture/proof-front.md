---
type: standard
title: Proof front
description: The target repository's canonical verification surface — layered tests, explicit fixture reach, measured source roots, a coverage ratchet, order evidence and a CI gate
resource: .agents/quenching.json, quenching/assets/bin/quenching/common/config.py, quenching/assets/bin/quenching/proof/**, quenching/references/proof-align/target-structure.md, quenching/references/proof-align/layer-contract.md, quenching/references/proof-align/gate-contract.md
tags: [architecture, proof, tests, coverage, verification]
timestamp: 2026-12-26
audience: both
authority: current
source: spec 1065 (task 3.3) — the `proof` namespace and its shared-loader refusal boundary are implemented by the shipped cq proof route
maintainer: quenching
---

# Proof front

The proof front is the verification surface a target repository converges toward. It makes the
suite's layers, fixtures, measured source roots, order evidence and CI gate explicit without
dictating which tests a product must have. The front is a contract for evidence, not a promise
that every adopting repository already has every layer.

<!-- rules -->

## Mold adoption

The proof front adopts the common minimum from
[`front-mold.md`](front-mold.md). Its applicability signal is the `proof` namespace in the
target's `.agents/quenching.json`; its read model is `cq proof status`, and its verifier is
`cq proof doctor`. The align and status bodies cite the executor projection at
`quenching/references/front-align/mold.md`, while this front keeps proof-specific
disposition in `quenching/references/proof-align/bands.md`.

Proof retains its domain deltas: layer meaning and derived markers, fixture reach, measured roots,
exclusions and ratchet floors, CI invocation and order evidence. Inventory, readme and ratchet are
extra route verbs; they do not replace the common `doctor`/`status` floor. The proof align and status
never run a target suite, and `pf-*` findings keep their existing structural or judgement owners.

## The canonical tree

An adopting repository has one proof root, `tests/` by default. The root owns the suite's entry
contract and its generated index; layer directories own the tests and their derived markers:

```text
tests/
├── README.md             # generated proof-front index and declared scope
├── conftest.py           # thin bootstrap only
├── fixtures/             # shared fixtures used by more than one test module
├── unit/                 # isolated functions and classes
├── contract/             # repository-facing interfaces and schemas
├── data/                 # optional; only when the repo declares a data layer
└── integration/          # sessions, services and external boundaries
```

The names `unit`, `contract`, `data` and `integration` are the recommended layer vocabulary. A
repository may use another layer name when its proof standard declares the meaning and the
directory projects one stable marker. `data/` is conditional: a repository that declares no data
transformation or data-product boundary does not create an empty data layer merely to satisfy the
tree.

The target-structure, layer and gate details are self-contained in the proof-front references:

- [target structure](../../../quenching/references/proof-align/target-structure.md)
  owns the tree, root and bootstrap shape;
- [layer contract](../../../quenching/references/proof-align/layer-contract.md)
  owns layer meaning, derived markers and fixture reach;
- [gate contract](../../../quenching/references/proof-align/gate-contract.md)
  owns measured surfaces, floors, order evidence, run cost, CI and entry-point proof.

## Configuration home

The proof declarations are owned by the `proof` namespace in the target repository's single
configuration home, `.agents/quenching.json` (or the legacy `.claude/quenching.json`):

```json
{
  "proof": {
    "proofRoot": "tests",
    "layers": {},
    "measuredRoots": ["src"],
    "proofExclusions": [],
    "ratchetPath": null,
    "orderProof": null,
    "cost": {
      "tempRoot": "isolated",
      "workers": "auto",
      "scopes": {"task": "…", "close": "…", "ci": "…"}
    }
  }
}
```

`proofRoot`, `layers`, `measuredRoots`, `proofExclusions`, `ratchetPath`, `orderProof` and `cost` are paths and
declarations owned by this front. The shared loader discovers and parses the envelope; the proof
adapter resolves these values relative to the repository root and applies the defaults and shape
rules defined below. No proof declaration is read from the `ops` or `specs` namespace.

`cost` is the run's declared price: `tempRoot` is `isolated` or `system`, `workers` is `auto` or a
positive integer, `scopes` names the `task`, `close` and `ci` commands, and `rerun` the command that
repeats only what failed. Every key is optional,
and an absent key other than `rerun` is reported (`pf-cost-undeclared`) instead of being defaulted into a pass; a value
of the wrong shape is a `pf-config-invalid` refusal, so a typo cannot read back as an honest
declaration. The standard that states the rules is
[test-cost.md](../ci-cd/test-cost.md).

Root-level copies of these keys are legacy flat declarations. A configuration that contains one,
alone or alongside `proof`, is refused with `sp-config-unscoped` and exit `2`; the refusal names
each key and its destination namespace. The proof front never merges the two shapes or treats a
flat `proofRoot` as an absent namespace.

## Layers and derived markers

Every test belongs to one layer directory. Its runner marker is derived from that directory during
collection; authors do not apply a second, hand-written layer marker. A test that genuinely spans
boundaries belongs to the narrowest contract that can state its assertion, while the wider reach
of its fixtures is declared separately.

The layer contract distinguishes four concerns:

1. **Classification:** the directory says what kind of evidence the test supplies.
2. **Projection:** collection derives the marker from the directory, so the directory and marker
   cannot silently disagree.
3. **Fixture ownership:** a fixture used by one module stays there; a fixture reused by multiple
   modules belongs in `tests/fixtures/` with its reach recorded.
4. **Data conditionality:** a `data/` layer is present only when the repository declares a data
   boundary; its absence is not a defect for a repository without one.

The layer contract defines `pf-unlayered`, `pf-unmarked`, `pf-loose-fixture` and
`pf-fat-conftest`. This standard names the codes and their owner; it does not duplicate their
finding logic.

The `data` layer is therefore **recommended when declared, never mandatory by the plugin**. The
repository's own source and product boundaries decide whether data transformations are a distinct
kind of evidence. A target that declares that boundary may not silently omit the layer; a target
that does not declare it does not create an empty directory for symmetry.

The generated `tests/README.md` is checked separately from the layer contract. When at least one
layer is declared, `cq proof doctor` emits `pf-readme-stale` if the README block is absent or no
longer matches the inventory; a target with no declared layers has no layer listing to keep fresh.

## Doctor and inventory report size

The JSON of `cq proof doctor` opens with `ok`, `errors`, `warnings`, `omitted`, `gate` and
`findings`. Its lists are cut to keep it under 50,000 compact characters, below the MCP server's
60,000-character guard. `gate` and the other fixed fields are never cut, so a target whose `gate`
alone passes the guard still gets a truncated answer, with the totals, `omitted` and `hint` readable
at its start; the lists are then read with `--detail`, whose pages carry no `gate`. `errors` and `warnings` count every finding, shown or not. `cq proof inventory` follows the
same rules without a verdict or findings: it opens with `omitted` and `gate`.

- Test modules come as `testModulesByLayer`, a count per layer.
- `ci` takes its room before `fixtures` and `conftests`, which grow with the suite.
- A list that does not fit loses its tail; `omitted` counts the items left out per list and `hint`
  names the call that reads them.
- `--detail <list> --offset <n>` (`detail` and `offset` over MCP) returns one page of one list, with
  its own `omitted` and `hint`. A consumer has the whole of a list only when `omitted` does not name it.

## Fixture reach

Every shared fixture declares the furthest state it may touch. The closed enumeration is:

| Reach | Meaning |
| --- | --- |
| `nothing` | Pure values or factories; no repository, process or service state. |
| `tree` | Filesystem state inside the test tree or a temporary checkout. |
| `session` | A process, database session, Spark session or equivalent runtime. |
| `workspace` | A shared external workspace, service, catalog or other environment boundary. |
| `custom:<reason>` | An explicit escape whose reason is reported and not graded by the default gate. |

`custom:<reason>` is an escape valve, not a fifth inferred class. A verifier reports it so a human
can decide whether a new reach is warranted; it does not award or remove proof credit on its own.

## The measured surface

The proof front declares which source roots are measured by the suite. Coverage, floor and ratchet
claims apply to that declared set only; an unmeasured product surface cannot borrow the suite's
coverage number. The generated `tests/README.md` records the roots and the command that measures
them.

A **coverage ratchet** is monotonic per source root: after a successful gate, the recorded floor
may rise to the measured value but may never fall. The front does not impose a universal
percentage. A repository with no meaningful measurable source root records that decision and its
reason rather than publishing an empty green number.

Unless `.agents/quenching.json` declares `proof.ratchetPath`, the floor lives at
`<proofRoot>/../.coverage-floor.json` — `/.coverage-floor.json` for the default `tests/` root.
An explicit path is resolved from the repository root and is the only override; the verifier never
searches for a convenient floor file.

## Resolved implementation decisions

The verifier discovers candidate product surfaces from the repository's top-level source
directories, excluding the proof root, hidden/tooling directories and the explicit
`proof.proofExclusions` list. It does not substitute the package metadata for that inventory: a package
declaration describes what a build imports, while the proof front must also expose shipped source
trees that coverage could silently omit. `measuredRoots` is the target's explicit declaration of
which of those candidates the gate measures, and coverage configuration is checked against it.

A project that does not use pytest is read, not refused. The inventory names its `runner`:
`pytest`, `unittest`, or `other` when there is no pytest configuration, no Python test under the
proof root, a manifest of another language at the repository root and no pytest file elsewhere (a
`conftest.py`, or a test module importing pytest). A check that reads something
only Python or pytest has answers `not-applicable` once, under `conditional`, and raises no finding:
`pf-unmarked` outside pytest, and `pf-empty-layer` and `pf-untested-entrypoint` for `other`, whose
tests the front does not inventory.

A CI line is the gate when it runs the declared `cost.scopes.ci` command or a known test runner of
the project's language. Where the `runner` is `pytest` or `unittest`, only Python runners count, and
only Python flags prove order: another language's runner is noted and is never the gate. Where it is
`other`, every known runner and flag counts. With CI definitions and no such line, the front cannot tell: `conditional` says
`undetermined` and no `pf-no-ci` is raised. `pf-no-ci` is an error when no CI definition exists.

Order proof is read from a randomizing flag in a CI definition that runs the gate. Where no flag can
be read, `proof.orderProof` declares in a sentence how order independence is proven.

## Gate rules

The verification gate carries six rules:

1. The measured surface is declared and every floor names the source root it protects.
2. The suite runs all declared layers; an empty declared layer is reported, while a conditional
   layer that the repository does not claim is omitted.
3. The gate does not stop at the first failure; it emits the evidence needed to repair the suite
   as a whole.
4. Order independence is exercised with randomized or otherwise declared ordering evidence, not
   assumed from one serial run.
5. CI runs the same proof contract and the active operations entry points that the repository
   presents as part of its interface have an explicit test or an explicit not-applicable record.
6. The gate is cheap without being narrower: the run declares its temp root, its worker count and
   the scope of each tier, and a narrow local scope never replaces CI.

The gate contract defines `pf-unmeasured-surface`, `pf-no-floor`, `pf-stop-first`,
`pf-order-unproven`, `pf-no-ci`, `pf-cost-undeclared`, `pf-temp-shared`, `pf-scope-wide` and the
conditional `pf-untested-entrypoint`. The layer contract
owns `pf-empty-layer` because its severity depends on whether the target declared the layer as
required evidence.

The resolution is declaration-sensitive rather than time-sensitive: `pf-empty-layer` is an error
only for a layer whose declaration is complete and explicitly carries `required: true`. A newly
minted layer defaults to `required: false`, so its intentional empty state is reported in the
README and mint report but does not masquerade as a failed proof gate. The owner may promote it to
required after its tests are in place; the next doctor run then enforces the promise.

## The run of a declared scope

`cq proof run <task|close|ci> [target]` is the one place where the front executes a target's command.
The doctor, the inventory, the status and the align never do.

- **The command is the project's own**, read from the repository's configuration file alone: a scope in
  the user or the local layer does not run.
- **It runs with no shell.** Leading `NAME=value` words become environment; an unquoted operator,
  expansion or glob is refused, because an operator can hide a red step. A project that wants a shell
  declares `bash -c '…'`. The `task` target fills the declared slot as one word;
  a slot inside a script takes only a plain target, with nothing a shell would interpret. A slot that
  is the whole script a shell takes by `-c`, however the option is written, is refused for any target.
- **A record is written only by the run that made it**, for `close` and `ci`, in
  `.quenching/gate/record.json`: the commit, the scope and the exit observed. No argument carries an
  exit code. A tree that was not clean before or after, a commit that moved, a killed or interrupted
  command: no record, and the older one is gone.
- **What it proves.** `ci` is recorded as `full` and proves any merge. `close` is recorded as
  `affected` and proves only a merge into the integration branch. `task` records nothing.
- **A gate that writes its own record only narrows this one**: a scope it says was smaller stays
  smaller, and its red stays red.
- **The output** goes whole to `.quenching/gate/<scope>.log`; the verb prints its end, and after a red
  run the declared `rerun` command, which it never runs.
- **The temporary root** is a directory of the run, on a RAM disk that has room and allows execution,
  else the system's; `tempRoot: system` leaves the environment alone, and `QUENCHING_TEST_TMPDIR`
  names another place.
- **It has no MCP tool**, and a generated grant holds it only where the source grant names it.

The record prevents a mistake and not a forgery. It does not see a file git ignores, nor a gate
hidden behind `npm test` or `make`: the audit of a branch compares the declared `close` and `ci`
commands and the scripts they name with the base's, and not what those scripts call.

## Finding ownership

The proof vocabulary is stable across target repositories. Each code has one owning reference so
the standard remains a map rather than a second checker specification:

| Codes | Owner |
| --- | --- |
| `pf-unlayered`, `pf-unmarked`, `pf-loose-fixture`, `pf-fat-conftest` | layer contract |
| `pf-unmeasured-surface`, `pf-no-floor`, `pf-stop-first`, `pf-order-unproven`, `pf-no-ci`, `pf-untested-entrypoint` | gate contract |
| `pf-readme-stale` | proof README generator |

The gate treats `pf-untested-entrypoint` as conditional on the target declaring an operations
front. A repository without that front records the condition as not applicable; it does not create
a synthetic operations test to make the proof count look complete.

**What counts as evidence** is read from the Python files under the proof root, and from nothing that
runs: an import of the module under a package root the project declares (setuptools `package-dir` and
`where`, pytest `pythonpath`); a string with its dotted name, its path, its file name when unique
among the entry points, or its console script; its name given to a loader or to a function of the
tests that calls one. A name only mentioned in a string is doubt: those entry points are one warning
with the count, never one error each. So are all the entry points left without evidence when a test
loads a module by a name no literal spells, since it may reach any of them. A load from a temporary place the test fills is not one, and a load
over a literal list is evidence for the modules it names.

## Why the name is `proof` and not `tests`

`tests` names an implementation location; `proof` names the evidence the location is responsible
for producing. The distinction follows the one-axis naming test in
[command-surface.md](../naming/command-surface.md): this front owns a kind of repository evidence,
not every file that happens to end in `_test` or `test_`. A target may keep compatibility paths or
additional test tools, but the proof front gives the evidence a stable contract and a name that can
be used by aligners, CI and documentation without pretending that a directory alone proves
anything.

## Why layers are declared rather than files imposed

The front declares layer meanings and gate evidence; it does not impose a file list on a target
whose product boundaries are different. This is the same scope boundary that
[align-surface.md](align-surface.md) applies to every local front: the align converges artifacts
that have an applicable contract and reports source gaps, but it does not invent a capability to
make a count look complete. A layer is consequently required only when the repository claims that
kind of evidence, while a declared layer must have a readable meaning and a non-empty proof plan.

## Boundary with the rest of the plugin

The proof front owns the target repository's test evidence. The aligned-front column and the
probe-before-inventory rule are owned by
[align-surface.md](align-surface.md); command naming and invocation are owned by the command
surface standard. The proof front may test those surfaces, but it does not re-home their contracts
or become a second automation router.

<!-- rationale -->

The target tree is a recommendation with explicit conditionality because a layer is useful only
when it names a kind of evidence the repository actually produces. A directory without a meaning
is ceremony, and an empty required directory teaches a verifier to reward shape instead of proof.

Derived markers keep the two ways of naming a layer from drifting. Fixture reach is separate because
the same test layer can use a pure value, a temporary tree or a shared workspace; putting that
dimension into the layer name would multiply directories without making isolation clearer.

The measured-surface and ratchet rules prevent a percentage from becoming a portable claim detached
from the code it measures. Order and CI rules complete the evidence boundary: a suite that passes
only in one file order or only on a developer machine has not proved the interface it advertises.

The front follows the architecture principle in [align-surface.md](align-surface.md): one local
front has one owner and one probe. It therefore exposes proof as a target tree and gate while
leaving the conductors that invoke it to their own command contracts.
