# `standards/architecture/`

System structure (layers, modules, boundaries) and the current/active **architectural
patterns**. **`patterns` lives here** — there is no `/docs/patterns/`; a design pattern is
a doc in this home.

**Boundary:** the shape of the system (the structural *why*). Code conventions (imports,
lint, symbols) live in [../code/](../code/index.md). An agreed-but-unproven architectural
rule sits here as `authority: background` (its history lives in `decisions/`). One standard per file
(files, not sub-folders); each carries `type: standard` + a derived `resource:`; add each to
[../index.md](../index.md).

## Current docs

| Doc | Covers |
| --- | --- |
| [align-surface.md](align-surface.md) | The aligned-front column — one align per local front carrying its content stages, the `security` and `git` pillars declared outside the conductor, the probe-before-inventory rule that makes a no-op align cost a couple of tool calls, the rule that no sweep records itself, and the conductor categories sharing the cycle-authorization contract — `/align` conducts the eight local fronts (`knowledge`, `design`, `components`, `ops`, `proof`, `toolchain`, `delivery`, `opensource`) and the `flows` check over the pillars; none reimplements what it conducts |
| [bundle-root.md](bundle-root.md) | The OKF bundle of a target repo lives at the fixed `/docs/` root and the design source at `/.design/` — neither root is configurable, because an LLM executor runs command bodies literally and a root it must resolve from configuration is a root it can resolve wrong |
| [configuration-arbitration.md](configuration-arbitration.md) | A shared configuration artifact has one writer for each semantic key, separate reader metadata, and no arbiter row for a read-only pillar, with a generated declaration first applied to pyproject.toml |
| [deploy-mode.md](deploy-mode.md) | `cq deploy` materializes the selected quenching modules in a target's generic layer — AGENTS.md, .agents/skills and a vendored runtime — while Claude Code receives only a generated bridge under .claude; install is not alignment and never calls a model. |
| [delivery-front.md](delivery-front.md) | The target repository's delivery surface — bounded pipeline shape, release reachability and ownership boundaries across workflow, proof, ops, toolchain and security |
| [design-front.md](design-front.md) | The single DTCG source, its portable and editorial projections, explicit arbitration with Impeccable, and the boundary between web and non-web drift |
| [front-mold.md](front-mold.md) | The one binding minimum for a local front declaration, route, align/status surface, disposition bands, with measured domain-specific deltas |
| [generated-listings.md](generated-listings.md) | A listing regenerated from disk is a second source of a fact something else already derives, so it earns its keep only where nothing else derives that fact and a checker can decide freshness; the decision criterion is whether a command already answers the same question on demand, the /docs/ bundle index.md files are the counterexample that bounds the rule, and a convergence condition may name only what a checker decides |
| [install-profiles.md](install-profiles.md) | A profile declares which of the eight local fronts a repository asks the root align to conduct; provider-owned specs and the security and git pillars remain available axes, and the profile does not alter skill files or host invocation behavior; the root align conducts the intersection of the profile with the enabled modules, and a module is one vertical or one front with the quenching- prefix |
| [mcp-server.md](mcp-server.md) | A closed parser-derived tool catalog over the cq core, three tool classes, bounded reference resources and a stdio launcher packaged with the plugin layout intact |
| [opensource-front.md](opensource-front.md) | The target repository's license, community and governance artifacts, written only from pinned templates through cq opensource apply, and the read-only aggregate of every owner's open source catalog answers into a conservative baseline level with stable os-* findings |
| [ops-front.md](ops-front.md) | The target repository's current operations surface — one normalized router, its entry-point contract, lifecycle and finding vocabulary, verified by the shipped cq ops route |
| [proof-front.md](proof-front.md) | The target repository's canonical verification surface — layered tests, explicit fixture reach, measured source roots, a coverage ratchet, order evidence and a CI gate |
| [read-only-views.md](read-only-views.md) | A front's read-only view is a separate command holding no write tools, never a dry-run mode on the command that writes — because allowed-tools is granted per command, so a mode flag can only ever be a promise the grant does not enforce |
| [root-migration.md](root-migration.md) | When a plugin release renames a root it itself declares — the bundle root moved from `/.docs/` to `/docs/` once — the migration is detected site by site from what sits on disk, never gated on a version bump, and resolved through exactly one route, `/quenching-align knowledge` |
| [reference-loading.md](reference-loading.md) | A body that needs a reference section at step N loads that section at step N, with the literal, copy-pasteable cq components read invocation — a preamble citation says where the rule lives and does not make the session open the file, and the opposite was measured happening across the eight /quenching-specs-* bodies |
| [report-mold.md](report-mold.md) | The shape a front's commands print their report in belongs to ONE section every one of them cites — three fixed bands, an ordered set of columns each command takes a subset of, and every column naming a command executable as printed — and a block whose cells come from a payload is rendered by the TOOL, with the body quoting the output, because a format rewritten in eight bodies goes stale in seven, a table rewritten in three renderers diverges in all three, and no checker sees either |
| [retiring-a-reserved-artifact.md](retiring-a-reserved-artifact.md) | A reserved filename that is retired keeps its slot in RESERVED and its skip in the hard block; only its checker goes, because unreserving it silently converts every surviving file into a malformed concept doc — plus the one departure this house made knowingly, and the three things that made it payable |
| [shared-mold-keys.md](shared-mold-keys.md) | A frontmatter mold cited by several commands is a fill-in invitation, so a key only one writer may legitimately set stays out of it and lives with that writer's own contract — prevention where a deterministic check is not available |
| [security-pillar.md](security-pillar.md) | A read-only pillar that reports workflow permissions, secret and ignore coverage, advisory dependency configuration and access ownership without owning a converged tree |
| [source-layout.md](source-layout.md) | one editable source, quenching/, reaches a repository only through cq deploy, and the satellites that install into no repository sit beside it under integrations/<name>/; in the source, skills/<name>/SKILL.md is the only entry point and the skill name is the folder name, a reference lives inside the skill that cites it or in the common references/ when two skills cite it, and everything that is not an entry point lives under assets/ or references/ and is cited by absolute path in the target dialect |
| [spec-backend.md](spec-backend.md) | A repository has one spec store, by default a git branch holding the canonical documents with an optional tracker card beside each, written at lifecycle transitions; how a repository that still names a tracker is refused, the Postgres store it may declare instead, what refuses a store that moved, five document primitives, one ID identity and one refusal boundary, and what the reader of an old tracker store relies on until it leaves |
| [specs-portal.md](specs-portal.md) | The project portal (cq portal serve, and its alias cq specs serve) reads only the specs store of the current project through the verbs the specs pillar lends, mounts the core's panels behind loopback, token, Host/Origin, read-only and CSP gates, takes panels of the project only from a host, under a versioned contract, renders every node through Preact and htm with no HTML sink, shows the line the task grammar does not read, and redeploys the surface with every change |
| [toolchain-front.md](toolchain-front.md) | The target repository's toolchain surface — manifests, locks, language pins and tool configuration, with explicit ownership boundaries and stable tc-* findings |
| [upgrade-actions.md](upgrade-actions.md) | A release ships actions as JSON files; `cq deploy` asks each one's read-only checks, records the pending ids in the deploy manifest and prints what to do, and never runs an action. |
| [type-follows-home.md](type-follows-home.md) | Every home in the canonical tree owns exactly one `type:` value (`standards/` → `standard`, `concepts/` → `concept`, and so on) — a home that renames without restamping every doc's `type:` recreates the naming complaint one level down, in the most greppable field of the bundle, and nothing today checks for the mismatch |

## Candidate sub-standards

Break this subject **one concept per file**. The method evaluates each candidate against
the repo, generates the applicable ones (`file:line`-anchored, full OKF frontmatter), and
records the rest below as deferrals (never a silent skip):
`layers` · `module-boundaries` · `patterns` · `dependency-direction` · `integration-points`.

## Coverage / deferred sub-standards

Per-subject ledger the verify gate reads. A subject is "done" only when every candidate is
**present or listed here** with a one-line why.

- _(none yet — fill on population)_
