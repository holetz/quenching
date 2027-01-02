---
type: standard
title: Versioning and release — the version lockstep
description: The version surfaces cq specs release bumps together — the source VERSION, the manifest of any marketplace plugin and its catalog (none today) and the bundled cq identity — and the copies it regenerates before the release commit
resource: scripts/release_preflight.py, quenching/assets/modules.json, quenching/VERSION, quenching/assets/bin/quenching/common/version.py, quenching/assets/bin/quenching/common/modules.py, quenching/assets/bin/quenching/specs/release.py, quenching/assets/bin/quenching/common/changelog.py, quenching/assets/bin/quenching/git/release.py, scripts/toolchain/ci_proof.py
tags: [release, versioning, lockstep, plugin, distribution]
timestamp: 2026-12-27
audience: both
authority: current
source: modularizar-specs-knowledge-components, one-entry-point, notice-installed-tool-version-drift, 2026-08-03, enxugar-create-e-eliminar-o-rung-hooks, configurable-branch-strategy, spec 1634, spec 1635; Codex marketplace upgrade regression, 2026-10-22; spec 2125 (release redeploys the surface); spec 2160 (install only by deploy); spec 2168, spec 740, spec 2630; lineage in ADR 0004, 0013, 0017
maintainer: quenching
---

# Versioning and release — the version lockstep

<!-- rules -->

A release bumps the version surfaces in lockstep. The rule is not bookkeeping tidiness:
`cq deploy`, a marketplace (when the manifest declares one) and the bundled `cq` identity read different
halves of the set, and a partial bump makes one of them wrong.

`cq specs release <version>` — the tool this section's *Verifying* block names — requires a matching
`## <version>` entry in `CHANGELOG.md`, then moves every surface in one release operation.

The release commit is self-contained: the verb refuses (exit 2, nothing written) when the tree
has changes beyond `CHANGELOG.md`, bumps, **regenerates the copy** — only
where `.agents/.quenching-deploy.json` exists and the repository runs from its own source (the
`cq` running the release is its `quenching/` folder, the question a deploy asks:
[plugin-configuration.md](/docs/standards/workflows/plugin-configuration.md)), that same `cq`,
with `deploy --target . --write`, so the gate's deployed surface lockstep
holds at the new version. Elsewhere the step does not exist, no file of the target's `quenching/`
folder is run, and a repository with a deployed surface is told it was not refreshed
(`surfaceLeft`). The verb then commits everything with the `CHANGELOG.md` entry, so
`verify_repo.sh` is already green on the tag. A failed regeneration leaves the bump uncommitted and
makes no commit or tag. A file that was ignored before the run and would enter the release commit,
because regeneration rewrote the `.gitignore` that hid it, is refused (exit 2,
`sp-release-git-failed`, `step: ignored-file`): the verb names every such path, undoes what it wrote
and never leaves the file out of the commit in silence. The `/release` command runs
`QUENCHING_FUNCTIONAL=1 bash scripts/verify_repo.sh --ci-proved`
before the bump, so the surface-load checks are measured, not skipped.

## What `/release` checks beyond the gate

The gate runs before the bump, on the old version, so it cannot see a test that turns red on the new
one: release 14.0.0 left `main` red that way. Three checks of this repository's `/release` cover what
the gate does not, and none of them writes the real checkout:

- **Stale npm packages**, before the gate: `python3 -m scripts.release_preflight packages` compares
  each `integrations/*/node_modules` with its lockfile. It reports and installs nothing.
- **The bump, rehearsed** before the real one: `python3 -m scripts.release_preflight bump <version>`
  releases the version in a throwaway clone with no remote and runs the test files that read the
  version. The files are found by their source, never listed by hand. A red test stops the release
  with nothing bumped or published.
- **The dependencies of the released commit**: `cq toolchain outdated --rev origin/<base>`, never
  of whatever the checkout holds.

## The release takes the CI's proof

**The CI's proof stands for the local suite.** A green full gate of the CI holds for the commit
under the bump when git says the two trees are one and the run really judged that tree: a
`pull_request` run judges the merge with the base, so the base must have been an ancestor of the
head. Then the release runs locally only what the CI did not: the surface-load checks, and every step
or test the CI skipped, read from the run itself and never from a list kept by hand. In doubt,
everything runs: no CI, a run that is red, unanswered, partial or not the full gate, another tree, or
a skip that cannot be read, keep the whole local gate. The run on the commit itself goes on existing:
the release does not wait for it when the tree is already proved, and a red one that has already
ended stops the release.

`python3 -m scripts.toolchain.ci_proof --commit <rev>` is that reading (exit 0 proved, 1 not proved,
2 could not tell), and `verify_repo.sh --ci-proved` asks it about `HEAD`. The tree may differ from
`HEAD` in `CHANGELOG.md` alone.

The full gate runs in parts ([test-cost.md](test-cost.md) §The full gate runs in parts), so the reading
takes the legs from the matrices of `ci.yml` at the commit and wants all of them:

- every part of both Pythons and both summing jobs ended in `success`; a missing or skipped one is not
  proved, although GitHub counts a skipped required check as passed;
- the log of every measured part names its own share, a measured suite that passed and the commit the
  summing job checked out;
- the skipped steps and tests are those of all the measured parts. Each part keeps a JUnit report of its
  own, which names its skipped tests: a part that counts a skip and whose report is absent or expired
  proves nothing. A repeated run keeps the report of every attempt under one name, and no artifact says
  its attempt: the report read, by artifact id, is the only one kept between the start and the end of
  the job whose log was read. None, two or a missing time could not tell. A step printed `DEFERRED:` ran in another part or job and is not a skip.

The runs of a tree are asked by head commit, one reading for each commit of the clone that has the
tree, never from the workflow's newest runs: an older red or unfinished run of the same content counts
too. A run on a commit the clone lacks is not seen.

Three cases that look green are not a proof:

- the commit answers fewer check runs than it counts (`total_count`): could not tell, and a red one
  among those read is still not proved. The same holds for the job list of a cancelled or unfinished
  run, and a run list of one head shorter than its count could not tell either;
- a cancelled or unfinished run of the same tree holds a job whose last attempt that ended it ended it
  red: not proved. A repeat cancelled before the job, or still running, answers nothing about an
  earlier red; an unfinished run with no red changes nothing, and only a completed green run proves.
  In a cancelled run, a red job that started after a cancelled job of the same attempt ended only told
  of the cancellation and is not counted; with a time missing, or equal times, it is. A job stopped by
  its own timeout also ends `cancelled`, so a later dependent job's real failure may be excused:
  accepted, because the green run is still needed;
- the checkout holds an untracked `*.py`, `*.so`, `*.pyd` or pytest config file that no committed
  ignore rule hides, loaded or not: the whole gate runs without asking the CI, and names the files,
  to be moved before running again.

**The release stamps the upgrade actions.** Before the regeneration, `cq specs release` writes the
released version into every action of the source's `upgrades` folder that is still at `next`
([upgrade-actions.md](../architecture/upgrade-actions.md)) and names them in `upgradeActions`. A file
that does not hold the format refuses the release (`sp-release-upgrade-failed`) and undoes what the
run wrote.

**A release refuses an unanswered breaking change** (`sp-release-breaking`, exit 2, nothing
released). A changelog fragment added since the previous tag with a line starting `Breaking:` needs
an upgrade action of the same spec number in this release, or a line `No upgrade action: <reason>`.
Each of the two lines is read bare or as a list item (`- Breaking: …`); the reason is not empty.
A major bump with neither a `Breaking:` fragment nor an action is refused too, which catches a change
nobody marked; in a minor bump an unmarked one passes.

## The version set

`quenching/assets/modules.json` is the declarative source, and `release_artifacts` in
`common/modules.py` derives the set from it:

| # | Artifact | Read by |
| --- | --- | --- |
| 1 | `quenching/VERSION` (the unpublished source; it carries no `plugin.json`) | `cq deploy`, which records the version in a target's `.agents/.quenching-deploy.json` |
| 2 | `.claude-plugin/plugin.json` of every entry of `plugins` with `marketplace: true` — none today: `plugins` is empty | Claude Code, to detect and apply a mod's upgrade |
| 3 | the file the manifest's optional `marketplace` key names → **every** entry's `version` — none today: the manifest declares no catalog and the repository has no `.claude-plugin/marketplace.json` | the marketplace listing |
| 4 | `quenching/assets/bin/quenching/common/version.py` → `VERSION` | every pillar's own `--version` (`cq specs`, `cq knowledge`, `cq components`) |

Adding a marketplace plugin to `plugins` (with the `marketplace` key) changes the derived set without editing the release code.
`cq specs release` loads the **target repository's** manifest; `RELEASE_ARTIFACTS` in `release.py`
is a derived export of the bundled manifest for existing callers, not a separately maintained list.
Artifact presence, the changelog entry, marketplace membership and existing version agreement must
all pass before any version moves.

## Why each half matters

<!-- rationale -->

**Artifact 1 is what a deploy installs.** A target receives the source's version with its payload
and moves only when `cq deploy --write` runs from the new release; a release that skipped the
source would redeploy the old number.

**Artifacts 2–3 are a marketplace plugin's upgrade route**, and they exist only in a repository that
publishes one. Its `plugin.json` and the listing must agree with each other and with the release, or
the upgrade either never fires or fires against a plugin that reports a version it does not have.

**Artifact 4 is the *tool identity*, held once.** Every command invokes the deployed `cq` at
`.agents/quenching/bin/cq` ([deploy-mode.md](../architecture/deploy-mode.md);
`quenching/references/align/tool-resolution.md` §Deploy mode: the target-local payload), so a bump
*delivers* nothing by itself. What the one constant still does is answer `--version` for every
pillar alike. Four scripts each carrying their own copy of this constant was never a design
choice — it was the shape a self-contained, no-import single file forced, back when each pillar
shipped as its own script ([frontmatter-parser.md](../code/frontmatter-parser.md), which owns that
history). One package with internal imports has no such constraint: `common/version.py` is read by
every pillar's `--version`, not duplicated by it.

Where a catalog is declared, `cq specs release` rewrites the `version` of **every** plugin entry in
it, never only the first. A marketplace entry with no `version`, or a catalog that disagrees with
the declared marketplace plugins, is refused. `test_specs_release.py` proves that over a synthetic
manifest that declares a catalog, and proves that the repository's own manifest declares none.

## Publication is checked before and after regeneration

`distribution_findings` in `common/modules.py` returns no finding for a manifest that declares no
`marketplace` key. Where one is declared, it proves that the catalog lists exactly the `plugins` entries with `marketplace: true`, each at its declared source path, with a
`plugin.json` bearing the declared name. `cq specs release` runs it before writing any version and
again after regeneration, so a generator cannot remove a delivery route between the preflight and
the tag. A missing catalog, a missing entry, a wrong source or a wrong identity is a failure even
when version equality passes.

Spec 2609 retired the accessory plugins (the HUD, the Specs panes, the prompt-cache band and the
quota band) and with them the marketplace catalog: `modules.json` keeps `plugins: []` and no
`marketplace` key.

Spec 2160 retired the module plugins, the specs reader, the Codex plugin and its 6.4.0 upgrade
baseline, and the OpenCode distribution
([ADR 0017](../../decisions/0017-install-only-by-deploy.md)). A target that installed them keeps a
frozen version until it runs `cq deploy`; the release that ships this is a major one and its
changelog entry says so.

## When the bump happens — once, at the release, on the primary branch

The surfaces move **once per release, on the primary branch, as the deliberate act that publishes
it** — see [branching.md](../git/branching.md). A version bump is never a task in a
spec's `## Tasks`, `/quenching-specs execute` never makes one, and `/quenching-specs conclude` no longer makes one
either: a spec's own conclude merges into its base — the integration branch under the integration
flow, the primary under the trunk flow — with the lockstep untouched, and the artifacts move only
when the release command runs `cq specs release`.

**Why not a task, and why not conclude either.** Three things break when the bump is scheduled as
anything other than the release's own act:

- **What the release *is* is not knowable at task 1, or even at one spec's conclude.** Whether the
  change is patch, minor or major depends on everything the primary branch has accumulated since
  the last tag — which may be several specs, not just the one concluding — and the task list inside
  any one of them is routinely revised mid-build. A number chosen at the top of a branch, or at that
  branch's own conclude, is a guess nothing downstream re-checks.
- **Two specs concluding into the same base no longer collide.** Under the old rule both
  bumped from the same base to the same number, and the second to merge resolved a conflict in
  the version module by hand. With the bump moved to the
  release, no conclude touches the lockstep at all — the base accumulates any number of
  specs with nothing to conflict on, and the collision this section used to warn about does not
  arise.
- **A spec that is abandoned or descoped carries no version claim to unwind.** Nothing in its own
  conclude touched the lockstep, so there is nothing to revert beyond the merge itself.

**Why the release, specifically.** That is the one moment everything accumulated on the primary
branch is about to be tagged and published: the bump commit IS the published state, and the tag
points at it, contained in the primary branch. A bump committed after the tag would be the one
thing the release forbids outright, the same way a post-merge commit to the base is forbidden
everywhere else in this front.

## The changelog entry travels with the tag, and the provider publishes it

The `## X.Y.Z` entry of `CHANGELOG.md` is the release's one source of notes. `cq specs release`
annotates the tag with the release subject followed by the entry's body
(`git tag -a --cleanup=verbatim -F -`, so a `#` line survives), and the payload returns it as
`notes`; an entry with only its heading tags with the subject alone. The `/release` command drafts the
entry before the plan with `cq git release draft <version>` — the `## Unreleased` body, when the file
keeps one, and one line per merge of `<last tag>..<tip>` on the tip's first-parent line, with its PR
number and spec id — and the human corrects it before the bump.

`cq git release push` run by an agent publishes only on a person's confirmation, or the person runs
it in their own terminal. A repository may authorize its agents with
`shared.git.agentRelease: true`, read only from `.agents/quenching.json`, a regular file, of the
commit of the remote's default branch, never from a branch the checkout names, the working tree, the
commit being pushed, a personal file or the environment. That document must also name the published
branch as `shared.git.releaseBranch` (absent: the default branch itself); no default branch
advertised, anything but one readable literal `true`, or another release branch asks. The key is a
rule for a cooperating agent and not a wall against a process with the person's own rights. The
payload says on whose authority it went (`authorized: "repository"` or `"person"`). This repository
declares it.

After the push, `cq git release publish <version>` turns the tag into the provider's release, reading
the same entry back:

| Provider (from `origin`) | What `publish` does | `kind` |
| --- | --- | --- |
| GitHub | `gh release create <tag> --verify-tag --notes-file -`, or `gh release edit` when it exists — a re-run is safe | `release` |
| Azure DevOps | nothing to create: Azure Repos has no release object, so the annotated tag on `origin` is the release, and the payload links its page (`…/_git/<repo>?version=GT<tag>`) | `tag` |
| neither | refused (`git-release-no-provider`, exit 2): the tag stays the release | — |

A tag not on the remote is refused (`git-release-tag-unpushed`), and a `gh` refusal is exit 1 with the
tag left standing: the release is then reported pending, never undone. Nothing is attached to the
release: no workflow reacts to the tag, and no app or installer is built from it. What reaches a
machine comes from `cq deploy` and the bootstrap
([ADR 0027](../../decisions/0027-remove-quenching-desktop.md)).

A target repository publishes its own releases through `/quenching-git release`: the same three verbs,
with `cq git release tag <version>` standing in for `cq specs release` — it commits `CHANGELOG.md`
alone on the primary branch under `QUENCHING_RELEASE=1` and creates the annotated tag, never pushing.
A changelog entry its conclude writes at a merge goes under `## Unreleased`, which the release
promotes to `## X.Y.Z`; its own version artifacts move by its standards, not by these verbs.

`draft` without `--since` starts at the nearest reachable tag shaped like a version, and takes the
whole history when there is none. An entry ends at the next `## ` line of any kind outside a code
fence or an HTML comment block (one that never closes is ordinary text), and `## X.Y.Z - date` and
`## [X.Y.Z] - date` are the entry of X.Y.Z. When `draft` or `tag` finds the start itself, a fragment
in the tree of any reachable version tag counts as released and is left out; `draft --since` is
honoured as written. `cq git release tag` refuses
(`git-release-fragment-missing`, exit 2, nothing written) while a fragment new since that tag has
neither its whole text nor its id in the entry: add its lines and run it again, or pass
`--allow-missing-fragments` when the entry already says it in other words.

### This repository writes one fragment per spec

A spec's changelog line goes in `changelog.d/<id>.md` (one `- …` bullet), **never in
`CHANGELOG.md`**: two open PRs appending under `## Unreleased` always conflict, and GitHub runs no CI
on a conflicting PR. `cq git release draft` adds to the `## Unreleased` body every fragment the tip
has and the previous tag lacks. Fragments are never deleted or edited once released; a later PR of
the same spec adds `changelog.d/<id>-<slug>.md`. A target repository may adopt the same convention
by declaring it in a standard of its own; without one, nothing changes for it.

**Each fragment says how its gain reaches a target repository**, in exactly one line, which
`cq git release draft` keeps: `Targets: deploy`, `Targets: align <front>: <finding code>`,
`Targets: upgrade action <id>` or `Targets: none — <why>`. `quenching/tests/test_changelog_targets.py`
refuses in the PR's CI a missing or malformed line, and a finding code or action the front or tree lacks; the fragments
older than the rule are its closed list `changelog_targets_exempt.txt`, which gets no new one. A key
added to the configuration schema also names there the evidence that recommends it to a repository.

## What a bump does not need to do any more

A deployed target carries the version in `.agents/.quenching-deploy.json` and moves only when
`cq deploy --write` runs from the new release, which is an explicit target action rather than an
upgrade a marketplace can miss. Earlier plugin generations shipped separate scripts an align could
copy into a target's `.claude/hooks/`, which meant a bump could leave a stale, still-executing copy
behind; a dedicated detector (`cq components drift`) existed for exactly that gap. That copying is
gone, so the detector was retired with the four scripts it used to compare an installed copy
against (`modularizar-specs-knowledge-components` spec, task 10.3); `cq deploy --check` is the
drift check for what a deploy owns.

## Verifying

The deterministic repository gate checks this checkout's own deployed
surface against the source. Direct read-only checks are:

```bash
python3 quenching/assets/bin/cq deploy --target . --check --json
```

Drift exits 1. Neither `--write` bumps an authored version surface or repairs a marketplace
version disagreement. Release regression fixtures prove a new consumer's surfaces move
with the set and preexisting disagreement changes no artifact.

The broader "did I break the shipped skeleton" gate is
[bundle-verification.md](../quality/bundle-verification.md) and
[surface-verification.md](../quality/surface-verification.md).
