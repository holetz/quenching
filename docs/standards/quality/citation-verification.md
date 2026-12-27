---
type: standard
title: Citation verification
description: How citation-check.sh proves a citation resolves against the base it claims — half 1 that the old name died and half 2 that the new name was born, blind and with no allowlist, and half 3 that the prose the plugin SHIPS promises only what the published skeleton delivers, since a command body and a reference are read inside a target checkout where our standards do not exist — the three scope rules read from the script's own header (the instrument does not measure itself, .specs/ is out of scope, golden/eval fixtures are frozen data), the spelling rule half 3 rests on (a markdown link promises a destination, a bare inline-code path names a doc the target may not have), that the gate and the task lane run it while no shipped flow does, and why the "every red is a harness defect" precedent stays scoped to functional-checks.sh alone until citation-check.sh earns its own evidence (Open Decision 3, opportunistic)
resource: quenching/assets/checks/citation-check.sh
tags: [quality, verification, citations, automation]
timestamp: 2026-12-26
audience: both
authority: current
source: revisar-politica-de-assets-checks, references-citam-standards-fora-do-esqueleto, citation-check-dedup-esconde-citadores-repetidos, varredura-de-dependencias-antes-do-banco-shape, 2026-08-18, varrer-caminhos-citados-que-nao-resolvem; lineage in ADR 0004
maintainer: quenching
---

# Citation verification

<!-- rules -->

What it takes to claim a citation resolves. The sibling
[surface-verification.md](surface-verification.md) covers whether a changed command **loads**;
this standard covers a narrower and cheaper question — whether every citation, anywhere in the
tracked tree, still resolves **against the base it claims**. `assets/checks/citation-check.sh` is
the implementation, in three halves: two about a rename inside this checkout, and one about the
prose this repository ships into other people's.

## The two halves, and why the cheap one is the trap

<!-- rationale -->

A rename has two halves. Half 1 measures that the **old** name died — no tracked file still
matches the retired script, namespace or command. Half 2 measures that the **new** name was
**born** — every cited path resolves to a file that exists, and every cited
`quenching:<ns>:<cmd>` corresponds to a body under `skills/**`.

A repository in which every citation points at nothing passes half 1 on its own — that is exactly
what a half-finished rename produces, and it is silent: the command registry is rebuilt at
**session start**, so the session that moves a body is structurally incapable of observing the
breakage it caused. Reading half 1 alone as success is the trap; both halves are required, and
half 2 is the one a rename actually gets wrong.

**Half 2 reports one finding per citing file, never one per dead path.** Its deduplication key is
the whole finding — the citing file, the citation as written, and the target it resolved against —
so N files citing the same dead path print N lines and count N, while a single file citing that
same path twice still collapses to one. The rule generalizes past this instrument: a deduplication
key that drops the site of a finding does not deduplicate, it subsamples. So `%d distinct` in the
summary counts **citation sites**, not dead paths and not files, which is what makes reading the
number instead of the lines safe. It is not a completeness claim: a citation half 2 never extracts
is not counted, and §What this does not cover names what stays outside.

The sweep is **blind, with no allowlist**: historical mentions are rewritten to the new name like
every other citation, because git history holds the past, the docs describe the present, and a
check with content exceptions is a check people learn to ignore.

## The three scope rules, read from the script's own header

`citation-check.sh`'s header states three scope rules and is the source of truth for them — cited
here as implementation, never copied, because a paraphrase drifts from the regex it describes the
moment either one is edited alone:

1. **The instrument does not measure itself.** A check that greps for a retired string necessarily
   contains that string, so the script's own file is out of scope by construction. To keep that
   from becoming a hole, half 1 first proves it can *see* — a canary (the plugin's own name) that
   must survive every rename — before trusting a zero-hit result as clean rather than blind.
2. **`.specs/` is out of scope.** It is the planning workspace, the record of what was decided, not
   a description of the present — the same exclusion every task-level `verify:` in a spec plan
   applies.
3. **Golden fixtures and eval run logs are data, not citations.** A golden is stdout a pre-refactor
   script actually printed, frozen the day it was captured; an eval run log is a grading record of
   one dated invocation. Both necessarily keep quoting a name that no longer exists, forever, by
   design — measuring them as live citations would fail the fixture format itself, not a rename.

None of the three is an allowlist: no path is exempted by being on a list, and each is a statement
about what a tree is describing (the present vs. a frozen or historical record), not an exception
carved out for convenience.

## Half 3 — the shipped prose promises only what the skeleton delivers

Halves 1 and 2 ask their question of **this** checkout. Half 3 asks half 2's question of the prose
this repository **ships**, against the base that prose is actually read from.

A command body under `quenching/skills/**` and a reference under
`quenching/references/**` are loaded inside a **target** checkout, with the target's
paths. The only bundle content the plugin delivers is the skeleton under
`quenching/assets/knowledge/` — index files and a single leaf standard. So a markdown link
to a `/docs/standards/**` the skeleton does not carry resolves here and in no other
repository.

**Half 2 cannot see this, and is not wrong to miss it.** Its header already states that a shipped
tree describes another repository, which is why it exempts `assets/knowledge/` and
`assets/templates/`. It simply never applied that reading to `skills/**` and
`references/**`, which are shipped the same way — so it resolves their bundle links against
this checkout, where every standard exists. The two halves measure the same text against different
bases and neither subsumes the other: **half 2 catches a link to a standard that exists nowhere,
half 3 a link to one that exists only here.**

### The spelling carries the promise

Half 3 measures **markdown links only**, and that is the rule rather than a gap:

- a **markdown link** to `/docs/**.md` promises a destination, so it is honest only where the
  published skeleton carries the file;
- a path written as **bare inline code** names a doc the target may or may not have written, and
  obliges the sentence around it to stand without it.

The distinction was **read from the repository, not invented for it**. Every conditional citation
in the shipped prose was already spelled bare, several saying so in the sentence itself — *"follow
it when present"*, *"if present"*, *"absent + OKF bundle present → the plan offers"* — while the
binding ones were spelled as links. What was missing was never the convention; it was the
instrument. Measuring the bare form too would turn every honest conditional mention into a finding
and leave a rule that reads *never name a standard the target owns*, which is worse than the
problem.

Both spellings of the same promise are one claim: rooted at the repo (`/docs/...`) and written
relative to the citing file (`../../../../docs/...`) normalize to the same tail before the
skeleton is consulted.

<!-- rationale -->

Half 3 carries its own arming proof, in the shape halves 1 and 2 each have: extracting **zero**
links is exit **2**, "nothing could be measured", never a pass — an empty corpus is how a sweep
reports a repository as clean over nothing.

### The two halves split the same two trees, and the split is the contract

Half 2 and half 3 both read `skills/**` and `references/**`. They are not redundant, and
the boundary between them is decided by **which repository a path is a claim about**:

| Half | Base it resolves against | What it catches |
| --- | --- | --- |
| 2 | this checkout | a path or a command name that exists nowhere |
| 3 | the published skeleton | a markdown link that resolves here and in no other repository |

**So half 2 must NOT resolve those two trees' own links against this checkout**, and until
2026-08-27 it did — reporting as broken the prose that describes another repository correctly, in
the very trees half 3 was written for. The `SHIPPED` list it skips now names all five shipped
trees plus the generated specs reader, and nothing is uncovered by the move: half 3 measures exactly
those trees against the base that matters.

## Who runs it, and when

**The gate runs it, and so does the task lane.** The step "citation checks" of
`scripts/verify_repo.sh` has run the whole script since 3671a7239 (spec 1093, 2026-09-02),
replacing the manual run decided on 2026-08-11. Since spec 2722,
`python3 -m scripts.toolchain.test`, with `--affected` or with the test paths the task names, first
checks the cited paths and commands in the diff's files (`--paths-stdin`): a finding in a committed
or indexed file stops it before pytest, and so does one in an untracked file git does not ignore,
when it is in a linked worktree or is named as a target. Any other untracked file, a draft of the
primary checkout, only warns; an ignored file is never read.
Two limits are accepted: a cited file that disappears while its citer does not change is caught
only by the gate, and a citing file whose name is not UTF-8 passes both.

**The flows shipped to targets do not call it** — neither `/quenching-align components` nor the
merge gate of `/quenching-specs conclude`; here it reaches them only through this repository's gate.

**Minting a `/docs/standards/` doc and citing it from shipped prose** is the defect to expect with
no rename at all: the link resolves *here*, so halves 1 and 2 cannot see it, and the task lane
does not run half 3. Only the whole script catches it (four such links, 2026-08-18).

## Scoped, not general: the "every red is a harness defect" rule does not extend here

`surface-verification.md` records a measured fact about `functional-checks.sh` alone: over the
whole `/.specs/archive/` record, every red run that harness ever produced traced to a defect in
itself, none to a surface regression. That fact was earned by a specific measurement, on a specific
harness, and it does not travel to `citation-check.sh` by proximity —
no equivalent measurement exists for either, and `citation-check.sh` in particular has too little
run history to support one (it entered the tree on 2026-08-09).

There is a structural reason the two are unlikely to fail the same way even once measured:
`citation-check.sh` is deterministic and spends no agent session, unlike
`functional-checks.sh`'s full, non-deterministic `claude -p` runs. The defect class that produced
the harness rule — a cp1252 read, a hardcoded marketplace ref, a turn cap, a probe flaky across
identical runs — has no equivalent in a tool with no LLM in its loop. That is a reason to find the
rule *plausible* here too, never a reason to assert it: this standard does not claim what nobody
has measured.

**Open Decision 3 (2026-08-11) chose the opportunistic route**: no dedicated measurement campaign
for `citation-check.sh`; a red run's cause is recorded when one
happens, and the rule above is revisited only on that evidence.

## What this does not cover

- **The citation-form rules themselves** — the registry name vs. `/quenching:<ns>:<cmd>` vs. a bare
  slash, and why a bare prefix reserves a namespace instead of asserting a retirement — are
  [naming/command-surface.md](../naming/command-surface.md)'s, cited by `citation-check.sh`'s own
  header rather than restated here.
- **Whether a changed command loads.** A citation resolving to a file proves the file exists, not
  that the session can invoke it — [surface-verification.md](surface-verification.md)'s question.
- **The `/docs/` bundle's own internal link integrity.** `cq knowledge validate` covers a bundle
  citing itself, run as the `verify:` of the docs sweep; `citation-check.sh` measures the bundle
  citing the *plugin*, which has no other instrument — see
  [bundle-verification.md](bundle-verification.md) for the former. The opposite direction — the
  *plugin* citing a bundle it does not ship — is half 3's, and has no other instrument either.
- **Whether a bare inline-code path tells the truth.** Half 3 measures links, by the spelling rule
  above. A bare path that names a standard as though the target had it, in a sentence that does not
  stand without it, passes. Tightening the rule waits on the first real case of one misleading a
  reader inside a target — evidence, not a schedule.
