# A run with work, and the status flow — `/quenching-align`

What the conductor reads once a run has something to do, or is a `status` run. `$ARGUMENTS`, the
execution order and the applicability probes are the skill's.

## Where a front's text lives

Each front's text lives in a reference its own module installs:
`.agents/quenching/references/<front>-align/align.md` and `…/status.md` (`security` has the latter
only), with its bands and contracts beside them. The `knowledge` status is the `status` flow of
`/quenching-knowledge`, run inline; the `components` align carries the `harness-align` step (`.agents/quenching/references/components-align/harness-align.md`).

## Workflow

### Authorization

Present one short plan: front, state, work in its content stages, counts and scope, plus skipped
fronts and their reasons. State plainly:

> This authorizes up to 3 cross-front passes of every stage below; each front align inherits this
> OK and asks again only for what its reference keeps apart: taste, a rename touching product code,
> policy, most of `flows`.

List each `sk-unused` skill as the human's own decision (retire or keep), with its path and last use;
the batch OK never covers it.

Wait for one OK. A decline writes nothing. A run scoped to one front asks the same once, for that
front alone.

### The fronts, in order

**Following a front.** Read its reference whole, once, and follow it inline, with the inherited
authorization and the same stages; its `cq <front> …` verbs run as written, each cited as the
`quenching` MCP tool per
[tool-resolution.md](.agents/quenching/references/align/tool-resolution.md) §Resolving the tool.

Follow each applicable front's `align.md` with the inherited authorization:

> Running under `/quenching-align` authorization granted at run start — skip your plan-confirmation
> pause; present your plan as narration and execute; code-coupled and irreversible items still gate
> individually.

Each reference says, in "Under the conductor", what takes its own OK: the batch OK never covers it.

### Front: `knowledge`

A hard failure establishing the bundle stops the conductor: later fronts write into it.

### Front: `design`

A hard failure establishing valid DTCG stops later fronts.

### Front: `components`

Applies `migrate --write`, then `bridge --write`, from the plan already shown.

### Front: `ops`

Its inventory feeds `proof`.

### Front: `proof`

Never runs the target suite.

### Front: `toolchain`

Its runtime evidence feeds `delivery`.

### Front: `delivery`

Policy choices stay with the owner.

### Front: `opensource`

License, people, contact, citation and funding are the owner's answers.

### Front: `flows`

Ask one yes at a time.

### Re-probe and convergence

Re-run the applicability probes and cross-front edges after a pass: what one front wrote
may be another's input (standards, registries, inventories, generated listings, runtime evidence, workflow
reachability, community artifacts, `.agents/quenching.json`). A changed edge
justifies another pass under the same authorization; an unchanged one is residue. Stop at convergence, residue, or the cap of 3 cross-front passes.

### The return to quenching

Only on a `digest`: follow §The question of that reference. It publishes outside the repository: the
Authorization OK never covers it, and an unattended run sends nothing.

### Report

The report ends with the findings line, as the skill says.

Report the upgrade actions settled and pending, passes, each front's ending verifier state, validator/doctor findings, registry-vs-disk state,
cross-front edges that fired, and every deferred decision with its owning command — each
`sk-unused` skill among them, left to the human.

## Flow: status (read-only)

Writes nothing and asks nothing. For each front in scope (all of them, or the named one),
follow `.agents/quenching/references/<front>-align/status.md` and report its result in the front's
own shape; a front not installed or skipped by profile is named with its reason. A named front that
is not a front of the table is an error: list the fronts and stop.

**Upgrade actions are only listed:** `.agents/quenching/bin/cq deploy --actions` <!-- cli: no MCP tool for deploy -->
in the report, nothing run or settled.

**The security question is fixed.** Every status, scoped or not, ends with the security
audit: follow `.agents/quenching/references/security-align/status.md` (it runs
`.agents/quenching/bin/cq security audit`) and put its table last. `status security` runs only that.
