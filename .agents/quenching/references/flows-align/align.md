---
allowed-tools: Bash(cq:*), Bash(cq.cmd:*), Read, Grep, Glob, Bash(python3:*), AskUserQuestion, Write, Edit
---

# /quenching-align flows — the git, release and specs flows

**Input**: `$ARGUMENTS` (an optional target repository root; omit to use the current repository).

Compares how the target branches, checks, releases and tracks work with what quenching recommends.
It owns no tree and no `cq` route: every row of §The checks reads a verb that already answers, and
the only file it writes on its own is `.agents/quenching.json`.
It also reviews that file against how the project is used, from the `review` rows of `config check`. The common front contract is in
[front-align/mold.md](.agents/quenching/references/front-align/mold.md).

Resolve `cq` per
[tool-resolution.md](.agents/quenching/references/align/tool-resolution.md)
§Resolving the tool. Set `TARGET_ROOT` to the supplied argument, or to `.` when omitted, and pass it
to every call as `root`. Branch on JSON and exit code, never on prose.

**Applies** to a repository with a git remote. With none it is `not applicable`, and
`git-preflight-remote-unknown` says so. A declared `shared.profiles.installed` keeps this front in
when it names `flows`, `specs` or `git`: a list made before the front existed never hides it.

## Under the conductor

It runs last. The conductor runs §The probe before the plan, so the plan shows the "Run" block,
which goes ahead on the run's OK, and the "Own" block, each item asked by itself when this front's
turn comes. Re-read `.agents/quenching/bin/cq config check` then: an earlier front may have changed the file.

## The probe

Independent reads; run them together, except `release_files` and `release_proof`, which run after
`release_status` answered, so its fetch is already there. Take `.agents/quenching/bin/cq config check` from the conductor when it
already ran it: it is the conductor's first probe, because it may seed the file.

```text
git_read(verb="preflight", root="$TARGET_ROOT")
git_read(verb="release_status", root="$TARGET_ROOT")
git_read(verb="release_files", root="$TARGET_ROOT")
git_read(verb="release_proof", root="$TARGET_ROOT")
git_read(verb="conventions", root="$TARGET_ROOT")
.agents/quenching/bin/cq --root "$TARGET_ROOT" config check
specs_read(verb="doctor", root="$TARGET_ROOT")
```

and, in the target, `cq git hooks --json` <!-- cli: no MCP tool for git hooks --> without `--write`.

## The checks

"Run" is the one OK of the align. "Own" is a yes of its own, asked per item and never covered by it.

| Code | Finding when | Remedy | OK |
| --- | --- | --- | --- |
| `flow-push` | preflight `push` is `fail` | what its `reason` names: credentials or a read-only remote | own |
| `flow-store` | preflight `store` is `fail` | create or push the store branch, as the message says | own |
| `flow-host-auth` | preflight `ghAuth` is `fail` | the person signs in | own |
| `flow-ci-idle` | preflight `ci` is `unavailable` | the owner fixes the runner or the billing | own |
| `flow-checks-optional` | a branch of `ci.requiredChecks` (GitHub) is `absent`, or `ci.buildPolicy` (Azure DevOps) is neither `present` nor `unreadable` | require the check in the host's branch rules | own |
| `flow-gate-unnamed` | a check is required on the base and `AGENTS.md` names none of them | one line in `AGENTS.md` naming the PR check that runs the repository's gate, so a spec may close on it | own |
| `flow-release-config` | `release_status` has `findings`, or exits 2 over the configuration | the key the finding names | run |
| `flow-release-stuck` | `release_status` shows `unpushed`, `pending`, `undone` or `undoneDoubtful` in a `signal` | `/quenching-git release` | own |
| `flow-proof-repeated` | `release_proof` has `repeated` | §A repeated proof | own |
| `flow-changelog-shared` | `release_files` has `changelog.state` `shared`: show its count of pull requests that edited `CHANGELOG.md` | one line in `AGENTS.md`: each change writes `changelog.d/<id>.md` and no longer edits `CHANGELOG.md`; `/quenching-git release` gathers the fragments | own |
| `flow-version-behind` | a row of `versions` in `release_files` is `behind` | the person sets the file to the released version, or releases the next one above the tag | own |
| `flow-guard-off` | a `review` row of this code: `shared.git.worktreeGuard` or `shared.git.protectBranches` is off | §The review rows | own, per key |
| `flow-githooks-inactive` | `cq git hooks` would write, or refuses over a foreign path whose hooks do not call the shipped ones | `cq git hooks --write`, or the `remedy` it prints | own |
| `flow-conventions-unread` | `conventions` has `configUnknown`, `configBad` or `namingRefusedBy` | correct the key it names | run |
| `flow-key-dead` | `config check` has `unknown` or `malformed` | §A key nothing reads | own or run |
| `flow-config-redundant` | a `review` row of this code: a key equal to its default that changes nothing | `cq config unset <key> --layer project` <!-- cli: no MCP tool for config unset --> | run |
| `flow-catalog-unused` | a `review` row of this code: a catalog no recent spec uses | the person removes it from the file; `config set` writes no catalog | own |
| `flow-rights-autonomy` | a `review` row of this code: the approvals of the last 90 days, by who gave them | none: listed with its evidence | never |
| `flow-rights-people` | a `review` row of this code: declared people no recent spec names | none: listed with its evidence | never |
| the `sp-*` code itself | `doctor` has `findings` | the finding's own `remedy` | run for a configuration key; own for a spec, a type in use or a card |

**What a read could not answer is no finding and no conformance.** `unknown`, `unreadable`, `skipped`
and a failed call are **not answered**: report each with the host's reason. Never fill one in from
the workflow files or from another check.

- `git-hooks-path-foreign`: read `commit-msg`, `pre-commit` and `pre-push` in that path. Each calls
  the shipped script → conformant. `git-hooks-not-deployed` is not applicable.
- `release_proof` exit 1 is no finding by itself: only `repeated` is. `not-proved` and `unknown`
  are reported with their `reasons`.
- `release_files` counts edits of the changelog; it never shows that pull requests conflicted, so the
  report does not say they did.
- A release with `next` pending and nothing in the signals above is work in progress, not a finding.

### A key nothing reads

- `near` has the key → it is a **typo or a misplaced key**: somebody meant that setting, and today
  the default applies. Never propose removing it. Show the old name, the new name and the value, and
  what changes when it starts to apply; on its own yes, set the new key and unset the old one. The
  new name already declared → show both values and let the person choose.
- No `near` → show the value and propose
  `cq config unset <key> --layer project` <!-- cli: no MCP tool for config unset -->, under the run's OK.
- `malformed` → the person gives the right value; it takes its own yes.

### The review rows

Each row of `review` has a `part`, its `evidence` numbers and, only when the sample is large enough,
a `proposal` with the `declineAs` string. Show the numbers and the gain; a row without `proposal`
is reported and nothing is offered. A key with no row gets no advice.

- `run` → under the run's OK. `flow-config-redundant` with `more` counts rows left out: the next
  align shows them.
- `own` → asked per item. A guard is shown apart from the rest, with both its numbers, and its yes is
  `.agents/quenching/bin/cq config set --layer project <key> true`.
- `rights` → a part of its own, evidence only. **No value is proposed, this front never writes the
  key, and no OK of the run covers it.**
- `told` (no `code`) → a fact of this machine, never written.
- `notAnswered` → not answered, with that reason.

A proposal the person refuses is remembered: write `shared.align.declined` with
`.agents/quenching/bin/cq config set --layer project shared.align.declined "<JSON list>"`, the list
being the one already declared, without the entries of the same code and key, plus the row's
`declineAs` as given. Only in a run that got its OK; a run declined as a whole writes nothing.

### A repeated proof

The same workflow ended green more than once on the same content, usually on the PR and again on the
push of its merge. Show each run with its event and minutes, and the two ways out; the workflow is
the target's, and this front never edits it:

- **Drop the push trigger** of that branch. The PR is the proof; a direct push is then judged by nobody,
  so it needs the branch closed to direct pushes.
- **Keep it and skip the heavy jobs** when the PR already judged the same tree. Every push still
  leaves a run, at the price of a condition to maintain.

Say that a cache, a deploy or a publication hanging on the push run would stop with the first.

## Workflow

### 1. Probe

Run §The probe, then read `AGENTS.md`. Nothing found → report "flows
conformant, nothing to align" with every **not answered** row, and stop.

**Done when:** each row of §The checks is a finding, conformant, not applicable or not answered.

### 2. Plan and apply

List the findings in two blocks: those under the run's OK, and those that take their own, each with
its evidence and remedy. Under the conductor the first block runs on the inherited OK; run
directly, it takes one OK. Then ask the second block item by item, each as its own question.
A decline leaves the item in the report, and a declined `review` proposal is recorded
(§The review rows).

Write only `.agents/quenching.json`, the `AGENTS.md` line and this clone's `core.hooksPath`. A
branch rule, a workflow, a credential, a runner, a card and a release belong to the person or to the
command named in the row.

**Done when:** every item was applied, declined or handed over.

### 3. Verify and report

Re-run only the reads whose rows changed. Report by code: evidence, what was applied, what was
declined, what waits for the person, and what was not answered and why.

**Done when:** no row is presented as healthy without an answer behind it.

## Invariants

- A key close to a known name is renamed or left; it is never removed.
- A key of rights is never written.
- No workflow, branch rule, hook body, permission or `allowed-tools` line is edited here.
