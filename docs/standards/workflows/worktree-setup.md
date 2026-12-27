---
type: standard
title: Worktree setup contract
description: The `worktreeSetup` hook prepares a code-isolation worktree from `.agents/quenching.json`; its absence is normal, the declaration is displayed verbatim before it runs, and provider-owned specs never use this hook as persistent storage
resource: quenching/assets/bin/quenching/specs/**, quenching/skills/quenching-specs/references/execute.md, quenching/skills/quenching-git/references/branch.md, quenching/references/git/isolation.md
tags: [workflows, specs, worktree, configuration, consent]
timestamp: 2026-11-25
audience: both
authority: current
source: prefer-worktree-isolation plan (task 4.2), revised by remover-backend-local-do-plugin (task 4.6); aligned to the loader by spec 1912 (namespaced example, real specs store); consent rewritten when the worktree became the unasked default (2026-10-30); `adopt` entry point by spec 458 (2026-11-25)
maintainer: quenching
---

# Worktree setup contract

<!-- rules -->

A worktree is a fresh checkout: it carries what git tracks and nothing else — no `node_modules/`,
no `.venv/`, no `.env`, no build output. In a repository with installed dependencies that makes the
default isolation the one that breaks at the first `verify:`. This standard is the one hook
that closes that gap, and the bounds that keep a hook from becoming a configuration system.

## Where it is declared

```json
{"shared": {"worktreeSetup": "./scripts/wt-setup.sh"}}
```

In `.agents/quenching.json` at the **repo root**, the plugin's single configuration home. The file
itself — every recognised key, the defaults, the reading rules, and the findings that judge a
malformed one — is owned by [plugin-configuration.md](plugin-configuration.md). This standard owns
only what the key *means*.

`worktreeSetup` lives in the `shared` namespace and holds a shell command, run as written. A flat
root-level `worktreeSetup` is refused with `sp-config-unscoped` (exit 2) and never read.

## Absence is the normal case, and never a finding

| State | `worktreeSetup` | Is it a finding? |
| --- | --- | --- |
| nothing declared | `null` | no |
| the declared command does not resolve | `null` in effect — reported as not run | no |
| the key misspelt (`worktree_setup`) | `null` | **`sp-config-unknown-key`** (warn) |

Most repositories declare nothing, so declaring nothing must cost nothing — `cq specs config` exits
0 with `worktreeSetup: null` and no output worth reading.

**The misspelling is the failure mode the finding exists for**: the file is valid JSON, the key is
simply never read, the setup silently never runs, and the human concludes the feature is broken. It
is `warn` and never `error` — a repository with a malformed config is still a repository, and every
other command still works. Neither it nor a truncated JSON file is ever raised as a raw traceback.

## Who runs it, and where

A verb that prepares a checkout runs it, and only those — `cq git worktree acquire`, on **every**
acquire of a worktree slot, immediately after the slot is switched to the spec's branch and linked,
with **cwd inside the slot**; `cq git worktree add`, the one-off form, once after the cut; and
`cq git worktree adopt`, once per worktree the harness cut, marked in the worktree's own git dir so
a resumed session does not run it again. The `adopt-worktree` hook also records the primary
checkout's path in the worktree's git dir (`quenching-primary`), which `guard-edits` reads to deny an
Edit/Write into the primary from that session (`/docs/standards/automation/hooks.md`). The cwd is the entire point: the tree that lacks the
dependencies is the tree that must install them.

`cq specs` reads the value and never executes it. That split is not ceremony — whether the command
resolves can only be judged relative to the new worktree, whose path `cq specs` is never told. The
check belongs where the answer exists.

**A failing setup never undoes the worktree.** The worktree exists either way; whether it is usable
is a fact to report, not a reason to tear down a tree that may already hold the human's chosen
isolation. `/quenching-specs execute` reports the output and the exit code, and says plainly which of the two
happened. A command whose first token does not resolve is reported as not run, for that reason,
rather than executed and blamed on the shell.

Only a verb that prepares a checkout runs it (`acquire`, `add`, `adopt`), plus the generated
Copilot setup workflow: `.github/workflows/copilot-setup-steps.yml` runs the same command verbatim
before a cloud session starts, so the delegated build begins in the same prepared tree
([spec-delegation.md](spec-delegation.md)). No other entry point exists; a command that cuts no
tree never runs it.

## The setup must be idempotent

A slot outlives its spec: the next `acquire` switches it to another branch and runs the setup again
over a tree that already holds the `.venv`, the installed dependencies and whatever the last run
created. **A declared `worktreeSetup` must be safe to run again** — install into an existing
environment instead of creating it, skip what is already present, and never fail because a
directory or a link it makes already exists.

**A slot keeps its own caches; an adopted worktree shares the primary's.** `cq git worktree adopt`
symlinks the declared `shared.regenerablePaths` directories from the primary checkout before the
setup runs — the declaration is the consent for sharing, and a setup that writes through the link
changes the primary checkout's copy. That is the price of not rebuilding, and it is why
`shared.regenerablePaths` is only for disposable content. A path the worktree already holds is
never replaced, and `--no-setup` skips the command.

`cq specs doctor` warns `sp-config-setup-idempotence` while `worktreeSetup` is declared and the
target has not said so. The target says so once, after checking its script:

```json
{"shared": {"worktreeSlots": {"setupIdempotent": true}}}
```

The declaration silences the warning and changes nothing else: the setup runs on every acquire
either way.

**This hook prepares only the code-isolation worktree.** Specs live on the `quenching` branch so no persistent specs worktree exists and this command is
never used to host, archive, or migrate a spec document.

## A moved repository is detected, never repaired

Git keeps absolute paths on both sides of a worktree, so renaming or moving the repository folder
leaves every slot cut before it unreachable. `cq git worktree slots`, `cq git worktree acquire` and
`cq doctor` name those slots (`movedSlots`) with the `git worktree repair` command ready to run.
The human runs it: nothing is repaired or deleted by quenching, so a `__pycache__` that kept the
old path inside a slot is theirs to clear. A slot of a RENAMED repository keeps the old name and,
once repaired, stays outside the pool.

## The consent is the declaration, displayed before it runs

This hook executes **the target repository's code**, which no `/quenching-specs-*` command did before it. The
bound is not a new confirmation:

- the command is displayed **verbatim** in the block that reports the cut — the same block that
  shows the spec, the base, the branch name and the worktree path;
- running it is the default, and the declaration in the target's own tracked configuration is the
  OK for it — under `autonomous` too, where no human reads the display;
- there is no second prompt, and no remembered "this repository is authorised" state.

The human judges the command where it lives: a tracked line in the repository, reviewed in the same
diff that carries every other change, instead of a question repeated on every build. The invariant
that carries it: **the command is never run without having been displayed first.**

## Why this setting stays in the shared configuration

<!-- rationale -->

The setting belongs in `.agents/quenching.json` because it is a target-repository operation, not a
provider storage operation. The shared file already carries Azure placement, hooks, profiles, and
proposal catalogues; keeping `worktreeSetup` there gives every command one read path and one shape
checker without making the code worktree part of the provider contract.

The conclusion is deliberately narrow: one declarative command, displayed before execution, run
once when the worktree is cut. It does not select a provider, name a specs root, or
create a persistent store. Where the specs live is not a setting: they are on the `quenching`
branch.
