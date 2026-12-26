---
type: standard
title: Subagent authoring
description: When work becomes a subagent, the definition contract for .claude/agents/, and how the surface is inventoried
resource: quenching/skills/quenching-components/references/agent-new.md, quenching/references/components-align/align.md, quenching/assets/bin/quenching/components/**
tags: [automation, agents, delegation]
timestamp: 2026-12-26
audience: both
authority: current
source: skill-front capability research (2026-07-27) — hookify/plugin-dev/agent-sdk-dev + official docs; instrument-and-extend-skill-front plan section 6; spec 2163 (2026-11-03); spec 656
maintainer: quenching
---

# Subagent authoring

<!-- rules -->

A **subagent** is a delegation: work runs in a fresh context and only its result returns.
A target's own definition lives in one file at `.claude/agents/<name>.md`, minted by
`/quenching-components agent-new` under one plan → one OK, inventoried (report-only) by
`/quenching-align components`. The plugin's six agents are one source in `quenching/agents/*.md`
with three generated projections; a target's own agent is never projected (§The client
projections).

## When work is a subagent — and when it is not

Whether a wait is safe and what a new context pays differ per harness; read them from
`cq components session cache` ([context-discipline.md](context-discipline.md) §The prompt cache is a
per-harness measurement). Delegate when the returned summary is **much smaller than the work** that produced it (a
repo-wide sweep, a many-file audit, a read that ends in one table), when slices run in
parallel, or when the tool set must be narrower than the conversation's. Keep work inline
when its output is as large as itself (a rewrite lands in context anyway), when it is one
quick lookup, or when the handoff context would cost what the isolation saves. A recurring
*workflow* is a command; a delegated *unit of work* is an agent — the two are not rivals,
and a command may invoke an agent as one step.

## The definition contract

- **`description` is always-on context** — the same cost discipline and caps as a
  command's, counted on the parsed value. It states what the agent does **and when to invoke
  it**; an empty one is `sk-agent-no-description` (the agent can never be delegated to).
- **`tools` is scoped** to the narrowest set — read-only (`Read, Grep, Glob`) for a
  verifier; omitting the field grants everything, which is a choice a reader must be able to
  see was made.
- **`Skill` in a fenced `tools:` is a hole.** A skill's `allowed-tools` widen the agent that runs
  it, and `Skill(<name>)` restricts nothing (measured, Claude Code 2.1.294), so an agent without
  unrestricted `Bash` never holds `Skill`: it `Read`s the command body and follows it with its own
  grants. `cq components lint` reports the breach as `sk-agent-skill-widens` (spec 1365).
- **A `cq` grant is written with the launcher's path once installed.** `cq deploy` turns
  `Bash(cq <verb>:*)` into `Bash(.agents/quenching/bin/cq <verb>:*)` and leaves the body's `cq <verb>`
  as shorthand. The harness matches the typed command literally, so the agent types the path its grant
  shows. `sk-agent-grant-gap` is a warning when the grant names that path (or its `.cmd` twin) and the
  body types bare `cq …`, for a user's agent and a shipped one alike. Another path, a `sudo` or
  `python3` before it, or a command with no grant is an error.
- **`model`/`effort` pins** are cache-safe here (the agent owns its context) but follow the
  same policy as everywhere: mechanical extraction may run cheap; judgment — anything that
  gates a deletion, ranks, or authors — inherits the session's.
- **`skills`, `memory`** are opened deliberately, never defaulted into: a
  preloaded skill's full body persists for the whole run, and agent memory is a recurring
  per-run cost.
- **The body is a system prompt, in second person** ("You are…") — a command body is
  imperative; the two voices never mix.

## The client projections

A plugin agent is ONE declaration in `quenching/agents/*.md` and three generated files:
`.claude/agents/quenching-<name>.md` (the Claude format, with `--harness claude`),
`.opencode/agents/quenching-<name>.md` (`mode: subagent`, with `--harness opencode`) and, when the
target declares `shared.projections: ["github"]`, `.github/agents/quenching-<name>.agent.md` (the
Copilot custom-agent format). `cq deploy` writes all three from the same bytes; none is edited by
hand, and `cq deploy --check` owns the drift. The `codex` harness gets no agent file: it receives
the skills in `.agents/skills` and the MCP registration only.

The Copilot projection maps the grant the Claude one already carries, never the raw source:
`Read` → `read`, `Grep`/`Glob` → `search`, `Edit`/`Write` → `edit`, `WebFetch`/`WebSearch` → `web`,
`TodoWrite` → `todo`, `Agent`/`Task` → `agent`, a `Bash` grant → `execute` (below), and
`mcp__quenching__<tool>` → `quenching/<tool>` (`quenching/*` for the whole server). `<tool>` is a
published `<pillar>_<class>` name ([mcp-server.md](../architecture/mcp-server.md) §Closed catalog):
a `Bash(cq <verbs>:*)` grant becomes the group tool of each verb under it, so it also reaches the
other verbs of that pillar and class — never another pillar or class, and a read-only agent stays
read-only. `Skill` has no
Copilot alias and is dropped; a head with no mapping refuses the deploy (`ct-deploy-source`), so a
capability never disappears in silence. The mount filters the names the same way: a pillar the
server does not publish declares no tool, and a narrowed deploy keeps the shell grant of a verb
whose tool the mount hides (`mcp/coverage.py`).

**The text follows the mount the same way.** A body is written for the whole server and cites
`<pillar>_<class>(verb="<v>", k=v, …)`; with a named `shared.mcp.mount`, the deploy renders each
citation of a pillar the mount hides as the `cq <pillar> <verb> …` line of the target's launcher
(`deploy/citations.py`, the arguments mapped from the verb's own `build_parser()`, never a table),
over the installed `.agents/quenching/`, `.agents/skills/`, `.claude/` and `.opencode/` text, so the
model is never sent to a tool the session lacks. A citation on a line a `cli: <reason>` marker
covers is left as written, so the worked mapping of `align/tool-resolution.md` §The fallback keeps
both sides. Mount `all` or none rewrites nothing, and the source
in `quenching/` stays written for the whole server. A citation the deploy cannot render (an argument
with no flag, `verb="help"`, a call that never closes) is the lint finding `sk-mcp-hidden-citation`;
under a named mount `sk-cq-cli-citation` does not fire for the pillars it hides in the installed
text, while the lint of the source ignores the checkout's mount. A target that
moves from a named mount back to `all` gets the tool form again by redeploying from the source, not
from its already rendered payload.

**`execute` is all or nothing on Copilot**: the client has no shell with a scope, so a
`Bash(<prefix>:*)` grant is either covered by the MCP tools or becomes the whole shell. The Copilot
projection narrows the grant whenever the deploy registers the server and `shared.mcp.cliFallback`
is off, in any mount, independent of the narrowing the other projections apply. A prefix grant the
published tools cover becomes `quenching/<tool>` and the agent gets no `execute`; only the residue
(a verb with no tool, or a pillar the mount hides) and a repository with no registered server or
with `cliFallback: true` keep `execute`. That shell is wider than the Claude grant, so the body
carries the prefixes as one line of prose and the deploy warns `copilot-unscoped-shell` per agent,
naming the prefixes. It never refuses: the reviewer would lose its gate. An agent only loses
`execute` through this rule, never gains it.

The model band projects too. The source's `model`/`effort` are a band, not a client id: `opus` and
`sonnet` map to an ordered list of the client's models, strongest first, written as `model` with
`effort` as `reasoning-effort`. The small tier never enters a plugin agent's band: `haiku` refuses
(`ct-deploy-source`), because judgment never descends and `import-memory` stays never-`haiku`
(ADR 0014). The list is dated client data — one line per client change, like the bench's
`THRESHOLDS`.

`include-custom-instructions: true` carries the repository's `AGENTS.md` into the Copilot
subagent's context, and `target: github-copilot` interprets the file with the Copilot schema. No
`.github/copilot-instructions.md` is generated: the root `AGENTS.md` is already the shared
instruction format, and the Copilot code review reads it. The review's own reach is a **seed**:
with the same `github` projection and a standards index, `cq deploy` writes `REVIEW.md` once
(never in the manifest) pointing `/docs/standards/index.md` and `/docs/glossary.md`; the
repository owns and edits it ([deploy-mode.md](../architecture/deploy-mode.md)
§Copilot setup steps and the review seed).

**The projection is opt-in by the repository.** `shared.projections: ["github"]` writes
`.github/agents/`; without the key a target gets no `.github/` file, so a repository without Copilot
carries no second register. An unknown value refuses with `ct-deploy-projection` before anything is
written, and each projection is listed in the deploy manifest, so removing the key removes the files
on the next `--write`.

### The scouts in OpenCode

An OpenCode action no rule names keeps the default, so the translation of a `tools:` line leaves
the web, Code Mode and other servers' tools open. The two scouts read untrusted text, so each file
carries a closed map of its own. The one of `spec-scout` **denies by name** (`translate.OPENCODE_CLOSED_AGENTS`; the single-word tools are
in `OPENCODE_DENIED_TOOLS` of `deploy/translate.py`): every MCP tool but `quenching_specs_read`, the
web, Code Mode, skills, questions, sub-agents, and every shell command but `cq specs show`, with
redirection denied. `components read` is out in both forms, because it returned a file that `read`
had been refused. It is not deny-first: a re-allowed `read` would come after the person's own rules
and widen them. Claude Code's `tools:` line is already an allow list and does not change.

The map of `session-scout` is **deny-first**: it allows `read` of one file, the
`quenching/sessions/<run>/extract.jsonl` under git's common directory, and nothing else, so it
widens no rule of the person beyond that file. `.git` stays in each pattern, because git commits
nothing under it: a link committed in the tree with the same ending is refused. A bare main
repository has no `.git` in the path, so the read is refused there. Another repository's batch
matches too; its run name is random and the agent can list no folder. In Claude Code `Read` is not
limited by path.

**The live test** (`quenching/tests/test_opencode_scouts_live.py`) reads the tools the installed
OpenCode offers, through a local stand-in for the model, with its own HOME and no model call. CI has
no OpenCode and skips it: run it on a person's machine after each OpenCode upgrade, with
`QUENCHING_OPENCODE_REQUIRED=1`, where a skip, a CLI that does not answer or a failed control is a
failure. A new single-word tool stays open until it is added to the list, and this test is what
finds it. It does not see the tools of the person's global plugins, nor tools OpenCode offers only
for some models or settings. A session permission rule, or the person redefining the agent, widens
the map again; the deploy writes neither.

**The proof line.** `test_opencode_scouts_proof.py`, which CI runs, requires below the hash of the
two generated maps. Write it only from a live test that passed; a change of a map needs a new one.

scout-proof: 89d8a4dae7012585 2.5.1+2.6.7 pass 2026-12-26

## The verifier shape

The highest-value agent for a kept-conformant repo: it **inspects and reports; it never
edits**. Its definition carries numbered check areas, an explicit **"not checked here"**
list (the false-positive control), *if-present* guards on optional features so minimal
artifacts pass clean, and a fixed report — status, critical findings, warnings, passed
checks, recommendations citing the standard each applies. Fixes re-enter through the
command that owns authoring, under its own confirmation.

The full pricing doctrine lives once, in
`quenching/references/components-command-new/capabilities.md`
§Subagents; this standard is the repo-side projection of it.

## The research profile

The operative profile lives once, in
`quenching/references/specs-develop/questions.md` §Surface refinement — the distributed contract
every target carries. This standard is the repo-side projection of it: the research sub-agent
answers one kind of question, what current practice says when the plan a spec's definition depends
on it, and the citation rule in `quenching/references/align/evidence-doctrine.md` §3 governs it.

- **Read-only, and wider than a verifier.** `Read, Grep, Glob, WebSearch, WebFetch` — never `Edit`,
  `Write` or `NotebookEdit`, and never `Bash`. It inspects and reports, like every verifier-shaped
  agent.
- **One table, no trail.** Per row: source URL, publication date, retrieval date, the claim, and
  what it would change in this spec. A source with no publication date says `undated`; a claim that
  cannot carry the three source facts is dropped rather than hedged.
- **Never writes and never decides.** The table is material for the orchestrator's own questions:
  the orchestrator writes the spec, chooses the alternative and cites the row. A web source grounds
  an alternative or a rationale; it never grounds a binding rule alone.
- **The return stays bounded** — the table, an explicit *not checked here* list, and no raw page
  text.

The definition pass consumes it in `## Alternatives Considered` or `## Design`, carrying the same
three facts beside the claim it supports.

## Plugin-shipped agents

The plugin ships exactly six agents in `quenching/agents/`, five prefixed `spec-` and
`session-scout` (as opposed to a target's own `.claude/agents/`). Each is one declaration with the three projections above; a
target's own agent stays Claude's interface and is never projected. Git (branch, commit, PR, merge,
cleanup) and decomposition into slices are flows of their verticals, not agents:
`/quenching-specs develop` proposes and captures the slices in the main session, and the
orchestrator publishes after the verifier's PASS.

| Agent | Pin | Role |
|---|---|---|
| `spec-runner` | sonnet/medium (opus when `complexity: high`, passed by the orchestrator) | Builds ONE developed spec in its own worktree (execute, conclude); runs develop only under declared autonomy |
| `spec-verifier` | sonnet/low | Audits the real git and spec state and returns PASS or FAIL with evidence; read-only on the repository, with behavior probes in a throwaway directory from 100 changed lines |
| `spec-reviewer` | opus/high | Reviews an epic's accepted commits for correctness, reproducing what it reports; read-only, once per epic, launched by the autopilot conductor |
| `spec-scout` | sonnet/low | Maps the code and standards a set of specs touches, at most ~2k tokens; read-only |
| `session-scout` | sonnet/low | Reads one extract of what a person wrote in past sessions and returns at most 10 repeated patterns; `Read` alone |
| `spec-orchestrator` | opus/medium | Conducts an epic or a queue, never a single spec; accepts a result only on a `spec-verifier` PASS and then publishes it |

Rules:

- One source file per plugin agent, `name` matching the filename, `description` within the command
  cap; the three projections are generated from it and are never edited.
- `tools` is the narrowest allowlist: an orchestrator holds no `Edit`/`Write`, a verifier and a
  scout are read-only, and delegation is limited to the plugin's own `quenching-specs:spec-*` agent types.
- The shared protocol lives once, in the orchestrator body, which the cache reuses across sessions;
  never in a scratchpad file a prompt points at.
- Every worker and the orchestrator forbid `git stash`, `checkout`, `switch` and `reset`, and end
  in a fixed return report. A worker result is accepted only on a `spec-verifier` PASS.
- **The fixed report carries the gate's exit in a field of its own.** A worker states
  `GATE: pass | fail | not-run — <command>` (or `ci <sha> <conclusion>`, [task-execution.md](../workflows/task-execution.md) §The closing gate may be the PR's CI) and `GATE_EXIT: <code | not-run>` as two lines, in
  every STATE; the verifier reads the code as a claim and never parses a number out of prose. A
  gate that did not run says `not-run` — an omitted line is read as inconclusive, never as a pass: `not-run` is inconclusive too, neither approves the gate nor fails the worker's acceptance, because CI certifies the gate at the merge.
- **A task that writes no repository file is accepted without a commit.** `files: (operational)`
  declares it; the verifier requires a sha only from the tasks that declared paths, and the scope
  check still charges any file the task wrote as an out-of-scope diff, so the marker can never hide
  a change.
- Plugin agents cannot carry hooks, so prohibitions are prose, enforced by the verifier's audit.
- Pass `model` explicitly when delegating; a declared pin may not survive into a subagent.
- Models: no `haiku` for agents that write product code, except the per-task executor of
  `/quenching-specs execute` on a task with a protected oracle (an executable `verify:` whose
  tests sit outside its `files:`, nothing under `/docs/`, projected context ≤ 80k by
  `cq specs estimate --task`) — ADR 0014. Judgment agents (`spec-orchestrator`, `spec-verifier`,
  `spec-reviewer`, `spec-runner`) never descend, and `import-memory` stays never-`haiku`.
