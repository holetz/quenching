---
type: standard
title: Command authoring and alignment
description: How the plugin's commands are classified, authored, named, and swept into conformance — one file per entry point, including the admission criterion that decides whether a command's description stays resident in context or goes typed-only, and where a target repository's skill is born and how its Claude bridge is generated and verified
resource: quenching/skills/**, quenching/references/**, quenching/assets/bin/quenching/components/commands/bridge.py, quenching/assets/bin/quenching/components/commands/migrate.py
tags: [automation, commands, taxonomy, authoring]
timestamp: 2026-12-25
audience: both
authority: current
source: collapse-skills-into-commands, 2026-07-26, correct-command-citation-form, 2026-07-31, route-commands-without-always-on-descriptions, 2026-08-02, spec 2118 (target skills in .agents/skills with a generated Claude bridge, 2026-10-28); spec 2160 (install only by deploy); spec 656 (`.agents/skills` always the source); spec 2588 (one destination per directive); lineage in ADR 0004
maintainer: quenching
---

# Command authoring and alignment

<!-- rules -->

The contract for how a command enters and stays in this plugin's automation surface, distilled
from the skill-authoring + skill-alignment change that first paired a skill with its wrapper.
`/quenching-components command-new` mints or edits one command; `/quenching-align components`
sweeps the whole surface into conformance. The naming these produce is governed by
[command-surface.md](../naming/command-surface.md); the layout rule for what may sit under
`skills/` by [../architecture/source-layout.md](../architecture/source-layout.md); the
writing-doctrine detail lives once in
`quenching/references/components-command-new/` and is cited, never restated.

**One file per entry point.** Claude Code merged custom commands into skills, so a command file
carries both the description that routes to it and the body that runs. Where this standard once
required a `SKILL.md` mirrored by a thin wrapper, there is now one file whose path is its
identity.

## Single-axis classification

Every command is classified on **exactly one axis: what it acts on** — asked as up to two
questions, in order, each with a single honest answer. The first question is a
subject/category; the second is the older domain-bound-vs-generic test, now read against
that category instead of standing alone.

**1. Category/subject — the first question.** Name the one subject the command belongs to
(`git`, `deploy`, `tests`, ...). A clean, evident answer wins. No evident subject, or
several unrelated ones, means there is no category: fall straight through to the second
question exactly as if this step did not exist — categorization only applies when it fits;
it is never forced.

**2. Domain-bound vs generic — the second question, read against the category.**
- **No category** — unchanged from before this rule: **domain-bound** when the command
  serves one folder subtree / one front, pathed after that folder plus a verb (see
  [command-surface.md](../naming/command-surface.md)); **generic** when it serves the
  surface as a whole, a flat command named verb-object; **neither** (kept as-is and
  reported) when several unrelated targets answer at once.
- **Category, no single real folder tied to the command** — e.g. `git` for a `commit`
  command: a subject, not a repo folder. The command nests flat under the category.
- **Category, and a real folder tied to the command** — the folder either **nests** inside
  the category or is **replaced** by it, per the convention already established for that
  category in *that* target repo (below). Several unrelated folders still fit neither and
  are kept as-is and reported, exactly as the no-category case.

### Reading the nest-vs-replace convention

The convention lives entirely inside the **target repo's own** `.agents/skills/<categoria>-*/`
— never in the plugin, and never in a dedicated registry file of its own:

- Skills already named `<categoria>-<folder>-…-<verb>` (the real folder folded into the one-segment
  name) → the convention already in force is **nest**.
- Skills already named `<categoria>-<verb>` with no real-folder segment → the convention already in
  force is **replace**.
- The category has no files yet in that repo, or the two shapes are already mixed
  (ambiguous) → ask the human once. The physical structure that first answer produces
  *becomes* the record — reused in silence for every later command of that category in that
  repo, with nothing else written down anywhere.

Two repos may read opposite conventions for the same category name without conflict: the
convention is never shared, catalogued, or asked twice for the same category in the same
repo.

**A technique is a parameter of a verb, not a new axis.** Variants of one action — different
elicitation scripts, different depths, different output shapes — become an argument to a single
skill, never sibling skills. The axis is the object plus the verb; the technique rides along. Four
interrogation modes (`interview`, `critic`, `premortem`, `alternatives`) shipped as
`/specs:refine --mode`, not as four `refine-*` commands, because four always-on
descriptions sit in context forever to express one verb four ways. Split only when the *object* or
the *verb* differs — a command that waits for a human-stated edit and one that generates the
questions are opposite directions of initiative and stay apart; two scripts for the same
interrogation do not.

## Authoring (`/quenching-components command-new`)

- **ONE file** per mint — a `commands/<path>.md` carrying frontmatter and body. Nothing else goes
  under `commands/`.
- **Writing doctrine** applied to every body: predictable naming, trigger phrases in the
  description's second sentence, a destination for every directive (§Every directive has one
  destination), a body well under the size cap with shared procedure pushed into a bundled
  reference cited by absolute path.
- **Read the taxonomy rule before minting** (this standard); offer to create it from the template
  when a bundle-carrying repo lacks it.
- **One plan → one OK**: classification, names, files to write, and the OKF tail presented as a
  single plan, applied on one confirmation.
- **The `Not for:` boundary is directional, so a mint edits the neighbours too.** Writing the new
  command's own boundary points *outward*; until the commands it competes with name it back, a
  spoken request still lands on whichever of them already claims the phrasing. Nothing grades this:
  `sk-no-boundary` sees an absent boundary, never an incomplete one, and `doctor` only asserts that
  no two commands resolve to the same path. The mint's plan therefore carries the return edge — the
  competitor set, and the clause each of them gains — as part of the one confirmation.
- **OKF tail** on every mint: regenerate the derived registry's GENERATED zone, offer a glossary
  entry for any coined term, append a log entry, and self-check.

## Every directive has one destination

<!-- rules -->

Skills, references, agents, rules and `AGENTS.md` are judged by one criterion: each directive is
**removed**, **mechanized**, **kept** or **converted**, in the order of questions that
`quenching/references/components-command-new/doctrine.md` §The destination of a directive owns.
Every pass that mints, edits, tightens or aligns instruction text applies that table and cites it.

- A prohibition stays in prose only when the action is irreversible, costly or external and no code
  stops it. It appears once, in the step where it happens, with the consequence.
- A closing list of invariants that repeats the steps is not a form this surface uses.
- History leaves the installed surface, per [context-discipline.md](context-discipline.md) §The
  rules/rationale marker convention.
- A cut of a rule nothing else carries is proved by an eval of the flow. A flow with no suite
  receives conversions and the removal of exact repetition only.

<!-- rationale -->

A prohibition with no target says what to avoid and leaves open what to do, repeated or contradictory
rules spend reasoning on reconciling them, and some lines had no reader at all: thirteen flows told
whoever was running them not to edit the file's `context:`. On 2026-12-17 the surface held 1,909
direct prohibitions in 1.26 million characters (artifact `linha-de-base.md` of spec 2588).

Anthropic's guidance for the same models points the same way: say what to do rather than what not to
do and give the reason
([prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices.md));
use a hook for what must always happen
([Claude Code best practices](https://code.claude.com/docs/en/best-practices)); between two
contradictory instructions the model may pick either
([Claude Code memory](https://code.claude.com/docs/en/memory)). Its report of removing over 80% of
Claude Code's system prompt without measurable loss
([2026-07-24](https://claude.dev/blog/the-new-rules-of-context-engineering-for-claude-5-generation-models/))
publishes no method, so here it justifies trying and the evals decide. Its harness work also found
that cutting in bulk lost performance and hid the cause
([2026-03-24](https://www.anthropic.com/engineering/harness-design-long-running-apps)), which is why
the sweep goes one front at a time.

## Alignment (`/quenching-align components`)


- **Read-only inventory** of the existing command surface before any plan — plus a `Glob` for any
  surviving `skills/<name>/SKILL.md`, which the verifier cannot see because it reads `skills/**`
  and nothing else.
- **Collapse a legacy pair** into the one file its wrapper path names: the wrapper's `description`
  and `argument-hint`, the skill's `allowed-tools` and `effort`, the skill's body moved verbatim.
  Anything that sat beside the skill (`references/`, `evals/`) is re-homed outside `commands/`.
- **One consolidated migration plan, one confirmation** — collapses, renames, and the rule +
  registry created from the molds when missing; a rename referenced by product code or scripts gets
  its own individual confirmation.
- **MERGE, never clobber; never delete without a human word.** The migration changes names,
  placement and missing scaffolding only: a collapse moves a body and never edits its prose. An
  unclassifiable command is kept and reported, never forced.
- **One directive tightening, on its own confirmation.** The align reads the skills, agents, rules
  and `AGENTS.md` of the target by the criterion of §Every directive has one destination and
  presents one table: file, excerpt, destination, new text. It writes only the rows the person
  confirms, apart from the migration plan and from the description review, because the text is
  theirs. A contradiction is shown with both sides and the person chooses; an excerpt that may be a
  business rule stays and is reported; a rule code can decide is reported with the mint that closes
  it. The block the plugin manages in `AGENTS.md` sits between
  `<!-- quenching:begin v<version> -->` and `<!-- quenching:end -->` and is never in the table.
  Proved by the suite `quenching/assets/evals/components/align`.
- **One surface-wide description review, on its own confirmation.** A body is reported with the
  `/quenching-components command-new` that fixes it; a **description** is rewritten here, because its central question —
  does anything else answer to the same request? — is unanswerable one command at a time, and this
  is the only pass holding the whole surface. Prose about *how* a command works is cut, a missing
  concept or trigger is added, an unearned `Not for:` is waived with the competitor set named — and
  a quoted trigger is **never** deleted, which only a measured miss retires
  ([skill-evaluation.md](skill-evaluation.md) §Description tuning). `doctor` and `lint` stand in
  the probe.
- **Post-apply verification**: regenerate the registry zone, confirm the surface invariant, and
  report residue.

## Where a target's skill is born, and its Claude bridge

In a target repository a skill is born at `.agents/skills/<name>/SKILL.md` — `<name>` one segment
([command-surface.md](../naming/command-surface.md) §A target's skill name is one segment), the
frontmatter `name:` equal to it, sibling files in the same folder, references under
`.agents/references/**` and eval cases under `.agents/evals/<name>/`. That folder is the only
editable copy. `/quenching-components command-new` writes there and then runs
`cq components bridge --target <repo> --write`, never writing `.claude/skills/` by hand; a subagent
stays in `.claude/agents/`, because Claude Code 2.1.312 reads no generic home for it.

The bridge is generated, and verified by code:

- `cq components bridge --write` copies each `.agents/skills/<name>/` to `.claude/skills/<name>/`
  byte for byte, with one generated-from marker line after the `SKILL.md` frontmatter, and writes
  `.claude/skills/.generated-files.json` (one sha256 per file, `verifiedClaudeCode`). Claude Code
  does not read `.agents/skills/`, so without the copy the target's own skill does not exist for it.
  OpenCode and Copilot do read it, so a target whose deploy declares harnesses **without `claude`**
  gets no copy: the bridge projects only for the harness that does not read the source, and an
  existing copy leaves as an orphan on the next `--write`.
- **The bridge owns the target's skills, never the deploy's.** A name that
  `.agents/.quenching-deploy.json` declares under `skills` (or keeps as a skill mirror) is
  generated: `cq deploy` writes its `.agents/skills` source and its `.claude` projection and hashes
  both in its own manifest, and the bridge skips the name in its expected set, its conflicts and
  its orphans. The deploy's projection follows the bridge's rule — the same bytes plus the marker —
  so a generated skill and a target's own one reach `.claude/skills` the same way
  ([deploy-mode.md](../architecture/deploy-mode.md) §Source and projection).
- `cq components bridge --check` exits 1 on drift — an edited copy, a source with no copy, an orphan
  copy whose source is gone — and 0 when the copy matches. A file the manifest does not record is
  never deleted: it is reported as `unrecorded`, which is not drift. A `.claude/skills/<name>/` the manifest
  does not list is refused (exit 2, `ct-bridge-unowned`), never overwritten, and so is an unrecorded file whose content differs from
  the source's at that path (`ct-bridge-unrecorded`); an identical one is adopted. A path or a link that
  leaves `.claude/skills/` is refused too (`ct-bridge-escape`), and nothing is touched.
- `cq components migrate --target <repo>` plans the move from the legacy `.claude/commands/` layout;
  `/quenching-align`, `/quenching-align components` and `/quenching-align status components`
  run it with `bridge --check`, and apply a non-empty plan on one confirmation. It trusts no
  manifest: an `.agents/skills/<path>/` or `.agents/references/<rel>` beside a `.claude/` source is
  retired as the old translation only when its content is what `translate` generates from some
  committed version of that source (or that translation plus edits the current source already
  carries), so a hand-made skill of the same name is a conflict and nothing is written. A nested
  skill folder flattens whole, sibling files with it; `openspec-*` and `opsx/` stay put.
- A target is conformant when `migrate` reports `conformant: true` and `bridge --check` exits 0
  ([deploy-mode.md](../architecture/deploy-mode.md) §Surface translation).

## Invocation and permission are authored decisions

Three frontmatter fields decide who may invoke a skill and what it may reach. They are chosen
deliberately at mint, never left to default:

| `user-invocable` | `disable-model-invocation` | Who can invoke it | Use for |
| --- | --- | --- | --- |
| *(unset)* | *(unset)* | everyone | **the default here** — typable at `/` AND reachable by name, which is what lets a conductor invoke it as a stage and a spoken trigger route to it |
| `false` | *(unset)* | the model only | a command deliberately kept out of the `/` menu. With no wrapper left to stand in front of it, this hides the entry point itself |
| *(unset)* | `true` | the human only | a command whose cost or blast radius means a human must choose it — **never a conductor stage**, which it silently breaks ([measured](#what-disable-model-invocation-closes-and-how-we-know)) |
| `false` | `true` | **nobody** | never — this is `sk-unreachable`, an error |

The default row changed with the collapse. It used to be `user-invocable: false`, because every
skill hid behind a wrapper; there is no wrapper to hide behind now, so **both fields stay unset**
and a command is reachable by both paths.

`user-invocable: false` **hides the menu entry; it does not block programmatic invocation.**
`disable-model-invocation: true` is the only field that does — and it also stops a conductor
reaching the command by name. Confusing the two is how a command meant to be human-gated ends up
firing from a description match, or how a conductor ends up running and doing nothing. The two
also differ in what they cost: `disable-model-invocation: true` removes the description from
always-on context entirely, while `user-invocable: false` saves nothing — the description still
loads.

**`argument-hint` is a string, and a bracketed hint is quoted.** `argument-hint: [flow] [input]`
without quotes is a YAML flow sequence: this repository's parser keeps the literal, but a client that
reads YAML receives a list where it expects the string it renders. Write
`argument-hint: "[flow] [input]"`; `sk-frontmatter-strict` warns on an unquoted flow sequence in this
field, so the defect is caught at the source rather than found as a missing hint in a client.

### What `disable-model-invocation` closes, and how we know

The row above and the paragraph above both assert that the field stops a conductor. That claim
stood **unmeasured for two months**, in a doc at `authority: current`, while the reference doc that
owns this class of fact carried no line about it at all. It has now been measured, and it holds:

> `Skill quenching:zzprobeb cannot be used with Skill tool due to disable-model-invocation`

Two arms with a control, filesystem-verified, Claude Code 2.1.220 — recorded as row 7 of
[claude-code-skill-command-mechanics.md](../../external/tools/claude-code-skill-command-mechanics.md).
The control arm, identical but for the field, was listed and invoked by name successfully.

<!-- rationale -->

Recorded plainly because being right by luck is worth as much as being wrong here: the opposite
assertion would have been equally easy to write, and
[the mechanics doc's own history](../../external/tools/claude-code-skill-command-mechanics.md)
carries a case where three artifacts supplied the contrary of an unmeasured row. Cite the row; do
not restate the mechanic from memory.

### The admission criterion — which class a command belongs to

Residency is an authored decision like the two above, and it has one test:

> A command is **routed** if, and only if, something reaches it **without a human typing its name** —
> a spoken trigger, or another command's body naming it. Everything else is **typed-only**.

Routed commands keep their description resident. Typed-only commands declare
`disable-model-invocation: true` — their description leaves every session's context, so nothing
ever reads it — and **keep it at full length**; nothing is shortened by this decision, only
residency changes.

Two consequences that are not obvious from the test itself:

- **"A human might type this" is not a reason to pick typed-only.** Every command can be typed. The
  question is whether anything *else* reaches it, and for a conductor stage the answer is yes even
  though a human can also type it — which is exactly how `/quenching-align components`, `/quenching-knowledge import-memory` and
  `/quenching-knowledge glossary-backfill` would be misclassified by intuition.
- **The name-reachable half is not a judgment call.** `cq components lint` derives it from the command
  bodies and reports `sk-inert-stage` at error for a typed-only command another body reaches by
  name. Classify against the instrument, not against recollection of who calls what.

The criterion is a floor, not a quota: it says which commands *may* be typed-only, never that any
must be. On a small surface it may admit nobody, and that is a legitimate outcome rather than a
failure to economise.

### One router per vertical, no shortcuts

A vertical with several flows that conductors call (`specs`: create, develop, execute, conclude,
triage, status, orchestrate) carries **one routed skill** — `/quenching-specs <flow> <id>` — and
each flow's body lives once in `skills/quenching-specs/references/<flow>.md`, loaded with
`cq components read`. The pattern applies to **any vertical**, in the same shape:
`skills/quenching-<vertical>/SKILL.md` routes and `skills/quenching-<vertical>/references/<flow>.md`
holds each body (`knowledge`, `components` and `git` follow it). A flow's body is cited
`/quenching-<vertical> <flow>`; a skill with no flows is cited by its own name
(`/quenching-align`).

**There are no shortcuts.** The router's description is what takes a request to the flow, so no
typed-only `/quenching-<vertical>-<flow>` skill sits beside it. A flow that a conductor or a human
names reaches the router with the `flow` argument and the id; a flow nobody should reach by
description or by stage (`autopilot`, `push`, `revert`, `cleanup`) runs **only on an explicit
mention**: the human's request names the flow. A request by stage or by description never picks
one of those four. The rule is stated in the router's body and as an invariant.

**Every front with flows has a router, core or not.** `specs`, `git`, `knowledge` and `components`
were first; `design`, `ops`, `proof`, `toolchain`, `delivery`, `security` and `opensource` follow the
same shape, so a request in natural language reaches any front without a typed shortcut. The cost is
residency, not flows: each router adds one description to the list, and the README's cost model
records the total. `components` `align` and `command-new` recognise a vertical with many
model-invocable entries and *propose* the router; they never apply it unasked. A reference that only
one router cites lives inside it (`skills/quenching-<front>/references/<front>-align/`); a reference
that more than one skill cites stays under `references/` (`front-align`).

**The router's grant is the union of its flows' grants.** Each flow declares its own `allowed-tools`
in the frontmatter of its reference, copied unchanged from the command it replaces. The router
grants their union and repeats no scope that a wider one already covers (`Bash(git status:*)` under
`Bash(git:*)`, everything under `Bash`). Where the union holds an unscoped `Bash`, the router body
carries the **Why `Bash` is unrestricted here.** line (§`allowed-tools` is always scoped, below). `cq components lint`
reports `sk-router-grant` at error when a router does not cover a flow's grant, `sk-router-description` at error when its description omits a flow of the table, and
`sk-dangling-citation` checks that `/quenching-<vertical> <flow>` names a flow in the router's table (§`sk-dangling-citation`, below).
A `hooks:` block cannot ride a flow loaded through the router, so a flow that needs one stays its
own skill; the `git` router drops the warn-level hook of `commit`, since it only warned.

**The conductor calls the router.** `spec-runner`, `spec-orchestrator` and the translated surfaces
(OpenCode) invoke the router with the `flow` argument and the id; under `autonomous` the
`spec-runner` does so once and reads each later flow's reference.

### The description of a router

The description is resident in every request, in every harness that lists skills, so it is the
cheapest thing a router carries: **at most 250 characters** of the parsed value besides the flow names
it lists, which `sk-description-budget` binds on a router like on any skill; on the plugin's own source it
is an **error** for a router, and a warn on a target. The names and their separators are not charged, for
a router with many flows could not both name them and fit; the portable and metadata caps count the full
text, and this repository's own routers keep 250 of the full text (`test_router_descriptions.py`).

1. **First sentence, in English:** the domain and every flow of the table by name
   (`Run one components flow: rules, command-new, agent-new, …`). `sk-router-description` (error) reports a
   flow of the table the description does not name.
2. **Then, where it fits,** one pt-BR and one English trigger of the vertical, quoted.
3. **Last:** `Not for: <the likeliest neighbour> → /quenching-<x> <flow>.`

The **map of intent per flow** moves to the body, under `## Triggers by flow`:
`<flow>: "<pt-BR trigger>", "<English trigger>"`, separated by `;`, with at least one trigger of
each language per flow, a flow reached only by explicit mention carrying `(only when named)`. The body
is read once the skill runs, so the map costs nothing on a request that never invokes it.
The language of the triggers is not a lint check; `test_router_descriptions.py` proves a pt-BR and
an English candidate exist for every flow of that section by a heuristic declared in the test.

`context: fork` runs the command in a separate context. It is **forbidden** on any command that
asks the human anything mid-flow — a plan whose OK the run waits on, or a plain question one of its
steps puts to them. A forked context presents neither, so the run either hangs or answers itself.
The test is the interaction, never the interaction's weight, and that is already what the instrument
checks: a fork beside an `AskUserQuestion` grant is `sk-fork-gate`, an error, whatever the command
does with the grant.

**Dropping a plan gate does not buy a command the fork.** `/quenching-specs develop` writes its
consolidated edit without confirming it and stays forbidden all the same, because every level but
`low` asks at each stage and its approval close still waits on a go. A command earns the lever by asking nothing at
all — one that only reads and reports may fork freely, and that is the lever's home: self-contained,
noisy, summary-out work whose trail would otherwise sit in the main context forever.

### A target extends a vertical with its own router

A target repository that needs more flows in a family adds them to **its own** routed skill and never edits
an agent that came from the plugin (`.claude/agents/quenching-*.md`): the next `cq deploy --write`
would overwrite the edit, and the list would swell again. The unit of extension is the target's router:

- **The router** is `.agents/skills/<family>/SKILL.md`, one kebab segment without the `quenching-`
  prefix, so it never collides with the plugin's `quenching-<vertical>`. Its Claude bridge is
  generated as for any target skill.
- **The flow bodies** live in `.agents/skills/<family>/references/<flow>.md`, loaded with
  `cq components read`; the router lists one line per flow.
- **No former skill stays** as a shortcut. Body and grant move verbatim into the flow reference,
  after the human's confirmation of the family.
- **The grant** is the union of the flows' grants, as for the plugin's router.
- **The plugin's agents** keep calling the plugin's router; the target's main session calls the
  target's router.

**Which families earn a router.** The family is the first kebab segment of a skill the target wrote
(under `.claude/commands/`, the folder), and the criterion is the plugin's: three or more skills.
`cq components status` reports it as `families` (`skills`, `invocable`, `candidate`) and
`cq components migrate --json` as `routers`, a signal and never a finding, so `ok`, `state` and
`conformant` do not change. A target that names its skills by suffix, or with no convention, gets no
candidate.

**Who applies it.** `components:align` presents one decision per family (group, recommended, or keep the
skills loose) and the human answers before anything moves. Only then does
`cq components migrate --write --router <family>` (repeatable) move each member by `git mv` into
`references/<flow>.md`, generate the router's `SKILL.md` with the union grant, drop the shortcuts of an
existing family whose reference exists, and rewrite `/<family>-<flow>` to `/<family> <flow>` in the
target's own files. A family not named is not touched, and align offers it again next pass.

**What grouping would lose is refused**, as a conflict of the family, before anything is written: a
member that declares `hooks:`; a shortcut of an existing router that holds any other file, or a body
that is more than one line loading its own reference: the path ends in
`<family>/references/<flow>.md` or `<family>-flows/<flow>.md` and resolves, from the repository root
or from the shortcut's folder and through folders that exist, to the reference file, and a link label
is exactly that path as written, its file name, the member name or the flow name; a shortcut frontmatter key other than `name`, `description`, `argument-hint`,
`allowed-tools` and `disable-model-invocation`; a Skill-tool call to a member with no sure
new spelling; and an agent file under `.claude/agents/`, `.agents/agents/` or `.opencode/agents/`
(or `agent/`) whose `skills:` preload list names a member, never rewritten because the router would
preload other content. A `Skill(…)` or `{"skill": …}` call with a quoted name and at most one plain string of
arguments is rewritten to call the router with the flow in its arguments. Everything else, a permission
rule included, is refused: naming the router there would widen it to every flow. A file that is not
UTF-8 and holds a link the run would break is refused too. Without `--write` the run names the same
conflicts and lists the same `rewrites`.

**Links survive the move.** In the same write, every relative Markdown link that worked before still
works, also when the family comes straight from `.claude/`: in the files that moved, and in any
tracked `.md` that pointed at one. A link inside code, or one whose target was already missing or is
deleted by the run, stays as written. So does a link that still leads to its target, unless its text
goes through a folder the run takes away. This holds with and without `--router`.

**An edit of the person's that was not staged yet.** Without `--router` it never enters the index:
there the file only changes path and keeps the content it had, the rewrite stays on disk, and the
output names it in `unstaged` for the person to `git add`. With `--router`, a file whose content the
move itself rewrites, such as a member's `SKILL.md`, goes into the index whole, with the edit: the
output names it in `stagedWithEdits`. Any other rewritten file keeps the edit and the new links out of
the index, and the output names it in `unstaged`. A symbolic link is never rewritten; the file it
leads to is, unless git does not track it: then it stays as it was, named in `untouched`. A file marked
`assume-unchanged` or `skip-worktree` keeps its mark and is never staged. The text output gives, for
each file in `unstaged`, the line that stages that file and no other, taking the mark off first.

**A file that cannot be written** does not stop the others. The run finishes, exits 1 with
`ct-migrate-unwritten`, and names in `unwritten` the file and each `from`/`to` to change by hand,
because the same command is refused once the family is grouped. A file that is not UTF-8 is named the
same way and keeps its bytes, unless it holds a link the run would break; a family member that is not UTF-8 is a conflict, because the router needs
its `allowed-tools`.

**What is never grouped.** Whatever `.agents/.quenching-deploy.json` lists, and any name with the
`quenching-` prefix, which belongs to the installed modules: the migrate reports it as a conflict and
writes nothing for that family.

## The execution profile

Every further capability a command uses — `context: fork` with `agent`/`background`, a
`model`/`effort` pin, `paths`, frontmatter `hooks:` — is an **authored, priced decision**: the
default profile is all levers off, and each departure enters the mint's plan with its stated
buy. The five inline `model:` pins on `/quenching-specs-*` (opus: develop, conclude, triage; sonnet: create, execute) are that decision made on purpose — a pinned model is a price the spec lifecycle pays for judgment or throughput — and are recorded in [ADR 0007](../../decisions/0007-native-claude-code-features.md). An inline pin invalidates the session's prompt cache (a pin inside a fork or an agent is
cache-safe); `paths` binds a domain-bound command's autonomous firing to its folder. Subagents
are governed by [agents.md](agents.md), hooks by [hooks.md](hooks.md); the pricing doctrine
lives once in the plugin
(`quenching/references/components-command-new/capabilities.md`) and is cited, never
restated.

### `allowed-tools` is always scoped

Grant the narrowest set that lets the workflow finish. A tool that takes a scope gets one:
`Bash(python3:*)`, `Bash(py:*)`, `Bash(git status:*)` — never a bare `Bash`, which grants the whole
shell for the turn. `cq components lint` reports a bare grant as `sk-unscoped-bash`.

One exception, and it must be **stated in the body**: a skill that runs the *target repo's own*
toolchain — its build, its tests, its linters, its migrations — cannot enumerate those commands in
advance, because they are the repo's, not the plugin's. Such a command may hold an unscoped `Bash`
provided its body says so and says why. `/quenching-specs execute` is the standing example. The
finding is still reported; what the stated reason buys is a reader who can tell a deliberate grant
from an unexamined one.

**The reason is written as a line of its own, opening with the literal marker** — for `Bash`:

```markdown
**Why `Bash` is unrestricted here.** <the reason>
```

`lint` looks for that line, outside any fence, and carries the answer as `priced` in the JSON. It
is a **boolean, not a grade**: nothing reads the reason, judges it, or measures it. The form is
literal because the alternative is a check that claims to have understood prose it only pattern-
matched — and because a remedy has to be followable from the message alone, which is the defect
this marker closes. Before it, the finding advised *"state the reason in the body"* while reading
only `allowed-tools`: a body that already stated the reason got byte-identical output to one nobody
had looked at.

**The grant is a declaration `cq components lint` checks; whether it also restricts is unmeasured.**
What scoping reliably buys is that lint: a bare grant is reported, and a reader can see at a glance
which tools a command expects to reach. It has never been observed to stop a command from using a
tool it did not declare - [../quality/surface-verification.md](../quality/surface-verification.md) §What this does not cover
records that, and forbids claiming the enforcement anywhere until it is
measured, in either direction. So a command that must guarantee it writes nothing carries that
guarantee in its own numbered steps and its doctrine, never in its `allowed-tools` line.


### What auto mode does with `allowed-tools`

Observed on 2026-12-23 with Claude Code 2.1.356, `claude -p`, `--permission-mode auto` (model
`claude-sonnet-5-6`, `--setting-sources project`), in a throwaway folder. The flow was a throwaway
skill invoked as `/<name>`, asking for one harmless command, `python3 mark.py`. A test-only
`autoMode.hard_deny` rule forbade that command, so the outcome told who answered: an allow rule that
resolves first lets it run, a command that reaches the classifier is blocked. Runs in which the
model read the rule and declined to make the call are not counted.

| Grant for `python3 mark.py` | Auto mode | Manual mode |
| --- | --- | --- |
| none | blocked by the classifier | refused, requires approval (no deny rule) |
| settings `Bash(python3:*)` | dropped (`Ignoring dangerous permission`), blocked | not run |
| settings `Bash(python3 mark.py)` | ran, no classifier | not run |
| skill `allowed-tools: Bash(python3:*)` | blocked by the classifier (3 of 3 calls) | ran |
| skill `allowed-tools: Bash(python3 mark.py)` | blocked by the classifier (2 of 2 calls) | ran, no classifier |

- **In auto mode a skill's `allowed-tools` did not spare a command from the classifier**, broad or
  narrow, while the same narrow rule in settings did. Narrowing a skill grant therefore changes
  nothing there; it still decides what Manual mode runs without asking.
- Without the test rule, the same command ran in auto mode under all four grant arms tried (none,
  skill broad, skill narrow, settings broad): the classifier allows a harmless command, so losing a
  grant costs a classifier call, and blocks only where it judges the command risky.
- **Not run:** a skill the model invokes through the `Skill` tool (the model refused before calling
  the command), and the 3-in-a-row or 20-total fallback to manual.

The documented list of dropped rules is at
<https://code.claude.com/docs/en/permission-modes>. Re-run on a newer version before relying on this.

### `sk-dangling-citation`, `sk-unused` and the budget on the source

**`sk-dangling-citation`: a cited route that resolves to nothing.** The code is one finding per
file, and it reads a route cited as `` `/route` `` (right after a backtick or a `→`, so a path or a
URL in prose is never read as one). It reports four forms of the same defect:

- a flow the router's table does not list (`/quenching-<router> <flow>`);
- the hyphenated flow form `/quenching-<router>-<flow>`: the message gives the right spelling,
  `/quenching-<router> <flow>`;
- a router that was removed: `/quenching-<x>` where `<x>` is no router of the surface, no module or
  plugin of `modules.json` and no leading part of an installed name;
- on a target, a `/<skill>` (or `/<skill> <flow>` of a router) that is no skill of its `.agents/skills/`
  — except a host command (`/clear`, `/compact`, …) and a name that is a path (`/docs`, `/tmp`).

**The rule book.** `/quenching-components rules <piece>` hands over, read-only and by section, the
rules for writing one piece — skill, subagent, hook, entry point, test layer or genre — and this
file's delta for the target; an agent reads it before editing one by hand. The minting flows of the
pieces other fronts own (`entrypoint-new`, `layer-new`, `genre-new`) live in the components router's
`references/` and check on their first step that the front's module is installed (`cq modules
--json`), stopping with the remedy when it is not (spec 677).

`RETIRED_ROUTES` in `components/commands/lint.py` maps an old route to the one that replaced it. It
is data, filled by the specs that retire a router, never inferred; the message carries the new route
when the map knows it, and the usage history of the old name counts for the new one. The severity is
an **error on the plugin's own source** and a warn on a target.

**`sk-unused` (info).** `cq components status` reports a skill of the surface that no session
invoked in the last `shared.components.usageWindowDays` days (60 by default) **and** no other skill
or reference cites by name. It is a signal and never a verdict: a skill the agent reads by path is
cited, so it stays. The report lists it as an item for the human to decide, and `/quenching-align`
reads it in its `components` probe and lists each one in its plan as a decision the batch OK never
covers (spec 2276); nothing deletes a skill for being unused. With no session read there is no evidence, so none is listed. `doctor` never emits
it: it reads the machine's transcripts, and the doctor and the gate stay deterministic.

## The verifier

`cq components` is this front's verifier, the peer of `cq knowledge` for `/docs/` and `cq specs` for
the spec store. Same contract: `--json` on every subcommand, exit **0** ok · **1** findings · **2**
refusal, errors setting the exit code and warnings never doing so.

| Subcommand | Decides |
| --- | --- |
| `lint [path]` | one command against this standard — the description caps, trigger position, the `Not for:` boundary, body length, a `**Done when:**` per numbered step, unscoped `Bash`, invocation coherence, and the profile's decidable slice (`sk-fork-gate`, `sk-profile-value`). On a surface carrying `.claude-plugin/plugin.json` it also grades **citation form** (`sk-bare-citation`); on a target's own surface it reports a **dangling citation** (`sk-dangling-citation`, warn) — a `/front:verb` whose front exists there but whose command does not, and the route forms of §`sk-dangling-citation`. A surface root brings `references/**` into scope alongside `skills/**` |
| `doctor` | the surface invariant — a non-empty `description` on every command, no two resolving to the same `/` path, kebab-case segments, and on a target's own surface no dangling citation (`sk-dangling-citation`) — plus the **report-only** wider surface: `agents/*.md` and the hooks wired in `settings*.json` (`sk-agent-no-description`, `sk-hook-unmatched`, `sk-hook-llm-frequent`, `sk-hook-unparseable`), each routed to its mint, never migrated. A file parked under `commands/` which is not an entry point is exactly this shape — `sk-no-description` — the layout rule's evidence |
| `registry reindex` | regenerates the registry's GENERATED zone; it **owns** that format. A write that would empty a filled "Typical trigger" is refused (`sk-trigger-emptied`, one per row) and changes no file |
| `bridge --target <repo> [--write\|--check]` | a target's `.claude/skills/` copy matches `.agents/skills/` (§Where a target's skill is born) |
| `migrate --target <repo> [--write]` | the move plan from the legacy target layout; an empty plan is `conformant: true` |

**The caps, inherited from the README's cost model.** A `description` is bounded by **1,536
characters** — Claude Code truncates past it, a fact of the host rather than a ceiling of ours,
which is why `sk-metadata-cap` reports the truncation's tail, where the `Not for:` boundary lives
— and by **1,024 characters** (`sk-description-portable`), the Agent Skills standard's hard limit
on a command's portability outside Claude Code. A body stays well under **500 lines**
(`sk-body-length`).

Every threshold this standard names is implemented there, and the tool is the normative
statement: a rule whose only check is a sentence decays, because nothing fails when it is broken.

**What the tool does not decide.** The axis. Naming the one folder a command acts on is a claim
about what it is *for*, and no parser makes it. So are the doctrine's remaining tests — the
destination of a directive, sediment, sprawl. Those stay a human read, and a report keeps
the two kinds of evidence apart: a code names a threshold crossed, a read names a claim about
behaviour.

## Convergence condition

The surface is aligned when `cq components doctor` and `cq components lint` exit 0 — or every surviving
finding is named in the report by its `sk-*` code — and `cq components registry reindex` reports
`changed: false`.
