# AGENTS.md — claude-quenching

Language: pt-BR — the contract is /docs/standards/agents/communication.md.
Ephemeral writes: .quenching/ — the contract is /docs/standards/agents/ephemeral-writes.md

This repository is the source of quenching, which `cq deploy` installs into target repositories. It
has no application build: command bodies and references are executable prose, while a few Python tools provide the local checks. Treat command-body edits like code.

## Operating

After changing the repository, run the single repository gate from its root:

```bash
bash scripts/verify_repo.sh
```

The gate is zero errors. Surface-load checks live at
`quenching/assets/checks/functional-checks.sh`; exit 2 is inconclusive, not green. The only
spec store is the git branch `quenching` (`cq specs config` prints `backend: git`), so there is no
local `/.specs/` workspace.

Three tiers, one gate — pick the narrowest that answers the question:

- building a task: `python3 -m scripts.toolchain.test <path>` runs the test file or directory the task
  touched, its `integration` layer included; `python3 -m scripts.toolchain.affected <file>` names the
  tests of a source file, and `--affected` runs the branch's selection, without that layer;
- closing a spec: the `Gate light` check on the PR head is the gate (it runs on the tree merged with
  develop), with only the tasks' tests, Ruff, `cq deploy --check` and the citation check run locally
  ([task-execution.md](/docs/standards/workflows/task-execution.md) §The closing gate may be the PR's CI);
  without it, `QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh` runs the whole gate on
  that selection, the coverage floor reporting `SKIPPED`, and the opencode-guard
  typecheck and tests reporting `SKIPPED` unless the diff touches `integrations/` or the hooks corpus; every spec PR targets `develop` and merges on the light CI
  (`ci-develop.yml`: Ruff, this affected gate against `origin/develop`, the static guard);
- nightly on `develop`, and the promote `develop → main` and `/release`: the full gate on `ci.yml`,
  floor enforced; a red nightly opens an issue, and what to do then is
  [branching.md](/docs/standards/git/branching.md) §The nightly full gate on `develop`;
  `QUENCHING_FULL_GATE=1` forces it locally.

This repository runs its own deployed surface: `.agents/quenching/`, `.agents/skills/`, the Claude
bridge and the OpenCode subagents are generated from `quenching/`. The runtime is not copied:
`.agents/quenching/bin/cq`, the MCP server and the bootstrap forwarders run `quenching/assets/bin/cq`.
After changing a command body, a reference or anything else the payload still carries (hooks,
templates, portal, `common/leak_patterns.py`), refresh it with
`python3 quenching/assets/bin/cq deploy --target . --write`; the gate's `deployed surface
lockstep` check is what refuses a stale install.

A browser round over the portal is `scripts/portal_round.py` (`serve` for a throwaway store alone,
`round <route>...` for screenshots): write no harness of your own.

A spec's changelog line goes in `changelog.d/<id>.md`, never in `CHANGELOG.md`, with its `Targets:`
line ([versioning-release.md](/docs/standards/ci-cd/versioning-release.md) §This repository writes one
fragment per spec).

## Navigation

Durable knowledge lives in [/docs/index.md](/docs/index.md); resolve unfamiliar terms in
[/docs/glossary.md](/docs/glossary.md). The product manual, command catalog, cost model and install
path live in [quenching/README.md](quenching/README.md). The registered sources are
`quenching/skills/**` and `quenching/references/**`. Do not replicate
durable knowledge in this file.
