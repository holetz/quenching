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
`quenching/assets/checks/functional-checks.sh`; exit 2 is inconclusive, not green. The spec
store is the git branch `quenching` (`cq specs config` prints `backend: git`), so there is no local
`/.specs/` workspace and the GitHub issues are a pre-migration copy `cq` does not read.

Three tiers, one gate — pick the narrowest that answers the question:

- building a task: `python3 -m scripts.toolchain.test --affected` runs the diff's tests and defers
  the `integration` layer;
- closing a spec: `QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh` runs the whole gate on
  that selection, the coverage floor reporting `SKIPPED`, and the site build and the `claude plugin`
  steps reporting `SKIPPED` unless the diff touches `docs/`, `quenching/skills/`, `quenching/references/`,
  `zensical.toml` or `integrations/`; every spec PR targets `develop` and merges on the light CI
  (`ci-develop.yml`: Ruff, this affected gate against `origin/develop`, the static guard);
- the promote `develop → main` and `/release`: the full gate on `ci.yml`, floor enforced;
  `QUENCHING_FULL_GATE=1` forces it locally.

This repository runs its own deployed surface: `.agents/quenching/`, `.agents/skills/`, the Claude
bridge and the OpenCode subagents are generated from `quenching/`. After changing a command
body, a reference or the shipped payload, refresh it with
`python3 quenching/assets/bin/cq deploy --target . --write`; the gate's `deployed surface
lockstep` check is what refuses a stale install.

## Safety that must stay visible

- Do not add `context: fork` beside a command's mid-flow gate; the minimal building cycle is the
  only documented exception, and its review lives in the PR.
- Never downgrade classification or executor sub-agents to `haiku` in
  `/quenching-knowledge import-memory`.

Both rules are sourced in `.agents/rules/` and projected by the deploy to `.claude/rules/` and
`.github/instructions/`, so each client loads them when those files are touched.

## Navigation

Durable knowledge lives in [/docs/index.md](/docs/index.md); resolve unfamiliar terms in
[/docs/glossary.md](/docs/glossary.md). The product manual, command catalog, cost model and install
path live in [quenching/README.md](quenching/README.md). The registered sources are
`quenching/skills/**` and `quenching/references/**`. Do not replicate
durable knowledge in this file.
