# /quenching-git release — step 5, publish

Runs from a clean checkout on `releaseBranch`, up to date with `<remote>` (`git_read(verb="state")`); none → stop and name it.

**A release under way comes first**, whatever `next` says; `<X.Y.Z>` is the signal's:
- `signal.unpushed` → **the person pushes** (part c) `signal.push`; `signal.blocked` → report it.
- `signal.commitsAfter` 0 with `signal.pending` or `unstamped` members → part c's `release_publish` of
  `signal.pending` (else `signal.tag`), then d.
- `signal.pending` behind newer commits → offer its `release_publish` first.

**a. Draft.**
```text
git_write(verb="release_draft", release_version="<X.Y.Z>")
```
No version in the input → propose one from `merges` and `## Unreleased`: a
breaking change to a consumer's contract → major, a new capability → minor, else patch.
`merges` empty and no `## Unreleased` body → nothing to release: report it and stop. `exists: true` →
use the written entry.

**b. One confirmation.** Show the version, the entry and the plan: "write `## X.Y.Z` into `CHANGELOG.md`", "commit it alone and create the annotated tag on
`<releaseBranch>`", "push the branch and the tag to `<remote>`", "publish the provider's release" and,
under the integration flow, "back-merge `<releaseBranch>` → `<base>` by PR". One decision sheet
([specs-develop/questions.md](.agents/quenching/references/specs-develop/questions.md) §1; A confirm,
B decline, the correction of the body free text in the reply); `autonomous` is that confirmation,
pre-given. A sub-agent without it returns `needs-human:` with the sheet.
Declined → write nothing.

**c. Write, tag, push and publish.**
```text
git_write(verb="release_draft", release_version="<X.Y.Z>", write=true)   # a corrected body: `Edit` CHANGELOG.md instead
git_write(verb="release_tag", release_version="<X.Y.Z>")
git_external(verb="release_push", release_version="<X.Y.Z>", remote="<remote>")
git_external(verb="release_publish", release_version="<X.Y.Z>", remote="<remote>")   # draft=true on request
```
**The person pushes** on `git-release-unconfirmed`: give them `remedy` as it is and wait (a sub-agent
returns `needs-human:`). Then read `release_status` again: publish only once `signal.unpushed` is gone
and `signal.tag` is `<X.Y.Z>`, both read from the remote; step 6 follows.

`release_push` refuses (exit 2) all but a clean, tagged, lockstep, fast-forward primary. `release_tag` refuses (exit 2), writing nothing; `partial: true` (a release commit left
untagged) → report it and stop, as on a refused push. `release_publish` exit 2
`git-release-no-provider` → the tag is the release. Exit 1 (`gh` refused) → the tag stands: report **provider release pending** with `gh`'s message and stop before part d, whose stamp
says it is done; a re-run is idempotent (`action: edit`).

**d. Stamp the version**, keeping the date, where `released` has a date and no version: each member,
or without a conducting spec each spec id in the draft's `merges`:
```text
specs_write(verb="record", spec=<id>, name="released", fields={"date": "<its date>", "version": "<X.Y.Z>"})
```
