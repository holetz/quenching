# `standards/git/`

How this repository uses git — long-lived branches, the publication trigger, and the conventions
`/quenching-specs execute` / `/quenching-specs conclude` read as read-if-present.

**Boundary:** the branch and publication *flow* lives here; the version lockstep that publication
moves lives in [../ci-cd/](../ci-cd/index.md); one spec's own task→commit record lives in
[../workflows/](../workflows/index.md). One standard per file; each carries `type:
standard` + a derived `resource:`; add each to [../index.md](../index.md).

## Current docs

* [branching.md](branching.md) — The two branch flows a repository declares — trunk (no key, every
  PR onto the primary) and integration (shared.git.integrationBranch, every spec PR onto develop
  under a light CI and only /quenching-git promote reaching the primary under the full CI) — this
  repository in the integration flow with develop as the host default, the release as a deliberate
  local act on the primary after the promote and before the back-merge, the trigger on demand with
  a declared cadence only as a reminder, the question that pushes toward grouping when one spec
  integrated since the last tag, and installing from @main or a tag

## Candidate sub-standards

Break this subject **one concept per file**. The method evaluates each candidate against
the repo, generates the applicable ones (`file:line`-anchored, full OKF frontmatter), and
records the rest below as deferrals (never a silent skip):
`branching` · `commit-conventions` · `tagging`.

## Coverage / deferred sub-standards

Per-subject ledger the verify gate reads. A subject is "done" only when every candidate is
**present or listed here** with a one-line why.

- `branching` — **present**: [branching.md](branching.md).
- `commit-conventions` — **deferred, not applicable.** With no `/docs/standards/git/**` on commit
  messages, `/quenching-specs execute` already applies the plugin's default
  (`quenching/references/git/commit.md` §Commit messages); writing one here would
  turn that default into a contract of this repository without anyone having asked for it.
- `tagging` — **deferred, covered by `versioning-release.md`.** The tag is created by the same
  `cq specs release` verb that moves the lockstep;
  [../ci-cd/versioning-release.md](../ci-cd/versioning-release.md) already documents it as part of
  the lockstep, and a standard of its own would duplicate that section.
