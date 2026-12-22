---
allowed-tools: Bash(cq:*), Bash(cq.cmd:*), Bash(git fetch:*), Bash(git log:*), Bash(git push:*), Bash(git merge-base:*), Bash(git rev-parse:*), Read, AskUserQuestion, Skill
---

# /quenching-git release — the changelog entry, the annotated tag and the provider's release

**Input**: `$ARGUMENTS` — optionally the exact `X.Y.Z` (omitted → proposed from what accumulated),
`remote:<name>` (default `origin`) and `draft` (a GitHub Release created as a draft). The word
`autonomous` is the human's pre-answer to step 3's confirmation.

Publishes what the primary branch (`releaseBranch`) accumulated since the previous tag as one
release: the `## X.Y.Z` entry of `CHANGELOG.md`, drafted from `## Unreleased` and the merged PRs; the
annotated tag whose message is that entry; and, after the push, the provider's own release — a
GitHub Release with the entry as its notes, or on Azure DevOps, whose repositories have no release
object, the annotated tag and its link. The target's own version artifacts (a `package.json`, a
`pyproject.toml`) move by its standards, before this flow; this flow versions the changelog and the
tag only.

## Workflow

### 1. Resolve the branches and the primary's checkout
```text
git_read(verb="base")   # `base`, `releaseBranch`, `flow`
git_read(verb="state")
```
The release runs from a checkout standing on `releaseBranch`, clean. Under `flow: integration` with
the integration branch ahead of the primary, run `/quenching-git promote` first: the release tags
the primary only. Under `promotion: selective` the integration branch is always ahead — it keeps
the specs not chosen — so no promote is required before the release: it tags what the primary
already carries. Exit 2 (`git-flow-collision`, `git-flow-branch-missing`,
`git-promotion-needs-integration`) stops with its `remedy`.
**Done when:** the checkout is on the primary, clean and up to date with `<remote>/<releaseBranch>`,
or the run stopped naming which.

### 2. Draft the entry
```text
git_write(verb="release_draft", release_version="<X.Y.Z>")
```
Without a version in the input, propose one from the payload's `merges` and `## Unreleased` body: a
breaking change to a consumer's contract → major, a new capability → minor, a fix or prose → patch.
`merges` empty and no `## Unreleased` body → nothing to release: report it and stop. `exists: true` →
the entry is already written and is used as it stands.
**Done when:** a version is proposed and its entry's `body` is in hand.

### 3. One plan, one confirmation
Show the version, the entry's body as it will be written, and the plan: "write `## X.Y.Z` into
`CHANGELOG.md`", "commit it alone and create the annotated tag on `<releaseBranch>`", "push the
branch and the tag to `<remote>`", "publish the provider's release" and, under the integration
flow, "back-merge `<releaseBranch>` → `<base>` by PR". One decision sheet
([specs-develop/questions.md](.agents/quenching/references/specs-develop/questions.md) §1; A confirm,
B decline, the correction of the body free text in the reply). A sub-agent returns
`STATE: blocked`, `NOTE: needs-human:` carrying the sheet.
**Done when:** the human confirmed one exact version and body, or declined — nothing written.

### 4. Write, tag, push and publish
```text
git_write(verb="release_draft", release_version="<X.Y.Z>", write=true)   # a corrected body: edit CHANGELOG.md instead
git_write(verb="release_tag", release_version="<X.Y.Z>")
```
```bash
QUENCHING_RELEASE=1 git push <remote> <releaseBranch> <X.Y.Z>
```
```text
git_external(verb="release_publish", release_version="<X.Y.Z>", remote="<remote>")   # draft=true on request
```
`release_tag` refuses (exit 2) a checkout off the primary, a tree dirty beyond `CHANGELOG.md`, an
absent entry or an existing tag, and writes nothing; its `partial: true` names a release commit left
untagged — report it and stop. A refused push stops before the publish. `release_publish` exit 2
`git-release-no-provider` → the tag is the release; say so. Exit 1 (`gh` refused) → the tag stands on
the remote: report **provider release pending** with `gh`'s message; a re-run of `release_publish`
is idempotent (`action: edit`).
Then stamp `released.version` on each spec id the draft's `merges` named whose `released` record
has a date and no version, keeping its date:
```text
specs_write(verb="record", spec=<id>, name="released", fields={"date": "<its date>", "version": "<X.Y.Z>"})
```
**Done when:** the tag is on the remote and the publish answered, or the run stopped at the step
that refused.

### 5. Back-merge and report
Under the integration flow the release commit lives only on the primary: bring it back, under step 3's
confirmation.
```text
git_external(verb="back_merge", remote="<remote>", wait=<seconds>)
```
Exit 1 is reported as **back-merge pending** with the PR's `url`, the `reason` and, on
`back-merge-conflict`, the `files` and the `recipe`; the release stands. Report the version, the tag, the release's `kind` (`release` or `tag`) and `url`, the
specs stamped, and the back-merge's PR.
**Done when:** every fact steps 2–4 produced is named.

## Invariants

- Never tag before the confirmation, and never publish before the tag is on the remote.
- The changelog entry is the one source of the notes: the tag message and the provider release read
  it, never a generated summary.
- Never rewrite a published tag or a release another run created: a correction is a new version.
