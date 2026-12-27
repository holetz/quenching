---
type: standard
title: Agent ephemeral writes
description: Where an agent puts a file it creates — the three destinations, the one question that sorts them, and the session-start declaration that makes the durable-ignored path present before the first write
resource: AGENTS.md
tags: [agents, files, ephemeral, scratchpad, harness]
timestamp: 2026-12-26
audience: both
authority: current
source: spec 1058 — declare where an agent's ephemeral writes live and put the contract in session context; the plugin's fixed `.quenching/*` paths named by spec 1912; the work area (`shared.workArea`) by spec 2351; its guard exemption by spec 2538; its retention rule by spec 3142
maintainer: quenching
---

# Agent ephemeral writes

<!-- rules -->

An agent has three honest destinations for a file it creates. The destination is decided at the
moment of writing, because that is when its reproducibility and audience are known. The test is
one question: **can I make it again?**

This standard governs the choice of destination, not the target's backup or filesystem layout, nor its
retention policy outside the work area (§What can be removed, and when). A target that adopts it declares its durable-ignored path on the root harness so
the pointer is present in session context before the first write.

## The three destinations

| Condition | Destination | Why |
| --- | --- | --- |
| another person must read it from a clean clone | versioned, in the tree | it is reviewed and survives the machine that created it |
| it cannot be reproduced identically, but is too large or sensitive for git | the target's declared durable-ignored area | it is irreproducible, but is not a disposable session artifact |
| it can be remade in minutes | the session scratchpad | it may die with the session at no cost |

Ask **can I make it again?** first. A reproducible file belongs in the session scratchpad unless
someone else must read it from a clean clone; that audience makes it a versioned artifact. An
irreproducible file belongs in the durable-ignored area when the target declares one, and in the
versioned tree when it must travel with the repository or be reviewed there.

**A draft that holds a git repository** (a clone, a `git init`, a bare remote for a test) goes outside
every real repository, whichever row it falls in: a new `mktemp -d` directory, checked with
`git -C <dir> rev-parse --git-dir`, which must fail. Inside a checkout, the work area included, tools
that walk up the tree can take the enclosing repository for the draft's own. `cq` stops at the draft's
own top and refuses its store there (`sp-store-nested-repository`); other tools may not.

## Declaring the durable-ignored area

The root harness (`AGENTS.md`; `CLAUDE.md` is legacy for hosts before Claude Code 2.1.277) may carry one line:

```
Ephemeral writes: <path> — the contract is /docs/standards/agents/ephemeral-writes.md
```

`<path>` is the target's own durable-ignored area. The line carries the path and the citation; it
does not restate this standard or invent a retention policy. Only the root harness counts, because
only it is in context at session start. A target that declares no durable-ignored area writes no
line and keeps the ambient default.

The declaration names a destination; it does not create one. On its own the durable-ignored area
does not survive a worktree: the line does not declare `sharedPaths`, materialise a link, or provide
history and backup. A worktree carries only tracked files, so the ignored destination remains local
unless the target also declares it as the work area (§The work area) or another target-owned
mechanism makes it shared. The policy for the path (retention, backup, sensitivity) stays the
target's.

## The plugin's own fixed paths

The plugin writes a few fixed paths under `.quenching/` on its own account: `.quenching/documentation/` and
`.quenching/red/` (the base worktree of a regression proof). They are the plugin's, not a choice of destination by an agent and
not the durable-ignored area a target declares; the routing test above does not apply to them. A
target whose declared durable-ignored area is `.quenching/` shares the directory, never the meaning.

## The work area

A target can give the durable-ignored area a mechanism, not only a name: the key `shared.workArea`
in `.agents/quenching.json` (`".tmp"`, say). Declared, that path is the **work area**:

- **one place for every checkout.** It is resolved in the primary checkout and linked into every
  worktree: `cq git worktree link` counts it as a shared path without it being repeated in
  `shared.sharedPaths`. A file a worker writes in a slot is the file the conductor, a later session
  or the human reads.
- **organised by subject**, one folder per subject at its root:

  | Folder | What goes there |
  | --- | --- |
  | `specs/<id>/` | what one spec keeps for a while: a preview, an extraction, an input exchanged between the worker, the conductor and the verifier |
  | `handoffs/` | handoff drafts (`/quenching-specs handoff`) and the handoffs a repository without a spec store keeps locally |
  | `improve/<YYYY-MM-DD>/` | the map of `/quenching-specs improve` |
  | `etc/<YYYYMMDD_HHMMSS>_<short-description>/` | any other agent work, a spec running or not: a study, a file handed to the human, an exchange between two sessions |
  | `<subject>/` | another kebab-case subject the target names, such as its own scripts' outputs or a recurring routine |

- **resolved by one verb.** `cq git workarea <subject> [--spec <id>] [--slug <text>]` (the MCP
  `git_write(verb="workarea")`) creates the folder and prints its absolute path, linking the area
  first when the primary checkout has no link for it yet. An agent never assembles the path by hand
  from a worktree: the area belongs to the primary checkout.
- **the one folder of the primary a worktree session may write.** The primary-checkout guard
  (`guard-edits` in Claude, the OpenCode guard plugin) denies a session in a linked worktree, or one
  holding a slot, any path of the primary checkout except the work area — the declared
  `shared.workArea`, else the legacy `.quenching/`. The test is by real path: a path passes only
  when its real path lies inside the area's real path and in no checkout nested there, so the
  area's own link to the shared store passes while a `..` or a link that leaves the area is
  denied.

The root harness's `Ephemeral writes:` line names the same path (`Ephemeral writes: .tmp/ — …`), so
a session that never runs `cq` (a chat, an analysis, an agent outside any spec) knows the
destination before its first write. `cq components doctor` warns (`sk-harness-workarea-line`) when
the line is missing or names another path. The routing test does not change: a file that can be
remade still belongs in the session scratchpad, unless another agent or a later session must read
it, which makes it the work area's. What the target forbids in an ignored area (personal data, a
secret) stays forbidden there.

Undeclared, the plugin keeps its legacy destinations in the current checkout's `.quenching/`
(`.quenching/handoff/` for the handoffs), and `cq git workarea` answers with that root and
`declared: false`.

### What declaring the key does to existing files

Nothing is moved, renamed or removed. From the moment a checkout has the declaration:

- `cq git workarea <subject>` answers the new folder, and `legacy` names the folders the same subject
  left in `.quenching/`, in this checkout and in the primary. The files there stay readable, and an
  old handoff locator stays valid.
- The link is ignored in the common `info/exclude` too, so a checkout of a branch cut before the
  declaration, which has no ignore rule, stays clean.
- A running session keeps the `Ephemeral writes:` line it read at its start, until it is reopened.
- The primary's `.quenching/` is no longer the folder a worktree session may write.

These paths stay in each checkout's `.quenching/`, declared key or not, because the plugin fixes
them: `bootstrap/`, `gate/`, `hooks/`, `coverage/`, `red/`, `documentation/`, the
`git-*-cache.json` caches and the `deploy-*.json` state. `.quenching/` itself is not a value for the
key: linked into every checkout, it would hold a link to itself through `slots/`.

Reverting the declaration is the way back: `cq git workarea` answers `.quenching/` again, and the
link and its files stay where they are.

### What can be removed, and when

The rule covers the declared area only, never `.quenching/`. Nothing goes by age alone: an entry past
its window is **offered**, and a person picks it.

| Entry | Offered when |
| --- | --- |
| each child of `specs/` | its spec is archived and nothing changed in it for 7 days |
| each child of `etc/`, `handoffs/`, `improve/`, `autopilot/` and `slots/` | nothing changed in it for 30 days |
| any other subject | never: the target that named it owns it |

An entry with a process working inside it, or holding git work that would be lost, is kept whatever
its age. `cq git builds` lists the entries with their size and what keeps each one;
`/quenching-git cleanup` offers the free ones. `cq git builds --delete <path>` removes only the paths
named, prints their size first, stays in the shared store and follows no link. A file held open by a
process whose working directory is elsewhere is not seen: say so before confirming.

## Loops that outlive their command

A loop started with `&` has no owner: the command that spawned it returns, the session ends, and the
loop keeps polling, writing and holding temporary files nobody will read. A gate measured while
orphaned `until ...; sleep` loops from an earlier session were still running took 399 s for work
that finished in 227 s once they were gone, and the load outlived the session that started it.

So a command does not leave a loop behind. A wait that must repeat belongs in the foreground with a
deadline — `timeout`, a bounded retry count — and a background job is waited for before the command
returns. A loop that cannot be bounded that way is a job, and a job belongs to the scheduler that
owns its lifecycle, not to a shell that happened to start it.

## The boundary

This standard owns the routing test and the declaration's shape. It does not own:

- the mechanism that makes an ignored area shared across worktrees, beyond the work area's link;
- the path, backup, or sensitivity policy of a target's ignored area, nor its retention beyond the
  work area's rule;
- the scratchpad behaviour of the agent runtime; or
- the command that aligns a harness and preserves this line.

Those concerns may cite this standard, but none of them changes the three destinations or the one
question that sorts a write.
