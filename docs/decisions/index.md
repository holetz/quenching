# `decisions/` — why a contract is the way it is

The **history and measurements** behind a contract: the dated measurement, the first cut that
failed, the chain of specs that moved a rule. A [standard](../standards/index.md) keeps only the
rule and a link here, so an agent reading the standard (`cq components read --rules-only`) pays for
the rule, not for how it was found. One decision per file, `type: decision`, numbered
`NNNN-<slug>.md` in the order written; a decision is **append-only**: a later one supersedes it
by saying so, never by rewriting it.

**Boundary:** `decisions/` = "why it became this rule". Distinct from
[standards/](../standards/index.md) (the rule itself) and [vision/](../vision/index.md) (direction).
An agreed-but-unproven rule is still a standard with `authority: background`; this home holds the
evidence, not the rule.

## Decisions

* [0001 — Spec backend measurements and history](0001-spec-backend-measurements.md) — the costs and false-for-a-year sentences behind the spec backend interface
* [0002 — Task execution contract history](0002-task-execution-history.md) — the attempt counter, the Handoff cadence and an unresolvable archived subject
* [0003 — Plan git record history](0003-plan-git-record-history.md) — the host-link default-branch rule, the in-place liveness exception and the unproven azure-boards assumption
* [0004 — Frontmatter source lineage](0004-standards-source-lineage.md) — the long `source:` lineage moved out of the standards' frontmatter
* [0005 — Glossary long forms](0005-glossary-long-forms.md) — the parts of glossary entries removed to keep each to one sentence
* [0006 — Specs move from tracker bodies to a git store with thin cards](0006-specs-move-to-a-git-store-with-thin-cards.md) — why the plan left the issue body, the measurements and the migration result
* [0007 — Native Claude Code features](0007-native-claude-code-features.md) — adopt, defer or reject per native feature: skill hooks, plugin agents, model pins, plugin eval, plugin data dir, workflows
* [0008 — Security review of the epic 1145 changes](0008-seguranca-das-mudancas-do-epico-1145.md) — the per-PR verdict on the sensitive changes merged without a working security hook
* [0009 — Security review of the epic 1163 changes](0009-seguranca-das-mudancas-do-epico-1163.md) — the per-PR verdict on the sensitive changes of epic 1163 and the evidence about the per-task security hook
* [0010 — Cost of delegating each commit to git:commit](0010-custo-de-delegar-o-commit-ao-git-commit.md) — the measured per-task cost of the Skill delegation in execute, the options compared and the recommended one
* [0011 — Security review of the epic 1192 and 1197 changes](0011-seguranca-das-mudancas-dos-epicos-1192-e-1197.md) — the per-PR verdict on the sensitive changes of epics 1192 and 1197, with the two defects captured as specs
* [0012 — The orchestrator's Agent(...) list is documentary](0012-lista-agent-do-orchestrator-e-documental.md) — the allowlist restricts nothing in a subagent; accepted, documented and audited by launched type
* [0013 — Split the plugin into eight generated-core modules](0013-plugin-module-split.md) — superseded by 0017; measured full-install parity and a smaller specs-only payload than the front-hiding single-plugin prototype
* [0014 — The small tier executes a testable task below the context cut](0014-tier-pequeno-em-tarefa-testavel.md) — haiku and gpt-6-luna admitted per task under a protected verify oracle and a projected context of 80k or less, with the dated prices; provisional until the pilot; the Codex part is superseded by 0020
* [0015 — Deploy mode: a vendored surface in the target generic layer](0015-deploy-mode.md) — why the target keeps .agents/AGENTS.md as source, vendors or pins the runtime, and receives only a generated Claude bridge
* [0016 — Spec store writes accumulate locally and the store branch keeps a single commit](0016-spec-store-writes-accumulate-locally.md) — why a store write stopped being a push: one local pending commit, sync points, and one parentless commit per sync under a lease
* [0017 — quenching reaches a repository only through cq deploy](0017-install-only-by-deploy.md) — why the module, reader, Codex and OpenCode plugin distributions were retired and which plugins stay
* [0018 — The plugin-model remnants are retired](0018-retire-omnigent-and-source-manifest.md) — why the Omnigent bundle, the source plugin.json, the source launcher and cq components translate were removed, and what identifies the source instead
* [0019 — Router skills and a source in the target dialect](0019-router-skills-and-target-dialect-source.md) — why the source became one router skill per vertical or front in the target dialect, with flows as references, shortcuts retired, quenching/ and integrations/ roots and hooks installed by the deploy
* [0020 — The Codex executor and the codex harness are removed](0020-remove-the-codex-executor-and-harness.md) — why the executor, its quota guard and the `codex` deploy harness left, what a target that still carries them sees, and the part of 0014 it supersedes
* [0021 — No VS Code extension or agent plugin](0021-no-vscode-extension.md) — why the deployed surface, the built-in worktree UI and the workspace tasks cover the VS Code client, and the measured demand that would reopen the decision
* [0022 — The codex harness returns, and `.agents/skills` is always the source](0022-codex-harness-returns-agents-skills-source.md) — why `cq deploy` declares every harness by default, writes each generated skill in `.agents/skills` and projects it into `.claude/skills` for `claude`, and the part of 0020 it supersedes
* [0023 — The fronts are arguments of the align skill](0023-fronts-are-align-arguments.md) — why seven front routers left the listing, `/quenching-align [front]` conducts every front, and each front's text became references published by its module; supersedes in part 0019
* [0024 — Custo de repassar resultado de worker por texto](0024-repasse-de-resultado-de-worker-por-referencia.md) — a cópia de relatório de worker nos prompts do orchestrator, medida em 28 transcrições, e por que o repasse por referência não foi construído
* [0025 — Leitura exploratória do spec-runner contra um mapa por diretório](0025-mapa-por-diretorio-codemap.md) — quanto contexto o spec-runner gasta se orientando, medido em 194 transcrições, e por que o codemap por diretório não foi construído
* [0026 — Rust and Node are confined to integrations/quenching-desktop](0026-quenching-desktop-rust-tauri.md) — why the tray app is a Tauri 2 shell over `cq portal serve`, why its stack stays in its own directory, and why the cq core and the gate stay standard-library Python
* [0027 — The quenching-desktop tray app and `cq app open` are removed](0027-remove-quenching-desktop.md) — why the tray app, its release workflow, the `cq app` pillar and the bootstrap `--desktop` offer left, what a machine that still has the app does, and the part of 0026 this supersedes
* [0028 — The old spec portal is retired and `cq specs serve` becomes an alias of `cq portal serve`](0028-aposentar-o-portal-antigo.md) — why the old portal, its chat and live sessions left for the project portal, what an installed target that still uses them sees, and why design-system/ and DESIGN.md left with it
* [0029 — The portal is a core that a project extends in place](0029-portal-core-extended-in-place.md) — why a project's own panels and screens load the core from its `.agents/quenching` under a versioned contract, why quenching does not become a Python package, and why a host may serve the core remotely while `cq portal serve` stays on loopback
* [0030 — The git branch is the only spec store](0030-one-spec-store.md) — why a repository that still names a tracker is refused, what an undeclared store does, why the card is off unless declared, and when the reader of the old stores leaves; amends 0006
* [0031 — cq talks to Postgres through psql, kept open for the life of the process](0031-postgres-transport.md) — the measured choice against one psql per statement and the psycopg driver, section rows against whole documents, what a machine must have and the time a listing has to meet
* [0032 — A repository has one spec store, and it may be git or Postgres](0032-postgres-is-a-second-spec-store.md) — why a second store is declared and never chosen for anyone, and what an installed cq does with a store it does not know, one that moved and a file that is gone; amends 0030
* [0033 — A host may open writes of the portal by name](0033-a-host-may-open-writes.md) — why a hosted portal writes again and only over Postgres, why each write is named in the host's code, and why the role policy is access control there; amends 0029
* [0034 — An idle Postgres connection is closed, so a database can suspend](0034-an-idle-postgres-connection-is-closed.md) — why the open psql is closed after a time with no request, and why by default for Databricks alone; amends 0031
