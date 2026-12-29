---
type: standard
title: The quenching MCP server
description: A closed parser-derived tool catalog over the cq core, three tool classes, bounded reference resources and a stdio launcher packaged with the plugin layout intact
resource: quenching/assets/bin/quenching/mcp/**, quenching/assets/bin/quenching/specs/mcp.py, quenching/assets/bin/quenching/components/mcp_citations.py, quenching/pyproject.toml
tags: [architecture, mcp, distribution, tooling]
timestamp: 2026-12-24
audience: both
authority: current
source: specs 2110, 1020213, 309, 417, 429 and 2366, 2749, 2751 and 2826; protocol, catalog, resources and installed-launcher tests
maintainer: quenching
---

# The quenching MCP server

<!-- rules -->

## One protocol, two mounts

`cq mcp` serves the available pillars and plugin references over stdio as `quenching`.
`cq specs mcp` remains the specs-only mount. Both use `quenching/mcp/server.py` for JSON-RPC,
size guards, elicitation and in-process dispatch; the specs tool names and schemas stay compatible.
A repository registers `quenching` through the `.mcp.json` that
`cq deploy` generates (this repository's root file included), which registers the whole server (`cq mcp`) by default and merges it into the target's
own file (`shared.mcp` only overrides the mount — `specs` for the specs-only one — and the Python
prefix;
[deploy-mode.md](deploy-mode.md#mcp-registration)). A harness that reads neither manifest launches
`cq mcp` itself.
The `mcp` package belongs to `quenching-specs`, under [source-layout.md](source-layout.md).

The workspace is the launch cwd or launch-time `--root`. One call may name another tree with
`root`, which every tool takes: the CLI's `--root`, an existing directory, relative to the
workspace; the call runs with it as the verb's `--root` and as its cwd, and anything else is a
`mcp-bad-arguments` refusal. A write of `git` or `specs` also refuses a `root` in no repository.
The variables by which git takes a checkout over the cwd (`server.GIT_LOCATION_ENV`, `GIT_DIR` and
`GIT_INDEX_FILE` among them) are dropped at startup and around each dispatch: a hook or a parent
process that leaks them does not move a call off its `root`.
Each call isolates stdin and captures stdout/stderr, restores cwd and stdin in `finally`, and turns
`SystemExit` into an exit code. A verb without JSON output returns `{ok, exit, text}`.

**A runtime that does not import is named, never opaque.** A specs tool whose core raises (the
lazily imported specs CLI or one of its verbs) returns the tool error `mcp-core-failure` with
`<Class>: <message>`, plus a `repair` on an `ImportError` (reload the server, redeploy if it
persists, the CLI meanwhile), as catalog calls already did. Both mounts probe at startup the specs
CLI and the module of every verb `COVERS` names: each failure goes to stderr and is named, with the
repair, in the `initialize` `instructions`, which stay exactly the default text when nothing
failed. An exception that still escapes to the stdio loop answers `-32603` as
`internal error: <Class>: <message>`, on one line and never with a traceback.

## A server older than the code on disk

A running server keeps the modules it loaded, so an install made after it started would leave it
writing by the old rules. `mcp/stale.py` holds the whole answer, for both mounts.

- **One snapshot.** At start the server takes a `stat` of `cq` and of every `.py` of its package,
  hashes them, and imports the whole package, so no later import reads a changed tree.
- **The check.** Each `tools/call` repeats the `stat` (about 1 ms over 306 files) and compares
  content only where it differs: a file rewritten with the same bytes is not stale. A hand-edited
  module is.
- **Stale.** The call goes to a fresh server started with the same command line, directory and
  environment: `initialize`, that one `tools/call`, exit. The first answer of a server process comes
  back with `serverStale` in the payload, asking to reopen the session, which alone shows new tools
  and arguments in `tools/list`; a session cannot reopen itself, so the later answers omit it, a
  protocol error excepted. Its `elicitation/create` is relayed to the client. A call costs one server start
  more (about 0.3 s).
- **No child, no write.** While `assets/bin/.deploying` exists (`cq deploy --write` creates it
  before the first file and removes it after the manifest), when the new server does not start, or
  when the server is already a child (`QUENCHING_MCP_CHILD`), a write is refused with
  `mcp-server-stale` and the CLI form in `cli`; a `_read` or `help` is answered by the code in
  memory, with `serverStale`. A child that ends after receiving the call says the write may have
  happened.
- `cq deploy --write` over an earlier install that changes the payload's code warns to reopen the
  sessions.

## Closed catalog, parser-derived arguments

`quenching/mcp/catalog.py` owns the explicit `CATALOG`: each row names a pillar, fixed verb path
and class. Its keys are logical names `<pillar>_<verb>[_<subverb>]`, replacing hyphens with
underscores: `components_read`, `knowledge_project`, `git_pr_create`,
`components_session_context`. Specs keep their logical names, including `specs_section_write` and
`specs_record`.

**One published tool per pillar and class.** The server does not publish the logical names:
`quenching/mcp/grouped.py` wraps the surface and publishes one tool per `(pillar, class)` pair —
`git_read`, `git_write`, `git_external`, `specs_read`, … — with a required `verb` argument, the
logical name minus its pillar (`git_pr_create` is `git_external(verb="pr_create")`). A client that
cannot list a hundred tools (Copilot) lists two dozen: measured on 2026-11-26, the whole server went
from 115 tools and 74,986 bytes of `tools/list` to 23 tools and 23,120 bytes, and the `core` mount
to 8 tools and 11,276 bytes. The published schema carries `verb` (an enum of the group's verbs plus
`help`), `of` and `root`, and admits the verb's own arguments flat beside `verb`; each verb keeps
its own `inputSchema` and validation in the inner tables. `verb="help"` answers the group's verbs
and their schemas (`of=<verb>` narrows it to one), a bad argument is refused with that verb's
`inputSchema`, and an unknown verb with `mcp-unknown-verb` and the group's verbs.

**The description repeats no verb that explains itself.** The `enum` and the signature already name
every verb, so the description carries one line, whole, only for a verb whose name and signature do
not say when to pick it: a sibling answers to a near name, the name points elsewhere, or the effect
is not in it. The lines are written by hand in `grouped.WHEN`; a verb left out keeps its full text in
`verb="help"`. On 2026-12-24 this took the `core` mount's `tools/list` from 21,662 to 15,612
characters, and the whole server's to 26,323. The `core` mount stays at or below 17,200.

**A string is read by the verb's schema.** The grouped schema types no argument, so a client may send
an object, a list, a boolean or a number as a string. `grouped.decode` converts it, inside lists and
objects too, only where the declared type leaves one reading: `true` or `false` for a boolean, plain
digits (18 at most) for a number, JSON of that very type with no repeated key for an array or an object.
A text where a list of texts is asked, with no comma and not opening with `[`, `{` or a quote, is a list
of that one item. Two lists are not read that way: a text with whitespace for a list of paths, ids or
revisions is refused (only the free-text lists of `grouped.TEXT_LISTS` take it), and the words of one
command (`grouped.COMMAND_WORDS`) are never read from a text, the refusal spelling the call only for
a line of plain words. `status` splits a `fields` text on commas, as the CLI does, and `section` takes a list
in `heading` as in `headings`. A field
typed `string`, a union that admits `string` (a spec id) and an untyped one are never converted.
Anything else stays as sent and the verb's validation refuses it, naming the argument.

**`record` reads `by` in either place.** Beside `name`, on a free record, it is `fields.by`. On
`approved`, `fields` may carry only `by`, read as `by` (same confirmation, same role check), and
today's `date`, which the server writes anyway. Two differing `by` values, another date or another
field are refused.

**The list says the arguments.** The description of the `verb` property carries each verb's compact
signature, `history_diff(revs, path?, name_only?)`, `?` marking the optional ones. `grouped.signature`
reads it off the schema that validates the call and nothing is written by hand; types and
descriptions stay with `verb="help"`. The plumbing in `grouped.PLUMBING` (`root`, `contract`,
`as_role`, `reason`, `opencode_db`, `copilot_home`, `usd`, `remote`, `allow_no_checks`,
`gate_exit`) appears only where the verb requires it. The whole `tools/list` stays at or below
30,000 characters and below a third of the one-tool-per-verb list.

**A name that varies is a synonym, never a second published name.** A small table per verb
(`catalog.SYNONYMS`, and `specs/mcp.py`'s `SYNONYMS`) reads `spec` as `claim_id` on the claim verbs,
`range` as `revs` on the history verbs, `sha` as `commit` on `task` and `spec` as `epic` on
`epic_progress`, before validation. The
published schema does not carry them, so the list and the prose teach one name; both names with
different values are refused. `add` and `remove` accept an integer id, `history_log` without `revs`
reads `HEAD` (`catalog.DEFAULTS`).

**A read with one meaning answers directly.** On `specs_read`, `show` asked for a section
(`section`, `sections`, `heading`, `headings`, `name` or `moment`), and the unpublished verbs
`section_read`, `read` and `get` with one, run `section`; `read` without one runs `show`; `section`
reads `name`, `section` and `sections` as `headings`. The argument names are in `SYNONYMS`, the
verbs in `READ_VERBS` beside it. The answer is the canonical read's plus `canonicalCall`. Differing
headings, headings with `moment`, and a section with `tasks` or `full` are refused with the call
ready, as are `section_read` and `get` without a section. Only reads have aliases.

**A suggestion never guesses a write.** In `mcp-unknown-verb`, a verb (or read alias) that another
tool serves names that tool, the same pillar's first. Otherwise only a `_read` tool suggests, by
similarity, one of its own verbs. The ready `call` carries the caller's arguments: a value above 120
characters or a missing required one is left out and named to fill in, and arguments the verb does
not take leave no call.

A group's annotations
aggregate its verbs: `readOnlyHint` and `idempotentHint` only when every verb has them,
`destructiveHint` and `openWorldHint` when any verb has them. `catalog.tool_names(prefix)` answers
the published names a `cq <prefix…>` grant reaches, `catalog.verb_names(prefix)` the logical ones.
`tools/list` is the authoritative available inventory; an absent pillar contributes no tools.

The schema comes from each pillar's `build_parser()`: flags become booleans, choices become enums,
repeated values become arrays, and positional arguments become properties. Required arguments stay
required. Every schema rejects additional properties. The server owns `--json` and turns `root`
into `--root`; there is no generic argv passthrough. `components` never receives the workspace as `--root`,
because its `--root` names the surface root holding `commands/`; it runs with the workspace as cwd
and finds the nearest `.claude/` from there. A new parser option on a catalogued verb is exposed without
editing the catalog; a new verb requires a new row. Interactive or long-running entry points,
including `specs serve` (an alias of `portal serve`), `specs mcp` and `portal serve`, are not catalogued.

**Catalog coverage.** Every `cq <pillar> <verb>` that a body under `quenching/skills/**` or
`quenching/agents/**` cites has a tool: a catalog row, a hand-written specs tool (whose verb path
`specs/mcp.py`'s `COVERS` names), or an entry of `quenching/mcp/coverage.py`'s `EXCEPTIONS`, which
carries its reason (`deploy`, `modules`, `mcp`, `specs mcp`, `specs serve`, `portal serve`).
The verb path is what the pillar's parser consumes, so a citation that ends on a
group names no verb and is prose. The gate's `MCP catalog coverage` check fails on any other
citation. A parameter that would move a row out of its class is hidden from the tool rather than
reclassifying it: `specs_artifact_read` takes no `out`, and `specs_handoff_write` takes no `push`,
which stays with `specs_push` — an `external` verb, published under `specs_external`.

**A call has no stdin.** A verb whose default source is stdin names in its row (`source`) the
argument the tool requires instead: `specs_artifact_write` refuses a call without `from_path`, with
`-`, or with a device or pipe such as `/dev/stdin`, before the verb runs. An option that only reads
stdin is hidden: `security_leak` takes no `pre_push`, whose scan of an empty list would answer clean,
and its refusal names the `cq` command that works.

**Citation form.** A body cites a covered verb as the call it makes: the unprefixed published tool,
`verb` first, then the verb's `inputSchema` argument names — `specs_read(verb="status", spec=<id>)`
— never as `cq <pillar> <verb>` nor by the logical name alone
([tool-resolution.md](/quenching/references/align/tool-resolution.md) §Citing a verb in a body). The
CLI stays where no tool covers the verb and on a line marked `cli: <reason>`, from a closed set:
`flag` (a flag the tool does not publish) and `fallback` (a CLI synopsis beside its tool). A call
on another tree passes `root`, a multi-section write passes `sections` to
`specs_write(verb="section_write")` or `specs_write(verb="create")` (one atomic write, refused whole like the CLI's stream), and an `approved` stamp
other than `by=human` passes `by`. `cq components lint` holds the form with `sk-cq-cli-citation` and `sk-mcp-unknown-tool` over
the bodies `components/mcp_citations.py`'s `ENFORCED` names: every `quenching-*` skill and every
shared reference, and the flow agents under `quenching/agents/`; an agent's `tools:` grants no raw `git`
or `gh` for a verb a tool covers. Three checks run only on
quenching's own source, never on a target, whose agents and references the user writes: an argument
named twice in one call is `sk-mcp-unknown-tool` (a call that spans more than 40 lines is not
checked); a marker that says only `no MCP tool`, or `no MCP tool for <thing>`, exempts nothing,
because the catalog answers that, while a narrower reason (`no MCP tool publishes --table`) stands;
and a call in `align/tool-resolution.md` that names its `verb` is checked like any other.

| Class | Meaning | MCP annotation |
| --- | --- | --- |
| `read` | Reads the workspace | `readOnlyHint: true`; a row whose verb reads the remote (`specs_claim_list`) also sets `openWorldHint: true` |
| `write` | Can change the workspace or specs store | `readOnlyHint: false`; worktree retire, worktree release and artifact rm also set `destructiveHint: true` |
| `external` | Can act outside the machine | `openWorldHint: true`; destructive merge/prune also set `destructiveHint: true` |

Annotations describe capabilities; they grant no permission. The specs surface asks the human once:
`approved` is the only gated record, and only a client acceptance writes it as `by=human`, and only
on a spec that met the ready gate; missing capability, decline or cancel refuses without a write.
`by` `session` or `orchestrator-forced` claims no human, so it writes without asking, still only on
a ready spec — the values the CLI writes for the simple track and declared autonomy. `by`
`human-in-context` writes without asking too: the flow already put the go to the human in the
conversation (develop's closing sheet, execute's inline question), and asking it again through the
client is the same decision twice; the value says the go was read, not confirmed by the client. What
the flow concludes after that approval is not a second decision — the `reviewed`, `merge` and
`outcome` records and `specs_write(verb="promote")` run without asking, exactly as their CLI verbs
do, so an autonomous run archives a spec without stopping to ask again.
`git_external(verb="pr_merge", spec=<id>)` stamps the
`merge` record once the PR merged, as the CLI's `--spec` does.

`specs_external(verb="push")` is the one spec-store write with no confirmation gate: it publishes every pending local write
of the clone with one push of the store branch, exactly like `cq specs push`, and calling the tool is
the publish. It takes no arguments and a repository without a git store gets a `sp-push-no-store`
tool error. `cq mcp` and `cq specs serve` start with `GIT_TERMINAL_PROMPT=0` so git can never block
the stdio loop on a credential prompt.

## When a reply is an error

`isError` throws in a client that scripts the tools and ends the script, so it marks a call that did
not answer, never the answer itself. The rule follows the class, in both halves of the server:

- **`read`** is an error only above exit 1. Exit 1 is findings (`specs_read(verb="validate")`): the
  payload arrives with them.
- **`write` and `external`** are also errors on `ok: false`: a commit with an empty index, a red
  check, a moved base, an open window.
- **A wait is not an error.** A catalog row names in `waits` the `reason`s that only say "not yet";
  today that is `git_external(verb="pr_merge")` with `pending` (checks still running or a
  completion still queued), `queued` (`gh` exited 0 and the PR is not read as merged) and `unknown`
  (merged or mergeable could not be told yet).

A refused argument (`mcp-bad-arguments`), a refusal or a transport failure (exit 2) and a core that
crashed or answered no JSON are always errors. The payload and the exit codes are the CLI's,
unchanged: `ok: false` stays in the payload, and the caller branches on it.

## Bounded resources

`quenching://references` indexes the shipped references. A resource
`quenching://references/<path>.md` resolves only inside `references/`, including after
symlink resolution. Documents at or below `DOC_WHOLE` (24,000 characters) can be returned whole;
larger documents return an outline. Repeated `?section=<heading>` parameters select sections
using the same section reader as `components read`. A served reference rewrites its
`.agents/quenching/references/` links to `quenching://references/`, so its sibling
citations resolve inside the MCP surface rather than to a checkout path. The shared
60,000-character response guard marks oversized replies as truncated and supplies a narrower-read
hint.

The specs resources remain available when the specs pillar is present: `quenching://config`,
`quenching://standards`, individual standards and `quenching://glossary`. Tool lists, spec listings
and document reads retain the existing specs size and pagination rules.

## Distribution and proof

`quenching/pyproject.toml` uses hatchling and reads the package version from the plugin's
`VERSION`. The wheel keeps the plugin tree under `quenching_plugin/`, so asset lookups using
`parents[N]` keep their meaning. Its `launch` module adds `assets/bin` to the import path and
exposes `quenching-mcp` and `cq`. Runtime dependencies are the Python standard library only;
Python 3.11 is the floor.

```bash
uvx --from "git+https://github.com/holetz/quenching@<tag>#subdirectory=quenching" quenching-mcp
```

Consumers pin a published tag; publishing that tag is a separate release decision. The local
packaging smoke is `bash quenching/assets/checks/functional-checks.sh --mcp-smoke`:
it builds the current committed HEAD through `git+file`, initializes the server and compares
its tool count with the in-process catalog. Missing uvx or unavailable network is inconclusive
(exit 2), never a pass. The MCP test families and repository gate prove the source and mirrors;
the target-host smoke after release remains a deployment check.
