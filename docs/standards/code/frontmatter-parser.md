---
type: standard
title: Frontmatter parsing — the one parser
description: The YAML subset `common/frontmatter.py` reads — the comment rule (a `#` opens a comment only at the start of a value or after whitespace, and never inside a quoted scalar), the canonical case list its tests hold it to, the anomaly sidecar, and why the union it now reads is wider than any of the three parsers it replaced
resource: quenching/assets/bin/quenching/common/frontmatter.py
tags: [code, parsing, yaml, frontmatter, tools]
timestamp: 2026-12-24
audience: both
authority: current
source: modularizar-specs-knowledge-components, 2026-08-10; lineage in ADR 0004
maintainer: quenching
---

# Frontmatter parsing — the one parser

<!-- rules -->

`common/frontmatter.py` is the **one** parser every pillar reads YAML frontmatter through —
`specs`, `knowledge` and `components` alike. Three hand-written mini-parsers used to hold this
line, one per shipped script, because each ran self-contained out of a target repo's
`.claude/hooks/` and could import nothing else
(`quenching/references/align/tool-resolution.md` §Resolving the tool). Nothing installs standalone any more — every pillar resolves through
`.agents/quenching/assets/bin/cq` — so the premise that forced three copies is gone, and this
module is what replaced them.

It governs the **subset of YAML** the parser claims to read, and — just as importantly — what it
must be able to say when it has read something it could not represent faithfully. That second half
is [../quality/parse-honesty.md](../quality/parse-honesty.md)'s rule; this file supplies the
mechanics it applies to.

## Normalizing upward, not picking a winner

The three predecessors never read the same YAML subset, and no two read the same one:

| Form | `specs` read | `skills` read | `okf` read |
| --- | --- | --- | --- |
| `key: scalar`, quotes, comment | yes | yes | yes |
| inline list `[a, b]` | yes | yes | no — kept the literal `"[a, b]"` |
| block list `- item` | yes | yes | no — read as `""` |
| block record (indented `k: v`) | yes | no | no |
| flow map `{a: b}` | yes | no | no — kept the literal `"{a: b}"` |
| block scalar `\|` / `>` | no | yes | no — kept the bare indicator |

Nobody read the union: `specs` read records and flow maps but no block scalars, `skills` the
reverse. `common/frontmatter.py` reads **every** row — so `knowledge` (formerly its own dedicated checker)
gained the four forms it used to flatten, and `components` (formerly its own dedicated tool) gained records
and flow maps.

**What that costs, deliberately.** `frontmatter_anomalies` had three divergent bodies, each a
carve-out for what its own parser could not read: `okf` reported every indented run because it
read none of them, `skills` exempted block lists and `hooks:`, `specs` tested its own parse
result. Only the last criterion survives a parser that reads everything — **an anomaly is a key
the parser could not turn into a value** — so `knowledge` and `components` now report *fewer*
anomalies than they did. Nothing became invisible: they stopped denouncing forms they can now
read.

## The comment rule

> A `#` opens a comment when it is the first character of the value or is preceded by whitespace,
> and never when it falls inside a quoted scalar.

A value is a *quoted scalar* only when its first character is `'` or `"`. A quote appearing
mid-value is an ordinary character, so `at the first '#'` is a plain scalar whose `#` is preceded
by `'` — not by whitespace — and is therefore part of the value.

The rule replaces `val.split("#", 1)[0]`, which honoured none of those three conditions and
truncated every value at its first `#`. That is not a hypothetical: it cut this repository's own
spec titles and would silently cut any command `description` mentioning a heading, a colour, or
C#.

**Inside a `{…}` map a ` #` belongs to the value.** For a value opening `{`, a comment opens only
after the map closed: at the first `}` before a ` #` that balances the braces, else at the first such
`}`. So `{subject: Merge pull request #7, pr: 7}` is read whole and `{a: b} # note` still loses its
note. A map that never closes is cut at its first ` #` and reported as `comment-stripped`.

**A list is read in every form YAML gives it.**

| Form beneath `key:` | Read as |
| --- | --- |
| `- item` with no indentation | the key's list: in a mapping, an unindented `-` has no other meaning |
| `[` continued on the lines below, indented or not | the whole list, up to the `]` that balances it outside quotes and comments; an unindented `key:` line ends the search, so an open list never takes the next key |
| an item with a comment or quotes | the scalar's own rule: `- Bash # shell` is `Bash`, `- "a # b"` and `- C#` keep the `#` |
| an item continued on lines deeper than its dash | one item, joined by a space |
| an empty item | skipped, and the items after it are read; only empty items is `[]` |

**A reader that must refuse a loss asks `read_key`**, which answers one key's value, its extent and
what was lost reading it. A rule's `paths:` (`deploy/translate.py`) is read this way: every list form
above is taken, while a named loss other than a comment and an empty item refuse the deploy, naming
the rule's file.

**One rule says what opens a key**, for the parse, the anomalies and the end of an open list
(`_key_end`): an unindented plain name before a colon, or any other text YAML takes as a key, whose
colon has a space or the line end after it (`cost (USD):`, `"on" :`, `'a: b':`). A colon in quotes, in
a closed `(…)`, in a comment or before `//` opens none, so `Bash(git log:*)` and an address are text.
A plain name takes no space after its colon (`title:x` is a key), so an unindented list item such as
`name:x` ends the list it stands in, reported as `unterminated-list`. A bare `...` line after a value
is reported as `unread-text`.

**A quoted key has the name YAML gives it.** `"allowed-tools":`, `'allowed-tools':`, `"on" :`,
`'it''s':` and `"a\"b":` are `allowed-tools`, `allowed-tools`, `on`, `it's` and `a"b`. A double-quoted
key with any other escape keeps its text, quotes included. `split_key` and `key_name` answer "which key
is this line" for the parse, the anomalies and every reader or writer that finds a key by name, so
`duplicate-key` compares names (`name` and `"name"` are one key). A sub-key of a block record or a flow
map takes the same name. A writer that replaces a quoted key writes it plain, and setting or removing a
key leaves no later copy of it.

A `[` that never closes is reported as `unterminated-list`: the value stays the text of its line, and
a `[` alone reads as empty.

**Text the reader leaves out is always named on its key.** What follows the `]` of a list on a later
line, a line under a value that opens no key (`- Read` and then an unindented `Bash`) and a map part
with no colon are `unread-text`; `cq components migrate --router` refuses a grant that carries it.
Two forms are not: a plain scalar wrapped onto indented lines without a trailing comma, read only to
its first line and not named, and the earlier copies of a repeated key, named `duplicate-key`.

**A writer replaces what the reader reads.** `value_end` answers where a value ends, from the same
code that reads it, and every writer of `specs/parse/fields.py` asks it. The extent is the lines the
value was read from plus the indented ones beneath it that no form reads.
`tests/test_specs_scalar_breaks.py` — `TheExtent` — holds each writer to it, CRLF included.

**A blank or comment line does not end an indented block.** A list or a record beneath a key goes on
at the next indented line, and the writers replace that same extent. After a blank or comment line
directly beneath the key, only a flat mapping is read: a nested one stays unread and is reported as
`indented-continuation` (`hooks:` has its own reader).

**An unterminated quoted scalar strips nothing.** When a value opens `'` or `"` and never closes
it, the parser cannot know where the scalar ends, so it keeps the value verbatim and reports the
anomaly rather than guessing a comment boundary.

**A quoted scalar is read back as its writer wrote it.** The reader strips the surrounding pair and
undoes the only escapes a writer needs: `''` inside single quotes, and a backslash before `"` or
`\` inside double quotes. Every other backslash stays, so a double-quoted Windows path is read as
written. This is what lets `cq specs new` and `cq specs title` quote a title that carries ` #`,
`: ` or a leading YAML indicator and get the same text back — plain when nothing needs quoting,
single quotes when there is no `'`, double quotes when there is a `'` but no `"` or `\`, and
single quotes with `'` doubled for the rest. `tests/test_specs_title.py` holds the round trip.

**A record is read again before its write is confirmed.** `set_frontmatter_record` renders `{…}`
when no value carries a comma or a ` #`, the indented form otherwise, and quotes there a value that
carries a ` #` or would not come back equal without quotes. It then parses the resulting document; a
record that differs raises `RecordNotReadBack`, which the CLI reports as `sp-record-not-read-back`
(exit 2) with nothing written. `tests/test_specs_record_round_trip.py` holds the round trip.

**No scalar a writer stamps carries a line break.** The parser splits the block with
`str.splitlines`, which breaks on `\n \r \v \f \x1c \x1d \x1e \x85 \u2028 \u2029` — so a value
carrying any of them is read back as two lines, the second a top-level key of its own: a title
could stamp `approved:`. `specs/parse/fields.py` holds the set (`SCALAR_LINE_BREAKS`), and
`set_frontmatter_key` and `set_frontmatter_record` raise on a value that carries one. Every verb that
takes a scalar from its caller — `new` (title and tags), `title`, `tags`, `assignee` and
`record --set` — refuses it first with exit 2 (`sp-bad-title` or `sp-bad-scalar`), together with
every other C0/C1 control except the tab. A writer also matches **only a top-level key**, never an
indented one inside a record, and replaces the key's continuation with it, so a `title: >-`
leaves no orphaned line behind. `tests/test_specs_scalar_breaks.py` holds one test per vector.

The same refusal guards caller text that lands on **one line of the body**, where a break would
forge the sections after it: `link add --group` (a `### N.` heading) and `task --reason`
(`sp-bad-scalar`, exit 2, with `field:`), and `task --subject` (`sp-bad-subject`, exit 2).
`tests/test_specs_line_inputs.py` holds one test per verb.

## The canonical case list

`tests/test_frontmatter.py` — `CANONICAL_CASES` — holds the parser to all twelve, unchanged from
the standard this file inherits from. `value` is what `parse_frontmatter` returns for `title`;
`anomaly` is what `frontmatter_anomalies` reports.

| # | Frontmatter line | `value` | `anomaly` |
| --- | --- | --- | --- |
| 1 | `title: a plain value` | `a plain value` | — |
| 2 | `title: a value # a note` | `a value` | `comment-stripped` |
| 3 | `title: truncates at the first '#'` | `truncates at the first '#'` | — |
| 4 | ``title: the `#` character`` | ``the `#` character`` | — |
| 5 | `title: C#` | `C#` | — |
| 6 | `title: "quoted # inside"` | `quoted # inside` | — |
| 7 | `title: 'single # inside'` | `single # inside` | — |
| 8 | `title: "quoted" # a note` | `quoted` | `comment-stripped` |
| 9 | `title: # a note` | *(empty)* | `comment-stripped` |
| 10 | `title: "unterminated` | `"unterminated` | `unterminated-quote` |
| 11 | `title: first` then `title: second` | `second` | `duplicate-key` |
| 12 | `title:` then an indented prose line | *(empty)* | `indented-continuation` |

Rows 3, 4 and 5 are the ones that make the rule worth stating: each contains a `#` that a naive
split removes and YAML keeps. Row 12 uses a bare wrapped line — no `- `, no `:`, no block-scalar
indicator — because that is the one indented form this parser still does not read on an
unrecognised key, which is what makes it a live case rather than a historical one.

**The list is a floor, not a ceiling.** The parser reads every form the table above enumerates
(inline/block list, block/flow record, block scalar) and more besides — so a key whose value it
genuinely reads must *not* raise `indented-continuation`, checked against the parse result itself
rather than re-derived. What no future edit may do is disagree with a row.

## The anomaly sidecar

`frontmatter_anomalies(text)` is a **sidecar**: it re-reads the block and reports what the parse
could not represent faithfully. `parse_frontmatter` keeps returning a bare dict, so no existing
call site changes.

| Kind | What it means |
| --- | --- |
| `comment-stripped` | a trailing comment was removed from a value or from a list item — and a stripped comment is byte-identical to lost prose |
| `unterminated-quote` | a value or a list item opens a quote that never closes, so its extent is unknowable |
| `unterminated-list` | a value opens a `[` list that never closes |
| `unread-text` | text stands in the value and is in no form this parser reads, so the value lacks it |
| `indented-continuation` | a key's value is empty and the indented lines beneath it, comments aside, are in no form this parser reads |
| `duplicate-key` | a top-level key appears more than once and the last one silently won — nothing guarantees Claude Code's own parser resolves it the same way |

Each is reported at **warn**, never error: the parser is stating a suspicion it cannot resolve,
not a violation it has proved. Severity and the reasoning behind it belong to
[../quality/parse-honesty.md](../quality/parse-honesty.md).

**`hooks:` is exempt, and the exemption is the dialect's, not a caller's.** `ANOMALY_EXEMPT_KEYS =
{"hooks"}` is a module constant: `components` has its own dedicated reader for that nested block
(`parse_frontmatter_hooks`), so whatever this sidecar would say about it is not evidence either
way. Handing each caller its own exemption set is exactly how the three predecessor copies
diverged in the first place.

`frontmatter_block(text)` is the second, narrower sidecar — `(has_block, well_formed)` — the one
signal only `knowledge` reads: whether a file opens a `---` fence at all, and whether that fence
ever closes. `parse_frontmatter` cannot express "fence opened, never closed" on its own; it
returns an empty dict for that exactly as it does for a file with no frontmatter, and only this
function separates the two.

## Why a sidecar, and two of them

<!-- rationale -->

Folding either signal back into `parse_frontmatter`'s own return — a `(fm, has_block, well_formed)`
triple, which is what the retired pre-refactor checker returned — would put a three-way unpack at
every call site in every pillar to carry a signal only one of them reads. Two call sites read
`frontmatter_block`; the rest read a bare dict exactly as before.

## What this does not cover

- **A real YAML parser.** Out of contract permanently — zero-dependency is what lets this module
  run wherever `python3` does, with nothing beside it.
- **Nested structure below the first level.** The diagnostic *names* what the parser could not
  read faithfully; it does not learn to read arbitrary depth.
- **What Claude Code's own loader does.** This module reads the same files, but nothing here is a
  claim about the platform's parser. Where the two could disagree — a duplicate key, most
  obviously — the anomaly says so instead of asserting a resolution.
- **Frontmatter *content*.** Which keys are required, the `type` vocabulary, and the description
  cap belong to [../automation/skills.md](../automation/skills.md),
  [../workflows/plan-artifacts.md](../workflows/plan-artifacts.md) and the OKF spec. This file is
  only about reading the bytes.
