# Contributing

## Opening an issue

Open an ordinary issue with the **Bug report** or **Feature request** template. You do not need to
write a spec.

Specs are not issues: they are created by the tool (`/quenching-specs create`), carry a structured
body that `cq specs` parses, and live on the git branch `quenching`. Do not hand-write one. A
maintainer captures a spec from an accepted issue.

## Changing the repository

- Artifacts in this repository are written in English (see
  [the communication standard](docs/standards/agents/communication.md)).
- Command bodies and references are executable prose; treat edits to them like code.
- Run the single gate from the repository root before opening a pull request:

```bash
bash scripts/verify_repo.sh
```

### The leak hooks

`scripts/githooks/` carries a `pre-commit` and a `pre-push` hook, and this repository declares
`shared.git.leakCheck: block` in [`.agents/quenching.json`](.agents/quenching.json): they refuse a
commit or a push that carries a CPF, a CNPJ, a Databricks host, token or cluster id, a
private key or an absolute path under your home directory. Point
git at them once per checkout:

```bash
git config core.hooksPath scripts/githooks
```

The hooks scan what is staged or pushed, never the whole tree. A commit is judged by the shipped
`pre-commit` alone, and may pass when its scan cannot run: with a warning, or in silence where the
checkout has no `.agents/quenching/bin/cq`. The push is the refusal: `pre-push` runs
`cq security leak --pre-push --generic-only` itself, before the shipped hook, and a scan that cannot
run stops the push. The repository gate
(`cq security leak --all --generic-only`) and CI scan every tracked file with the generic patterns.
The repository carries no private denylist: a list of organization-specific terms kept next to it
would itself be the trace it should prevent, so it was retired on 2026-10-27, and keeping those terms
out is a review duty on every change. A private denylist of your own machine, outside the repository,
counts in the shipped hooks when it exists
([security-pillar.md](docs/standards/architecture/security-pillar.md) §The leak gate). A finding is fixed
by removing the content, never by weakening a pattern or passing `--no-verify`.

The same two hooks refuse an author or committer email outside
`shared.gitIdentity.allowedEmails` in [`.agents/quenching.json`](.agents/quenching.json): the
configured identity at `pre-commit`, every published commit at `pre-push`. The refusal names the
email; fix it with `git config user.email <an allowed address>`, or re-sign a commit already made
with `git commit --amend --reset-author`. The specs store refuses the same identities on its own
writes.

Both also run the shipped branch protection, on here through `shared.git.protectBranches`: a direct
commit or push to `develop` or `main` is refused, and work enters them by pull request
([hooks.md](docs/standards/automation/hooks.md) §The branch protection githooks).

`scripts/githooks/` also carries a `commit-msg` hook: it refuses a subject outside
`shared.git.subjectPatterns`, a subject prefixed with another spec's branch, and an agent
co-authorship trailer ([hooks.md](docs/standards/automation/hooks.md) §The `commit-msg` githook).

A target repository gets the identity check through `cq deploy`, which ships `pre-commit` and
`pre-push` under `.agents/quenching/assets/githooks/` (they run `cq git identity`, which needs no
optional module, and the branch protection, off until the target declares
`shared.git.protectBranches`), plus the `commit-msg` hook, which judges nothing until the target declares
`shared.git.subjectPatterns`. Deploy writes no git configuration and warns while the hooks are inactive in a
target that declares the list; activate them once per clone:

```bash
git config core.hooksPath .agents/quenching/assets/githooks
```

Durable knowledge lives in [docs/index.md](docs/index.md); the product manual is
[quenching/README.md](quenching/README.md).
