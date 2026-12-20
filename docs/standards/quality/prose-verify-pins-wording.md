---
type: standard
title: A `verify:` that greps prose pins the wording it asserts
description: A check written as a grep over prose does not prove the prose — it pins it to the phrase the check named, and the resulting failure is ambiguous between "the text is wrong" and "the check named a phrase nobody agreed to"; how to write the assertion, how to read the failure, the third reading that is never permitted, the negative face where the check forbids a string the spec itself requires elsewhere, and what a test over the instruction surface may pin
resource: quenching/skills/**, quenching/references/**
tags: [quality, verification, prose, specs, verify]
timestamp: 2026-12-17
audience: both
authority: current
source: observacoes-do-triage-sem-portador-de-acao, 2026-08-27; spec 2588 (what a surface test may pin); lineage in ADR 0004
maintainer: quenching
---

# A `verify:` that greps prose pins the wording it asserts

<!-- rules -->

## The rule

> A `verify:` that greps prose **does not prove the prose — it pins it to the phrase the check
> named.** Write the assertion over a phrase the wording has already settled, or accept that the
> check is choosing the words before the writer does.

A check over code asserts a **behaviour**: it passes with any implementation that behaves that way.
A check over prose asserts a **sequence of characters**, and prose has infinitely many sequences
that say the same thing. On the `verify:` line the two look alike, and they are not the same thing.

## How to read the failure

A failure here is **ambiguous by construction**, and the two honest readings call for opposite
actions:

| What is wrong | How you recognise it | What to do |
| --- | --- | --- |
| the text | the required phrase is the one the author actually meant, and the text does not contain it | change the text |
| the check | the required phrase was never agreed — a sentence-initial capital, a synonym, a different order | it is a definition defect: `/quenching-specs develop` fixes the `verify:` |

The **third reading is never permitted**: rewriting the check to match whatever the text happens to
say. It is the prohibition `/quenching-specs execute` already carries — never edit the assertion so
it stops failing — applied to the case where the assertion is a string.

## How to write the assertion

- **Name a phrase the wording has already settled**, never one it has yet to choose. The moment to
  write that `verify:` is after the text exists; before that it is a guess about words.
- **Prefer the middle of the sentence to its edge.** A fragment that can open a bullet will be
  capitalised by whoever writes it, and that capital is exactly the difference that takes down a
  `grep` without `-i`.
- **Assert the term, not the sentence.** The smaller the required fragment, the less wording the
  check pins — and the term is precisely the part that should not vary.
- **Prove the check knows how to fail** before writing the text that makes it pass: running it
  against the tree before the fix and requiring a non-zero exit is what separates a check from an
  ornament.

## The negative face: the check that forbids a string

The inverse form — `! grep -q "<palavra>" <arquivo>` — looks safer, because it chooses no words: it
only forbids one. **It pins more, not less.** A prohibition holds over the whole file, so it reaches
every legitimate use of the word the spec itself requires elsewhere, and the author finds that out
only when the check shuts the door in front of the right text.

Three measurements on the same branch (spec 1003), all with the string `mkdocs`:

| Where | The legitimate use the check forbade |
| --- | --- |
| a command's body | the spec required, in a `## Proposal` bullet, that the command recognise the legacy configuration — which can only be written by naming it |
| the plugin's README | the version changelog records what 0.9.0 actually delivered; rewriting that would falsify the record |
| the translated mirror | it is a literal translation of the source, so it inherits both the legacy handling and the changelog |

The failure mode is the same in all three: **the check's target is the file, and the rule's target
was the mechanism.** What had to disappear was not the word — it was the command nobody can run any
more, the flag that does not exist, the plugin that does not run. Written this way, the check goes
back to asserting behaviour:

```bash
# forbid the dead mechanism, not the word
! grep -qE "mkdocs build|--site-dir|awesome-pages" <arquivo>
# and, when the file has a historical half, sweep only the living half
! awk '/^- \*\*[0-9]+\.[0-9]+\.[0-9]+:/{exit} {print}' README.md | grep -qi mkdocs
```

**Two rules fall out of this.** A prohibition over a file that contains history has to delimit the
live part, because history is not corrected — it is rewritten, and rewriting it is lying. And a
prohibition over a **generated** artifact is never the right check: what you assert of it is that it
is up to date with its source, not what the translator happened to produce.

The third reading stays forbidden here: none of this authorises loosening the prohibition so the
text that happens to exist can pass. What authorises the swap is the prohibition **contradicting a
written requirement of the spec itself** — and the swap is then declared, with the reason recorded
where the reviewer will find it.

## What a surface test may pin

A test over the instruction surface (`quenching/skills/`, `quenching/references/`,
`quenching/agents/`) asserts what breaks, never how a sentence reads:

| The test asserts | Why it breaks something |
| --- | --- |
| a citation resolves, file and `§` | the reader loads nothing and the run goes on without the rule |
| a cited verb, flag or finding code exists | the call is refused |
| the grant covers what the flow calls | the step is blocked |
| the order of the steps | a gate runs after what it guards |
| a format another program parses | the parser reads nothing |

**A literal sentence is pinned only when a program or another agent reads it as a contract**, such as
the fixed report of the `spec-runner`, a record's field or a marker a lint counts. The test then names
the reader, in a comment or in its own name.

**Any other guarantee is about behavior, so an eval carries it.** When a tightening reddens a test that
pins a sentence, take the first that applies:

1. The sentence is a contract: the text keeps it, and the test gains its reader's name.
2. The test meant a structure: rewrite it over the citation, the verb, the grant, the order or the
   format, and prove that the new assertion fails without the structure.
3. The test meant a behavior: an eval case asks for the shortcut the sentence forbade, and the test
   leaves in the same commit that adds the case.
4. The behavior is already covered by a mechanism's own test or by an existing eval case: the test
   leaves, and the commit names what covers it.

This is not the third reading above. That one rewrites an assertion to match whatever the text says;
here the assertion leaves only after its guarantee has another proof.

<!-- rationale -->

On 2026-12-17 `cq components bench --layers direcionamento` counted 498 sentences of the surface
copied literally into 55 test files. Each one turned a shorter or clearer wording into a red gate, so
the surface only grew.

## Relation to neighbouring standards

- [self-matching-guards.md](self-matching-guards.md) — the case where the checker itself matches the
  text it forbids. Here it is the inverse: the check does **not** match a text that is right.
- [prose-sweeps.md](prose-sweeps.md) — a mechanical substitution corrupts precisely the sentences
  that *talk about* the substituted form. All three say the same thing from different angles: prose
  is not a stable mechanical target.
