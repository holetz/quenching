# `standards/ci-cd/`

Build and deploy — how code becomes a running artifact, "code defines YAML", manifest
generation, pipeline stages, versioning/release.

**Boundary:** the *build/deploy* path; the job/task framework that runs the work lives in
[../workflows/](../workflows/index.md); deploy *targets* and governance live in
[../platform/](../platform/index.md). One standard per file (files, not sub-folders); each
carries `type: standard` + a derived `resource:`; add each to [../index.md](../index.md).

## Current docs

* [test-cost.md](test-cost.md) — what a run may write, how many workers it may take and how much of
  the suite each tier runs: one temp root outside the repository, a git configuration of the run's
  own, a shared worker budget, three scopes and the batch run of the integration branch
* [versioning-release.md](versioning-release.md) — The source version surfaces that
  `cq specs release` bumps together, with any marketplace plugin manifest and catalog entry (none today) moved to the same version

## Candidate sub-standards

Break this subject **one concept per file**. The method evaluates each candidate against
the repo, generates the applicable ones (`file:line`-anchored, full OKF frontmatter), and
records the rest below as deferrals (never a silent skip):
`build` · `deploy` · `manifest-generation` · `pipeline-stages` · `test-cost` · `versioning-release`.

## Coverage / deferred sub-standards

Per-subject ledger the verify gate reads. A subject is "done" only when every candidate is
**present or listed here** with a one-line why.

- `test-cost` — **present**: [test-cost.md](test-cost.md).
- `versioning-release` — **present**: [versioning-release.md](versioning-release.md).
- `build` — **deferred, not applicable.** There is no build step: the plugin ships markdown
  command bodies and one dependency-free stdlib Python package, copied as-is.
- `deploy` — **deferred for product code.** Distribution is `cq deploy` into a target repository;
  `cq deploy` is surface installation, not a product
  deployment, and nothing reaches a running environment.
- `manifest-generation` — **deferred.** The manifest (`modules.json`) is
  hand-edited and small; nothing generates it today.
- `pipeline-stages` — **present, inline.** `.github/workflows/ci.yml` is the plugin's own pipeline:
  it runs on pushes and pull requests into `main` (never on the `quenching` specs-store branch),
  and nightly on `develop` or by a manual start, with one run per ref (`concurrency` cancels
  superseded runs, never a nightly one) and a timeout per job. On a red nightly, the `notice` job
  opens or comments on one issue and the next green run closes it; each part of the suite keeps its
  junit report. Jobs: `suite`
  (Python 3.13 in 4 parts, each running its share of `scripts/verify_repo.sh` with the runner's whole
  worker budget — one randomized, parallel suite pass under
  `pytest-randomly`/`pytest-xdist`/`pytest-cov`, measured through `sys.monitoring`; part 1 adds the
  doctors and builds), `gate` (sums the parts and checks `.coverage-floor.json` on their combined
  data), `suite-floor` and `gate-floor` (the same suite in 4 parts on Python 3.11, the floor of
  `requires-python`, unmeasured, as the compatibility check, because the
  deterministic checks read interpreter-independent files; see [test-cost.md](test-cost.md)),
  `lint` (`ruff check`, rules E and F configured in `pyproject.toml`) and `functional` (static only:
  `functional-checks.sh --selfcheck` and `--selftest`; CI has no `claude` CLI and measures no surface
  load, which runs under `QUENCHING_FUNCTIONAL=1 bash scripts/verify_repo.sh` and is required by `/release`).
  Actions are pinned by full commit SHA with the tag in a comment.
