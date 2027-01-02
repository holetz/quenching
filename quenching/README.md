# quenching (plugin)

A team tool for the Claude Code surface of a
repository: **specs, git, knowledge and components** are its core. It carries one canonical **Open Knowledge Format (OKF v0.2)** bundle
of `/docs/` and the tools used to inspect it, force an existing base into conformance,
insert new knowledge, capture terms into a fixed glossary, drain the project's Claude
Code memory into it, import external sources into it, keep the repo's `AGENTS.md` a thin pointer over it, and organize
the repo's own **automation surface** (`.agents/skills/`) under one
taxonomy — so every repository that adopts the plugin looks the **same**. It also carries the repo's
**spec-driven plan lifecycle**: the ten `/quenching-specs` flows over a specs
front stored on a git branch with thin GitHub or Azure Boards cards, with the OKF bundle as its knowledge substrate, driven end
to end by the bundled stdlib `cq specs`.

The **design front** adds one DTCG source at `/.design/tokens.json`, deterministic projections
for Impeccable and editorial media, and a human-arbitrated import path for an Impeccable-authored
`DESIGN.md`. Impeccable remains optional and owns web craft; quenching owns the source, product
projection, genres, and non-web adapters.

**Core fronts** (maintained actively): `knowledge`, `specs`, `git` and `components`. **Non-core
fronts** (`design`, `ops`, `proof`, `toolchain`, `delivery`, `security`, `opensource`): arguments of
`/quenching-align`, not skills of their own (`security` through `status` only), with reduced
maintenance — defect fixes, no new features. quenching is not a
security boundary: the documentation makes no claim that an assistant cannot write through an
available shell or Python interpreter.

All of it sits behind **one interface, repeated on every front**: ONE `align` per front —
probe-first, so a clean front costs a couple of tool calls — that forces the structure into
shape and carries that front's content stages. Read the next section and you know the whole
plugin.

## The eight fronts, the non-converging axes, and the one align per front

The plugin acts on **eight** surfaces of a repository, and the interface is the **same on each**.
Eight local fronts have an align, the specs axis has no local tree to converge,
and one root command spans the eight aligned fronts. The `security` and `git` axes are
**pillars** rather than fronts — they converge no tree of their own, so they carry no align at all
(see [`architecture/align-surface.md`](../docs/standards/architecture/align-surface.md)
§The security subject is pillar-shaped and §The git pillar has no align):

| Front / pillar | Module (a front is an argument of `/quenching-align`, not a skill) | **align** — probe-first, structure + content |
| --- | --- | --- |
| `/docs/` — the OKF bundle | `/quenching-knowledge` | `/quenching-align knowledge` |
| specs — the `quenching` branch, with GitHub or Azure Boards cards | `/quenching-specs` | lifecycle and status commands |
| `/.design/` — the DTCG design source | `quenching-design` | `/quenching-align design` |
| `.claude/` — the automation surface | `/quenching-components` | `/quenching-align components` |
| target-declared operations root | `quenching-ops` | `/quenching-align ops` |
| target-declared verification root | `quenching-proof` | `/quenching-align proof` |
| target-declared toolchain surface | `quenching-toolchain` | `/quenching-align toolchain` |
| target-declared delivery surface | `quenching-delivery` | `/quenching-align delivery` |
| license, community and governance artifacts | `quenching-opensource` | `/quenching-align opensource` |
| the git, release and specs flows — a check over live answers, no tree of its own | `quenching-specs` | `/quenching-align flows` |
| *(pillar)* — read-only security questions | `quenching-security` | **none** |
| *(pillar)* — a repository's own git facts | `/quenching-git` | **none** |
| **all eight aligned fronts, then `flows`** | *(root)* | **`/quenching-align`** |

**The probe comes before the inventory.** Each implemented align opens by running its front's own verifier
(`cq knowledge validate`, `cq design doctor`, `cq components doctor`/`lint`, `cq ops doctor`, `cq proof doctor`, `cq toolchain doctor`, `cq delivery doctor`, `cq opensource doctor`); a clean
probe stops with nothing to inventory, plan, or confirm. Otherwise: one read-only inventory → ONE
consolidated plan → one OK → apply → verify, then the front's content stages, each run only when
the probe found it work:

| Front | Content its align carries beyond structure |
| --- | --- |
| `docs` | drains project memory, thins the harness (moving durable knowledge into homes), and OFFERS the glossary backfill on a cheap proxy — looping to a fixpoint, the one front with a real internal loop |
| `specs` | none driven — an empty section, a complete spec awaiting its close, an unresolved discovery are each **reported with the command that owns it**; every lifecycle action needs fresh human intent |
| `/.design/` | imports or preserves an external `DESIGN.md` only after source arbitration, installs missing brand assets, builds projections, and reports optional Impeccable detector results |
| `.claude/` | audits every command **body** against the writing doctrine — the one thing the migration itself is forbidden to fix — and reports each violation with the `/quenching-components command-new` that closes it |
| `ops` | probes the declared root and router, applies mechanical and structural drift under one plan, and reports judgement findings; status is the read-only view |
| `proof` | probes the declared verification surface, applies bounded gate repairs, reports judgement findings, and keeps status read-only |
| `toolchain` | probes manifests, locks, language pins and tool configuration, applies only bounded repairs, and leaves build policy with the target owner; status is the read-only view |
| `delivery` | probes provider-equivalent workflows, reports pipeline reachability and provenance, and leaves provider, environment, promotion, publication and permission policy with the target owner; status is the read-only view |
| `opensource` | aggregates every owner's catalog answers into the baseline level, writes only the license, community and governance artifacts it owns from pinned templates, and leaves the license, maintainers, contact and funding to the owner; status is the read-only view |
| `flows` | reads what `cq git`, `cq config` and `cq specs` already answer: checks required to merge, the CI proving one tree twice, guards and hooks off, a release stuck half way, keys nothing reads; says which answers the host refused, and asks for most changes one by one |

The cross-front `/quenching-align` conducts the eight aligned fronts and then `flows` in dependency order on one nested OK and **loops
across fronts**, because they feed each other: a spec's distillation is glossary work the
`docs` front must then index; the design front installs product/design standards; the components front creates the rule and registry that the `docs`
listings must carry.

The specs axis has no sweep conductor: each spec is captured, defined, built, reviewed and closed
by the command that owns that stage. Defining and building remain separate decisions, and each
stage's own authorization and verification contract stays visible to the human.

Every entry point shares one contract: any item whose blast radius reaches **product code**
confirms on its own, always — and inside a conducted run, so does every **irreversible close**.
That contract lives once, in
[`align/convergence.md`](references/align/convergence.md).

## The 5 skills

**One folder per skill** — each `skills/<name>/SKILL.md` carries both the description that routes to
it and the body that runs. A router (`quenching-specs`, `quenching-git`, `quenching-knowledge` and `quenching-components`) keeps its flows in its own `references/`, so its rows below are flows, not
extra skills. A front (`design`, `ops`, `proof`, `toolchain`, `delivery`, `opensource`, `flows`, `security`) is no skill: it is an argument of `/quenching-align`, and its text lives in `references/<front>-align/`, published by the front's own module (`flows` by `quenching-specs`). The tables below are the manual, and the count is a property of their rows rather than a
second structural inventory: the `5` in this heading is the manual's canonical displayed total, while
[`tests/test_readme_surface.py`](tests/test_readme_surface.py) reads it and fails the suite whenever
these tables and `skills/**` disagree
([`quality/surface-verification.md`](../docs/standards/quality/surface-verification.md)
§A hand-written inventory of the surface needs a machine holding its lockstep).

**The listing cost.** All six descriptions are resident in every session, so the descriptions are
the always-on cost of the plugin. Each description names its flows and carries at most 250 characters (the map of triggers per flow lives in the
router's body, read only when it runs). The six total about 1.2 thousand characters (about 0.3 thousand tokens); the
ceiling is 6 × 250 = 1.5 thousand characters (about 0.4 thousand tokens). The seven front routers the
plugin carried before spec 676 added about 1.3 thousand characters more to every session.

The split is by front and pillar: `/quenching-knowledge` acts on the OKF `/docs/` bundle,
`/quenching-specs` on the specs branch and its cards, `/quenching-align design` on the DTCG
source and its projections, `/quenching-components` on the target's `.claude/` automation surface,
`/quenching-align ops` on the target's operations surface, `/quenching-align proof` on the target's verification surface, `/quenching-align toolchain` on the target's toolchain surface, `/quenching-align delivery` on the target's delivery surface, `/quenching-align opensource` on its license, community and governance artifacts, and `/quenching-git-*` on a repository's own git facts. Two commands sit at the root. Claude auto-routes to a command by its `description`; typing the command is
the explicit entry point.

### The `knowledge` front — the OKF `/docs/` bundle

| Command | Does |
| --- | --- |
| `/quenching-knowledge` | The single entry point of the knowledge flows: picks one of the twelve flows (add, define, learn, import, import-memory, glossary-backfill, status, documentation build, plan, produce, review, write) by the flow you name and loads that flow's reference; no alias entry stands for a flow. |
| `/quenching-align knowledge` | Forces `/docs/` into the canonical OKF bundle and pulls in the content sitting out-of-band — probe first, then ONE confirmed plan, looped to a fixpoint. |
| `/quenching-knowledge status` | The front's only **read-only** view: where the bundle stands, what is conformant, what drifted. Writes nothing. |
| `/quenching-knowledge add` | Inserts ONE concept doc — right home, right type, honest stamp. |
| `/quenching-knowledge learn` | Captures ONE piece of generic understanding into `concepts/`, for what is true beyond this repo. |
| `/quenching-knowledge define` | Adds or refines ONE entry in the fixed glossary. |
| `/quenching-knowledge glossary-backfill` | Sweeps the whole bundle for terms nobody ever defined, and backfills them. |
| `/quenching-knowledge import` | Imports an external source — files, folders, URLs — into the bundle as many docs, with provenance. |
| `/quenching-knowledge import-memory` | Drains the project's Claude Code memory into the bundle, then clears it. |

### The `design` front — the `/.design/` DTCG source and projections

| Command | Does |
| --- | --- |
| `/quenching-align design` | Installs or converges the brand pack, preserves source truth, arbitrates external DESIGN.md proposals, and rebuilds every projection. |
| `/quenching-align status design` | Reports DTCG validity, generated identity, sidecar/assets, genres, adapters, and optional Impeccable detector state without writing. |

`cq design build` and `cq design import` are the deterministic rails used by these commands. The
source is DTCG 2025.10; `DESIGN.md` is a deliberately lossy portable projection, while rich
motion, shadows, breakpoints, and snippets remain in the source and sidecar.

### The `components` front — the target's `.claude/` surface

| Command | Does |
| --- | --- |
| `/quenching-components` | The single entry point of the components flows: picks `rules`, `command-new`, `agent-new`, `hook-new`, `entrypoint-new`, `layer-new`, `genre-new`, `command-eval` or `command-retro` by the flow you name and loads that flow's reference; no alias entry stands for a flow. |
| `/quenching-align components` | Converges the whole `.claude/` surface onto one file per entry point, then audits every body and rewrites every description against the writing doctrine. |
| `/quenching-align status components` | Reports the command count, fronts and finding codes for the target's automation surface without writing. |
| `/quenching-components command-new` | Mints or edits ONE command — the structural half, including its `description`. |
| `/quenching-components command-eval` | Measures whether a command actually teaches anything: with/without runs, graded on evidence rather than on how the body reads. |
| `/quenching-components command-retro` | Mines ONE session for what it evidences about ONE command that ran in it — cost, redundancy, bugs, and what the human had to fix by hand. |
| `/quenching-components agent-new` | Mints or edits ONE subagent definition, scoping its tools to the narrowest set and pricing its always-on cost. |
| `/quenching-components hook-new` | Wires ONE scoped hook — the narrowest scope and cheapest handler that still catch what they must. Warns by default; blocks only on the human's word. |
| `/quenching-components rules` | Reads, without writing, the rules for writing ONE piece — skill, subagent, hook, entry point, test layer or genre — by section, plus the target's delta. Read it before editing one by hand. |
| `/quenching-components entrypoint-new` | Mints ONE Python entry point from the contract, registers it in the declared router, and regenerates the operations registry. |
| `/quenching-components layer-new` | Mints one named layer with its marker, reach, budget, fixture home and collection rule, then proposes test moves for a separate confirmation. |
| `/quenching-components genre-new` | Mints ONE editorial genre contract with fields, register, and HTML/Typst/PDF destinations. |
| the `harness-align` step of `/quenching-align components` | Refactors `AGENTS.md` into a thin pointer over the bundle, so doctrine lives once; legacy `CLAUDE.md` is removed. |

### The ops front — the target's declared operations surface

| Command | Does |
| --- | --- |
| `/quenching-align ops` | Probes the declared operations root and router, applies mechanical and structural drift under one plan, and reports judgement findings without driving them. |
| `/quenching-align status ops` | Reports the root, router, packages, lifecycle, findings by band, and registry freshness without writing. |

### The proof front — the target's declared verification surface

| Command | Does |
| --- | --- |
| `/quenching-align proof` | Probes the proof gate, applies mechanical and bounded structural repairs under one plan, defers a floor when the measured surface changes, and reports judgement findings without driving them. |
| `/quenching-align status proof` | Reports layers, fixtures, measured roots, floors, CI evidence, findings by band, and the explicit fact that the suite was not run — without writing. |

### The toolchain front — manifests, locks, pins and tool configuration

| Command | Does |
| --- | --- |
| `quenching-toolchain` | The single entry point of the toolchain flows: picks `align`, `status` by the flow you name or by the words of the request. |
| `/quenching-align toolchain` | Probes applicability, inventories the target's toolchain artifacts, applies only mechanical and bounded structural repairs, and reports target-owned build policy. |
| `/quenching-align status toolchain` | Reports applicability, manifests, locks, language pins, tool configuration and `tc-*` findings without writing. |

`cq toolchain outdated` lists the newer versions and known vulnerabilities of `uv`, npm and GitHub
Actions pinned by SHA. A release shows it before the tests, and it runs on demand at any time.

### The delivery front — workflows, reachability and release shape

| Command | Does |
| --- | --- |
| `quenching-delivery` | The single entry point of the delivery flows: picks `align`, `status` by the flow you name or by the words of the request. |
| `/quenching-align delivery` | Probes provider-equivalent workflows, applies bounded pipeline-shape repairs under one plan, and reports provider and release policy without choosing it. |
| `/quenching-align status delivery` | Reports applicability, workflow inventory, reachability, provenance and `delivery-*` findings without writing or running a pipeline. |

### The opensource front — license, community and governance artifacts

| Command | Does |
| --- | --- |
| `quenching-opensource` | The single entry point of the opensource flows: picks `align`, `status`, `readiness` by the flow you name or by the words of the request. |
| `/quenching-align opensource` | Probes applicability, plans the license, contributing, conduct, support, governance, owners and template artifacts on one OK, and writes each through `cq opensource apply` from a pinned template, never choosing the owner's license, maintainers, contact or funding. |
| `/quenching-align status opensource` | Reports every owner's catalog answers, the OSPS baseline level reached and `os-*` findings without writing. |
| the readiness part of `/quenching-align status opensource` | Assesses secrets in tree and history, internal identifiers (SaaS tenants included), the owner's declared terms, attribution and the owner's license, consent and provenance evidence before a repository goes public, read-only; reports blockers, warnings and unmeasured coverage and never approves publication. |

### The flows check — how the target branches, checks, releases and tracks work

| Command | Does |
| --- | --- |
| `/quenching-align flows` | Compares the target's git, release and specs flows with what quenching recommends, over reads that already exist. A configuration key goes under the one OK; a guard, a rename, a branch rule, a hook or a release asks for its own yes. Edits no workflow. |
| `/quenching-align status flows` | The same table, read-only: finding, conformant, not applicable or not answered, with the host's reason. |

### The security pillar — read-only repository security questions

| Command | Does |
| --- | --- |
| `quenching-security` | The single entry point of the security flows: picks `status` by the flow you name or by the words of the request. |
| `/quenching-align status security` | Reports security questions and ownership findings without aligning, repairing or writing repository values. |

### The `git` pillar — a repository's own git facts

| Command | Does |
| --- | --- |
| `/quenching-git` | The single entry point of the git flows: picks `branch`, `commit`, `merge`, `sync`, `conflict-resolve`, `pr-create`, `pr-review` or `pr-status` by the flow you name and loads that flow's reference; no alias entry stands for a flow. |
| `/quenching-git branch` | Takes isolation for a build: a worktree by default and unasked, a plain branch only when the human asks, stating the cost and stamping the `branch:` record. |
| `/quenching-git commit` | Commits what is already staged, under the target's own convention when one is declared. Never `git add -A`. |
| `/quenching-git commit-incremental` | Turns the current worktree's pending changes into cohesive commits with explicit paths and safe stop conditions. |
| `/quenching-git push` | Publishes one branch to an exact remote and refspec after measuring preconditions and receiving confirmation, without force or PR side effects. |
| `/quenching-git revert` | Creates a compensating commit for one known target after showing its effect and requiring an explicit mainline for merges, without rewriting history. |
| `/quenching-git pr-create` | Pushes and opens a pull request, with `Closes #<n>` when an issue is named, reporting plainly whether that keyword will actually close it. The word `autonomous` (accepted by `pr:create`, `conclude`, `spec-runner` and `spec-orchestrator`) is the conductor's pre-answer to its confirmation: the PR is published without asking, by the `spec-orchestrator`, after the `spec-verifier` PASS. |
| `/quenching-git pr-status` | Reports one read-only snapshot of a pull request's provider state, checks, reviews, threads and mergeability, preserving unknown causes. |
| `/quenching-git conflict-resolve` | Finishes a merge or rebase already stopped on a conflict: reads each side's intention in the sources, resolves hunk by hunk keeping both, runs the target's gate, and ends the operation — stopping uncommitted when the gate fails because of the resolution. |
| `/quenching-git merge` | Merges a branch home on one of four strategies, offered and never chosen for the human. |
| `/quenching-git sync` | Rebases a work branch onto the latest base, with `--update-refs` so a stacked branch is not orphaned. |
| `/quenching-git cleanup` | Prunes branches merged or gone and worktrees git still registers with no directory on disk. It also assesses the live worktrees and slots: an eligible worktree is removed, and the slot of an archived spec, or of a parked one with no commit of its own, released, only after the human picks it and confirms it is inactive. Nothing is pruned that the human did not pick from that report. It also lists the build folders `shared.buildDirs` declares and the old entries of the shared work area, and deletes only the paths the human confirms. |
| `/quenching-git release` | Conducts one release by stages the configuration turns on: selects the specs, tests them behind a cost gate and the release window, promotes them by PR, publishes the `## X.Y.Z` changelog entry, the annotated tag and the provider's release (a GitHub Release, or on Azure DevOps the tag and its link), runs the steps the target declares once the deploy is confirmed, and returns the primary to the integration branch. `cq git release status` says where it stands, so any session resumes it. The merge into the primary asks for its own declaration. Runs only when named. |
| `/quenching-git promote` | The promote stage of a release, alone: under the integration flow, carries the integration branch to the primary by one PR merged under the full CI, then back-merges the primary by PR when it carries what the integration branch lacks; under `shared.git.promotion: selective`, carries only the chosen specs, cherry-picked onto a promotion branch cut from the primary (`cq git inventory`, `cq git promotion-branch`); refuses under the trunk flow. |
| `/quenching-git pr-review` | Works through a PR's unresolved review threads, one confirmation per thread. |

**The co-authorship guard.** `quenching-specs` declares a `PreToolUse` hook in
`assets/modules.json`: on the shell tools it **denies** any `git commit`/`merge`/`tag`/`notes`,
`gh pr` or `cq git` command whose message carries the co-authorship of an AI coding agent — a
`Co-Authored-By:` trailer naming Claude/Anthropic, Copilot, Codex/OpenAI or OpenCode, the
`noreply@anthropic.com`/`noreply@openai.com` addresses, or a `Generated with`/`Generated by` line
naming one of them — so the agent reruns it without the attribution. A `Co-Authored-By:` naming a
person passes, and a new agent enters by one entry in the identity list plus one test case, never a
branch per client; the body's name, `deny-claude-coauthor`, is historical. It never rewrites the
command (`updatedInput` only applies paired with `allow`, which would auto-approve whatever the
command chains), fails open on any crash, and is off when `QUENCHING_ALLOW_AGENT_COAUTHOR=1`; the
historical `QUENCHING_ALLOW_CLAUDE_COAUTHOR=1` stays accepted. Pair it with
`"attribution": {"commit": "", "pr": ""}` in the target's settings so the trailer is never written
in the first place.

**The editing guard.** `quenching-specs` also declares `guard-edits` on the editing tools: it
**denies** a write to the surface `cq deploy` generates (listed in `rules.json`, which the deploy
leaves beside the body and `_rules.py` reads), to `.specs/` under `backend: git`, and, in the plugin's own sources, the
introduction of `context: fork` outside the minimal building cycle or of a `haiku` model in
import-memory. The detail is in
[`automation/hooks.md`](../docs/standards/automation/hooks.md).

The `security` and `git` pillars carry no `align`: they converge no tree, only answer read-only
questions about the target's live evidence, so there is nothing a probe could find drifted
([`architecture/align-surface.md`](../docs/standards/architecture/align-surface.md) §The
security subject is pillar-shaped and §The git pillar has no align). The `specs` axis hands off to
the git pillar rather than executing git
itself — `/quenching-specs execute` invokes `/quenching-git branch` for isolation, and
`/quenching-specs conclude` reviews, writes `## Outcome`, distils, sweeps its own flow — each defect
of the project's automation becomes its own captured spec, never a task of this one — and proves the
pre-merge gate green, then
**names** `/quenching-git pr-create` or `/quenching-git merge` as the human's own next command
instead of running either. The archive waits for the merge: `cq specs reconcile --write` closes every
merged spec, and `conclude`, `execute`, `orchestrate`, `/quenching-git merge` and the orchestrator
all run it.

### The two root commands

| Command | Does |
| --- | --- |
| `/quenching-align` | The one door of every front: `align [front]` converges the eight aligned fronts and the `flows` check on ONE confirmation, or only the named one, in dependency order; `status [front]` reads a front or all of them and ends on the security audit. It never reimplements a front's verifier. |

The `specs` front has ten commands and a flow worth reading as a whole, so it gets its own section
below.

## The `specs` flow — the ten `/quenching-specs` flows

The plugin's **spec-driven plan cycle** keeps each spec as a canonical document on the `quenching`
branch of the code repository's remote, the default spec store. GitHub and Azure Boards are optional
mirrors: a thin **card** beside the spec as the human-facing projection, off unless
`specs.card.provider` is declared. The conceptual model (thirteen sections, seven frontmatter
records, derived stages) does not depend on the card, and every command drives
`assets/bin/cq specs` (uniform `--json`, strict exit codes `0` ok · `1` findings · `2` refusal)
rather than a repository path. Every command on this front reads the `/docs/` bundle as context
going in and distils durable knowledge back out when a spec closes.

A repository whose `backend` still names a tracker, `github` or `azure-boards`, is refused
(`sp-store-tracker-retired`). `cq specs migrate --to git` (a dry run unless `--write`) moves its
specs onto the branch: it only reads the tracker and sets `backend` to `git` last. `cq specs
tracker-store` answers whether specs are still kept in a tracker (exit 1 yes, 0 no, 2 when nobody
can say).

`"backend": "postgres"` keeps the specs in a Postgres database instead of the branch; a repository
has one store. A person prepares the database with `cq specs database prepare --write`, and
`cq specs database status` says what it holds. One database may hold several repositories
(`prepare --share`), and `cq specs database rename-repository` renames one.
`cq specs move-store --to postgres` and `--to git` move
every spec between the two (a dry run unless `--write`): every byte is compared before the store that is
left is closed, and a run that stopped is finished by the next one.

The **unit of work is a spec** — ONE canonical markdown document for its whole lifecycle. It is
`specs/<id>.md` on the branch (`specs/archive/<id>.md` once closed), written without a checkout into
ONE local pending commit and sent only at sync points (archive and restore,
`cq git push`, `cq git pr create|merge`, `cq specs push`): each sync replaces the branch with one
parentless commit under `--force-with-lease`, so concurrent writes to different specs both land and
the branch always holds a single commit. Creating a spec sends one thing ahead of those points:
the next id number (`specs/.next-id`), never the spec's text. `cq specs status` lists the specs with
unsent local writes. The card holds a
title, a summary, `Tasks n/N`, the phase and stage, a link to the file and the `spec:*` labels, is
rewritten only at lifecycle transitions, and never holds the plan; `card: github | azure-boards |
none` configures it, and `cq specs new --card <n>` adopts an existing issue. **Frontmatter records human judgments** (`priority`, `refined`,
`approved`, `branch`, `reviewed`, `merge`, `outcome`); the store, git and section state record
everything else — `ready` is a *derived* stage, and the OK to build is the
`approved: {date, by}` stamp, where `by` is `human-in-context` (the go given in the conversation), `human` (confirmed by the client), `session`, `orchestrator-forced` or the historical `low-gear`. Four more frontmatter keys — `tags`, `assignee`, `start`, `target` — are
**state, never records**: first-level frontmatter keys. A fifth key, `summary:`, is neither a record nor one of those four — one line
saying what the spec is, written at capture and refreshed by every
`/quenching-specs develop` pass, and it is what
`cq specs next --front --table` prints as its `Summary` column. `.agents/quenching.json` (or the legacy `.claude/quenching.json`) is where a target declares
the `card`, the Azure placement (`azureStates`, `azurePlacement`, `azureColumns`) and the
project's own `subjects`/`tagCatalog` — the closed sets `/quenching-specs create` proposes a spec's subject
and tags from, confirmed by a human, never picked silently. Because a spec writes its durable rule
**directly into `/docs/standards/`** (honestly `authority`-graded), there is no second store to
bridge to:
isolation-while-building is a real git **branch or worktree** (offered inline by `/quenching-specs execute`
when it starts from the base branch, recorded as `branch: {base, work}`, each task committed alone
with its sha on the task line; step 5g never writes `origin/HEAD` and aims a declared security-review hook at the work checkout's `origin/<base>...HEAD` diff, so the review sees the worktree and not the base). `cq specs export --spec <slug> | --all` dumps the canonical markdown to disk on demand —
write-only, nothing reads it back, so it is never a second store.
`cq specs serve [--port N] [--host 127.0.0.1] [--read-only] [--open] [--json]` is an alias of `cq portal serve` (below), over the root `cq specs` resolved. The old portal it served, with `--sessions`, `--chat` and the `specs.chat` keys, was removed (spec 2695, [ADR 0028](../docs/decisions/0028-aposentar-o-portal-antigo.md)). `/quenching-specs board` launches the portal.

`cq specs findings [<id>]` lists the **registry of findings**: what a review or a build saw and nobody corrected on the spot, one file each on the `quenching` branch. `cq specs finding-new` registers one, after comparing it with those already there (exit 1 shows the similar ones and writes nothing); `cq specs finding-set` gives it a destination (a question to a person, a repair, a spec), closes it or reopens it, and the first to reach the remote stands. Several ids, comma-separated, take one `--spec`, `--repair`, `--resolve` or `--dismiss` in one commit sent once; each is judged alone and named with its result. An agent does not dismiss or lower a `high` one, and resolves it only with a commit that exists, a spec archived as `done` or the person's word. `cq specs waiting` lists those that ask a person something and those 30 days without a destination. The candidates are the ones of a nearby line (10 at most) in the same file, of nearly the same words or of the same quenching code; a shared file alone is none. `/quenching-specs findings import` judges the lines of old `## Discoveries` in waves until none is left, on one yes, and `findings group` then proposes few specs for what it registered, on another. Autopilot, triage and conclude read or feed it; the rules are in [findings.md](../docs/standards/workflows/findings.md).

`cq specs finding-return` sends the findings about quenching itself, seen in another repository, to quenching's own registry, **which is public**. Only `/quenching-align` calls it, and only a run by a person sends: it shows the exact file of each one and the destination, asks a yes of its own, and an unattended run only lists what waits. Seven closed values leave (the id, the severity, the flow, the step, the code, the kind of defect and the version), under a neutral author and with the day alone; no sentence somebody wrote does. Whoever may not push to quenching, by the answer of `gh`, sends nothing and nothing fails.

`cq specs repair-set <id>` writes a **repair**, the one spec that closes the reproduced findings of one review on one branch. `/quenching-specs develop repair <finding id>...` opens it, and the autopilot opens one for the findings of its own review. Each finding gets a failing test and neighbours on both sides, what must be refused and what must pass; the reviewer reads the fix again before the gate; a second defect in the same files stops the repair and sends the findings to a full spec. `cq git pr create` and `pr merge` with `--spec` refuse a repair whose review does not cover the head (`git-pr-repair-unreviewed`). `cq` checks that the cases exist, not that they are enough.

`cq config show --effective [--json]` prints every configuration key with its effective value and the layer it came from (`default`, `user`, `repository`, `branch`, `local`), plus the path and state of each layer; it only reads.

`cq config init [--write]` seeds `.agents/quenching.json` with every adjustable default spelled out (preview without `--write`; an existing file is refused, never merged), and `cq config check [--json]` lists the seeded keys the file lacks and the leaves inside a known namespace that nothing reads, such as a typo like `shared.autonomy.maxWorker` (exit 1; `cq specs doctor` warns on the same leaves as `sp-config-unknown-leaf`). `cq config check <key>` says only whether the file declares that key (exit 0 yes, 1 no), and `cq config unset <key> --layer <layer>` also removes a key `check` reports as unknown in that layer. `cq doctor` prints the same list in a `config` block and only reports it; `/quenching-align` runs the check and seeds an absent file under its one authorization.

`cq doctor` exits 1 when the repository declares a git control that does not run in this clone — `shared.git.protectBranches`, `shared.git.subjectPatterns`, `shared.git.leakCheck: block` or `shared.gitIdentity.allowedEmails` with `core.hooksPath` unset or holding no shipped githook, or the `opencode` harness deployed without the `quenching-guard` plugin. Its JSON carries a `governance` block (`declared`, `active`, `findings`) and each finding names the command that activates the control; a repository that declares nothing has no finding. The JSON `ok` is `false` whenever a finding exists, so a script that read `cq doctor` by exit code now sees 1 where the declared governance is inert (a breaking change). `cq git hooks [--write] [--json]` activates the githooks in a clone: it previews by default, `--write` sets the local `core.hooksPath` to `.agents/quenching/assets/githooks`, and a `core.hooksPath` that already points elsewhere is refused (exit 2) and never overwritten, with what those hooks must call. The deploy still writes no git configuration.

`cq doctor --antivirus [--json]` lists the paths and processes an on-access antivirus (Defender, Trend Micro) should spare for this repository — the repository (its primary worktree, never the folder that holds a separate git dir), its `<repo>-slot-*` worktrees, the quenching cache (one root: `$XDG_CACHE_HOME/quenching`, else `%LOCALAPPDATA%\quenching` on Windows, else `~/.cache/quenching`), the `.venv` and the `uv` cache — as `Add-MpPreference` commands and a plain list for a central console. It applies nothing: the exclusion is your or your IT's decision, and Tamper Protection refuses it on managed machines. It refuses outside a git repository (exit 2, `cq-antivirus-no-repo`) and when the repository root is itself a disk root, the home, the system temp or an ancestor of one (`cq-antivirus-unsafe-root`); any other listed path that broad moves to "Not listed" instead of becoming an exclusion.

The repository layer is read through a configuration provider. `file` is the default and the compatibility read: with nothing declared, every value, refusal and `cq config show --effective` row is what it was, `.agents/quenching.json` included (and the legacy `.claude/quenching.json`). `QUENCHING_CONFIG_PROVIDER=<name>` (read from the environment, never from the file) selects another registered provider; a name nothing answers to is a refusal (exit 2) naming the registered providers, never a fallback to the file. Under a non-file provider the repository needs no `.agents/quenching.json`, `cq doctor` stops asking for it, `cq config show --effective` names the provider as the repository layer's source, and `cq config init` and `cq config check` refuse, because a write the provider did not receive would be a silent divergence. `cq config export [--json]` prints the repository layer as the envelope a service would hold, so the file can be loaded there and then deleted; it only reads. No service provider ships yet: this release delivers the seam.

**The project portal is the interface of configuration and board (the *única interface*):** `cq portal serve [--port N] [--host 127.0.0.1] [--read-only] [--open] [--json]` serves the repository holding the current directory: the shell ported from bricksmith (side navigation, top bar, `Ctrl+K` palette, hash routes, light and dark themes) over that project's store, with the panels Início, Tarefas, Portfólio, Configuração, Deploy and Ajuda. The Configuração screen shows every key by section, with what it changes, its value in each layer (default, user, project, branch and local) and which one wins; it edits all of them, structured catalogs included, and shows the lines that change in each file before writing. A project's own extension declares its settings to the same screen. The Ajuda screen documents what quenching delivers, with a page for each vertical, a search, frequent questions and a glossary, in Portuguese and in English; an extension adds its own pages to it. Loopback only, a per-run token on every call, `Host`/`Origin` validated, `--read-only` disables writes on the server; writes go through the CLI's own verbs, so refusals keep the CLI's code. The multi-project central server and `cq portal add|remove|list|recent|info|bench` were removed (spec 2691).

| Command | Role |
| --- | --- |
| `/quenching-specs` | The single entry point of the specs flows: picks `create`, `develop`, `execute`, `conclude`, `status`, `orchestrate`, `handoff` or `po` by the flow you name or the spec's stage, and loads that flow's reference. No alias entry stands for a flow. |
| `/quenching-specs findings` | The one place that asks about findings: groups them by theme, most severe first, asks through the client's question tool with the recommended option first, and records each answer as repair, spec or dismissed. `conclude`, `autopilot` and `align` only count the ones waiting. |
| `/quenching-specs status` | The front's only **read-only** view: specs by derived stage with task progress, the frontmatter records as the history they narrate, the verifier results, and provider configuration findings. |
| `/quenching-specs create` | ONE spec in `plans/`, ONE call, ONE closing screen — effort proportional to input, never an interrogation. A sentence becomes `## Problem` and `summary:`; a Claude Code plan file becomes every section it actually supports, mapped and never invented. Subject, type, tags and `complexity` are resolved and written with the capture, then shown — corrected or not — on the one screen at the end, which also offers to hand straight into `/quenching-specs develop` — whether that pass asks anything is the `complexity` the same screen shows. |
| `/quenching-specs develop` | Two operations in ONE pass, both derived and neither offered as a choice: **compose** takes the spec from wherever its derived stage leaves it to a closed ten-section ready set, and **refine** argues with the composed spec and may overturn anything in it, the proposal included. Discovery resolution opens the pass, the approval close ends it — recommending approve, refine, or refine with the premortem against the spec's own signals. Questions grouped by dependency, each with an inline recommendation; one edit per pass, records `refined:`. Never edits code. |
| `/quenching-specs execute` | Builds `## Tasks` one verified commit at a time: clean tree required, a worktree taken inline when it starts from the base branch, `verify:` run under the spec's declared policy, four-item diff self-review, then the box ticked with the subject of the commit it is about to make (`cq specs task --check --subject`) so code and box land in ONE commit. Writes only the `/docs/standards/` a task explicitly names; everything else is one finding in the registry (`cq specs finding-new`). Marks an isolated branch's own description with the slug(s) it built there — never on the base — so `conclude` can self-discover it later. Stops at the last commit. |
| `/quenching-specs conclude` | Closes a spec out, resumable, **merging last**: whole-branch review (`reviewed:`), the emergent `/docs/`, the archive with `outcome: done` (refuses on open boxes unless forced) or `abandoned` (always allowed), ONE distillation pass, the flow sweep that captures each defect of the project's own automation as its own spec — never developed in this run —, the release obligations your standards attach to the merge itself (a version bump, a changelog entry — never a spec task) — all on the work branch — and only then the merge, stamped as `merge: {strategy, subject, pr}` once it is confirmed, by the **route** you chose alongside the strategy: local, or a pull request where `gh` resolves the repo (pushed, opened and merged in one consented block, with `pr:` recorded). Called with no `--spec`, reads the branch's own marking first — one valid slug resolves silently, several ask, none falls to a diff-measured offer to materialize a minimal spec — before falling back to a plain list-and-ask. Nothing is committed to the base after it. |
| `/quenching-specs improve` | **Typed only.** Maps a repository's genuinely relevant improvement opportunities with read-only scouts (evidence, consequence, no duplicate of an open spec, at most 15), settles the owner's decisions in rounds (the epic's autonomy policy among them, written into its `## Design`), and turns the approved part of the plan into an epic with member specs. Never builds. |
| `/quenching-specs orchestrate` | Launches the `spec-orchestrator` agent over an epic id or a list of spec ids: dependency waves, at most 3 workers, a result accepted only on a `spec-verifier` PASS. A pre-check separates the specs that run alone from those that need a human (develop now, launch the independent subset, or `--autonomous`, which stamps `by=orchestrator-forced`); without `--autonomous` a `medium`+ spec with no `approved` comes back `blocked` as `needs-approval`. A thin launcher; the protocol lives in `agents/spec-orchestrator.md`. A spec is accepted as done only when archived with an Outcome, and a worker `blocked` with a `needs-human:` note is never re-spawned: its question goes to the human. |
| `/quenching-specs handoff` | Compacts the current conversation into a handoff stored beside its spec on the `quenching` branch, pushes it, and closes with the locator, the read command and the prompt the next session starts from — referencing existing plans, issues, commits and diffs rather than duplicating them. |
| `/quenching-specs autopilot` | **Typed only.** The invocation is the human's delegation for an unattended run: rounds of health, queue (each loose spec proves relevance or is abandoned with evidence), the `/quenching-specs improve` map decided by the conductor as delegated owner, the ranking of the front from the direction it received, an epic with the dated autonomy policy in its `## Design`, the `spec-orchestrator` with `autonomous`, a read-only correctness review per epic, whose reproduced findings become next-round specs, then the gate. Never forces a decision that widens a grant or an executing surface — those go to a human epic. Runs ONE round by default; `--until-dry` or `--until` repeat rounds (a resumable round record, the next round in a fresh context) until the deadline or a whole round produces no spec with evidence and consequence, and `--max-launches` (provisional 40) caps the launches of the whole tree. |
| `/quenching-specs po` | The digital PO agent: opens on the `specs_read(verb="context")` snapshot and runs one playbook — critical demands (class of service, cost of delay, expedite WIP, duplicates), deadlines (the Monte Carlo `forecast` p85 as the proposed due, percentiles in plain words, `insufficient-history` said as such), preparation (epic splits, scope per team and person, the next items of the ranking made ready to build), the weekly review, or a chat — and shows every write as ONE proposal table with its evidence and role. Writes only what the human approved; never `priority` (autopilot's) or `approved` (develop's), never an invented override. |
| `/quenching-specs board` | Runs only when the request names it. Starts `cq portal serve` in the background and prints the URL: the project portal (board by derived stage in the ranking's order, a detail panel for each spec, epic, milestone and project, epics with waves, Esperando, portfolio and Gantt, capture, note) over the same backend as the CLI. An agent-opened one never approves: the person opens their own. `--read-only` disables writes on the server. |

### The quenching MCP server — the CLI catalog and references

`cq mcp` starts the stdio `quenching` server. A repository registers it through the entry `cq deploy`
writes for the whole server into the `.mcp.json` at the target's root
(`.agents/quenching/assets/bin/cq mcp`, started by a direct interpreter, never `uv run`), merged into
its own harness files, always (`shared.mcp` only overrides the mount — `specs` for the specs-only
server — and the Python prefix, and the target's other entries are kept); a harness that reads
neither manifest launches `cq mcp` itself.
It exposes a closed catalog of available CLI verbs, including the specs verbs below, published as
**one tool per pillar and class** — `git_read`, `git_write`, `git_external`, `specs_read`, … — with
a required `verb` argument: the verb `git pr create` is `git_external(verb="pr_create", …)`, so a
client that cannot list a hundred tools lists two dozen (23 for the whole server, 8 for `specs`,
`git` and `components`). `verb="help"` answers a tool's verbs and their schemas; `tools/list`
reports which tools are available. Each verb's schema comes from its parser. An absent pillar
contributes no tool. The `read`, `write` and `external` classes describe effects through MCP
annotations, without adding grants. The workspace is the launch cwd or launch-time `--root`; one call names another tree
with `root`, which every tool takes.

Run a released version without installing the plugin manually:

```bash
uvx --from "git+https://github.com/holetz/quenching@<tag>#subdirectory=quenching" quenching-mcp
```

Replace `<tag>` with a published release tag. The same package exposes `cq` as a console script;
its runtime uses only the Python standard library (Python 3.11+). The wheel preserves the plugin's
asset layout under `quenching_plugin/`. Packaging a local committed HEAD can be checked with
`bash quenching/assets/checks/functional-checks.sh --mcp-smoke`; exit 2 is inconclusive.

`quenching://references` lists the shipped reference documents; read one with
`quenching://references/<path>.md`, or select headings with `?section=<heading>`. Large documents
return outlines, and the shared response guard bounds the result. The specs resources below
remain available. The architectural contract is
[mcp-server.md](../docs/standards/architecture/mcp-server.md).

### The specs MCP server — reads, writes and gated moves, stdio

`cq specs mcp` remains the specs-only stdio MCP server (JSON-RPC 2.0, stdlib only).
Its verbs also appear in the full `quenching` server above, and both publish them grouped:
`specs_read`, `specs_write` and `specs_external` (`push`, the claims), each taking `verb` — the
first column below. Every verb
dispatches in-process through the same core as `cq specs`, so the backend, refusals and exit codes are the
CLI's; the server holds no store logic.

| Verb (`specs_read`) | Arguments | Answers |
|---|---|---|
| `list` | `limit` (default 50, max 200), `offset` | the lean listing, paged (`count`, `returned`, `nextOffset`) |
| `status` | `spec` | one spec's sections, stage, tasks and gates |
| `show` | `spec`, `tasks` (ids, at most 20) | the map, or only the named tasks |
| `section` | `spec`, `headings` or `moment`, `scope` | the named sections only |
| `next` | `spec` or `epic` (neither: the ranked front), `limit`, `offset`, `autonomous` (with `epic`) | the next action, the epic's ready members (with `autonomous`, also those to develop first) or the front, both paged |
| `epic_progress` | `epic` | one epic's progress |

Write verbs (`specs_write`) run the same CLI verbs, in the same process, and add no store logic:

| Verb (`specs_write`) | Arguments | Does |
|---|---|---|
| `create` | `name`, `title`, `type`, `tags`, `complexity`, `verification`, `level`, `sections` | captures a spec into `plans/`, its first bodies (`## Problem` among them) in the same write |
| `section_write` | `spec`, `heading`, `body`, `scope`, `sections`, `append` | replaces ONE section, or several in one atomic write (up to 200,000 characters per call); `append` adds to the section instead, and a replacement that drops lines answers the way back |
| `record` | `spec`, `name`, `fields` | merges fields into a record; only `approved` is gated |
| `task` | `spec`, `action` (check, uncheck, block, descope), `task`, `reason`, `subject`, `commit` | moves one checkbox |
| `epic_add` | `epic`, `spec`, `after`, `group`, `label`, `move` | lists a spec as an epic item |
| `discover` | `spec`, `text` | appends a `blocked:`, `unblocked:`, `decision:` or `claim:` line to the spec |
| `level` | `spec`, `value` (`epic`), `clear` | reads one spec's level, declares it an epic or withdraws the declaration |
| `promote` | `spec`, `to`, `outcome`, `dry_run` | moves between `plans/` and `archive/`, stamping the outcome; `dry_run` reports the move or the gate that refuses it and writes nothing; never forced |

One human decision, asked once: `approved` is the only gated write. The server asks the human
through the client (MCP `elicitation/create`) and runs the verb only on an accept — no argument
confirms anything, a client without the `elicitation` capability gets
`mcp-confirmation-unavailable`, a decline or cancel gets `mcp-confirmation-refused`, and nothing
changes. The server writes `approved`'s `date` and `by=human` after the accept (`fields` may only
repeat `by` or today's `date`), and only on a spec that met the ready gate (`mcp-not-ready`
otherwise, before the question). `by=human-in-context`
is the go the human already gave in the conversation (develop's closing sheet, execute's inline yes):
it writes without asking, so the same go is never asked twice, still only on a ready spec. `cq specs record <id> approved` refuses
an unready spec with the same `mcp-not-ready`.

What the flow concludes after that approval writes without asking: the `reviewed`, `merge` and
`outcome` records and the `promote` verb run as the CLI verbs do. The archive is refused (exit 2) only
by its own gate — an empty `## Outcome`, an open task under `done`, or `done` work not yet merged
into `origin/<base>` — never by a confirmation; `outcome` is not a `record` at all, because `promote` is its one writer.

Size policy: no tool returns a whole spec; reads go by section and by task, listings are paged, and any
answer above 60,000 characters is cut with `truncated: true` and a `hint` naming the narrower call.
Closed surface: the tool tables are closed maps to fixed verbs, with no generic `cq` tool and no argv
passthrough, so no other verb is reachable and a flag-shaped value is refused before the core runs. A
failure is a result with `isError: true` and the CLI's refusal `code`. Registering the server adds no
permission or grant, and nothing here swaps a `Bash(cq specs ...)` grant for these tools.

Resources: the server also lists and reads read-only context, so an agent can fetch the contracts without a
file path. `quenching://config` is the payload of `cq specs config`; `quenching://standards` lists the
standards under `docs/standards/` (title, authority, URI) and `quenching://standards/<path>.md` reads one;
`quenching://glossary` lists the OKF glossary terms. A standard under `DOC_WHOLE` (24,000 characters) comes
whole with its outline; a larger one answers the outline, and `quenching://standards/<path>.md?section=<heading>`
reads one section. `quenching://glossary?term=<term>` reads the entries (comma-separated, at most 20 terms).
A URI resolves only to those two fixed files or to a `.md` inside `docs/standards/`: any other path, a
traversal or an unknown URI is a JSON-RPC error (`-32602` bad parameters, `-32002` not found), never a file
read. The same 60,000-character ceiling cuts an oversized answer with `truncated: true` and a `hint`.

The shared facts live once — the spec document, the thirteen canonical sections, the
gates, the record vocabulary, and the `cq specs` surface in
[`specs-develop/spec-driven.md`](references/specs-develop/spec-driven.md),
the execution mechanics in
[`specs-execute/execution.md`](references/specs-execute/execution.md),
the git defaults (read-if-present, never installed) in
[`git/conventions.md`](references/git/conventions.md),
the distillation doctrine in
[`specs-conclude/distill.md`](references/specs-conclude/distill.md).
The per-spec commands are never conducted by any sweep, because each needs fresh human intent a
conducted pass does not have. Every command on this front is **quenching-native** — no
`metadata.generatedBy` anywhere.

## The signature: a canonical OKF bundle of `/docs/`

quenching installs **the same tree** in every repo (adapted to what fits — a repo
without data gets no `catalog/`):

```
/docs/               # OKF bundle root
  index.md               # the ONLY index.md with frontmatter: okf_version: "0.2" + home listing
  glossary.md            # the fixed A–Z term lookup, bundle root — not inside a home
  standards/             # "how WE do it" (current) — architecture/ code/ naming/ data-modeling/
                         #   ci-cd/ workflows/ quality/ platform/  (type: standard)
  catalog/               # our data — <system>/index.md · <schema>.md · <schema>/<table>.md
  vision/                # direction by area (type: vision)
  documentation/         # product docs site — Diátaxis prose (type: documentation)
  concepts/              # generic knowledge we hold (type: concept)
  external/              # what we consume — tools/ libraries/ regulations/ (type: external)
```

Specs live on the `quenching` branch, not in the code tree or the OKF bundle. `/quenching-specs create` and `/quenching-specs develop` operate through `cq specs`,
not through files checked into the target repository. An agreed-but-unproven decision is a
`standard` with `authority: background`; its history lives in `decisions/`.

**OKF-strict rules the plugin enforces:**

- `index.md` is **reserved** — a listing, **no frontmatter** (the one exception is the
  root `/docs/index.md`, which carries **only** `okf_version: "0.2"`).
- Every concept doc (non-`index.md`/`log.md`) carries **non-empty `type`** from the
  fixed vocabulary above, plus the OKF recommended fields and the method's extra keys.
- `log.md` is **retired**: nothing creates one, appends to one, or checks one. The name
  stays reserved so a log surviving an earlier alignment is recognized rather than flagged
  as a malformed concept doc — retired is not unreserved.
- Links are **relative** within a home, **absolute from the bundle root** (`/docs/...`)
  across homes.
- Folder names **and concept-doc file slugs**, frontmatter keys/enums, and the `type`
  vocabulary are **canonical English** (cross-repo greppable); **body prose may follow the
  repo's language**, and identifier-derived slugs (catalog tables, repo names)
  stay verbatim.
- **Structure is aggregated and listed** — a run of prefix-clustered files
  (`nomenclatura-*.md`) folds into a subject subfolder; every folder that holds concept docs
  has an honest `index.md`. The validator flags (WARN) a missing `index.md` (`dir-no-index`),
  a listing that links to a nonexistent file (`index-broken-link`), and a concept doc nothing
  links to (`index-orphan`).

The OKF contract lives in the skills' `references/`; the installable payload is in
[`assets/`](assets/README.md).

## Model policy

`cq specs estimate <id> --json` reports a **declared-reading estimate** by task section: unique
declared files and Impact standards, plus the execute command body and spec build sections, using
UTF-8 bytes / 4 rounded upward. Files repeated in one section count once; a new section counts its
reads again. Missing/new files and tasks without declared files remain `unresolved`. The default
worker **size estimate** is **200000 input-context tokens**: it says how much reading a spec of
that size fits, and it never stops a build; `--worker-budget` declares an explicit override.
The estimate **never proves** a full build fits: system/harness overhead, conditional references,
future code, tool/test output, iteration count and growing history are excluded. Total reading
volume is not a context peak. The verb runs only when called: develop does not check it before
approval, and no flow asks, blocks or proposes decomposition over a token budget.

The command registry loads at **session start**, so surface changes require fresh `claude -p`
processes. `assets/checks/functional-checks.sh` deploys this checkout into throwaway targets and proves root
substitution, conductor reachability and description routing. Each check is a **billed agent
session** owned by the command that changes the surface; the default is the body subset and
spoken routing is opt-in (`--only 3`).

**The model policy is conservative — judgment is never downgraded:** the small tier (`haiku`) writes product code only as the executor of ONE testable task —
an executable `verify:` whose tests sit outside the task's `files:`, a disposable worktree,
nothing under `/docs/`, and a projected context at or under 80k (`cq specs estimate --task`
reports `smallTierEligible`). One attempt; a failed `verify:` returns the task to the session
model. Develop, conclude, the spec-orchestrator, spec-verifier, spec-reviewer, spec-runner and every
`/docs/standards/` write never descend, and `import-memory` stays never-`haiku`.

| Surface | Policy |
| --- | --- |
| `/quenching-knowledge define` | **no pin** — the edit is mechanical, but an inline `effort: low` is part of the session's prompt-cache key, so it recomputes every input token on the next request ([`capabilities.md`](references/components-command-new/capabilities.md) §Model and effort). A single-entry edit does not buy that back. **No hook either** — the rung-1 frontmatter block this row once described was removed when the plugin's own wiring covered the same case, and that wiring was later discontinued outright, so nothing answers a write event here any more (`/docs/standards/automation/hooks.md`). What checks conformance at write time is the body's own **Self-check against the conformance core** step, run by the command, not fired by anything |
| `/quenching-specs create` | **`model: sonnet`** — the capture is mechanical and effort-proportional, so the tier it does not need is the expensive one. Zero interrogation before the write, no sub-agents. The pin is paid for once, in the **cache trap** ([`capabilities.md`](references/components-command-new/capabilities.md) §Model and effort): an inline `model:` is part of the session's prompt-cache key, so **changing** it recomputes every input token on the next request. A pin left alone costs nothing after the first run, which is what makes a stable pin affordable and pin-churn expensive. **The closing screen's hand-off into `/quenching-specs develop` (`model: opus`) is the one path that changes the pin mid-session** — an inline `model:` switch recomputes the input tokens on the very next request, so the hand-off is not free the way an ordinary `Skill` invocation is; unmeasured as of this writing, and worth a real run before assuming the cost is negligible |
| `/quenching-specs status` | **no pin**, no sub-agents, **no `Write`/`Edit` in `allowed-tools`** — it classifies against a fixed finding vocabulary it does not own, and `cq specs status` is scoped to full-progress plans rather than run per plan. The former `effort: low` was dropped for the cache trap: a read-only view is not worth invalidating the session's prompt cache |
| `/quenching-knowledge status` | **no pin**, no sub-agents, **no `Write`/`Edit` in `allowed-tools`** — the `docs` counterpart of the row above, and its `effort: low` was dropped for the same reason. Both bodies also forbid `context: fork` by name: each doubles as a sweep's preview, and the report has to land in the conversation where the OK will be given |
| `/quenching-specs board` | **no pin**, runs only when the request names it, `Bash(cq:*)` only — a launcher over `cq portal serve`; the server is stdlib Python and its assets live in `assets/portal/shell/` (Preact and htm vendored and pinned, no build, no CDN) |
| `/quenching-specs orchestrate` | **no pin**, no `Write`/`Edit` in `allowed-tools` — a launcher; the plugin ships five agents in `agents/` that carry the pins: `spec-orchestrator` opus/medium, `spec-runner` sonnet/medium (opus when `complexity: high`, passed by the orchestrator), `spec-verifier` and `spec-scout` sonnet/low, `spec-reviewer` opus/high (read-only, once per epic, launched by the autopilot conductor, not by the orchestrator). No spec route runs on haiku: the small-tier rung is per task, inside execute. |
| `/quenching-specs conclude` | **`model: opus`** when a human invokes it directly (under the `spec-runner` it runs on the runner's model, sonnet or opus by `complexity`, because the pin does not switch the runner's session), no sub-agents — the branch review, the merge choice, the outcome, and the distillation are all judgment; there is nothing mechanical here to downgrade, and the review reads a whole branch diff for coherence rather than one task's |
| `/quenching-knowledge glossary-backfill` | **no pin** on the orchestrator (the former inline `effort: medium` charged the cache trap); slice sub-agents `model: haiku` + `effort: low` (pure extraction, cross-checked by the orchestrator) — a sub-agent's pin is cache-safe, it has its own context. `Bash` scoped to `python3`/`py`: its reading is `Grep`/`Glob`/`Task`, and the checker is the only shell it runs |
| `/quenching-knowledge import-memory` | classification sub-agents `model: sonnet` + `effort: low`; **executor sub-agents inherit the session model** (their self-check authorizes memory deletion). `Bash` stays unrestricted **and is now priced in the body**: step 1 derives the memory directory as one compound shell expression, which no prefix grant can match |
| `/quenching-align knowledge` / `/quenching-align components` | repo-wide grep/find sweeps delegable to one read-only `haiku` + `effort: low` collector; every classification stays with the orchestrator when run standalone. `/quenching-align components`'s `Bash` is scoped to `git grep` / `git check-ignore` / `grep` / `python3` / `py` — the two-scan sweep, the build-artifact check, the checker, and nothing else; `/quenching-align knowledge` keeps the unrestricted grant its body prices. **Exception:** under `/quenching-align knowledge`'s parallel content prep, harness's read-only discovery (steps 1–4, incl. MOVE/KEEP classification) runs in a background `Task` agent pinned `model: sonnet` — never haiku, same misclassification-risk rationale as the cycle's assessment agent |
| `/quenching-align knowledge` (content passes) | per-pass read-only assessment via a `sonnet` + `effort: low` sub-agent (haiku ruled out: a false "nothing to do" ends the loop early) |
| `/quenching-align` | no pin, no sub-agents — the front probe is a handful of globs and two CLI calls, and every write belongs to the sweep it invokes (which carries its own policy row) |
| `/quenching-knowledge import` | extraction/executor sub-agents may run `model: haiku` + `effort: low` — import **deletes nothing**, so a misclassification only misfiles a doc (correctable); the orchestrator keeps each `index.md` honest and resolves cross-slice dedup |
| `/quenching-knowledge add` / `/quenching-knowledge learn` | no pin — they inherit the session model (they classify, route, and gate operations). **Neither carries a frontmatter hook block** — the rung-1 blocks these two once carried were removed when the plugin's own wiring covered the same case, and that wiring was later discontinued outright, so no hook fires on their writes (`/docs/standards/automation/hooks.md`). Each body's own **Self-check against the conformance core** step is the conformance check at write time: a step the command runs, not a rung anything enforces |
| `/quenching-components command-new` | no pin, no sub-agents — classification on the axis, doctrine-grade drafting, and the plan gates inherit the session model |
| `/quenching-align components` | no pin. Its §7 doctrine audit **may delegate collection** to read-only `Task` collectors — one per slice, reporting *what each body contains* (which levers its frontmatter carries, what it cites, where its steps end) on a surface large enough that reading every body would bury the conversation. Every verdict stays with the orchestrator: "this body has no positive prescription" is a claim about behaviour, and the read that makes it must also weigh the fix |
| `/quenching-specs develop` | **`model: opus`** when a human invokes it directly (under the `spec-runner` it runs on the runner's model, sonnet or opus by `complexity`, because the pin does not switch the runner's session) — the whole command *is* judgment: generating the questions a spec never answered, recommending an answer to each, and deciding when the interrogation is done. There is nothing mechanical here to downgrade, and a cheap model that asks generic questions produces exactly the refinement theatre the command exists to replace. Cost is bounded by each stage's declared stop condition and by one edit per pass, not by a model tier. One **read-only** sub-agent is permitted, and only for compose and refine: it sweeps the code and the `/docs/standards/` the spec declares and returns one table (`references/specs-develop/questions.md` §Gathering the evidence). It reads; it never asks, writes, or decides — every question, every `cq specs` call and every confirmation stays with the orchestrator. **This is not `context: fork`**, which cannot ask a question at all, so the never-fork rule is untouched |
| `/quenching-specs execute` | **`model: sonnet`** — a single spec is built by the `spec-runner` in its own context by default (`shared.autonomy.executeVia: runner`; `session` keeps the build in the main session), and the decisions stay with the human in the main session; the loop is write · verify · self-review · tick · commit against a spec that already decided what to build, and the judgment it does keep is gated by a human at every confirmation. A per-task **executor sub-agent is permitted** when the task declares `files:` and touches no `/docs/` — pinned to the **session model** — `sonnet` with this command pinned — or to `haiku` for ONE attempt on a task `cq specs estimate --task` reports `smallTierEligible` (a protected oracle catches the cheap model's mistake; a failed `verify:` returns the task to the session model). The orchestrator keeps spec selection, every confirmation, every `cq specs task --check`/`--block`, every `/docs/standards/` write, the commit, and the pause decision. Two tasks run concurrently only when `cq specs parallel` reports the `[P]` group eligible; serial is the default. **This is not `context: fork`** — the orchestrator stays in the live conversation, so the never-fork rule is untouched (`references/specs-execute/execution.md` §This is not `context: fork`) |

Shared contracts keep gates explicit; missing `gh` or `az` is a named refusal
(exit 2).

## Install

quenching is served only by installation into the target repository with `cq deploy`
([ADR 0017](../docs/decisions/0017-install-only-by-deploy.md)); there is no marketplace plugin
to install for it. Try it first in a disposable repository. From a clone of this repository:

```bash
python3 quenching/assets/bin/cq deploy --target <repo> --write
```

Or, with no clone, from a release tag through `uvx` (Python 3.11+, no Node):

```bash
uvx --from "git+https://github.com/holetz/quenching@<tag>#subdirectory=quenching" \
  cq deploy --target . --modules core --write
```

`<tag>` is a release tag such as `7.0.0` (list them with
`git ls-remote --tags https://github.com/holetz/quenching`); a literal `<tag>` fails with
`Git operation failed`. `holetz/quenching@main` installs the last release's tree; never omit the
ref, because the repository's default branch is `develop`, which carries unreleased work. To upgrade an installed target, drop `--modules`: the recorded manifest
keeps its modules, while `--modules core` narrows a wider install and deletes the rest.

The package is built as a wheel straight from the checkout (`uv build --wheel`), because it takes
the OpenCode plugin from `integrations/`, above this folder; a plain `uv build`, which builds an
sdist first, fails.

| Option | Values |
| --- | --- |
| `--modules` | `core` (default: `quenching-specs` plus `quenching-align` — specs, git, knowledge, components), `all`, or a comma list of modules; `specs` is always included because it owns the one `cq` |
| `--harness` | `claude`, `codex`, `opencode` (default: all three) or `none`; `claude` also serves the GitHub Copilot harness (below); `codex` gets the skills in `.agents/skills` and the MCP server in `.codex/config.toml` |
| `--runtime` | `vendor` (default, offline) copies the runtime; `uvx` writes a shim pinned to the release tag |
| `--profiles` | overrides the derived `shared.profiles.installed` |
| `--check` | exit 1 on drift instead of writing |
| `--prune-legacy` | removes a pointer-only `CLAUDE.md` |

Deploy writes `AGENTS.md` and `.agents/quenching.json` only when absent, plus the generated
`.agents/skills/` (the source of every skill), `.agents/quenching/` (with the target's own
`.agents/quenching/bin/cq`), with `claude` the `.claude/skills/` projection, per selected harness the Claude and OpenCode subagents, and — when the
repository declares `shared.projections: ["github"]` — the Copilot subagents under
`.github/agents/`, all from the same `quenching/agents/*.md`. It records what it owns in
`.agents/.quenching-deploy.json`. `CLAUDE.md` is not created. Deploy installs the surface only: the
target's `/quenching-align knowledge` installs `/docs/` and converges the fronts.
The full contract, including the surface translation, is [deploy-mode.md](../docs/standards/architecture/deploy-mode.md).

**The GitHub Copilot harness reads the `claude` files.** The VS Code Agents window and the Copilot
CLI read the target's `.claude/settings.json` hooks and its `.mcp.json` as their own, so a Copilot
session gets the same guards and the `quenching` MCP server with no settings or MCP file of its own.
For subagents, declare `shared.projections: ["github"]`: the deploy writes
`.github/agents/quenching-<name>.agent.md`
from the same five agent sources, with the Copilot tool aliases, the model band and
`include-custom-instructions: true`, so the repository's `AGENTS.md` reaches the subagent. Copilot's
`execute` has no scope, so an agent whose shell grant the registered MCP server covers gets no
`execute` at all; one that keeps a residue (or runs with `cliFallback`) gets the whole `execute`, and
the deploy warns `copilot-unscoped-shell` naming the agent and the prefixes. Without
the key nothing in `.github/` changes. The hook
command is one polyglot line that bash, PowerShell and cmd parse alike, started by the repository's
`shared.mcp.command` prefix (else the Python the deploy finds on the machine, no version pinned; a
`uv`/`uvx` prefix is replaced by a direct interpreter, for the hooks and the MCP server alike):
override it with `shared.mcp.command` when a machine needs another
([hooks.md](../docs/standards/automation/hooks.md)). A deploy and `cq bootstrap` start a prefix
only when it is a plain Python (`python`, `python3`, `python3.<n>`, `py -3`) found outside the
repository; any other is written as declared and reported as not checked. Open a Copilot session with **New Worktree**
(or **Branch**, when you prefer it): a `SessionStart` hook runs `cq git worktree adopt` in the
checkout the client cut — it links the declared `sharedPaths` and the declared
`shared.regenerablePaths` directories from the primary checkout, runs the declared
`worktreeSetup` once, and tells the agent it is already isolated. The agent adopts that worktree
when `cq git state` reports it as its own (a new branch of no spec is) and never cuts a second one
for it; on the base, a detached HEAD or another spec's branch it takes a slot.

**Each harness gets what an orchestrated run needs.** Claude Code (and Copilot through the same
file) gets `quenching` in `enabledMcpjsonServers`, so the registered server starts in a trusted
folder without a prompt. OpenCode gets `experimental.subagent_depth: 4` in `opencode.json` for the
conductor → orchestrator → runner → child chain. The allows for the slots (`<repo>-slot-*`, beside the checkout or in its `.worktrees/`) and the
sibling store (`<repo>.*`) name the machine's own checkout, so `cq bootstrap` writes them
into the user's Claude Code settings and global OpenCode config, never into a versioned file, and a
worktree build never stops on an `ask`. A global OpenCode `experimental` block with other keys keeps the depth out, because a
project block would hide them; the deploy warns with the line to add by hand
([deploy-mode.md](../docs/standards/architecture/deploy-mode.md)). No `WorktreeCreate` hook is
written: the slot is the flow's to take.

A deployed target runs the same ids this manual writes: `/quenching-<vertical> <flow>`, for
example `/quenching-specs create`, with the source written in that dialect
([source-layout.md](../docs/standards/architecture/source-layout.md)). A route into a module that was
not deployed is reported `not-installed: <module>`, and `cq <front>` for it exits 2 naming the
module.

Local development of this repository uses the same path: it runs its own deployed surface, and
`python3 quenching/assets/bin/cq deploy --target . --write` refreshes it after a change to
a skill body, a reference or the payload.

### Migrating from the retired plugins

Releases before ADR 0017 published the surface as Claude marketplace plugins (`quenching`, then the
nine `quenching-<module>` modules and `quenching-specs-reader`), a Codex plugin and an OpenCode
distribution under `~/.opencode/`. None is published any more, and an installed copy competes with
the deployed one for the same command names. Migrate a target once:

1. Uninstall the retired plugins from each harness, and remove their `enabledPlugins` entries
   from the target's `.claude/settings.json`.
2. Run `cq deploy --target <repo> --write` as above.
3. Rename every typed or cited command in the target's own files — `.agents/skills/**`,
   `AGENTS.md` (legacy `CLAUDE.md`), hooks and scripts — from `/quenching-<module>:<front>:<verb>`
   to `/quenching-<vertical> <flow>`.

The accessory plugins for Claude Code, and the HUD and the Specs panes for OpenCode, are retired too:
`cq bootstrap --cleanup-plugins` (`--write` to apply) unregisters the ones still
installed. For OpenCode, the same verb installs the prompt-cache and quota bands:
`cq bootstrap` says what each one reads and does, `--write` installs them, and
`--without-plugin <name>` leaves one out for good.

Nothing in the target's `/docs/`, `.agents/quenching.json` (or legacy `.claude/quenching.json`) or
spec store changes. A project that only read another project's specs through the retired reader
deploys `core` instead: the read verbs ship with it.

## Uninstall or reverse

Re-running `cq deploy --write` with a narrower `--modules` or `--harness` removes the dropped part
of the surface. To remove all of it, run `cq deploy --target <repo> --remove` to see the plan, then
`--remove --write`: it deletes every owned file that still holds the bytes deploy wrote, keeps and
reports any file edited in the target, takes only its own hooks out of `.claude/settings.json` and
only its own server out of `.mcp.json`, `.codex/config.toml` and `opencode.json`, and deletes the
manifest. It never touches the target's `/docs/`, its own skills, `AGENTS.md` or
`.agents/quenching.json`: those are repository-owned data and configuration. Reverting the commit that
deployed the surface works too, and also takes back the `AGENTS.md` and `.agents/quenching.json` that
commit created. A clone whose `core.hooksPath` names `.agents/quenching/assets/githooks` runs
`git config --unset core.hooksPath` afterwards, or git silently skips its own `.git/hooks`. To
reverse an alignment, review and revert the target repository's own commits; removing the surface
is not a data rollback. If an upgrade is the problem, deploy the previous release tag again.

In a deployed target the CLI is `.agents/quenching/bin/cq`; this checkout runs
`quenching/assets/bin/cq`. The resolution rules are in
[`references/align/tool-resolution.md`](references/align/tool-resolution.md).

## Upgrade

A target upgrades by running `cq deploy --target <repo> --write` again from a newer checkout or
release tag; the manifest keeps the recorded modules, harnesses and runtime unless a flag overrides
them, and `cq deploy --target <repo> --check` reports drift in between. Going back a version from a
git checkout, to a source that lacks the commit the target was deployed from, needs
`--allow-regress`; without it `--write` refuses and lists the commits that would be taken back.

A release may ask something of the repository itself. The deploy reads the installed version, asks
each upgrade action's read-only checks and prints what is pending, in order; it runs none of them.
The pending ids stay in the deploy manifest (`upgradePending`), so they arrive with the merge of a
deploy made in a worktree. `cq doctor` names them and `/quenching-align` handles them before its
first front. `cq deploy --actions` lists them again, with the command line or the steps of each, and
`cq deploy --settle-actions` drops what is done; in the main checkout it only names it, and the next
`--write` drops it. See
[`architecture/upgrade-actions.md`](../docs/standards/architecture/upgrade-actions.md).

The release history is kept in the root [`CHANGELOG.md`](../CHANGELOG.md). The plugin version is
updated only by a deliberate release; `cq specs release <version>` checks the changelog entry,
updates the published artifacts in lockstep and annotates the tag with the entry, and
`cq git release push <version>` sends the primary branch and the tag together (an agent's call takes a
person's confirmation, unless the remote's default branch declares `shared.git.agentRelease: true`), and
`cq git release publish <version>` turns the pushed tag into the GitHub Release. See
[`ci-cd/versioning-release.md`](../docs/standards/ci-cd/versioning-release.md) for the release
contract.

<!-- quenching-proof-readme-start -->
<!-- quenching-proof-readme-sha256 05db50f7d3eaf33b28994b3dd6859d7bed2f119d82a6cf627bbdf910b3d78c97 -->
## Declared proof layers

### tests
- Proves: the `tests` proof contract declared by the target.
- Marker: `tests`
- Reach: tree
- Budget: not declared
- Required: yes
- Fixture modules: none

### Declared cost contract
- Temp root: `isolated` — outside the repository, removed when the run ends
- Workers: `auto`
- Task scope: `python3 -m scripts.toolchain.test <path>`
- Close scope: `QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh`
- CI scope: `bash scripts/verify_repo.sh`
<!-- quenching-proof-readme-end -->
