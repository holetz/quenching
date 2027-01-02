---
type: standard
title: Spec claims contract
description: A build reserves its spec with a lease on the `origin` (`refs/quenching/claims/<id>`, compare-and-swap by push), so two machines never build the same spec — only execute acquires, it renews per task, conclude, a blocked or failed runner and the autopilot's round end release, the reconcile deletes terminal leases, an expired lease frees itself, and taking a live one is the human's call
resource: quenching/assets/bin/quenching/specs/claims.py, quenching/assets/bin/quenching/specs/commands/claim.py, quenching/assets/bin/quenching/specs/commands/reconcile.py, quenching/assets/bin/quenching/specs/commands/fields.py, quenching/skills/quenching-specs/references/execute.md, quenching/skills/quenching-specs/references/conclude.md, quenching/skills/quenching-specs/references/autopilot.md, quenching/agents/spec-runner.md, quenching/agents/spec-orchestrator.md
tags: [workflows, specs, claims, lease, autonomy]
timestamp: 2027-01-01
audience: both
authority: current
source: epic 404 (specs 405, 406, 407), reservation of specs across machines; epic 749 (spec 752), claim versus responsible person; spec 3200, the revoked approval; spec 3386, the one read of an approval
maintainer: quenching
---

# Spec claims contract

<!-- rules -->

Two machines running `/quenching-specs autopilot --until-dry` on the same repository would pick the
same spec: nothing one machine does is visible to the other until a push. A **claim** is the build's
reservation of a spec, written where every machine reads — the `origin` — and it must never hold a
spec hostage: a claim nobody releases frees itself, and nothing but a build takes one.

## The lease

The claim is the ref `refs/quenching/claims/<id>` on the `origin`: a parentless commit whose tree
holds one `lease.json` (`spec`, `holder`, `stage`, `acquired`, `renewed`, `expires`, optional
`label`). Creating, replacing and deleting it are pushes with `--force-with-lease`, so the server
compares and swaps and two writers never both win; the same ref lives locally (`git update-ref`
with the expected old value) when there is no remote. It is the same for the git, GitHub and Azure
backends, it never enters the store's history, and it never conflicts with a document write.

- **One id.** A numeric id is one lease whatever zeros pad it: `0042` is `42`. A lease an older
  `cq` wrote under a padded ref is read, renewed and released on that ref. With two refs for one
  spec, a revocation speaks first, then another machine's live lease; `release` deletes every one
  of this machine's and `take` leaves only the taken one.

- **Holder.** `<machine>:<session>`: the machine is a random id generated once into
  `git config --local quenching.machineId`, the session is `OPENCODE_SESSION_ID` or
  `CLAUDE_SESSION_ID`. Never a hostname or an email: the ref goes to the remote. A `label` is
  declared by the user, never inferred.
- **Mine.** A lease is *mine* when its machine is this one, whatever the session, so a re-spawn
  is never locked out by its own lease.
- **Validity, not vigilance.** A lease expires `shared.autonomy.claimMinutes` (45) after its last
  renewal, with a 2-minute clock tolerance; a dead holder frees the spec when it expires.
- **Terminal.** A lease of an archived spec, or one carrying an `outcome` or `merge` record, is
  ignored by every reader. A `merge` record the git contradicts
  ([plan-git-record.md](plan-git-record.md) §A `done` spec is archived after its merge, never before)
  ends nothing: the lease stays live for `acquire`, `next --front` and `status`, and
  `reconcile --write` reports it as `kept` (spec 2542), with or without a `strategy` in the record, and
  also when `promote` finds the merge unproven in the same run (spec 2543). The readers ask only the local refs, so a
  clone without the work ref, or whose base is stale, answers from what it has.

The verb is `cq specs claim acquire|renew|release|take|list <id>`: exit 0 ok, 1 held by another
machine or the compare-and-swap lost, 2 git could not answer.

## Who acquires, renews and releases

Only the **build** reserves. `create`, `develop` and `status` never do, so a spec
developed by one person and handed to another to build carries no lock.

| Moment | Who | Action |
| --- | --- | --- |
| before the worktree is cut or adopted | `/quenching-specs execute` step 2 | `acquire`; exit 1 stops with `held-by: <holder> until <expires>` |
| after every task tick | `/quenching-specs execute` 5e | `renew`; `not-holder` stops |
| at its opening | `/quenching-specs conclude` step 1 | `renew`; `not-holder` stops |
| before each wave | `spec-orchestrator` | `renew` for every live worker's spec |
| after the handoff (`done`) or the archive (`abandoned`) | `/quenching-specs conclude` step 7 | `release` |
| returning `blocked` or `failed` | `spec-runner` | `release` |
| end of a round | `/quenching-specs autopilot` step 7 | `release` of every `mine` lease on the round's specs |
| any post-merge close | `cq specs reconcile --write` | deletes the lease of every terminal spec, by compare-and-swap with the sha it read |

A git that cannot answer (exit 2) is reported and the build goes on unreserved: the claim protects,
it never blocks a build because the remote is unreachable. A `claims` check in `fail` from
`cq git preflight --probe-claims` (opt-in: the default preflight reads `skipped` and writes nothing
to the remote) means the remote refuses the refs, and the run says another machine could pick
the same spec.

The push runs the clone's `pre-push`, so a hook can refuse the reservation. The answer reaches the
calling agent's transcript, so it carries no text of the hook: only that `pre-push` refused and its
exit code, the rules of quenching's own gates its output names (from the closed set the gates
define), and the `git push --dry-run` that runs it again without publishing. `--json` and the tool
carry the same in `hook: {name, exit, codes}`. It blames the hook only when git's trace2 events of
that push record it failing; another refusal shows git's own words. A ref that moved is a lost
compare-and-swap (exit 1), whatever the hook did.

## A revocation takes the lease, and a revoked spec is not claimed

`cq specs record <id> approved --revoke "<reason>"` takes an approval back while the build has not
started ([management-model.md](management-model.md) §A revoked approval). The claim is what keeps a
build from starting meanwhile.

- **The revocation holds the same ref**, `stage: revoke`, from before it writes to after its push,
  and only when no lease is live, **this machine's included**: a live lease is a started build. It
  lasts 5 minutes, so one that died holding it frees itself.
- **A live `revoke` lease is nobody's to use.** `acquire`, `renew`, `take` and `release` answer
  `revoking` (exit 1) from every machine, its own included.
- **A revoked spec is not claimed.** `acquire`, `take` and a `renew` of a lapsed lease take the
  lease first, then fetch the spec; on `revoked` with no `approved` they give the lease back and
  answer `revoked` (exit 1). Read after the lease, no revocation lands between the check and the
  answer. A store that cannot be fetched is exit 2 and keeps no new lease: a live one that was
  replaced is put back, and kept as replaced when the remote refuses that too.
- **The `branch` stamp refuses too** (`sp-record-revoking`, `sp-record-revoked`), which covers a
  branch cut with no claim. A task tick (`check`, `descope`) and a `pr` record are refused with the
  same sentence, judged on the document already read, with no fetch of their own.
- **An `approved` stamp reads the remote once, before anything is judged** (spec 3386): the store
  branch and the leases of the spec in one fetch of at most 10 s (a lower `QUENCHING_GIT_TIMEOUT_S`
  holds). What it judges, compares with `--expect` and writes is that state with the clone's unsent
  writes over it. On Postgres the lease is read first and the document after it.
  - A revocation under way is `sp-record-revoking`, before any answer that the approval stands.
  - A lease known to be there and not read is `sp-record-lease-unread`: it never counts as none.
  - A revocation the clone's copy did not hold is `sp-record-revoked` with its reason, once; after
    that a person approves again, and nobody else does (`sp-approved-revoked`).
  - With no answer the stamp goes on from the copy and says so (a warning, and `notChecked` in the
    JSON), unless the last lease this clone saw is of a revocation that may still be landing.
  - A plain read of `record <id> approved` keeps the 30 s copy, except after such a lease. The
    question the MCP server puts to a person waits the same 10 s, and `branch` and `claim` keep the
    limit of git.
- **No remote, no revocation** (`sp-revoke-remote`). A build goes on unreserved when the remote does
  not answer; a revocation does not, since nothing would protect it.
- **Not covered:** a build whose lease lapsed and whose `branch` stamp is still unsent looks not
  started, and its later push is refused as stale. A clone on an older `cq` knows neither the
  `revoked` record nor the lease's stage.

## Choosers

`cq specs next --front` leaves out a spec with a live lease of another machine
(`claimedExcluded`, `--include-claimed` lists it); `list --lean`, `list --full` and `status --json`
carry the `claim`. The `spec-orchestrator` never schedules such a spec (`STATE: blocked`, `NOTE: held-by:`),
and the autopilot keeps it out of the round's queue. An expired, terminal or unreadable lease
(`claim: null`) never keeps a spec out.

A spec whose `branch`, `merge` or `pr` record cannot be read is never offered: `next --front` names it
in `unreadableExcluded`, with the record, and `--include-claimed` does not list it. Its lease is not
terminal: `acquire` from another machine stays `held`, and `reconcile --write` reports the claim as
`kept`. Both name the record (spec 2519).

## A claim is not who answers for the spec

A claim names the **session** building a spec — `<machine>:<session>`, alive for minutes, gone at
the build's end. Who **answers** for the spec is a person of the store's directory, recorded in
the spec itself: `owner` (one person id) and `assignees` (person ids), written by
`cq specs owner|assignees`, and filtered with `--owner`/`--assignee`
([management-model.md](management-model.md) §Areas and who answers for a spec). Neither derives
from the other: a build never writes `owner` or `assignees`, a claim never names a person, and an
assignee does not reserve the spec against another machine's build.

## Taking a live lease

`take` replaces a live lease of another machine, and it is **the human's call only**: asked on a
decision sheet in an interactive run, returned as `needs-human: held-by: <holder>` by a sub-agent,
and recorded in the spec's `## Execution` with who was taken (`discover`, a `claim:` line). The autopilot and the orchestrator
take only an expired lease, which `acquire` already does.

## Grants

The `tools:` of the `spec-orchestrator` (which calls `renew`) and of the `spec-runner` grant the
four agent verbs one by one — `Bash(cq specs claim acquire:*)`, `renew`, `release` and `list` —
never `Bash(cq specs claim:*)`, and the deploy maps them to the published tools of their class:
`mcp__quenching__specs_external` (`verb` `claim_acquire`, `claim_renew`, `claim_release`) and
`mcp__quenching__specs_read` (`claim_list`). The class tool also reaches the other verbs of
`specs_external` — `push` among them — which the grouping accepts as the price of a short
`tools/list` ([mcp-server.md](../architecture/mcp-server.md) §Closed catalog); no other agent gets
them, and the commands that call them already
hold `Bash(cq:*)`. `take` reaches no agent grant: it has no MCP tool (a declared coverage
exception), so neither a scoped grant nor a whole-server one (`Bash`, OpenCode `quenching_*`)
covers it, and an agent body that ran `cq specs claim take` in a shell would break its own rule.

<!-- rationale -->

## Why a ref and not a record

A `claim` record in the store would be local until the next sync, only the git backend has a
compare-and-swap, and the sync refuses a same-spec conflict with the whole document. An `assignee`
is a human field with no validity and no compare-and-swap on GitHub. A ref on the `origin` is the
one place every backend shares and the server compares.
