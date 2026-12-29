---
type: standard
title: Branch flow — trunk or integration, PR onto the base, deliberate release
description: The two branch flows a repository declares — trunk (no key, every PR onto the primary) and integration (shared.git.integrationBranch, every spec PR onto develop under a light CI and only /quenching-git promote reaching the primary under the full CI) — this repository in the integration flow with develop as the host default, the release as a deliberate local act on the primary after the promote and before the back-merge, the trigger on demand with a declared cadence only as a reminder, the question that pushes toward grouping when one spec integrated since the last tag, and installing from @main or a tag
resource: .agents/skills/release/SKILL.md, quenching/skills/quenching-git/references/promote.md, quenching/skills/quenching-git/references/release.md, quenching/assets/bin/quenching/common/config.py, quenching/assets/bin/quenching/git/**, quenching/assets/bin/quenching/specs/**, quenching/assets/hooks/protect-branches.py, quenching/skills/quenching-specs/references/execute.md, quenching/references/align/convergence.md, .github/workflows/ci.yml, .github/workflows/ci-develop.yml
tags: [git, branching, release, workflow, main, develop]
timestamp: 2026-12-28
audience: both
authority: current
source: eliminar-branch-de-integracao, 2026-08-17; spec 2160 (install only by deploy); spec 731 (configurable integration branch); spec 2630 (provider release); specs 2696, 2698, 2699, 2700, 2701 and 2739 (the staged release of epic 2702); lineage in ADR 0004
maintainer: quenching
---

# Branch flow — trunk or integration, PR onto the base, deliberate release

<!-- rules -->

A repository declares which of two flows it runs. The **base** is where a spec is cut from and
where its PR merges; the **primary** (`releaseBranch`) is where a release lands and the tag lives.
The trunk flow keeps them one branch; the integration flow separates them.

## The two flows

| Flow | Declared by | Base | Primary |
| --- | --- | --- | --- |
| trunk (default) | no `shared.git.integrationBranch` | the primary | `shared.git.releaseBranch`, else `origin/HEAD → init.defaultBranch → main` |
| integration | `shared.git.integrationBranch: "<branch>"` in `.agents/quenching.json` | that branch | `shared.git.releaseBranch`, else the same chain |

`cq git base` answers both (`flow`, `base`, `releaseBranch`), and every caller of the base chain
reads it there ([plan-git-record.md](../workflows/plan-git-record.md)). The declared key comes ahead
of `origin/HEAD` on purpose: with the integration branch as the host default, a stale `origin/HEAD`
still resolves right, and a declared `releaseBranch` is never inferred. A primary equal to the
integration branch refuses `git-flow-collision`; an integration branch `origin` does not carry
refuses `git-flow-branch-missing`, whose remedy is to create it from the primary. Without the key
nothing changes for any repository.

## This repository: the integration flow

| Branch | Role |
| --- | --- |
| `develop` | **Integrates.** The host's default branch and the base of every spec: each PR merges here under `ci-develop.yml`, the light gate (Ruff, the repository gate on the `affected` scope against `origin/develop` on a PR and, on the push a merge makes, against the commit `develop` was at before it — `github.event.before`, the full gate when that commit is unknown — the static functional guard and, when the diff selects one of its focused tests, the Windows job; the suite runs in parallel parts and the check named `Gate light` is the job that sums them, [test-cost.md](/docs/standards/ci-cd/test-cost.md) §The light gate runs in parts), and `shared.ci.integrationEnforce`. That gate runs with every `refs/remotes/origin/*` of the checkout removed (the base is passed as a sha), so a test that reads the checkout's own refs fails on the spec PR and not first on the promote, whose checkout has none. Its `concurrency` gives each push a group of its own (the sha), so no later merge cancels or replaces a push run and every merge gets its complete run — a push tests only its own diff, and a group keeps [one running and one pending run](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#concurrency); a PR keeps the group of its ref, where a newer commit cancels the older run. |
| `main` | **Publishes.** Declared `releaseBranch`. It receives only the promote PR from `develop` and a hotfix PR (and a spec cut before the switch, whose write-once `branch.base` still names it) under `ci.yml`, the full gate, and `shared.ci.enforce`. The release is the only act that moves the version lockstep ([versioning-release.md](../ci-cd/versioning-release.md)) and creates the tag. |

A spec is `done` when it enters `develop`: the archive gate reads its own `branch.base`, unchanged.
Nothing records a spec's later arrival on `main`.

The primary (`releaseBranch`) is never a work ref. A checkout standing on it counts as standing on
the base: `/quenching-specs execute` and `/quenching-git branch` cut a worktree from `origin/develop`
instead of adopting it, and `cq specs record <id> branch` refuses it as `work`
(`sp-record-branch-release`, exit 2).

**Names are semantic here.** `shared.git.branchNaming: semantic`
([plugin-configuration.md](../workflows/plugin-configuration.md) §The `shared.git.branchNaming` key):
a spec's branch is `<type>/<id>-<handle>` and its commits and PR title `<type>(<scope>): …`. A
`plan/<id>-…` branch cut before the switch keeps its name and its subjects until it closes, and the
hooks and every reader accept both forms.

## The nightly full gate on `develop`

A spec merges on the affected scope, so `ci.yml` also runs the full gate on `develop` every night
(its schedule runs on the default branch) and by a manual start (`gh workflow run ci.yml --ref
develop`). While it is red, one issue titled "The nightly full gate on develop is red" is open, and
the next green run closes it.

- **Read the run the issue links.** It names the jobs, and the steps when the run could be read. A
  step that is not a test (the coverage floor, a doctor) is fixed as any pre-existing red.
- **Tests failed** → find the culprit by the recipe of
  [test-cost.md](/docs/standards/ci-cd/test-cost.md) §Finding the culprit, then capture it with
  `/quenching-specs create`: the merge, the failing tests and the reproduction.
- **Do not promote a commit with a red full gate.** The nightly's checks attach to the commit it ran
  on, so a promotion of that same commit shows them.

## The PR is the entry route

All work enters its base through a pull request: `/quenching-git pr-create` opens it against the
spec's `branch.base`, else the resolved base, and human review lives in the PR. There is no local
merge of specs. The two long-lived branches move only by a merged PR — `/quenching-git push` refuses
both, and where `shared.git.protectBranches` is on, as in this repository, the git hooks refuse a
direct commit or push to them from any client
([hooks.md](../automation/hooks.md) §The branch protection githooks). The release is the one direct
write to the primary, declared by `QUENCHING_RELEASE=1`.

## The promote carries the integration branch to the primary

`/quenching-git promote` refuses under the trunk flow. Under the integration flow it opens ONE PR
`develop → main` whose body lists the specs integrated since the primary, merges it under
`shared.ci.enforce` and a `full` gate record — `integrationEnforce` never applies to a PR into the
primary — and then runs the back-merge (§Hotfix and the return to the integration branch). It never
versions or tags.

## The selective promotion

`shared.git.promotion` is `merge` by default — the promote above, the integration branch carried
whole — or `selective`, for a target whose integration branch holds specs at different stages of
validation and must reach the primary one chosen set at a time. `selective` without
`shared.git.integrationBranch` refuses `git-promotion-needs-integration` (exit 2); `cq git base`
reports the mode as `promotion`.

**The inventory** (`cq git inventory`, `git_read(verb="inventory")`) is the specs the integration
branch carries and the primary does not, read from git alone over
`<remote>/<release>..<remote>/<integration>` on the integration's first parent. Each merge is one
spec's entry, identified in a chain: the branch its subject names, a local
`<branch>: merge (<strategy>)` included, read as a work branch (`plan/<id>-…`, `<type>/<id>-…`); `Related work items: #<id>` in its body; the anchor of its commits'
subjects. `shared.git.branchPattern` never identifies a spec. What a merge names is decided in one place (`workref.named_specs`), which `cq git pr --spec` reads too: the
spec of its branch, then every id of its `Related work items:` lines, each once: the list right after
the colon (`#1, #2`), which the first word that is no id ends, so a line that opens with prose names
nobody. A merge none of them names, and a
commit of one parent on the integration's own line (a squash merge, unsupported), go to `unowned` —
never dropped, never promoted. A commit is already on the primary when a commit there carries
`(cherry picked from commit <sha>)` with its sha; in `merge` mode also when `git cherry` finds an
equivalent patch. A trailer proves nothing about the sha it names when the same message also carries
the trailer of a copy made from it: that one was inherited. A copy made without `-x` carries only
what it inherited, which nothing tells apart from its own, so it counts. A back-merge brings the
copies, which the range no longer lists.

**What a missing commit holds** (`selective` only). A commit missing from the primary, or in doubt
there, holds every id named by anything that brought it to the integration branch, and none of them is
delivered before it. One function answers it (`inventory._bringers`). What brought a commit is:

- the merge that landed it on the branch's own line, and each merge inside that one that brought it
  there: a stacked pull request, at any depth. A sync of the integration into a topic branch lands
  nothing;
- the commit itself when it has one parent (a squash), by its `Related work items:` line or by a
  `<branch>: ` subject;
- for a reapply, a revert of a revert, what brought the work it restores. A pending plain revert holds
  only the specs it lists: the primary still has the others' work whole.

The first id a merge names owns its commits and has the row. The others may be no spec at all, a
parent work item, so none gets a row: the row of the commit, in `undone`, `unowned` and
`unownedDoubtful` too, says `alsoNames[{id, merges[]}]`, `merges` being the shas that name the id.
While an id is there:

- `released` is refused on it (`sp-released-not-on-primary`), and the remedy names the spec to promote,
  or, for a commit no spec owns, the `git cherry-pick -x` that brings it by hand;
- `promotion-branch` and `window open` answer `joint[{spec, id, merges, message}]` when only one side was
  chosen (`spec` is `null` for a commit no spec owns), and refuse an id that has no row, with the same
  message;
- `release status` keeps such a member in `waiting`, with the pair in `signal.joint`.

**When it stops holding.** A missing commit holds a spec that does not own it only while the primary
lacks what the commit changes (`inventory._lacked`). The primary lacks nothing of it when:

- every path it changes is the same at both tips, a file moved later followed to its new name. A commit
  in doubt still holds: an equal patch with no trailer is a person's to judge;
- the same work is already there: a commit with the same diff, byte for byte, that the spec owns, or a
  commit of the range that names the spec, is on the primary by a standing copy or by its own sha, and
  no revert there undid it. Neither commit is built on the other, and applying one over the other
  changes nothing, so the same lines added twice in a file stay two works;
- a revert that stands on the integration undid it. The revert has one parent, comes after the commit
  and takes out all that it names. It stands while nothing later brings the work back: a revert of it,
  or a copy that names the commit, one a back-merge brought included.

In any other case, or when git cannot tell (below 2.40 two equal diffs are not compared), it holds. The
owner of a commit is not touched by this, nor are the rows of `undone`, whose work is off the primary.

No text prints a command that brings an undone commit: the `remedy` of its row says that there is
nothing to bring and names the revert, and one in doubt keeps only its declaration. The same goes for
the revert, when the primary never had what it undoes: it holds nobody.

The limits: work redone by a commit that names nobody and has no trailer holds nobody;
a squash that names no id holds nobody, since git does not say whose it is; and a commit
that another spec's branch, cut from this one, took to the integration first holds this spec only by its
own subject or line.

**A copy in part** (`selective` only; `merge` mode trusts the trailer, whole or not). A trailer proves
a commit promoted when some copy naming it is **whole**: path by path, it adds and removes all the
lines the source does. Context and line numbers do not count, more than the source did is not a part
left out, several copies of one commit add up, and an empty commit is a person's declaration (an empty
merge is not). One copy of several commits counts their net effect, and only a commit that owns a line
the copy lacks is in doubt. A path that is the same at both tips has nothing left to promote, and a
`shared.git.generated` path is not compared: a glob that matches every path hides every part, and the
inventory says so in `warnings`. Otherwise the commit is in doubt: `doubts[{sha, primary[], paths[]}]`
names the copies and the paths left out, and nothing promotes it again by itself. The remedy declares
it, or a person brings what is missing with the same trailer line.

The limits of the comparison: lines are counted, not placed, so the same line added elsewhere counts
as brought, and so does a copy of several commits that drops a move made by two of them. A part lost
on both branches, as when a back-merge takes the primary's side over it, is the same at both tips and
raises nothing.

**A doubt.** Under `selective` an equal patch alone proves nothing. A pending commit is in doubt when a
primary commit that it does not descend from has the same diff, compared byte for byte, whitespace
and line endings included, on any git the `cq` supports; a primary commit whose trailer names another commit of the range is that one's copy and puts
no other in doubt. What a commit was built on cannot be its copy, so a spec written over a back-merged
removal is listed as missing.

- A spec with every pending commit in doubt goes to `doubtful`; one with only some stays in `specs`,
  and the text says how many are already on the primary or in doubt. Both carry
  `doubts[{sha, primary[]}]` and the `remedy`. A commit no spec owns goes to `unownedDoubtful`,
  whatever trailer the equal commit carries. "Nothing is missing" is never said with any of them left.
- `promotion-branch` refuses a chosen spec in `doubtful`, and one with some commits in doubt when
  applying such a commit would change the primary (`git-promotion-doubtful-spec`, before anything is
  cut). When it changes nothing, the run goes on, the copy comes out empty and `doubts` reports it.
- The two ways out, both a person's, printed in the `remedy` as commands: **already promoted** is
  declared by a commit on the primary, through a PR, empty is enough, with one trailer line per sha
  **in doubt**, never a pending one that is not, and a sha that the message of another of them already
  cites goes in a commit of its own, else it does not count; **promote it on purpose** is `git cherry-pick -x
  --allow-empty --keep-redundant-commits` of every pending sha on a branch cut from the primary, then
  its PR, and it may restore what the primary deleted. `cq git inventory --doubts` lists the commits in
  doubt, one trailer line each.
- Below git 2.40 there is no `merge-tree --merge-base`: a doubt goes on only when the primary already
  holds every path as that commit left it, else it is refused with that reason.
- `release status` keeps the promote stage open; `window open` refuses a spec in `doubtful`
  (`git-window-doubtful-spec`).
- The limits: a trailer naming a commit whose lines the copy happens to carry is trusted; a copy without the trailer whose patch differs from the original (a resolved conflict,
  commits squashed into one, a changed context) is listed as plainly missing, and promoting it can
  bring back what the primary removed since: read the promotion PR's diff.

**A promote undone on the primary.** A revert there leaves what the promote brought as ancestors of
the primary, outside the range, and merging again brings nothing back. What a promote delivered and a
revert of the primary's own undoes goes to `undone`, by spec; a revert the integration authored and
promoted does not. A primary commit that may undo it and names no commit goes to `undoneDoubtful`
with its `reason`: its diff is the exact inverse of what was delivered, or it says it reverts and
touches it. `release status` keeps the promote open, in both promotion modes, and asks for no date.
The ways out are a person's: revert the revert through a PR, or declare on the primary, by an empty
commit with the `(cherry picked from commit <sha>)` line, that it is settled. The limit: a revert
reworded without the word and not an exact inverse is not recognised.

The payload is `{promotion, flow,
remote, integrationBranch, releaseBranch, range, specs, doubtful, unowned, unownedDoubtful,
reverted, undone, undoneDoubtful}` (`warnings[{code, message, globs}]` only when there is one); each spec is
`{spec, identifiedBy, merge, merges[{sha, pr, subject, date}], entered, ageDays, commits[{sha,
at, subject}], promotedCommits, paths, probableDependencies[{spec, paths}], alsoNames[{id, merges}]}` (`alsoNames` under `selective`), in entry order; `at` is
the commit's place in the integration's own order. A probable dependency is another listed spec that
touched a path before this one's last commit there, so two specs may depend on each other: whoever
selects decides, and the store (`dependsOn`, decisions) is joined by the consumer, never by the inventory.

**Reverts.** A spec with a revert in its history is never promoted by the verb: the inventory lists
it in `reverted`, the promotion branch refuses it, and a person promotes it by hand.

- **What puts a spec there** is a commit saying `This reverts commit <sha>`, git's own line, on the
  integration or on the primary, before or after a back-merge: the spec that brought it, and each
  spec whose commit, merge or copy on the primary it undoes, known also by the merge that brought the
  commit to either branch, even when a later revert brought the content back. Under `selective` a
  reverted copy also undoes each commit it brought whole under an inherited trailer. A rollback without that
  line cannot be told from an edit and is not seen.
- **Its row** is a spec's row plus `reverts[{sha, subject, on, undoes, undoesSpec}]` (`undoesSpec`
  false: the spec only brought the revert) and the `remedy`; `commits` lists what has no standing copy
  on the primary, reverts included. There only the trailer proves a copy, and a copy reverted on the
  primary no longer counts.
- **By hand**: on a branch cut from the primary, bring what the integration has of the spec, with one
  `(cherry picked from commit <sha>)` line per sha in `commits`, and open its PR. A sha that another
  listed commit's message already cites goes in a commit of its own, an empty one is enough: beside
  it, it does not count, and promoting again can duplicate code. The merge takes the spec off the
  list, unless the copy brought it in part, and then the row carries `doubts`; its next work is
  listed there again.
- A revert that reaches no spec stays in `unowned`.

**The promotion branch** (`cq git promotion-branch`, `git_write(verb="promotion_branch")`) is cut
from `<remote>/<release>` under the name the caller composes (`gitConventions.branchName`), and
receives, by `cherry-pick -x`, the pending commits of the chosen specs in the integration's own order,
interleaved between specs. It never fetches and never pushes. Generated files — `shared.git.generated` globs, rewritten by the
`shared.git.regenerate` command, run without a shell at the root with a timeout — keep the
branch's version on a conflict that touches only them, and every copy touching one is regenerated,
the result entering that same commit. The commit that concludes a picked conflict and the amend of
a regeneration run with the hooks on; a refusal stops with `git-promotion-hook-refused` and the
branch as it stands. A conflict on a source file stops with `git-promotion-conflict`, the files and
the original diff: **the primary prevails**, so a hotfix already there is kept, and the person
promoting resolves, stages and reruns with `--resume`. Each commit is handled once: the branch's
trailers say what was copied, and a record in the git directory (`quenching-promotion/<branch>`) which
copies came out empty. The run declares each of those itself, with an empty commit that carries the
source's message and trailer, so a branch of empty copies still opens a PR, and every resume repeats
it in `declared`. With something
left to copy and no record (another clone), specs that do not
match what the branch carries, or a missing commit the integration has before one already copied,
`--resume` changes nothing and refuses `git-promotion-state-unknown`: the promotion is built again
under another name. The shipped `commit-msg` lets a message carrying the trailer keep its own spec's `plan/`
subject on another branch.

**A discarded copy.** A copy that comes out empty after a conflict in a source file is not one the
primary already had: a resolution dropped the changes. The record keeps which sources conflicted, so
the copy is `discarded` by whatever route it came out empty.

- The run never declares it. It goes on with the other specs and names the spec in `discarded`, with
  the `remedy`; the inventory still lists it, and no flow stamps `released` on it.
- An empty commit a person made of it by hand would count as delivery once merged, so the run stops
  there (`git-promotion-discarded`).
- Only a person counts it as delivered, by naming the spec after the run reported it: `--resume
  --delivered <id>`, which an agent sends only with the person's word (`--by human-in-context`, else
  `git-promotion-needs-person`). The declaring commit says that the changes were discarded. The answer
  covers the copies known then, on that branch.
- A conflict in generated files alone discards nothing: the copy is declared as any empty one.
- A record with no `conflicted` key is an older version's (release 14.0.0): every empty copy on its
  branch, noted or committed by hand, is of unknown origin, held, reported and answered as a
  discarded one. Only a copy the current run itself finds empty is declared.
- The limit: in a clone without the record, an empty commit made by hand is not told from a declaration.

**The PR into the primary.** `/quenching-git promote` under `selective` takes the chosen ids, builds
the branch, pushes it and opens its PR under `shared.ci.enforce` and a `full` record, stamps
`released` only on the ids it promoted, and back-merges as above. `cq specs record <id> released`, the
MCP tool included, fetches both branches and refuses a new or changed `date` on a spec the inventory
still lists as missing from the primary or in doubt (`sp-released-not-on-primary`), or when it cannot
be read (`sp-released-unread`); adding `version` to a stored date is not asked. The integration branch stays ahead
of the primary by design, so the release no longer waits for a promote. Under `selective` the
`guard-shell` hook lets a `gh pr create --base <release>` / `az repos pr create --target-branch
<release>` through when every merge base of the head with `origin/<integration>` is in
`origin/<release>` — the head carries nothing only the integration has, a promotion or a hotfix
branch. The head is the one the command declares (`--head`, `--source-branch`), never the checkout
in its place; one that does not resolve, or git that does not answer, denies. The integration branch
is never the declared head, whatever the local refs say, only a plain `git push` may come before the
PR in the same command, and the command is written literally
([hooks.md](../automation/hooks.md) states what it denies and what it does not see). The OpenCode guard runs no git and keeps denying that
shell PR, pointing at `cq git pr create`; the two guards diverge on purpose, and the flow opens the
PR through `cq`, which no hook sees.

## The release window

In a staged release the chosen specs are tested on the integration's own
environment, and a merge there that touches the same artifacts overwrites what is under test. The
**release window** makes that merge wait. It is the ref `refs/quenching/release-window` on `origin`:
a parentless commit holding one `window.json` (`{spec, members, files, openedAt, openedBy}`), moved by
`push --force-with-lease` so the server compares and swaps, visible to every machine at once and the
same under any spec backend. There is one window at a time and it never expires.

| Verb | What it does |
| --- | --- |
| `cq git window open --spec <release> --specs <ids>` (`git_external(verb="window_open")`) | writes the window; `files` is every compared file the members' pending commits (`cq git inventory`) change, a rename's old path included. One already open is `reason: already-open` (exit 1), a lost swap `lost`; an id the inventory does not list refuses `git-window-not-in-inventory`, the trunk flow `git-window-trunk` (exit 2) |
| `cq git window close --spec <release>` (`window_close`) | closes the window that release opened; another release's is `not-owner` (exit 1), none open is `closed: false` (exit 0) |
| `cq git window close --abandon --reason <why>` | closes any window and writes the reason under `## Execution` of the release spec, which puts it in the activity feed. With `--sha <sha>` it is the one way to close an unreadable window (below) |
| `cq git window show` (`git_read(verb="window_show")`) | the open window, the commands the target declares ([release-flow.md](../workflows/release-flow.md) §The window commands) and the globs in force (`notCompared`: `generated`, `ignore`) |
| `cq git window check --base <branch> --head <ref> [--source <branch>] [--fork]` (`git_read(verb="window_check")`) | the answer `cq git pr merge` would give, for a branch policy or a CI step: exit 0 free, exit 1 held (`release-window`) or not judgeable (`release-window-unreadable`) |

**The merge.** `cq git pr merge`, on GitHub and on Azure DevOps, asks for the window when the PR's base is the
integration branch, before it reads any check and again right before it merges, since a release may
open it during the CI wait; the second read is judged on the base, source and head of the PR as re-read. The files of the PR come from `git diff
--name-only --no-renames base...head` on the head the merge pins. One in common → `reason:
release-window` (exit 1) with the release, who opened it and since when; nothing is merged, the PR
stays open, and every caller treats it as a **wait**. A window or a diff git cannot read is
`release-window-unreadable` and never merges; so is a configuration file that exists and does not parse,
and, with an integration branch declared, a PR the provider reports with no base. No configuration
file is no window.

**What cannot be judged is held**, as `release-window-unreadable`, by `check` and `cq git pr merge`
alike, and every exit 1 of `check` carries `held: true`:

- a `shared` or `shared.git` that is not an object, an `integrationBranch` that is not a branch name
  and, with one declared, such a `releaseBranch`; `null` is undeclared;
- a `window.json` whose `spec` is not a text, or whose `members` or `files` (`dirs`) are not lists of
  texts;
- with no integration branch declared, a directory outside any git repository;
- while a window is open, a PR into a base that is neither the declared integration nor the declared
  release branch, when `origin` has no branch of the `integrationBranch` name (a branch that does not
  exist, `origin/develop`): the base may be the real integration. The remote is always asked, and one
  that does not answer holds too. A PR into the declared release branch reads nothing and is free;
- in `check` alone, a `--base` other than the integration and release branches that `origin` does not
  carry while a window is open. A tracking ref of the checkout answers without the network.

One limit is accepted. An `integrationBranch` that names another branch that does exist on `origin` is
not told from the right one: a PR into the real integration reads as another base and passes.

**An unreadable window** is one git did return and that is no window, or a tree git lists without
`window.json`. It holds every merge until somebody drops it by name, in two steps. `cq git window
close --abandon --reason <why>` deletes nothing: it refuses with `git-window-abandon-unseen` (exit 2)
and shows `found: {ref, sha, path, content}`, the document as it is, or `content: null` with why in
`unread`, and the whole command to repeat. That command adds `--sha <sha>`, and deletes only the window
at that sha; another sha is shown again. It is an act a person or the conductor of a release decides;
no flow, hook or retry runs it, and no refusal of a merge suggests it. The answer repeats what went, in
`dropped`. The reason goes to
the release spec when the document still names one; otherwise `record-failed` (exit 1, `closed: true`)
says it is recorded nowhere. `--spec` never closes such a window. A remote that does not answer, a git
that fails or is killed and a corrupt object close nothing: `git-window-git`, since the window nobody
read may be valid.

A ref that points at a blob, or whose `window.json` is a folder, is such a `git-window-git`: `cq`
does not close it.

**The unit is the file.** Two specs that change different files of one folder do not wait for each other;
measured on the first target, 50% of the spec pairs collided by directory and 4% by file. An artifact
that is a whole folder is not covered as one: two files of it collide in the promotion's cherry-pick,
not here. Neither side of the comparison counts:

- the generated files, `shared.git.generated`, which a promotion regenerates;
- the globs of `specs.release.window.ignore`: the **shared** files almost every change touches without
  touching the same artifact, such as registries, manifests and docs. Never list the artifact under
  test there: a PR that overwrites it would pass. `cq git window show` prints what is in force.

Both lists match like the promotion's (`fnmatch` on the whole path, `*` crossing `/`, and a trailing
`/**` covering the folder) and come from the configuration of the checkout that runs the verb, when it
runs. A malformed `ignore` opens no window and holds every PR that an open one judges. A window opened
before the unit changed carries `dirs` and is judged by directory, and answers `dirs`, until it closes.

**What passes.** Two branch names: the primary itself, the back-merge that ends the release, and the
work branch of a member, because the fix of a failed test goes to the member spec by PR during the
window. And a back-merge under any other name, such as the recipe's `back-merge/<date>` after a
conflict, when it is proven: the head holds the tip of the primary and, beyond the primary and the
integration branch, at most one commit, a two-parent merge that differs from git's own merge of its
parents only in the files that conflict, each keeping the type and mode one parent gives it: a
resolution that turns a file into a symlink or a submodule, or changes its executable bit against both
parents, is held, and a conflicted file may be deleted only where one side lacks it. A shallow
checkout is held. A proven pass says so, `provenBackMerge.conflicted` in the answer of `window check`
and of `pr merge`, so the reviewer reads those files. The name alone never passes it, so a `back-merge/x` with work
of its own is held, and so is work carried inside the merge commit. What git cannot answer, a git
without `merge-tree --write-tree` (2.38) included, is not proven. The resolution inside a conflicted
file is the PR review's to judge. A fork's branch never passes.

**The way out by hand.** A back-merge that cannot be proven, for instance after the primary moved past
it, goes through with `cq git window close --spec <release>`, then the merge. The refusal says so.

**Who opens and closes.** `/quenching-git release` opens it before the test and closes it after the
back-merge. No merge closes it by itself: a hotfix's back-merge in the middle of a release would end
the test. A forgotten window shows its age in `cq specs context` (`risks.window`).

**Its identity.** The window's commit is signed with the configured git identity, and the pre-push
allowlist judges it like any other commit: the exemption of the build lease
([security-pillar.md](../architecture/security-pillar.md) §The identity allowlist) does not cover this ref.

**What it does not stop by itself**: a merge the provider completes, from its own page or by
**auto-complete**, never runs `cq git pr merge`. There the branch policy of the integration branch
holds it, with a build that runs `cq git window check` and is required to pass:

- the job needs the target's `cq`, read access to `origin` and enough history for the merge base of
  `--base` and `--head`; a clone too shallow answers `release-window-unreadable`;
- `--head` is a commit or a ref of that checkout (`HEAD` in a PR build). `--source` takes the branch
  name or the full `refs/heads/…` a CI variable carries; `--base` takes those and the tracking ref
  too: `develop`, `refs/heads/develop`, `origin/develop` and `refs/remotes/origin/develop` are one branch;
- without `--source` no head is exempt, so pass it, and `--fork` when the PR comes from one;
- the build answers for the moment it ran. A held PR does not enter by itself when the window closes:
  someone runs the check again. A check that passed before the window opened does not hold either,
  unless the policy expires old results.

## Hotfix and the return to the integration branch

A hotfix leaves the primary and goes straight back to it, so it never carries what the integration
branch accumulated. It exists in every integration flow, `merge` or `selective`.

**The prefix marks it.** A branch named `hotfix/<id>-<handle>` is a hotfix; no word of the command
and no work item type is. `/quenching-git branch` cuts it from `<remote>/<releaseBranch>` and records
the primary in `branch.base`; from there the record alone carries the base through the gate, the PR,
the merge and the reconcile. Under `shared.git.branchNaming: plan` the type is not chosen by
default, and a hotfix branch is named by the human. `/quenching-specs execute` adopts a `hotfix/` branch only when it holds no commit that
only the integration branch has (`carriesIntegration` of `cq git hotfix-checks`); otherwise it
refuses and the branch is cut again from the primary.

**The close-out differs in three points**, because the base is the primary:

1. the gate runs on its **full** scope: `shared.ci.enforce` applies and an `affected` record proves
   nothing there;
2. before the PR, the conclude reads `cq git hotfix-checks` and announces each
   `shared.git.hotfix.preflight` command whose globs match the diff. The agent runs them under its own
   permissions; `cq` only lists them;
3. once merged, the spec is stamped `released` with the merge day together with `done`: for a hotfix
   the two are the same event. A date already there is kept, and the back-merge runs either way, so a
   conclude of the archived hotfix tries again one that failed.

`/quenching-git pr-create` opens a PR into the primary only when `branch.base` names it. It opens it
through `cq git pr create`: under `promotion: merge` the `guard-shell` hook and the OpenCode guard
deny a `gh pr create` or `az repos pr create` into the primary from every branch but the integration
one, a hotfix included.

**The back-merge** (`cq git back-merge`, `git_external(verb="back_merge")`) follows every merge into
the primary — a promote, a release, a hotfix — under the authorization of that merge, because it is
its consequence. It fetches, does nothing when `<remote>/<integration>` already holds
`<remote>/<releaseBranch>` (`action: none`), and otherwise opens the PR primary → integration, or
adopts the one already open in the same repository, merges it under `integrationEnforce` and proves
the ancestry after a fresh fetch (`action: merged`). On GitHub the back-merge waits for the checks
its own pull request asks for and the ones the integration branch's rules require, not for a push
run of the release branch on the same commit; a check that is already red, a push one included,
still stops it, and with no check of its own or the rules unreadable it reads every check. It never
resolves a conflict: the PR stays open
and `reason: back-merge-conflict` brings the `files` and the `recipe` — a branch cut from the
primary, the integration merged into it, a PR into the integration. Any other refusal keeps its
`reason` with the PR open, and running the verb again resumes from it. A pending back-merge is
reported and undoes nothing: the hotfix or the release stands.

**A pull request of a long branch may name a spec.** The `cq git pr` verbs take `--spec` for the
integration branch into the primary, and for the primary or `back-merge/<date>` into the integration
branch, when the range between the two ends has a commit that names the spec: its branch in a merge
subject or as a `<branch>: ` subject prefix, or its id on a line starting `Related work items:`. A
revert is no proof. It writes neither `pr` nor
`merge`, which are the spec's entry into the integration branch. A topic branch never qualifies,
whatever its commits say; nor does a fork's head. A range that cannot be read (no single remote, a
missing commit, a shallow clone) is refused, and nothing is fetched. The repair-review check still
applies, so a delivered repair spec opens that pull request without `--spec`. A composite's release
PR names the composite and is stamped on it, at create and record as at merge.

## The trigger is demand, not cadence

The release is a deliberate act of the maintainer. No merge counter and no clock opens one — the
trigger is "I decided to publish", never "time has passed" or "something merged".

A target may declare a cadence (`specs.release.cadence`) and a maximum age on the integration branch
(`specs.release.maxAgeDays`). Both only **remind**: they say a release is owed or a spec has waited
too long, and the human decides ([release-flow.md](../workflows/release-flow.md) §Age and cadence).
With neither declared — the default, and this repository's case — nothing reminds.

**The mitigation against habit.** Nothing in the flow forces several specs to be grouped into one
release: the maintainer is a single person, so the scenario where every spec becomes a release out
of habit costs one release per spec and gains nothing. So when **a single spec** was integrated since
the last tag — counted as the merges into the base, `develop` here, never as merges into `main`,
where one promote carries any number — the release command asks whether that is a release or a
habit: one question only, at the single moment where it fits.

## Where the flow is declared

| What | Where | Consumers |
| --- | --- | --- |
| The flow | `shared.git.integrationBranch`, `shared.git.releaseBranch` ([plugin-configuration.md](../workflows/plugin-configuration.md)) | `cq git base` and every caller of the chain |
| The naming convention | `shared.git.branchNaming` | `cq git conventions`, read by every git flow |
| The promotion mode | `shared.git.promotion`, `shared.git.generated`, `shared.git.regenerate` | `cq git base`, `cq git inventory`, `cq git promotion-branch`, `/quenching-git promote`, the `guard-shell` hook |
| The hotfix preflight | `shared.git.hotfix.preflight` | `cq git hotfix-checks`, read by the conclude of a hotfix |
| The commands around the window, and the files it ignores | `specs.release.window` | `cq git window show`, announced by `/quenching-git release`; `ignore` by `window open`, `window check` and `cq git pr merge` |
| The CI exigence per base | `shared.ci.enforce`, `shared.ci.integrationEnforce` | `cq git pr merge`, which reads the PR's base from the provider |
| The policy in prose | this document | `/quenching-specs execute` and `/quenching-specs conclude`, as read-if-present |
| The version bump | [versioning-release.md](../ci-cd/versioning-release.md) | the release verb |
| The `base` inference chain | [plan-git-record.md](../workflows/plan-git-record.md) | the unstamped spec |

## Publication, in two halves

- **What the release is** — patch, minor or major; whether it is worth publishing now; what changes
  for whoever installs it — is **human judgment**, conducted by a dedicated command. That judgment
  is not automatable: see [versioning-release.md](../ci-cd/versioning-release.md) on why a
  versioning policy stays out of scope.
- **How the release is executed** — the artifacts' lockstep and the tag, mechanically — is the
  `cq specs release` verb, which refuses any checkout not on the primary; in a target repository,
  `cq git release tag`, which commits only `CHANGELOG.md`. Either tag is annotated with the
  `## X.Y.Z` changelog entry, and `cq git release publish` turns the pushed tag into the provider's
  release: a GitHub Release with the entry as notes, or on Azure DevOps the tag itself
  ([versioning-release.md](../ci-cd/versioning-release.md) §The changelog entry travels with the tag).

In a target both halves are the **publish** stage of `/quenching-git release`, which conducts the whole
release; the stages, what turns each on and how a session resumes one are
[release-flow.md](../workflows/release-flow.md) §The conductor. `/quenching-git promote` is its promote
stage, run alone.

## Publication is always local

`/release` runs the promote, then the bump, the commit and the tag on `main` with no release PR,
pushes `main` and the tag, publishes the GitHub Release from the changelog entry, and back-merges
`main → develop` by PR with `cq git back-merge` — proven by
`git merge-base --is-ancestor origin/main origin/develop` — so the next promote never conflicts on
the version artifacts. Each spec's review already happened in its entry PR; the release only
chooses when the accumulation becomes a version. A target repository runs the same sequence through
`/quenching-git release`, whose stages promote, publish and return.

## The consumer names a ref

A consumer deploys from a release tag with `cq deploy`; there is no marketplace plugin
([ADR 0017](../../decisions/0017-install-only-by-deploy.md)). A source named with no ref resolves
through the host's default branch, which is `develop` and carries unpublished work under the version
label of the last release. So every install instruction names the ref: a release tag for one exact
version, or `holetz/quenching@main` in a `uvx git+…` source for what was published. A target stays on
what it deployed until it is deployed again.
