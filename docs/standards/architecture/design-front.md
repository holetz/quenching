---
type: standard
title: Design front
description: The single DTCG source, its portable and editorial projections, explicit arbitration with Impeccable, and the boundary between web and non-web drift
resource: quenching/assets/bin/quenching/design/**, quenching/assets/design/**, quenching/skills/**
tags: [architecture, design, dtcg, impeccable, projections]
timestamp: 2026-12-24
audience: both
authority: current
source: design-front architecture proposal revision 2, confirmed by the implementation and quenching/tests/test_design.py
maintainer: quenching
---

# Design front

<!-- rules -->

The design front keeps values, judgment, and artifacts in separate layers without duplicating
authority. It is a quenching front; Impeccable is an optional consumer and remains the owner of
screen craft.

## Mold adoption

The design front adopts the common minimum from
[`front-mold.md`](front-mold.md). Its applicability signal is the presence of the DTCG source at
`/.design/tokens.json`; its read model is `cq design status`; its verifier is `cq design doctor`,
with `cq design build --check` proving generated identity. The align and status bodies cite the
executor projection at `quenching/references/front-align/mold.md` and the design
disposition map at `quenching/references/design-align/bands.md`.

Design's permitted deltas are the DTCG source/projection graph, explicit source arbitration with
an optional Impeccable proposal, web versus non-web drift, asset and font evidence, contrast policy,
and genre rendering. The design route keeps its extra `build`, `import`, `genre` and `render` verbs;
they do not weaken the common `doctor`/`status` floor. The bands map records that design currently
has no safe structural finding: source, visual, asset and projection choices remain with the
owner rather than being disguised as mechanical repairs.

## One source, three output classes

`/.design/tokens.json` is a DTCG 2025.10 document. Quenching-specific values occupy only the
`org.quenching` extension; free-form component properties do not pretend to be tokens of a
`string` type that DTCG does not have ([model.py](../../../quenching/assets/bin/quenching/design/model.py)).

`cq design build` projects this source into three classes:

| Class | Artifacts | Authority |
| --- | --- | --- |
| Interoperability | `PRODUCT.md`, `DESIGN.md`, `.impeccable/design.json` | complete derivatives for external consumers |
| Editorial | `MEDIUM.md` and genre-rendered instances | contracts and medium-specific outputs |
| Internal adapters | `tokens.css`, `tokens.typ`, `tokens.py`, `brand-api.md` | values from the same DTCG graph at runtime |

The executable list and in-memory calculation live in
[build.py](../../../quenching/assets/bin/quenching/design/build.py):70. A pointer is not a
valid projection because consumers read the artifact's content.

`tokens.typ` projects each color the Typst language expresses — `srgb`, `srgb-linear`, `hsl`,
`oklab` and `oklch` — as a Typst color constructor, `alpha` included, so a template can consume the
token as `fill:` or `stroke:`. A color space Typst has no constructor for keeps the portable CSS
string; the adapter never converts wide-gamut color on its own.

## The portable boundary is deliberately lossy

`DESIGN.md` emits only `colors`, `typography`, `rounded`, `spacing`, and components limited to
eight properties — the closed set is in
[model.py](../../../quenching/assets/bin/quenching/design/model.py):29. Motion, shadows,
breakpoints, ramps, and complete snippets stay in DTCG and sidecar schema 2. An import never
removes DTCG tokens or components omitted by the projection, an empty `components` map included; it
starts from what the source has, updates what `DESIGN.md` cites and names the rest as retained. A
color is compared as the projection prints it (hex precision), so an untouched project imports
nothing.

`PRODUCT.md` comes from canonical headings in the OKF homes. `## Platform` must be the plain value
`web`, `ios`, `android`, or `adaptive`; the generator refuses to infer it. The three portable
artifacts are created at the root, the location shared by context searches and the Impeccable 4.1.2
detector.

## Two directions, one human choice

An `DESIGN.md` written by `/impeccable document` is a proposed change. `cq design import` folds its
portable subset into `tokens.json`; `cq design build` makes the current source win. The doctor
reports byte-level divergence and does not choose taste — the fold implementation is in
[importer.py](../../../quenching/assets/bin/quenching/design/importer.py):27.

The GENERATED header declares provenance, not arbitration. `build`, `genre new` and `align` refuse,
before writing any output, when a destination exists, has some non-blank text, differs from what
they would write and carries no generated mark (a first `align`, with nothing to compare yet, blocks
on every non-blank unmarked one); the refusal names each file and the ways out
([build.py](../../../quenching/assets/bin/quenching/design/build.py), `persons_outputs`). The mark is
the opening comment in its first lines, so a file an older version wrote is still regenerated, and a
marked file edited by hand is overwritten (the source wins). `.impeccable/design.json` is JSON with
no mark, and a person writes it through `/impeccable document`: it is a person's only when a
non-blank `DESIGN.md` without the mark stands beside it.

Only `align` gives up an unmarked file, on the person's word: `--design-winner` for `DESIGN.md` and
the sidecar, `--product-reviewed` (or `--product-json`) for `PRODUCT.md`. An `import` leaves
`DESIGN.md` unmarked, so the rebuild after it is `align --write --design-winner build`. A first
align preserves an external `DESIGN.md` until it creates and imports the source; only then does it
build the projections ([align.py](../../../quenching/assets/bin/quenching/design/align.py)).

## Verification split by competence

`cq design doctor` decides source validity, generated identity, orphaned assets, and repeated
literals in non-web primitives ([doctor.py](../../../quenching/assets/bin/quenching/design/doctor.py):21).
The Impeccable detector decides web drift in color, font, radius, and size when installed. Its
absence never fails the build or becomes an invented green result.

## One genre, N destinations

On Windows, write a genre's `engine` at the top of the repository as `./engine.cmd`: a bare name is looked for in `PATH` alone (inside a git hook or `shared.dispatch.bodies`, `.\engine`). A contract under `/.design/genres/` declares fields, registry, and media. `cq design render` applies
the same tokens to HTML or Typst; PDF is a compilation of the Typst projection, not a second
template. The two operations and their gates live in
[genre.py](../../../quenching/assets/bin/quenching/design/genre.py):23. Button, input,
navigation, chip, and card form the interoperable vocabulary; eyebrow, rule, and frame are the
editorial extension of the brand pack.

## Alignment order

The `/align` root command conducts `/docs/` → `/.design/` → `.claude/`. Design comes after knowledge
because it projects product truth and installs standards; it comes before components because the
consolidated report must describe the final surface. The deterministic entry point for the new
pillar is in
[cq](../../../quenching/assets/bin/cq):66.
