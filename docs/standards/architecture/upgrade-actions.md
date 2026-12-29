---
type: standard
title: Upgrade actions — what a version asks of a deployed repository
description: "A release ships actions as JSON files; `cq deploy` asks each one's read-only checks, records the pending ids in the deploy manifest and prints what to do, and never runs an action."
resource: quenching/assets/bin/quenching/common/upgrade.py, quenching/assets/bin/quenching/deploy/upgrade.py, quenching/assets/bin/quenching/deploy/cli.py, quenching/assets/bin/quenching/specs/proven_no.py
tags: [architecture, deploy, upgrade, release]
timestamp: 2026-12-29
audience: both
authority: current
source: spec 3120; spec 3219; spec 3313; spec 3318; spec 3325; spec 3328; spec 3346
maintainer: quenching
---

# Upgrade actions — what a version asks of a deployed repository

<!-- rules -->

## The format

One file per action, `<spec>-<slug>.json`, in the payload's `upgrades` folder under `assets`; the
file name is the id. Every
field but `replaces` is required, and an unknown key is an error.

| Field | Value |
| --- | --- |
| `version` | `X.Y.Z`, or `next` until the release stamps it |
| `title` | one line |
| `runner` | `command`, `agent` or `person` |
| `applies`, `done` | a check: `{"cq": [words], "yes": 0 or 1}` |
| `run` | only with `command`: the `cq` words of the command line that is printed |
| `do` | only with `agent` or `person`: a list of short steps; may name a `/quenching-*` flow |
| `replaces` | ids of earlier actions |

A check answers about what its action changes and nothing else: an action about one configuration
key asks `config check <key>`, never the whole `config check`, whose other findings would keep it
pending. A published action file whose check or steps are wrong is corrected in place: a target that
recorded its id asks the corrected file on its next deploy.

An action has a runnable done condition; one that nothing can observe stays in the changelog. It is
safe to repeat, because an interrupted one is done again. Its `run` carries no flag that accepts a
loss or forces. A payload that breaks any of this refuses the deploy (`ct-upgrade-payload`).

## Checks

A check is a `cq` verb of class `read` in the MCP catalog, in a pillar `quenching-specs` owns, with
no flag at all. It runs with the `cq` of the running payload, `--json` appended, no shell, in the
target, for 60 seconds at most. Exit `yes` is yes and the other of 0 and 1 is no, only when stdout
is a JSON object. Anything else is **unknown**: the action stays pending, and its steps and command
line are withheld. `done` is asked before `applies`. One deploy runs the same words once, for both checks
of an action and for two actions alike, and reads each `yes` from that exit; nothing is kept for the next
deploy.

The entry of an unknown action has the `exit`, the `code` of the refusal when it is shaped like one, and
in `check` the line that runs that check by hand in the target, with `--json`, which prints the whole
refusal. The line names the `cq` that ran the check while nothing is written into the target, since the
installed one may lack the verb, and the installed one after `--write`. **The report repeats no advice of a refusal**: the verb knows the state it met, and a copy has
to be right in every state.

## The proofs of a no

`tracker-store`, `card-choice`, `findings-log` and `findings-backlog` first refuse a configuration file
that is there and gives no document: one that does not parse, a folder, a dangling link
(`sp-config-unparseable`, exit 2). Neither a yes nor a proof is looked for.

A no takes the action off the list of every clone, so a check that reads the store, a tracker or a
remote gives one only through `prove_no` (`quenching/assets/bin/quenching/specs/proven_no.py`), on one
of these proofs. A yes needs none. The question is about the repository of the target: the deploy runs
the checks without the variables that point git elsewhere (`GIT_LOCATION_ENV`: `GIT_DIR`,
`GIT_WORK_TREE`, `GIT_CONFIG` and the like), and no proof holds while one of them is set.

1. **File**: the tracked configuration file declares the answer: `"backend": "git"` for the move of the
   specs, `specs.card.provider` for the cards. Tracked is what git lists as an ordinary file, with no
   `skip-worktree` or `assume-unchanged`; an edit not yet committed counts, and goes in the same commit
   as the manifest.
2. **Store**: `origin` is the one remote and has one address, its store branch was fetched for this
   question, the clone holds no write that it did not send, and the store owes nothing. One address is
   one `url`, no `pushurl`, and the same SSH or HTTP address from git to fetch and to push, after
   `insteadOf` and `pushInsteadOf`; two addresses count as one only where both hosts are a forge by its
   own name and host and path name one repository (GitHub's `ssh.` and `www.` hosts are `github.com`). One remote means that nothing names another: not
   `remote.pushDefault`, the `remote` or `pushRemote` of a branch, a remote group, a file of
   `.git/remotes` or `.git/branches`, nor a `remote.*` setting that comes from the environment.
3. **Empty host**: the same, with no store branch after the fetch, and either the tracked file says
   `"backend": "git"`, or the host is by its own name GitHub (its tracker asked, and empty), Azure DevOps
   (no placement declared, or its tracker empty), `gitlab.com` or `bitbucket.org`. What the file
   declares counts when it is tracked, or when there is none and git would not ignore one.
4. **Alone**: git read the repository, and nothing in it names a remote, in the sense of proof 2.

The other variables stay as they are. `GIT_CONFIG_COUNT` and `GIT_CONFIG_PARAMETERS` carry settings the
fetch needs, so only a `remote.*` among them stops a proof; `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM` and
`GIT_CONFIG_NOSYSTEM` choose the person's own settings, and git is asked for the addresses with them in
force; `GIT_CEILING_DIRECTORIES` can hide a repository and never shows another.

**Everything else is exit 2, `sp-clone-unsure`, and the action stays pending.** The list is closed: to
answer no in one more case, add a proof that holds for every clone, never a reason to doubt to code
that says no by default. The refusal states these proofs in one text for every check and promises no
result: it never says what this clone lacks. A repository on a self-hosted forge declares the key of
proof 1 or 3, once.

A no is also final: old lines of a spec being built are owed when the build ends, so
`findings-backlog` with nothing else left is exit 2 (`sp-import-deferred`). Its counts go with the
refusal, and the import flow ends on `remaining`, not on the exit code.

## Selection and replacement

A deploy asks about the actions above the installed version up to the new one, those at `next`, and
the ids already pending. A fresh install is asked nothing. An installed version that is not `X.Y.Z`
asks every action, and so does a manifest with no list; one newer than the source adds nothing. An
action hides what it replaces, through
the whole chain, while it is done, applicable or unknown; one that does not apply replaces nothing.
The order is version, `next` last, then spec number, then id. There is no dependency field.

## The pending list

**The checks decide, a record never does.** An action leaves the list only when its own checks say
done or not applicable, on a proof that holds for every clone. No answer is stored apart from the list, so a
stale id costs one more check and never a lost action.

The ids are in the deploy manifest, under `upgradePending`, `[]` when nothing is pending. That
file is tracked, so a deploy made in a worktree brings its list to every clone with the merge, in the
same write as the version. The key is no drift. Pending actions change no exit code of `cq deploy`
or `cq doctor`, `--check` runs no check and names the recorded ids, and the source repository
records nothing.

A manifest without the key was written by a `cq` that does not know the list, 14.1.0 or earlier, and
nobody can say what was pending. `--write` asks every shipped action again; `--actions` asks those up
to the installed version, because a later one names verbs that target does not have yet. A fresh
install writes `[]`, except over a manifest that cannot be read or beside an old list.

`.agents/.quenching-upgrade.json`, where an earlier version kept the list, is still read; the next
`--write` moves its ids to the manifest and deletes it, and one that cannot be read stops that write
(`ct-upgrade-state`). While it is there and ignored, it holds the slot: never declare it regenerable.

`cq deploy --actions` asks the recorded ids again and writes nothing (exit 0 none, 1 pending, 2
refusal, a manifest that cannot be read included). `--settle-actions` drops what is done or no
longer applies:

- in a linked worktree, or without git, those ids leave the manifest: the edit belongs to the branch
  and travels with its merge;
- in the main checkout nothing is written (`written: false`) and the next `--write` drops them. Git
  carries an uncommitted edit from one branch to the next, where the action may still apply. A
  `--write` there that takes a recorded id off the list has one warning, in the text and in the JSON,
  that names it and asks for the manifest, and the configuration file when it has changes, to be
  committed on this branch before a switch.

`cq doctor` runs no check, so it names a recorded id until one of those writes takes it out.

## Trust

Instructions and command lines come from the payload of the running `cq` alone. The target's file
holds ids: one the payload does not ship is reported and kept, with nothing to follow; a value not
shaped like an id is counted and never repeated.

**The deploy runs checks only.** A `command` action's line is printed, and the agent or the person
runs it under that command's own grant. A verb that executed an action would let a grant that covers
`cq deploy` reach any command an action names.

## Release

`cq specs release` stamps the released version into the actions at `next`
([versioning-release.md](../ci-cd/versioning-release.md)). When the verb an action needs is removed,
the same change ships an action that replaces it.
