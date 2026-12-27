---
type: standard
title: Upgrade actions — what a version asks of a deployed repository
description: "A release ships actions as JSON files; `cq deploy` asks each one's read-only checks, records the pending ids in the target and prints what to do, and never runs an action."
resource: quenching/assets/bin/quenching/common/upgrade.py, quenching/assets/bin/quenching/deploy/upgrade.py, quenching/assets/bin/quenching/deploy/cli.py
tags: [architecture, deploy, upgrade, release]
timestamp: 2026-12-27
audience: both
authority: current
source: spec 3120; spec 3219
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
is a JSON object. Anything else is **unknown**: the action stays pending, the check and its exit are
reported, and its steps and command line are withheld. `done` is asked before `applies`.

## Selection and replacement

A deploy asks about the actions above the installed version up to the new one, those at `next`, and
the ids already pending. A fresh install is asked nothing. An installed version that is not `X.Y.Z`
asks every action; one newer than the source adds nothing. An action hides what it replaces, through
the whole chain, while it is done, applicable or unknown; one that does not apply replaces nothing.
The order is version, `next` last, then spec number, then id. There is no dependency field.

## The pending list

`.agents/.quenching-upgrade.json` holds `{"schemaVersion": 1, "pending": [ids]}` and no done record:
the checks are the truth. A write puts it down before the manifest and deletes it when empty. A
file that cannot be read stops a `--write` (`ct-upgrade-state`). `--check` runs no check and names
the recorded ids. Pending actions change no exit code of `cq deploy` or `cq doctor`. The source
repository records nothing.

`cq deploy --actions` asks the recorded ids again and writes nothing (exit 0 none, 1 pending, 2
refusal); `--settle-actions` drops what is done or no longer applies.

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
