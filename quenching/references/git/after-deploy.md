# After the deploy — the steps a release and a hotfix run in production

Followed by step 5b of `/quenching-git release` and by step 8 of `/quenching-specs conclude` for a hotfix.
Every call runs in the session that follows it.

## The steps, in order

`<id>` is the conducting spec of the release, or the spec of a hotfix; a release with neither passes no
`spec=`.

```text
git_read(verb="release_steps", spec=<id>, remote="<remote>")
```
`declared: false` → nothing to do. Else `steps` holds each one in order with its `state`, `preview` and
`apply`, and `next` says where to go on: a step `done` or `skipped` never runs again.

**Work from a clean checkout that holds `commit`**, the primary's for one: every command below runs the
files of the checkout, and `checkout-behind` is the refusal of one that lacks it. Name it as `root=` on
each call and run each command there.

**a. Confirm the deploy.** The merge or the tag alone is not a deploy.
```text
git_external(verb="release_confirm", spec=<id>, remote="<remote>")
```
`cq` runs the target's `confirm`. `not-deployed` is a wait: call it again, up to 30 minutes in all, then
report the deploy as unconfirmed with the pending steps, and stop; running the release again resumes
here. `not-delivered` → go back to the stage that is open.

**With `runner: pipeline`** the target's pipeline runs the steps and this call only reads their results.
`pipeline-pending` is the same wait, except for a step `failed`, which is reported at once. Go to part d.

**b. Preview.** For each pending step, in order, announce its `preview`, run it yourself and record it:
```text
git_external(verb="release_step", spec=<id>, step="<step>", result="previewed", remote="<remote>")
```
A preview that fails is recorded `failed` with its `reason`, and the run stops there.

**c. Ask, then apply.** One decision sheet
([specs-develop/questions.md](.agents/quenching/references/specs-develop/questions.md) §1) shows every
pending step with its `apply` and what its preview printed: A apply them in this order, B stop here.
**Neither `merge` nor `autonomous` answers it**; a sub-agent returns `STATE: blocked`,
`NOTE: needs-human:` with the sheet. On the yes, one step at a time:
```text
git_external(verb="release_step", spec=<id>, step="<step>", result="applying", approved=true, remote="<remote>")
<run its `apply` yourself, exactly as returned>
git_external(verb="release_step", spec=<id>, step="<step>", result="done", remote="<remote>")   # exit 0; else result="failed", reason="<why>"
```
- **`failed`** → stop: the next steps wait. After the cause is fixed, the step starts again from its
  preview. A fix of the step itself reaches the primary by its own PR, and part a, called again, reads it.
- **A step found `applying`** → an earlier session died in it and its result is unknown. Never run it
  again on your own: ask the person what happened, and record `done` or `failed`.
- **`lost`** → another session is running the steps: read them again before anything else.
- **A command under `templates`** has a placeholder with no value here: never fill it by hand; report it.
- **`skipped`** is a person's word alone: `result="skipped"`, `approved=true` and their `reason`.

**d. Report** each step with its result, and what is pending by name. A release with a pending step is
not finished: say so, and go no further in the flow that called.
