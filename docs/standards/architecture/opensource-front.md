---
type: standard
title: Opensource front
description: The target repository's license, community and governance artifacts, written only from pinned templates through cq opensource apply, and the read-only aggregate of every owner's open source catalog answers into a conservative baseline level with stable os-* findings
resource: quenching/skills/**, quenching/assets/bin/quenching/opensource/**, quenching/assets/opensource/templates/**, quenching/references/opensource-align/**
tags: [architecture, opensource, governance, community, license]
timestamp: 2026-12-19
audience: both
authority: current
source: spec 1637 (epic 1627) — route, aggregate, level, apply and template sha256 proved by test_opensource_front.py; module resolution measured with the nine principal modules on PATH; spec 2160 (install only by deploy); spec 1965 (showcase advisories, proved by test_opensource_front.py ShowcaseTest); spec 2621 (os-readme-visual-missing, the guide field and the README story guide, proved by ShowcaseTest)
maintainer: quenching
---

# Opensource front

The opensource front is the repository surface that carries a project's license, contribution
process, code of conduct, support and governance text, code owners, issue and pull request
templates, citation and funding files. It is the eighth local front: it converges a tree of
artifacts it owns, and it reports — never re-measures — the open source catalog controls the other
fronts own.

<!-- rules -->

## Mold adoption and name

The front adopts the common minimum from [`front-mold.md`](front-mold.md): a stable `doctor` and
`status`, typed exits (0 clean, 1 findings, 2 refusal) and one disposition band per code, mapped in
`quenching/references/opensource-align/bands.md`. Its name is `opensource` and its
finding prefix `os-` is reserved to it. New open source questions land in this front; the
`security`, `delivery`, `toolchain` and `proof` fronts keep only the catalog answers they already
own.

## The route

`cq opensource` has three verbs:

| Verb | Writes | Answers |
| --- | --- | --- |
| `status` | nothing | every owner's catalog block, the baseline level, the artifact rows, findings and advisories |
| `doctor` | nothing | `status` plus applicability and template integrity |
| `apply --artifact <name> [--var k=v]... [--dry-run]` | one artifact | the written target, its source template and the placeholders substituted |

## The aggregate never measures

`status` calls `owner_controls(owner, root)` for every owner `controls.json` declares — the same
function each owning front already embeds — and only assembles the result. It never calls another
front's CLI, so a disabled module cannot take the aggregate down, and it never adds a probe for a
control another owner holds. A requirement of another owner appears in that owner's block with the
command that closes it, never as an `os-*` finding. `present` is candidate evidence, never
conformance.

## The baseline level is conservative

For each level N, the active, non-optional requirements whose `levels` carry N decide its state:
all `present` → `met`; any `missing` → `unmet`; no `missing` but any `not-measured` or `refused` →
`unknown`. The attained level is the largest N such that levels 1..N are all `met`, else 0, and
each level lists its `blocking` requirement ids. A requirement only a provider answers stays
`not-measured`, so the level is `unknown` rather than rounded up until a provider probe exists.

## Findings and applicability

Exit 1 only when a non-optional control the catalog gives to `opensource` has a `missing`
requirement. An optional control and an artifact no control names produce an `info` advisory that
never changes the exit code. `doctor` reports `applicable` when the root carries a `LICENSE*` or
`COPYING*` file or `shared.profiles.installed` names `opensource`, and `not-applicable` otherwise;
the root conductor reports and skips a `not-applicable` front, while
`/quenching-align opensource` invoked directly runs anyway. No configuration namespace
exists: the owner's answers live in the align plan and in the written artifacts.

## Showcase advisories

`status` also reports up to three `info` advisories about what the forge shows of a public repository,
measured over the files `git ls-files` lists. None changes the exit code, and none is
emitted outside a git repository:

- `os-readme-media-missing` — the tree carries an interface (`.html`, `.htm`, `.jinja`,
  `.jinja2`, `.j2`, `.vue`, `.svelte`, `.jsx`, `.tsx`) and the root `README*` cites no image,
  video or picture other than a badge. The README is the knowledge front's, so the row carries
  `owner: knowledge`, its `command` and `guide` (the deployed path of `opensource-align/readme-story.md`). The closing action is the owner's: a screenshot or GIF
  made with synthetic data, stored under `.design/assets/` and cited by the README. The design
  doctor counts that citation as a reference, so the asset is not orphaned.
- `os-readme-visual-missing` — the tree carries no interface and the root `README*` cites no image,
  video or picture other than a badge, and no fenced `mermaid` block. A tree with an interface gets
  `os-readme-media-missing` instead. The row carries `owner: knowledge`, its `command` and `guide`:
  the story guide that fixes the order of the README, its visuals and a six-question review, which
  the align hands to the owner. The front still never writes the README.
- `os-language-skew` — the dominant language by bytes is `JavaScript`, `CSS`, `SCSS`, `Less` or
  `HTML`, and another language dominates once the directories under a vendor segment (`static`,
  `assets`, `plugins`, `vendors`, `lib`, `libs`, `third_party`, `external`) or a `templates`
  segment leave the count. Paths already carrying `linguist-vendored`, `linguist-generated` or
  `linguist-documentation`, or with `linguist-detectable` unset, are out of the count, and so are
  the paths the forge discards by default (`node_modules/`, `vendor/`, `bower_components/`,
  `*.min.js`, `*.min.css`). The row names `language`, `honest`, `paths` and the `.gitattributes`
  lines to propose. The owner commits them; `apply` never writes them.

The forge's description and topics are provider facts and stay with `cq opensource readiness`.

## Writing through the route, from pinned templates

Every artifact is written by `cq opensource apply`, never by the model. It copies the template
byte for byte, substitutes only the placeholders `sources.json` declares for it, and refuses with
exit 2 when the target exists (`os-target-exists`), a declared placeholder has no value
(`os-var-missing`), a value names no placeholder (`os-var-unknown`), the artifact is unknown
(`os-artifact-unknown`) or the license has no vendored text (`os-license-unvendored`). It never
overwrites.

Upstream templates — Contributor Covenant 2.1, DCO 1.1 and the SPDX texts of `MIT` and
`Apache-2.0` — are pinned by URL, license and sha256 in `sources.json`; a template whose bytes no
longer hash to its pin is `os-template-drift`: `doctor` reports it as an error finding and
`apply` refuses that template. Upstream text is never adapted beyond the placeholders upstream itself declares. The authored
templates (contributing with the DCO sign-off, support, governance, code owners, issue and pull
request templates, citation, funding) are short and carry no pin.

## The owner's choices stay the owner's

The license, the maintainers, the code owners, the conduct contact, the citation authors and the
funding account are the target owner's answers. The align asks for them in its one plan and writes
them as declared; it never proposes a default, and a batch authorization never covers them.

## The module

The front is the module `quenching-opensource` of `assets/modules.json`, which `cq deploy --modules`
selects. It owns the `opensource` commands and the `opensource` package, ships the `common` and `controls`
packages and the `opensource-controls` and `opensource-align` references as generated support, and
does not own `cq`: in a target that did not receive the module, `cq opensource` exits 2 naming the
module to add with `cq deploy --modules`.

The catalog follows its reader, not this module: every deploy that carries the `controls` package
ships `assets/opensource/controls.json`, so each owner's `status` answers without this front.

<!-- rationale -->

Aggregating instead of measuring keeps one answer per control: the catalog gives every control
exactly one owner, and a second probe here would let two fronts disagree about the same evidence.
Writing through the route keeps upstream texts byte-identical, which a model-produced copy cannot
promise, and the sha256 pin turns an accidental edit of a vendored text into a finding rather than
a silent divergence.
