# Changelog

Release history for the quenching plugin. The installation and upgrade contract remains in the plugin
README; this file keeps the versioned record that `cq specs release` checks before publishing.

Since 7.0.0 quenching reaches a repository only through `cq deploy`: the target carries its own
copy of the tool at `.agents/quenching/bin/cq` and upgrades by deploying again from a newer release
tag. Since 9.0.0 no accessory plugin ships: the HUD, the vitrines, the cache and the quota left
with the desktop app, and the portal served by `cq` is the one interface.

What a bump moves, when it moves, and why each half of the lockstep matters is one rule with one
owner: [`ci-cd/versioning-release.md`](docs/standards/ci-cd/versioning-release.md). The
short version for a consumer: the version is published once, deliberately, as a release — never at a
spec's own conclude — and `cq --version` is what answers which one you are running.

## 14.4.0

Minor release about what happens after a deploy, and about answers that leave nothing out. A release or a hotfix can now run the
target's own steps once the deploy is confirmed; the portal and the `cq specs` and `cq git` verbs say what they hid, dropped or got wrong.

**Before you upgrade.** Nothing to do beyond `cq deploy`: no upgrade action, and the new key `specs.release.afterDeploy` is optional.

### Added

- A release and a hotfix can run commands of the target once their deploy is confirmed. New key `specs.release.afterDeploy`: `confirm` says the deploy is there, `steps` run at the end of every release and hotfix (announcing it, for one), and `specSteps` is the file where a spec declares its own. Each step has a preview and an apply, a person says yes before the apply, a failed step holds the next ones, and a resume never repeats what is done. `cq git release status` names the pending steps, and the new verbs are `cq git release steps`, `confirm` and `step`. No evidence recommends the key: only the target knows what it runs after a deploy. A target that declares nothing sees no change (spec 3306).

Targets: deploy

### Fixed

- The portal says what it left out: the Gantt draws an open spec whose epic is concluded and counts the concluded lines a team or "Fora de épico" hides; a human step naming a removed project says so on the Gantt and the spec page; the page of a repair names the findings no task covers; a damaged file of the findings log no longer turns the open counts into floors; a resent milestone form names a milestone; and the Portfólio shows every column beside the detail panel. No upgrade action (spec 3340).
- `cq specs`: `status --fields steps` answers, `record humanTime --set outside=` takes what `effort --outside` takes, `link move --session` lets a session move its own claimed specs, a spec document that is not UTF-8 and an unreadable finding are refused by name, one unreadable member costs only its own epic the card update, the scope of a milestone or project passes abandoned epics, and a project cannot be removed while a step is being linked to it. No upgrade action (spec 3341).
- The undeclared-path warning of `cq git commit --task` names in a merge only what differs from every parent, comes with the answer when a hook rewrites the subject, survives a path the locale cannot encode, and leaves out what a deploy in a subfolder generates (spec 3342).
- Taking a free worktree slot moves its work-area files to the primary checkout instead of letting the new branch overwrite them, and `cq git worktree release` onto a checkout it cannot write refuses (`git-worktree-release-move-failed`) instead of ending in a traceback (spec 3342).
- The knowledge check reads a wrapped plain `description` whole; half 3 of the citation check accepts the standards the design brand pack installs; `proof` keeps its floor note for a coverage artifact `ratchet` cannot read, and `proof status` prints the conditional notes in Python projects too. No upgrade action (spec 3345).
- An `origin` in the form `ssh://git@ssh.github.com:443/owner/repo` now names its repository, as the other GitHub forms do; an address with a bracket or a second `@` names none. No upgrade action (spec 3358).
- `cq specs next --milestone` no longer offers a story whose abandoned epic still waits for another spec, by `dependsOn` or `after:` (spec 3360).
- `cq git worktree acquire` names the folder it cannot write when a free slot's files cannot be moved (`git-worktree-slot-move-failed`), instead of saying every slot is held (spec 3360).

Targets: deploy

### Pull requests

- fix(specs): A milestone run waits for what an abandoned epic waits for, and acquire names the folder it cannot write (#1801, spec 3360)
- feat(release): A release runs the post-deploy steps its specs declare (#1799, spec 3306)
- fix(portal): The portal hides no row, reason or column in silence (#1796, spec 3340)
- fix(git): cq git names what a task commit left undeclared and a worktree slot loses no file (#1793, spec 3342)
- fix(checks): The checks raise no false warning and drop no note, and two gaps of the tests close (#1794, spec 3345)
- fix(specs): The cq specs verbs answer right for members, sessions, races and damaged files (#1795, spec 3341)
- fix(remote): cq reads the repository of an ssh address on port 443 (#1792, spec 3358)
- Back-merge main → develop (2026-12-29) (#1798)

## 14.3.0

Minor release about the per-user setup and what `cq` prints. The setup that a deploy generated as a script is now a verb,
`cq bootstrap`, which a pull keeps current; a lost configuration file no longer turns controls off in silence, and the output of a
failure or a leak carries no secret.

**Before you upgrade.**

- **A setup script that calls `.quenching/bootstrap/bootstrap.py`** keeps working in this version. Change it to
  `.agents/quenching/bin/cq bootstrap`: the next major version removes the old files.
- **If you pasted the VS Code block of `cq doctor --access`**, paste it again to be asked before `cq bootstrap --write`.

### Added

- The per-user setup is a verb: `cq bootstrap` reports (`--check`, the default) and `cq bootstrap --write` applies. It runs from the deployed runtime, so a pull updates it and a fresh clone has it. With no `cq` on the `PATH` yet, call `.agents/quenching/bin/cq bootstrap --write` (`.agents\quenching\bin\cq.cmd` on Windows). The items and the options are the same (spec 3350).
- `.quenching/bootstrap/bootstrap.py`, `.sh` and `.cmd` keep working and only forward to `cq bootstrap`; they need Python 3.11, as `cq` does, and exit 3 on a malformed command line. The next major version removes them: change a setup script that calls them to `cq bootstrap` (spec 3350).
- The backups of `cq bootstrap --write` go to `~/.local/share/quenching/backups/` (`$XDG_DATA_HOME` when set). The ones already in `.quenching/bootstrap/backups/` stay, and releasing a worktree slot no longer discards them (spec 3350).
- Claude Code and OpenCode ask you before an agent runs `cq bootstrap --write`, or the old files with `--write`; VS Code does once you paste the block of `cq doctor --access` again. Any command with `bootstrap` before a `--write` asks too. It is a safeguard, not a barrier: a flag or a verb split by quotes, a variable, a glob or a script that holds the command passes it (spec 3350).

Targets: deploy

### Fixed

- A `quenching.json` lost from the working tree and still tracked by `HEAD` no longer turns off the identity allowlist or a `leakCheck: block`: both go on judging by the committed version and name the command that restores it, which now works in a sparse checkout; a configuration below the git top is found too, and `cq doctor` says the controls are unknown when an unreadable legacy file sits beside a valid one (spec 3337).
- The leak check shows the path of a file with a finding in its content masked, so a secret in a file or folder name is no longer printed there, and `cq toolchain outdated` answers a failed uv call with a fixed sentence instead of uv's own text, which can repeat the credential sent to the index (spec 3338).
- Under `shared.git.promotion: selective`, an id mentioned in the prose of a `Related work items:` line no longer takes a merge from its spec: only the list right after the colon counts. The `released` stamp now asks the remote the promotion used (`--remote` in `cq specs record`, `remote` in `specs_record`, default `origin`). No upgrade action (spec 3339).
- The "Responsável" filter of the Board, the Portfólio and the Gantt is always in the bar, with "Todos"; when no person is declared and no spec has an owner, its list says "nenhum responsável declarado" instead of the filter leaving in silence (spec 3347).
- `cq git worktree acquire --spec` over a slot that already holds the branch stamps the missing `branch` record and reports it in `branchRecord`, as it does when it switches a slot (spec 3348).
- `cq git audit` follows a rename of the audited branch, so in a reused worktree the branch switches of earlier specs are no longer listed as rewrites of this one (spec 3349).
- A configuration file whose two values are separated only by a comment (`1/* x */2`) is refused as invalid JSON instead of being read as one value (spec 3350).
- Portal: the Início screen no longer shows "Faltam números de: Portfólio" while the provider has not answered about pull requests: it says how many are being asked and reads again when the answers arrive; a query that failed is still said as not read. A closed pull request is now remembered between runs of the portal and is asked again (spec 3352).
- Refusals of `cq` name the call that works where it was read: the commit refusals say `paths` to a tool call; `finding-add`, `finding-list`, `archive`, `workarea`, `search` and `config get` suggest the right verb; `specs show --section` names `specs section`; the push confirmation names `git_external(verb="push")`; and a stale MCP server says `serverStale` once instead of in every answer. Nothing a guard allows or refuses changes (spec 3353).
- The `Related work items:` list reads `AB#<id>` and ids separated by `;` or `and` again, as 14.2.0 did; it still ends at any other word, so an id in prose names nobody. No upgrade action (spec 3356).
- Deleting on purpose a `quenching.json` whose committed `allowedEmails` list is malformed can be committed again once the deletion is staged; a file only missing from the working tree is still judged by `HEAD`. No upgrade action (spec 3356).

Targets: deploy

### Pull requests

- feat(bootstrap): The per-user setup runs as cq bootstrap, with no generated script in the repository (#1782, spec 3350)
- fix(git): The work-items list keeps its written forms, and a malformed configuration can be deleted (#1791, spec 3356)
- fix(leak): What cq prints about a failure or a leak carries no secret (#1790, spec 3338)
- fix(git): Read only the listed work item ids and ask the remote the promotion used (#1784, spec 3339)
- A lost configuration file no longer turns off the identity and leak controls in silence (#1787, spec 3337)
- fix(portal): Home does not report pull requests still being checked as missing numbers (#1788, spec 3352)
- fix(cq): A refusal of cq names the call that works, in the surface that was called (#1786, spec 3353)
- fix(git): The audit of a reused slot reads the branch switches of earlier specs as rewrites of this one (#1785, spec 3349)
- fix(git): worktree acquire over a slot that already holds the branch leaves the spec without its branch record (#1783, spec 3348)
- feat(portal): The owner filter stays with Todos and says when nobody is declared (#1781, spec 3347)

## 14.2.0

Minor release about the portal's filters and the upgrade actions of a deploy. The Board, the Portfólio and the Gantt share one
filter bar whose choice lives in the address, `/quenching-specs execute` shows a recap before it builds a spec nobody approved,
and a pending upgrade action leaves the list only on proof that it is done or does not apply.

**Before you upgrade.**

- **Expect old upgrade actions to be asked once more.** The first `cq deploy --write` over a manifest of an earlier version
  asks every action again; those already done leave the list by their own checks.
- **A repository on a self-hosted forge** may see an action stay pending with `sp-clone-unsure`; its message states the proofs
  that settle it.

### Fixed

- The `repair_set` MCP tool accepts `open=[]`, which writes the list of a repair again as `cq specs repair-set <id> --open` does; it refused it as `mcp-bad-arguments`. A call with no `open` answers as before (spec 3307).

Targets: deploy
- Fixes from the review of spec 3289: `doctor`, `promote` and `findings-log` name an unreadable finding of the log; the findings screen's "Com spec" number counts what open specs hold (`cq specs findings --held`); the findings standard no longer says `finding-return` names a finding a spec took.
Targets: deploy
### Changed

- `/quenching-specs execute` on a `ready` spec nobody approved shows a recap before it asks: the problem and the result, each decision with its reason and who took it, the assumptions, the open decisions, the risks, and what changed in the repository since the spec was captured. The person approves, refines decisions and sees the recap again, or stops, all before the build is reserved or a worktree is cut. A spec another machine holds, or one that waits for a human step, stops before the recap. An `autonomous` run is unchanged. No upgrade action (spec 3311).

Targets: deploy
- The pending upgrade actions of a deploy are recorded in the deploy manifest (`upgradePending`), no longer in `.agents/.quenching-upgrade.json`. In a repository that ignores dotfiles, a deploy made in a worktree slot now brings its list to the primary checkout with the merge, and leaves no ignored file that holds the slot. `cq deploy --settle-actions` in the main checkout leaves the tree clean; in a linked worktree it edits the manifest of that branch (spec 3313).

  A list an earlier version wrote is still read. If one holds a slot, run `cq deploy --write` there: it moves the ids to the manifest and deletes the file. No upgrade action.

Targets: deploy
### Fixed

- `cq config set shared.mcp` and the Configuração screen refuse a `mount` that names a pillar nobody has, instead of leaving it to the next deploy or session (spec 3314).
- A pushed promotion branch with copies of only part of a release's members, as when one was wholly discarded, is now named by `cq git release status` under `git-release-branch-partial`, and the promote step opens no PR over it (spec 3314).
- The PO flow's write list in the management standard includes `effort`, and a test of the gate's slots no longer fails on a slow machine (spec 3314).

Targets: deploy
### Fixed

- Portal: the bulk project picker of the Portfólio no longer offers a project every selected spec already inherits; an e-mail refused in a project's name or goal names the field; focus stays on the project card after Pausar, Concluir or Reativar; the Gantt wraps the load subtitle, keeps the label of today in sight and off the first load row; "Agrupar" no longer breaks inside the word, and a count of one is written in the singular (spec 3315).

Targets: deploy
### Fixed

- `cq git commit --task` now names in `warnings`, in the payload and the text output, each committed path the task does not declare in its `files:`, the deploy's mirrors aside. It only warns (spec 3317).

Targets: deploy
- A pending upgrade action leaves the list only when its own checks say it is done or does not apply. An action settled on a branch that never merges is asked again on the others, and a deploy by 14.1.0 or earlier no longer erases the list: the manifest always carries `upgradePending`, empty when nothing is pending, and one without it has the shipped actions asked again. `cq deploy --settle-actions` in the main checkout names what is done, and the next `cq deploy --write` drops it. `cq doctor` calls the ids recorded, because it runs no check (spec 3318).

  The first `cq deploy --write` over a manifest of an earlier version asks every action once. No upgrade action.

Targets: deploy
### Fixed

- The MCP `specs_write(verb="repair_set")` keeps every id of `open`, so findings are no longer dropped with an `ok` answer and two reviews are refused as `sp-repair-mixed`. `cq git release status` looks for a promotion branch only under `promotion: selective`, so under `merge` `signal.branch`, `missing` and `partial` are empty and a leftover branch neither is named as the release's nor stops it (spec 3319).

Targets: deploy
### Fixed

- A person asked to approve a spec again sees first that its approval was revoked, with the date, who and the reason: in the recap of `/quenching-specs execute`, in the question asked after the runner comes back blocked, and at the close of `develop`. While a revocation is under way `cq` refuses the approval with `sp-record-revoking`; before, a repeated approval answered that it already stood. No upgrade action (spec 3322).

Targets: deploy
### Fixed

- The undeclared-path warning of `cq git commit --task` leaves out the files a deploy generates in any repository or subfolder, reads globs and folders in `files:` by one rule, names at most five paths in `message` (all in `paths`), and its remedy names `--reason` and lists in `refused` the paths `task add-files` would not take (spec 3323).

Targets: deploy
- An upgrade action is no longer dropped for everyone by a clone that cannot know. The checks of 3119, 3127, 3131 and 3289 answer no only on a proof that holds for every clone: the tracked configuration file declares it; `origin` is the one remote, with one address to fetch and to push, and its store, just fetched and with nothing unsent, owes nothing; that `origin` has no store, and either the tracked file says `"backend": "git"` or the host is GitHub, Azure DevOps, `gitlab.com` or `bitbucket.org` with no spec in its tracker; or the repository names no remote. Everything else is exit 2 (`sp-clone-unsure`) and the action stays pending. The deploy asks about its target even where `GIT_DIR` or a similar variable points git to another repository. This changes `cq specs tracker-store`, `card-choice`, `findings-log` and `findings-backlog` for a person too. A repository on a self-hosted forge declares the key the refusal names, once, in `.agents/quenching.json`. `findings-backlog` is also exit 2, with its counts, while the only old lines left are of specs being built, and `/quenching-specs findings import` ends on `remaining`. `cq deploy --write` in the main checkout names the recorded actions it took off the list and asks for the manifest, and a configuration file with changes, to be committed on that branch before a switch, and `/quenching-align` says when settled ids leave the manifest. No upgrade action (spec 3325).

Targets: deploy
- The Board, the Portfólio and the Gantt of the project portal share one filter bar: text, project, team, owner, type, epic, milestone, tag, health and "Mostrar concluídas", each screen drawing the ones it has something to choose in. The choice is in the address, so a link, a reload and Back keep it, and it stays while an item opens, changes and closes beside the screen. "Ver no Gantt" and "Ver no Portfólio" carry it whole. A filter the other screen does not apply, or a value nobody has any more, filters nothing, and the bar names it with the way to take it out. On the Gantt a filter picks the group or its lines, and the bar, the counts and the date of a group stay those of the whole. On a narrow screen the bar folds and the filters that are on stay in sight. "Ocultar concluídos" of the Portfólio is now "Mostrar concluídas", off as before (spec 3326).

Targets: deploy
- `cq deploy`, `--actions` and `--settle-actions` now show why an upgrade check is unknown: the entry has the `code` of the refusal, and its `check` is the line to run in the target, which prints the whole reason. One deploy runs a check once where `done` and `applies`, or two actions, ask the same words, so an origin that is not a known forge is contacted half as often. `cq specs tracker-store`, `card-choice`, `findings-log` and `findings-backlog` refuse first a configuration file that is there and cannot be read (`sp-config-unparseable`), and `sp-clone-unsure` states the proofs that exist instead of naming a key to declare. No upgrade action (spec 3328).

Targets: deploy
### Fixed

- Under `shared.git.promotion: selective`, a spec listed second in the `Related work items:` line of an Azure DevOps merge, or listed there while the branch names another spec, is no longer stamped `released` while the primary lacks what that merge brought. The refusal names the spec to promote. `cq git inventory` lists the same specs as before and adds `alsoNames` to a row whose merges name other ids; `cq git promotion-branch`, `cq git window open` and `cq git release status` say so (`joint`) when only one side is chosen. A spec stamped before this version keeps its date: `alsoNames` shows whether a part of it still waits. No upgrade action (spec 3330).

Targets: deploy
- A deploy preview, `--actions` and `--settle-actions` print, for an unknown upgrade check, a line that names the `cq` that ran the check: the one installed in the target may be older and lack the verb. After `--write` it names the installed one, as before. No upgrade action (spec 3333).

Targets: deploy
- The filter bar of the project portal (3334): in Times, and in Carga for a team the directory does not declare, a line stays only for one spec that passes every filter, so a feature no longer shows for a story of another team. The lists hold the values of every row on the screen, concluded ones included, and every person the directory declares. When anything those lists come from could not be read, a value that is missing stays in force and the bar says "não lido aqui", never "não encontrado aqui", so a failed read no longer turns a filter into the whole list. A project that could not be read refuses, and is no longer said not to exist.

Targets: deploy

### Pull requests

- revert(git): Go back to the joint merge check of 3330 (#1778, spec 3336)
- fix(portal): Redesign after repair 3332 (#1776, spec 3334)
- fix(git): A commit missing from the primary holds every spec that names it (#1775, spec 3331)
- The preview of a deploy names a command that answers there (#1774, spec 3333)
- feat(portal): The portal screens share one richer filter bar, and going from Portfólio to Gantt keeps the filters (#1773, spec 3326)
- fix(git): A spec listed second in a joint merge counts as part of that merge (#1772, spec 3330)
- fix(deploy): The deploy says why an upgrade check is unknown, and runs each check once (#1771, spec 3328)
- fix(deploy): Redesign after repair 3324 (#1770, spec 3325)
- fix(specs): Redesign after repair 3320 (#1768, spec 3322)
- fix(git): Redesign after repair 3321 (#1769, spec 3323)
- fix(deploy): The pending upgrade list survives a dropped branch and a deploy by an older cq (#1767, spec 3318)
- fix(specs): Repair of the review of spec 3312 at f37de62 (#1766, spec 3319)
- fix(git): A task commit takes a file the task does not declare, and says nothing (#1765, spec 3317)
- feat(specs): Execute opens a developed spec with a recap and lets the person refine its decisions before the go (#1761, spec 3311)
- Repair of the review of spec 3289 at 8cdfa07 (#1763, spec 3309)
- Portal: project dialogs that name the field and keep focus, the bulk picker without inherited projects, and the Gantt labels that are cut (#1760, spec 3315)
- fix(deploy): A deploy made in a slot leaves its pending upgrade actions where nobody sees them (#1762, spec 3313)
- Four small faults: the MCP mount at the write, the promotion branch in the release status, a test clock and a list in a standard (#1759, spec 3314)
- fix(mcp): The repair_set tool refuses open=[], which repair.md asks for to write the list again (#1758, spec 3307)

## 14.1.0

Minor release about delivery. The portal gains the read-only Entregas screen, the forecast of a milestone counts the queue
ahead of it, estimates are compared with measured time, and a promotion no longer counts as delivered a spec whose changes
a person discarded.

**Before you upgrade.**

- **Working hours are published.** Concluding a spec now stores the start and the length of each stretch in which the person
  was engaged in its sessions, and that record is published with the specs. No setting turns it off: tell the people who
  work in the repository first.
- **Update every clone and machine that writes to the same store**, open sessions and portals included, and only then run
  the upgrade action `3289-findings-log`. An older `cq` does not see a finding that became a spec and can register it again.

- Measured whether test runs of different repositories on one machine need a shared worker budget: neither rule passed, so nothing changes; the figures are in the test cost standard.

Targets: none — the measurement script, its figures and a standard of this repository; nothing a deploy installs changes.
- `/quenching-git release` stops offering again what the primary already has: a `cherry picked` line that names a spec's merge proves the commits it brought when the copy is whole, `cq git promotion-branch` declares each empty copy itself, a spec already `released` is shown apart and out of the proposal, and `cq git release status` with no spec lists the open release specs in `openReleases` (3257).
Targets: deploy
- This repository has one script for a browser round over the portal, `scripts/portal_round.py`: it seeds and serves a throwaway store, and opens routes in both themes, both languages and the given widths (3268). No upgrade action.

Targets: none — a script of this repository, not shipped by the deploy
- The MCP signature of `task`, `worktree_acquire` and `window_close` now names `reason?`, and the help of `task` says `uncheck` needs a `reason` too, so an `add-files` or `uncheck` is no longer written without it (3270). No upgrade action.

Targets: deploy
- `agent-time` of one spec no longer reads the Claude Code sessions last written before the spec was created, times only the sessions of that spec, and parses each transcript once; the numbers it measures stay the same, and `--all` still reads everything (3271).
Targets: deploy
- The portal forecasts each milestone at its place in the `rank` queue, so the work ahead of it is counted: dates move later where several milestones are open, some milestones that read "No prazo" now read "Em risco", and Marcos and the milestone panel say the date assumes the ranking order (3274). No upgrade action.

Targets: deploy
- A human step can say who it depends on outside the team (`cq specs step-set --depends-on`) and records the day it was opened; the milestone panel separates what is blocked from the order between specs, the Marcos count covers only the first, `execute` proposes a step for a task blocked on someone outside and the PO's review follows the open ones up (3275). No upgrade action.

Targets: deploy
- The portal has a read-only "Entregas" screen for who manages: each milestone or epic with its date, forecast, effort left and impediments, what depends on someone outside the team, what changed since a day and who misses a date if a milestone moves ahead or gets more work (3276). No upgrade action.

Targets: deploy
- The seeded VS Code tasks gain `quenching: portal`, which runs `cq portal serve --open`: the portal opens in the browser with no command to type, and closing the terminal stops it. A repository that already has `.vscode/tasks.json` gets the task named by `cq doctor --workspace`, with the block to copy (3278).
Targets: deploy
- The `blocked:` and `unblocked:` lines stay in `## Discoveries` until major 15, not 14 (3280). No upgrade action.

Targets: deploy
### Added

- `agentTime` keeps the time of commands left running in the background apart from the active time (`background`, `backgroundOpen`), and `specs effort` and the portal say the estimate is active time (spec 3281).

### Changed

- The estimate says its samples come from a single builder only where the finished specs, measured or not, have more than one builder (spec 3281).

Targets: deploy
### Added

- `cq specs agent-time` also measures the person's engaged time in the sessions of a spec (pauses of at most 15 minutes between their messages and answers) into the new `humanTime` record, numbers only and covering the sessions only; `cq specs effort <id>` shows it beside the estimate, says `not measured` where there is no measure, and `--outside N` adds the minutes spent elsewhere (spec 3282).

Targets: deploy
### Added

- A done spec shows the recorded estimate, the measured time and their ratio, and `specs flow` gives that ratio over its history window, by task count, with the number of specs behind it (spec 3283). An estimate changed after the build started is not counted.

### Changed

- An agent total counts a spec estimated from the history at the mean of its group instead of the p50, and says so; totals go up (spec 3283). The range of one spec stays p50 and p85.
- The read of one spec parses the archived specs with no measured time only when one person built all the measured ones (spec 3283).

Targets: deploy
- A spec concluded with no agent time now stores why (`agentTime.reason`), `agent-time --coverage` shows the measured specs by builder and month with those still recoverable on this machine, and the estimate warns when every sample was built by one person (3284). No upgrade action.

Targets: deploy
- The request the portal copies for the PO carries only the direct milestones and projects of a spec; the inherited ones show apart in both dialogs with no remove control, and the PO playbook dates a milestone by the queue forecast (3287). No upgrade action.

Targets: deploy
- Portal: the Gantt button says it opens the Portfólio, a milestone chip on a card and a linked milestone in Projeto open the milestone panel, the milestone panel changes its owner (`milestone-set --expect-owner` guards a stale screen), and three slips of the Entregas screen and the singular of the progress charts read right (3288). No upgrade action.

Targets: deploy
- A finding given to a spec leaves the open findings at once: no list, count, queue or findings screen shows it. It stays in a log (`specs/artifacts/_findings-log/`), read by its id, by its spec (`findings --spec`, `show`, the detail of the spec in the portal) or with `--closed`. The archive of that spec settles it: resolved with the spec as proof, or open again when the spec was abandoned; closed in any other way, it stays with its spec. A finding closed before this version stays where it was, under "Mostrar fechados", and the detail of the spec that proves it names it too. `finding-new` still finds a repeat there, through a local index: with 10,000 findings it takes 0.3 s instead of 6.9 s. The upgrade action `3289-findings-log` prints `cq specs findings-settle`, which moves the findings already in a spec; nothing is lost before it runs, and a second run writes nothing (spec 3289).

  Before you run it: update quenching in every clone and machine that writes to the same store. An older `cq` does not see the findings in the log: it answers that such an id does not exist, and its `finding-new` can register one of them again as new.

Targets: upgrade action 3289-findings-log
- `/release` of this repository now rehearses the bump in a throwaway clone and runs the tests that read the version before it writes anything, reports stale npm packages before the gate, and checks the dependencies of the commit being released.

Targets: none — the release skill and its script are local to this repository
- The portal browser round's throwaway store (`scripts/portal_round.py`) now holds a dated milestone, an epic of the two stories, a step waiting on someone outside and three specs delivered on past days, so the forecast, epic, step and simulation screens can be proved without a wrapper (3293).
Targets: none — a script of this repository, not shipped to a target.
- The portal counts one block on someone outside as one impediment: a blocked story that an open or proposed step holds is no longer counted beside the step, on the Marcos card and on the milestone and epic rows of Entregas. The detail lists keep both (3294). No upgrade action.

Targets: deploy
- Corrections from the review of the "Entregas" screen: `step-set --depends-on` asks the role of capturing; a step on an epic or a feature holds the milestones of its stories and shows on every epic that has them, and a closed one stays listed with its result once the story ends; what changed and the milestone history are read by the local day; a refused forecast and one past the ten-year horizon are said as such; the simulation command shows the seed it ran with (3296). No upgrade action.

Targets: deploy
- The request to the PO flow that the "Entregas" screen gives to copy names the milestone or the epic by its id alone (`marco <id>`, `épico #<id>`), and the screen shows the name beside the command. A quote or any other text in a name no longer enters what the agent reads, and two deliveries of one name give different requests. The PO flow reads the id, says the name and proposes the write, the order of the milestones included (3297). No upgrade action.

Targets: deploy
- A repair with a finding that no task title names is reported by `cq specs validate` (`sp-repair-untasked`) and, while the spec is not approved, does not pass the ready gate: `approved` is refused before the build. A repair already approved is not held (3298).

Targets: deploy
- `cq git promotion-branch` no longer counts as delivered a spec whose changes a conflict resolution discarded: the copy is reported in `discarded`, stays in the inventory and is never declared by the run. Only a person counts it as delivered, by naming it in `--resume --delivered <id>` (an agent brings their word with `--by human-in-context`), and `/quenching-git promote` stamps no `released` on it. Every resume repeats `declared`, and a hook that refuses the declaring commit now gets a remedy that works (3299).
Targets: deploy
- The mean that agent totals add is now calibrated by the same replay of the history as the p50 and p85, and never stands below the p50 of the spec, so totals built from the history change (spec 3300).

Targets: deploy
- Portal and forecast corrections (3301): the project dialog of a spec no longer offers a project the chosen specs all inherit, and lists it under "Herdados"; the note above the Entregas table has the padding of the card; the day of a finding's last change and of an OKR contribution is the local one, not the UTC one; the text of `cq specs forecast` says `beyond the horizon` instead of `None`; and `cq specs doctor` warns `sp-milestone-id-format` for an id of `specs.milestones` that no element can take, which is still read. No upgrade action.

Targets: deploy
- `effort --outside`, and `record humanTime --set outside=`, ask the role like every other effort write; a stored reason for no agent time no longer draws an open spec as started on the portfolio; `scripts/portal_round.py` drops its store when the terminal hangs up (3302).
Targets: deploy
- Under `shared.git.promotion: selective`, `cq specs record <id> released` (and `specs_write`) no longer accepts any id: a new or changed `date` is refused, writing nothing, while the inventory lists the spec as missing from the primary or in doubt (`sp-released-not-on-primary`) or when it cannot be read (`sp-released-unread`). The stamp now fetches `origin` first. Adding `version` to a stored date, the `merge` promotion and the trunk flow are unchanged (3304). A selective promotion begun on 14.0.0, whose record has no conflict mark, no longer counts any empty copy of that branch as delivered, one committed by hand included: they are reported in `discarded` and a person answers for them. No upgrade action.

Targets: deploy
### Fixed

- `cq specs agent-time` never counts one minute of the person's attention in two sessions of a spec: `humanTime.bySession` keeps the engaged intervals of each session and `minutes` is the length of their union, whatever the order of the measures and also when a session is read shorter or is no longer on the machine. A record written before is still read, with the numbers it has (spec 3305).
- **Published working hours:** the `humanTime` record that `cq specs agent-time --write` and the conclude of a spec store holds the start and the length of each engaged stretch of the person, not only a total. It is published with the specs, so it is public where the repository is, and cannot be reliably taken back. No setting turns it off: tell the people who work in a repository that installs quenching (spec 3305).

Targets: deploy
### Changed

- Dependencies are up to date on patch and minor releases: a deploy writes `astral-sh/setup-uv` v10.4.2 into a Copilot setup workflow, and the OpenCode cache and quota plugins it installs ask for `@opentui/core` and `@opentui/solid` 0.9.19 in `package.json`. The development tools of this repository move to `coverage` 7.18.0, `pytest-xdist` 3.9.0, `ruff` 0.17.8 and `@types/node` 22.20.8, which a deploy does not install. No upgrade action (spec 3310).

Targets: deploy

### Pull requests

- The patch and minor updates of the dependencies go in before release 14.1.0 (#1755, spec 3310)
- feat(specs): A finding that becomes a spec leaves the open findings and the portal, and stays in a log no routine read loads (#1754, spec 3289)
- fix(specs): The attention measured for a spec never counts one minute in two sessions (#1752, spec 3305)
- fix(specs): Repair of the review of spec 3286 at decf7d0 (#1753, spec 3302)
- A spec the primary still lacks cannot be stamped as released (#1751, spec 3304)
- fix(release): A release runs every check that depends on it before it is published (#1749, spec 3290)
- fix(specs): A repair spec validates with a finding that no task names (#1746, spec 3298)
- fix(portal): Small corrections of the portal left by the round of 2026-12-28 (#1750, spec 3301)
- The portal browser round's throwaway store has no milestone, epic or step (#1748, spec 3293)
- The mean of a total follows the same calibration as the range of a spec (#1747, spec 3300)
- fix(git): A promotion never counts as delivered a spec whose changes a person discarded (#1745, spec 3299)
- fix(portal): One block on someone outside counts as one impediment, not two (#1744, spec 3294)
- fix(portal): Redesign after repair 3295 (#1743, spec 3297)
- feat(specs): The attention a person gave to a spec is measured in its sessions, beside the estimate (#1742, spec 3282)
- fix(specs): The role check of step-set --depends-on, and five corrections of the delivery screen, proven by the repair 3295 (#1741, spec 3296)
- fix(portal): Four portal controls lead where they say: the priority button, the milestone chip, the linked milestone and the milestone owner (#1739, spec 3288)
- feat(specs): A finished spec is compared with the estimate recorded on it, and a total no longer adds medians (#1740, spec 3283)
- The agent time of a spec shows the work left running in the background (#1736, spec 3281)
- A request copied to the PO names only what a person linked, and a proposed due follows the queue (#1738, spec 3287)
- A read-only management screen shows each milestone and epic with its date, its forecast and where a manager can act (#1737, spec 3276)
- A release does not offer again the specs the primary already has (#1735, spec 3257)
- feat(specs): An impediment names who it depends on, even outside the directory, and the portal separates it from the order between specs (#1732, spec 3275)
- A finished spec with no agent time says why, and the coverage of the history is visible (#1734, spec 3284)
- fix(mcp): The task signature the MCP server shows leaves out reason, so the first add-files call of most workers is refused (#1733, spec 3270)
- perf(specs): agent-time reads every Claude Code transcript of the repository to measure one spec, and reaches its 90 s limit on a busy machine (#1731, spec 3271)
- test(toolchain): Measure whether test runs of different repositories on one machine need a shared worker budget (#1714, spec 3074)
- fix(portal): The portal's forecast of a milestone counts the queue ahead of it, not the whole throughput for each milestone (#1730, spec 3274)
- a browser round over the portal has no shared script, so each build writes its own (#1729, spec 3268)
- feat(portal): A VS Code task opens the portal in the browser, with no command to type (#1728, spec 3278)
- Back-merge main → develop (2026-12-28) (#1726)

## 14.0.0

Major release about the portal's Specs screens. Every item opens in one detail panel, Portfólio is one nested table, the
load of the Gantt is per person in hours, and projects are managed from the portal. Ranking leaves the portal and
`/quenching-specs triage` goes: the autopilot ranks at each session.

**Before you upgrade.** Run `cq deploy --write` from this version, commit what it wrote and reopen the agent sessions,
OpenCode, the MCP servers and the portal. What changes for existing users:

- Breaking: `/quenching-specs triage` is gone (3263). Give `/quenching-specs autopilot` a direction in words, such as "the
  export report first"; it writes the ranking at the end of its step 2 and says what moved.
- Breaking: Board, Portfólio and Marcos no longer drag or move anything (3263). They show the order the autopilot wrote, and
  Marcos is ordered by date.
- Breaking: no write of the core is left for a host of the portal (3263). `specs.hostWrites`, `embed(writes=("rank",))` and
  `Caller.writes` are still accepted and grant nothing; `cq specs doctor` warns `sp-host-writes-no-effect`. The upgrade
  action `3263-host-writes` removes the key: `cq config unset specs.hostWrites --layer project`.
- **The spec and epic pages are gone** (3261). Their old addresses open the same item in the panel.
- **The portal no longer creates an epic or links a spec to one** (3264). Use `/quenching-specs create`, or
  `/quenching-specs po` to reorganise what exists.
- **No screen of the portal marks a note as read** (3262). The PO flow does, once the person answered.
- **The Gantt's load counts hours of a person, not items of a team** (3267). It is measured against `weeklyHours` of the
  person, or `specs.weeklyHours`, 30 by default. Only stories with an owner or an assignee count, and a story with no
  recorded effort is shown as estimated.

**One detail panel** (3261). A story, feature, epic, milestone or project opens at the right of the screen, which keeps its
filters and scroll. Milestone, project, owner, due and effort are changed there, over what the screen showed.

**Portfólio, Projeto and Marcos** (3255, 3264, 3266, 3279). Portfólio is one table of epics, features and stories, whose selection
bar changes the owner and the team and adds several specs to milestones and projects in one commit; an owner, a team or a
milestone is chosen and then applied with a button. Each metric card draws its weekly series. Projeto creates, edits, pauses, concludes, links and removes projects, and creates stories and
milestones inside one. Marcos is a table, with the detail in the panel.

**Revisão and the PO flow** (3262, 3265). Revisão only reads: one card per spec with what the PO has not attended to and
what it lacks for the Gantt, and the changes picked there become a request to copy for `/quenching-specs po`. That flow gains
the mode `organize`, which proposes and, once confirmed, writes a reorganisation of epics, features and stories.

**Verbs** (3255, 3261, 3264, 3265, 3267, 3273, 3279). `cq specs link move` changes every parent in one write or none, judged
against the remote; it refuses an archived spec, needs the network and sends the clone's unsent writes with it. `project-set`, `owner` and `due` gain
`--expect`, which writes only if the value is still what the caller read. `project-set` gains `--remove-project`, `place`
takes `projects`, `flow --json` answers `series`, and full rows of `list` carry `load`. `management/v1` is 1.32.0.

**Commit links** (3035). The short sha of a done task links to its commit page on GitHub or Azure DevOps, with no user or
password of `origin` in the address; another host keeps the sha as text.

**Known limits.** The request copied on Revisão lists the milestones and projects a story inherits as if they were its own;
the PO flow shows them before it writes. The Gantt still has a button named "Priorizar no Portfólio", which only opens the
Portfólio. The advisories of `parse5` and `minimatch` remain in the packages of the opt-in OpenCode bands, cache and quota.

### Pull requests

- fix(portal): Revisão groups by the milestones a story inherits, and link move refuses an archived epic (#1724, spec 3279)
- link move refuses a spec another clone already moved, instead of leaving it in two epics (#1723, spec 3273)
- The review screen only reads what the PO has not attended to, and teaches the PO which commands to use (#1721, spec 3262)
- feat(portal): Projeto creates stories and milestones inside a project, and Marcos is a table ordered by date (#1722, spec 3266)
- feat(portal): O portal liga cada tarefa feita à página do seu commit no GitHub ou no Azure DevOps (#1718, spec 3035)
- feat(portal): The Gantt measures load per person in human hours, and its legend names only what is shown (#1717, spec 3267)
- Every Specs screen opens the same detail panel for a story, feature, epic, milestone or project (#1720, spec 3261)
- feat(specs): The autopilot ranks the front at each session, and the portal no longer ranks (#1719, spec 3263)
- Portfólio shows epics, features and stories in one nested table, with charts of its indicators over time (#1716, spec 3264)
- The PO flow reorganises epics, features and stories (#1715, spec 3265)
- A person creates and manages projects from the board and the project screen (#1711, spec 3255)
- Back-merge main → develop (2026-12-28) (#1713)

## 13.2.0

Minor release about speed and the portal. In Claude Code a shell command starts one hook process instead of up to 20, the
guard no longer lets a command pass because it took too long to read it, and the portal gains three screens, a new frame and settings of its own.

**Before you upgrade.** Run `cq deploy --write` from this version, commit `.claude/settings.json` (it now holds one hook
entry for the shell) and reopen the agent sessions, OpenCode, the MCP servers and the portal. What changes for existing
users:

- **Every shell command in Claude Code starts one hook process** (3245), about 30 ms on Linux, where a plain command such
  as `ls` started none and a line with `$(...)` started 11 to 20. The guards now read every command, so forms no rule
  named, such as `gh -R o/r pr create`, are judged too.
- **The board keeps what no release shipped** (3253). Its Concluída step held the last 7 days; it now also holds what was
  concluded since the last recorded release and has no release of its own. `shared.portal.board.doneDays` and
  `keepUnreleased` change it. The Gantt hides concluded specs unless you ask for them.
- **`cq specs record <id> approved` refuses a spec that is not ready** (3238), as the MCP already did. Existing approvals
  stay.
- **The leak check judges what it used to skip in silence** (3220, 3240): a text file with a NUL byte, one shown as binary
  in a push, and the bytes behind a textconv filter.
- **Commit, push and guarded spec writes refuse over more configuration that cannot be read** (3212): an unreadable user file
  or legacy file, or a configuration file that `HEAD` tracks and the checkout lost.
- **Checks before a merge and a release say what they could not read** (3223, 3231, 3236): a list that did not come whole is
  `unknown`, never `proved`.

**Speed** (3218, 3233, 3245, 3246, 3247, 3248, 3249). A shell line with `$(...)` went from about 0.9 s of CPU in hooks to
under 0.05 s. A guard that read the same text again and again, past its 25 s limit on some commands, reads it once. The OKR
screen opens in 0.14 s where it took 2.9 s on a store of 2,250 specs. `cq git release proof` answers in about 3 s instead of
18. Agents that write to the spec store of one clone at once wait their turn instead of being refused.

**Portal.** New screens: **Achados**, with the findings, their numbers, filters and next command (3254), and **Ajuda**, with a
page for each vertical, a search and a glossary (3251). **Configuração** shows and edits every key in each layer, and says which
one wins (3250). The Gantt draws a bar from the recorded dates when a spec has no planned ones (3252). The footers with source
and CLI are gone, and the refresh, its status and the user are at the top right (3256). The Portfólio filters by person and
groups by quarter (3157). Every screen says the same state, count and day of a story, and one whose pull request is not merged
is not counted as done (3152, 3215, 3232, 3244). A note sent twice is written once (3214).

**Portal hosts and extensions** (3080, 3250, 3251). A host may let a person rank specs as themselves; it is off by default,
and every other write stays refused. An extension may declare its own settings (contract 1.3) and help pages (1.4).

**Specs** (3190, 3197, 3210, 3224, 3225, 3230, 3237, 3239, 3242). `findings import` judges a whole backlog in one go. A story held
by a blocked epic is not offered as ready. A revoked approval is known to the runs, the claims and the next approval. The agent
time of a session goes to the spec it worked on, and a handoff reads only its own session.

**Align, deploy and checks** (3183, 3195, 3208, 3216, 3217, 3219, 3221, 3222, 3226, 3228, 3234, 3241). A second align run ends
clean and reads less text. The proof, ops, delivery and components checks stop accusing what a project already does right,
also in a project of another language. The guards read a command however it is written, `env` included. A deploy leaves a
clean target on Windows too, and moving commands into a router refuses, by name, what it would lose.

**Known limits.** Two high advisories of `parse5` (GHSA-wp8c-jm64-5g84) remain in the packages of the opt-in OpenCode bands,
cache and quota. Some contrived commands still take the guard several seconds, close to its limit past 30,000 characters. The new
hook entry has no test run on Windows.

### Pull requests

- feat(portal): how long a concluded spec stays on the board and the Gantt is a setting (#1707, spec 3253)
- fix(plugin): guard-shell reads each text once per judgement (#1704, spec 3249)
- fix(plugin): The Gantt draws no bar for a spec without planned dates (#1709, spec 3252)
- feat(portal): The portal loses its footers, and the refresh, its status and the git user go to the top right (#1706, spec 3256)
- The portal shows the findings in a screen of its own, beside the board (#1705, spec 3254)
- feat(portal): the portal has a help centre, with a page for each vertical and pages an extension adds (#1710, spec 3251)
- feat(portal): The Configuração screen shows and edits every setting by scope, in sections, and takes the settings an extension declares (#1708, spec 3250)
- chore(plugin): One hook process per shell call, whatever the command (#1700, spec 3245)
- The portal's OKR screen opens without building the full status of every story and epic (#1703, spec 3248)
- Local writers of one clone wait their turn on the git spec store (#1702, spec 3247)
- The OKR screen and the Gantt tell delivered work apart from archived work (#1699, spec 3244)
- The ceiling on instruction text is passed and no gate reads it (#1601, spec 3178)
- perf(specs): The portal's first open derives the inherited blocks once and encodes its reads plainly (#1701, spec 3246)
- fix(git): An old deploy manifest no longer clears a copied grant in the git audit (#1696, spec 3241)
- The leak check of a push judges the bytes of a file, and a file name cannot imitate a refusal (#1697, spec 3240)
- fix(specs): The agent time of a spec never exceeds its clock, loses a record or takes the wrong session (#1695, spec 3239)
- docs(plugin): The documents and references say what quenching does today (#1693, spec 3229)
- fix(specs): Handoff facts read over MCP never come from another session (#1694, spec 3242)
- In Claude Code the shell guard starts for every gh, az and git call, however the program is written (#1690, spec 3234)
- fix(portal): The portfolio screens agree with the epic page (#1692, spec 3232)
- fix(specs): the CLI refuses approved on a spec below the ready gate, as MCP does (#1691, spec 3238)
- fix(hooks): The guards and the grant checks read a command and a rule however they are written (#1677, spec 3221)
- release proof never calls a commit proved from a cut list of required checks or an unseen continuation token (#1687, spec 3236)
- Every portal screen says the same state, count and day of a story (#1684, spec 3215)
- fix(specs): Taking a session back leaves the rest of the other spec's record exactly as it was (#1689, spec 3237)
- fix(git): A sub-agent told to push a branch without a PR has no way to get the confirmation the push flow asks for (#1688, spec 3193)
- A deploy leaves a clean target that also works on Windows (#1685, spec 3222)
- fix(ci): The Nightly notice job cannot start: its step gets the whole needs object in one variable (#1686, spec 3235)
- Check the agent and body token budgets when a plan asks for new text in them (#1683, spec 3183)
- The agent time of a spec is counted on another spec when its session planned before it built (#1682, spec 3190)
- fix(checks): The citation check sees a standard cited without its prefix and in the shipped templates and code (#1681, spec 3217)
- fix(specs): An answer about milestones reads the activity history once, however many milestones it has (#1680, spec 3233)
- The proof front asks a project in another language only for what it can measure (#1678, spec 3228)
- The import of old findings costs less and says what it did, after its first full use (#1679, spec 3230)
- ci(workflows): The full gate of a promotion runs in parallel parts and keeps the coverage floor (#1676, spec 3213)
- fix(align): Align and deploy stop missing five small gaps, with no question on every run (#1675, spec 3216)
- fix(components): Moving commands into a router loses no content, hook or link (#1674, spec 3226)
- 3207 — The guard heredoc cost test allows 60 s of CPU instead of 20 s (#1664, spec 3207)
- fix(git): The checks before a merge and a release say what they could not read, and a hotfix merged by a round is closed (#1671, spec 3223)
- The leak check reads what it skips today and knows the home on every system (#1672, spec 3220)
- release proof never calls a commit proved from a list that did not come whole (#1673, spec 3231)
- A story held by a blocked epic or feature is never offered as ready (#1670, spec 3224)
- fix(align): A second align run ends clean: an upgrade action's command works, and an answered row is not asked again (#1667, spec 3219)
- A handoff and a compaction read only their own session (#1669, spec 3225)
- The portal says what each write does and what was kept, and sends the same note once (#1668, spec 3214)
- perf(git): cq git release proof answers in under 5 s with the same verdicts (#1666, spec 3218)
- feat(portal): The Portfólio filters by person and groups by quarter (#1665, spec 3157)
- fix(portal): A story whose pull request is not merged has the same state on Portfólio, Gantt and the epic page (#1652, spec 3152)
- fix(specs): After an approval is revoked, the new approval, the run set and the claim all know about it (#1658, spec 3210)
- A pull request that touches what the Windows tests read runs them before it merges (#1660, spec 3211)
- The shipped skills, references and agents cite only standards that cq installs (#1653, spec 3208)
- fix(checks): The proof, ops, delivery and components checks stop accusing what a project already does right (#1650, spec 3195)
- fix(config): Configuration that cannot be read or was lost is said, not passed over, by doctor, the identity check and the guarded writes (#1661, spec 3212)
- feat(specs): A large backlog of old findings is imported in one go, with batches in parallel and few false questions (#1655, spec 3197)
- feat(portal): A person writes to the store through a host that answers for them (#1656, spec 3080)
- Back-merge main → develop (2026-12-27) (#1663)
- ci: The full gate has 35 minutes, so a slow runner does not cancel a green suite (#1662, spec 3211)

## 13.1.0

Minor release with a security fix: `cq toolchain outdated` no longer prints npm's own text, which could carry a registry
token. Writing to the spec store is many times faster, and the align now reviews a repository's quenching configuration.

**Security** (3189). In 12.3.0 and 13.0.0, `cq toolchain outdated` printed npm's error text, in text and in JSON. A registry or
proxy that repeats the token it was sent put that token there. If you stored or shared such output, rotate the token.
Now a failed npm call shows npm's error code, when it is known, and the command to run for the detail. When you rotate a
token, clear npm's own debug logs too (`_logs` in the npm cache): npm writes there what the registry answered.

**Before you upgrade.** Run `cq deploy --write` from this version and reopen the agent sessions, OpenCode, the MCP
servers and the portal. What changes for existing users:

- **A broken `.agents/quenching.json` refuses commit and push** (3204), with one line that names the file and the fix. It
  used to turn the identity check off in silence and the leak check into a warning. No file, no change.
- **A release may stop where it passed** (3160, 3188, 3189), only where `specs.release.blockVulnerabilityFrom` is
  declared: a dependency that could not be checked now stops it, a release with no selection runs the check too, and the
  check reads the commit being released, not the current checkout. What nothing can check, a `Dockerfile` or a
  `requirements*.txt` for instance, is listed once with a reason in `specs.release.uncheckedExceptions`.
- **With `shared.git.worktreeGuard` on, the shell guard refuses to create a branch and move the primary checkout onto
  it** (3159).
- **The portal approves a spec only on the spec's own page** (3155), where its text is on the screen.
- **Dates follow the local day** (3196): `milestones`, `rank`, `forecast` and `context` now agree with the portal.
- **`shared.guidance.develop` is gone** (3177): no flow read it. An upgrade action asks to unset it.
- **`cq proof run task <path>` refuses a command where the path would be the whole script of a shell** (3186).

**Speed** (3181, 3199, 3203). A store write that changes no spec reads none of them when tracker cards are on: in a store
of about 1,300 specs it took 5 s of CPU and takes 0.7 s. `cq specs finding-set` takes several findings in one commit and
one push: linking 50 of them went from 63.5 s to 1.4 s. The shipped `pre-commit` starts `cq` once and uses about 30% less
CPU.

**Align** (3148, 3165, 3173). `/quenching-align flows` compares the configuration with how the project is used: keys that
change nothing, catalogs nobody uses, the two git guards and the worktree slots, each with its evidence. A refused proposal
is remembered and not made again until the evidence changes. It also finds a changelog every pull request edits and a
version file that fell behind the tags. `cq proof doctor` names a test that is skipped because the CI never installs its
tool.

**Git and releases** (3142, 3201). `cq git builds` and `/quenching-git cleanup` cover the old entries of the shared work
area. A promotion or back-merge pull request may name the spec whose commits it brings.

**Specs** (3143, 3177, 3179, 3200, 3202, 3205). The tracker card of an epic or feature follows its members when they
move. An approval can be revoked before the build starts, with `cq specs record <id> approved --revoke "<reason>"`: no
build starts on that spec, and only a person approves it again. A decision written after the approval is shown as such to
who builds and reviews. While a push is unconfirmed, the refusals say so and what to do. The guidance a project declares
for `improve`, `execute` and `review` is read by those flows.

**Portal** (3150). A read the store refused is no longer shown as an empty answer, and no message carries git's text, a
local path or a remote address.

**Install** (3138). The per-user bootstrap installs the OpenCode cache and quota plugins, keeps the comments of a
configuration it edits and settles in one run. The quota plugin reads your Claude subscription token and sends it only to
Anthropic; `--without-plugin <name>` leaves one out.

**Known limits.** Two high advisories of `parse5` (GHSA-wp8c-jm64-5g84) remain in the packages of the opt-in OpenCode
bands, cache and quota. In the portal, a note typed again after the form was closed is written twice.

### Pull requests

- fix(toolchain): The policy of a released commit is read on Windows too (#1659)
- The vulnerability check of a release reads the dependencies of the branch being released, not of the current checkout (#1641, spec 3189)
- fix(specs): The card of an epic moves when one of its specs moves, though the epic's own document did not change (#1654, spec 3205)
- feat(specs): An approval can be revoked before the build starts (#1649, spec 3200)
- fix(release): The release proof reads every check run and every full-gate run, not the first page (#1651, spec 3209)
- Many findings are linked, dismissed or resolved in one command and one send to the store (#1648, spec 3199)
- fix(portal): A read that the store refused is never shown as an empty answer in the portal (#1621, spec 3150)
- fix(git): The pull request that promotes a delivered spec is not refused for coming from another branch (#1643, spec 3201)
- fix(identity): The identity check refuses when the quenching configuration cannot be read (#1645, spec 3204)
- test(specs): The forecast tests pass in every time zone, UTC+12 to UTC+14 included (#1646, spec 3206)
- The affected test run refuses every declared command whose target would be the script of a shell (#1644, spec 3186)
- A release runs the vulnerability check whenever the project declares the block (#1636, spec 3188)
- fix(hooks): The worktree guard refuses to create and enter a branch in the main checkout (#1635, spec 3159)
- feat(config): The align reviews the quenching configuration of a repository against how the project really works (#1633, spec 3165)
- Reopening a task, the generator warning and a citation of this repository's own standard behave right in a target (#1639, spec 3202)
- feat(deploy): The per-user bootstrap installs the OpenCode cache and quota plugins and settles in one run (#1623, spec 3138)
- fix(specs): While a push is unanswered, an archive move, a carried section and --drop explain themselves wrongly (#1634, spec 3143)
- feat(git): This repository and the targets declare one shared work area instead of a .quenching folder per checkout (#1625, spec 3142)
- A decision added to a spec after its approval is shown as such to who builds and reviews it (#1620, spec 3179)
- perf(git): one `cq` call for a commit's identity and leak checks, and a leak blocks in this repository (#1632, spec 3181)
- test(toolchain): A change to any Python file of the shipped package selects the import budget test (#1630, spec 3192)
- A person approves a spec only where its text is on the screen (#1618, spec 3155)
- feat(proof): Turn the improvements made since 12.2.0 into align checks a target can use (#1613, spec 3148)
- The align counts the pull requests that edit the changelog and finds a version file behind the last tag (#1628, spec 3173)
- fix(specs): A verb and a portal screen take the same local day as today (#1631, spec 3196)
- A release stops when a dependency could not be checked and the project blocks on vulnerabilities (#1616, spec 3160)
- feat(config): The guidance keys a project declares for improve, develop, execute and review are read by those flows (#1629, spec 3177)
- A write in the spec store no longer reads every open and archived spec to keep the cards (#1640, spec 3203)
- Back-merge main → develop (2026-12-26) (#1642)

## 13.0.0

Major release: specs live in one store, the `quenching` git branch, and the upgrade itself carries what each repository
has to do. Findings get a full life, from being seen to being resolved, and everyday git commands cost about half.

**Before you upgrade.** Run `cq deploy --write` from this version and reopen the agent sessions, OpenCode, the MCP
servers and the portal. Then run `/quenching-align`: it handles the upgrade actions first. What changes for existing
users:

- **GitHub Issues and Azure Boards are no longer a spec store** (3119, 3129, 3131). A repository whose `backend` names
  `github` or `azure-boards`, or that names none while the tracker still holds its specs, is refused
  (`sp-store-tracker-retired`) until its specs are on the branch. The upgrade action `3119-specs-to-git` prints the one
  line that moves them, `cq specs migrate --to git --write`: it only reads the old items, sets `backend` last, is safe to
  run again and writes nothing when it refuses. `cq git push` keeps publishing the code meanwhile.
- **Cards are opt-in** (3131): a tracker card is written only where `specs.card.provider` is declared. Without it new
  specs get no card and the existing ones stop following. The action `3131-keep-the-cards` asks a person.
- **`cq specs discover` takes only `blocked:`, `unblocked:`, `decision:` and `claim:`** (3123): any other line is refused
  (`sp-discover-finding`). A finding goes to `cq specs finding-new`. The old lines are still read, and the action
  `3127-extract-old-findings` offers to move the ones that still hold.
- **Gone** (3129, 3130, 3131): `cq specs migrate --to github`, `--to azure` and `--thin-open-cards`, `cq specs sync` with
  the Azure Boards cache, `azurePlacement.repository` and the `parent` of a subject. `cq specs export` writes the
  documents to disk.
- **`cq delivery doctor` may exit 1 where it passed** (3169): it names a run of an old commit that is not cancelled, a
  job with no time limit and a summary job that can be skipped, each with the text to paste.
- **A task whose test command ran no test is not marked as done** (3052), whatever its exit code.
- **Hooks look for leaked secrets** (3166): the shipped `pre-commit` and `pre-push` warn about what is being committed or
  pushed; `shared.git.leakCheck: block` makes them refuse.
- **`cq specs finding-return --write` always asks** (3187), and the OpenCode agent that builds specs is denied it.

**Findings** (3123, 3124, 3125, 3127, 3132). `/quenching-specs findings` is the one place that asks about them, by theme
and severity, with a recommended option; `conclude`, `autopilot` and `align` only count them. The findings of one review
are closed by one spec, on one branch, each with a failing test before its fix. `findings import` judges the old lines of
the specs against the code. A finding about quenching itself can be returned to its public registry: the person sees the
exact file, of seven closed values and no sentence, and nothing leaves without a yes to that question.

**Align** (3149, 3167, 3168, 3169, 3170). A new front, `flows`, compares a repository's git, release and specs flows with
what quenching recommends and asks for each change apart. `cq proof` tells the truth in projects that do not use pytest,
`cq proof run` runs the command the project declares and keeps the record a merge without CI needs, and a session is told,
without blocking, when a test run is wider than its task.

**Releases** (3149, 3174, 3185). `cq git release proof` says whether the CI already judged a commit's content:
`/quenching-git release` then repeats no suite, and a red run stops the tag, also while it is being repeated. A back-merge
on GitHub waits only for the checks that matter to it.

**Speed** (3045, 3141, 3182). A `cq git` call loads only its verb: a small commit through the shipped hooks takes about
half the CPU it did. Measuring a session's context in OpenCode reads that session, not the whole database of the machine.

**The machine** (3164). `cq config machine` says whether the computer can take heavy work now: disk pressure, memory, free
space and the temperature of an NVMe disk. `execute`, the orchestrator and the autopilot ask it before running tests or
launching a worker; nothing already running is stopped.

**Portal** (3136, 3151, 3153, 3154, 3156, 3194). It no longer says "nothing waits for you" about what it could not read,
judges milestones by the local day, shows an epic planned past its due as at risk, and writes a note once when its answer
was lost. Contract 1.2 lets an extension's panel offer items to the search and a card to Home; only an extension that
declares 1.2 is asked for them.

**Specs** (3175, 3176). `cq specs section --write --append` adds to a section without reading it, and a write that drops
lines answers with the way back. Execute and develop say what may leave a repository that quenching is only reading:
counts, codes and versions.

**OpenCode and Copilot** (3161, 3180, 3184). The scout denies every tool its source does not grant, the guard's warnings
now reach the agent, and the generated Copilot setup installs `uv` when the project's setup calls it.

**Known limits.** `verify-ran` does not notice three cases: a Go package without `-v` whose tests are all skipped, a
translated `dotnet test` and `mvn -q`. Moving the specs reads the tracker as it is at that moment: close the open edits
there first. In the portal, a note typed again after the form was closed is written twice. Two high advisories of `parse5`
remain in the packages of the opt-in OpenCode bands.

### Pull requests

- A test fixture leaves its mock of the spec store in the command modules (#1637, spec 3198)
- fix(portal): The portal asks an extension for a search or a card only from contract 1.2 on (#1627, spec 3194)
- fix(git): The release proof does not take the summary job of a cancelled run for a real failure (#1626, spec 3185)
- fix(deploy): Sending findings to quenching's public store always asks the person, though every other cq verb is pre-approved (#1617, spec 3187)
- feat(toolchain): The machine's test budget covers every pytest and gives way when the disk is under pressure (#1624, spec 3163)
- feat(specs): Make the git branch the only spec store and keep GitHub and Azure Boards as optional mirrors (#1602, spec 3119)
- perf(git): A cq git call loads only the verb it runs, so each commit, hook and agent call starts faster (#1610, spec 3182)
- A discovery or an answer to a note that is sent twice is written once (#1622, spec 3154)
- feat(portal): A panel of an extension takes part in the search, in Home and in the notices of what was not read (#1619, spec 3156)
- feat(align): The align compares the git, release and specs flows of a target with what quenching recommends (#1585, spec 3149)
- fix(opencode-guard): The warnings opencode-guard holds never reach the agent (#1614, spec 3180)
- fix(portal): An epic whose plan ends after its own due date is not shown as on time (#1615, spec 3151)
- feat(config): A machine guard holds new heavy work while disk, memory, CPU or GPU is at its limit (#1598, spec 3164)
- fix(specs): A trial on a real target can copy its content into public specs, commits and fixtures (#1612, spec 3175)
- Um verify que não executa nenhum teste conta como prova da task (#1609, spec 3052)
- fix(portal): The portal judges milestones, the Gantt and the ages by the same local day (#1611, spec 3153)
- ci(plugin): The light gate runs its suite in more than two parts (#1608, spec 3086)
- feat(specs): Open the git branch as the only spec store and turn the tracker card off unless it is declared (#1597, spec 3131)
- O estimate --task conta arquivos gerados que a estimativa da spec inteira desconta (#1605, spec 3045)
- The portal says nothing waits for the person when it did not count it (#1607, spec 3136)
- A spec that improves quenching says how the gain reaches the target repositories (#1577, spec 3147)
- test(suite): A suíte de testes não gera relatórios de erro do apport no Ubuntu (#1606, spec 3117)
- feat(specs): The return of findings about quenching to its own store, in an align a person runs (#1600, spec 3132)
- Tests in a new worktree slot run in parallel from the first run, not one at a time (#1603, spec 3184)
- feat(proof): A target's own gate counts as proof for the merge, the review and the audit (#1589, spec 3168)
- feat(specs): An upgrade action extracts the findings of old specs into the registry (#1594, spec 3127)
- Remove the export of specs to a tracker and the Azure Boards sync cache (#1579, spec 3130)
- fix(toolchain): The citation check does not judge an untracked file, so a task's verify passes before its commit and fails after (#1599, spec 3172)
- perf(session): Session context and session cache read only the sessions they measure (#1596, spec 3141)
- fix(specs): Adding a line to a section of a spec does not erase what was there (#1592, spec 3176)
- feat(specs): A findings flow where the person answers, always as questions with a recommendation (#1593, spec 3124)
- fix(release): The release's reading of the CI proof counts every check of the commit, not only the first page (#1595, spec 3174)
- feat(hooks): The reminder about tests works in every client and reads the scopes the project declares (#1588, spec 3170)
- fix(gate): A reused slot keeps integrations/ node_modules older than the lockfile (#1591, spec 3162)
- Read the old spec stores without writing to them, and move one to the git branch in a run that can resume (#1563, spec 3129)
- feat(specs): A repair flow that closes the findings of one review in one branch, with the same reviewer before the merge (#1586, spec 3125)
- test(suite): The test suite can read the session history of the machine that runs it (#1590, spec 3171)
- feat(git): The git hooks a target receives check for leaked secrets, as their warning says they do (#1582, spec 3166)
- The align finds the CI runs a target wastes and the red ones nobody sees (#1581, spec 3169)
- Back-merge main → develop (2026-12-26) (#1587)
- Specs stop carrying findings in their body (#1583, spec 3123)
- The proof front tells the truth in a project that does not use pytest (#1580, spec 3167)
- The OpenCode map of quenching-spec-scout denies by name what its source does not grant (#1578, spec 3161)

## 12.3.0

Minor release: everyday commands and tests do less work, the guards and the role policy close the ways around them,
and a deploy can now tell a repository what a new version asks of it.

**Before you upgrade.** Run `cq deploy --write` from this version and reopen the agent sessions, OpenCode, the MCP
servers and the portal. What changes for existing users:

- **Repositories with a `quenching` store branch and no `backend`** (3105): a write no longer goes through a tracker
  inferred from the remote; it refuses with `sp-role-policy-unread`. Declare `backend` in `.agents/quenching.json`.
- **A key declared twice in the configuration** (3098): with a branch rule of `shared.git` repeated, `cq deploy`
  refuses (`ct-deploy-config`) and the installed rules stand; join the keys and deploy again. A repeated role
  declaration or denylist key stops the writes it protects. `cq specs doctor` names every repeated key.
- **Role policy** (3068, 3089, 3095, 3105): a configuration that is there and cannot be read refuses the guarded
  writes instead of counting as "nothing declared", and a `people` entry nobody can be matched to does the same.
  `specs.rolePolicy` in a person's own file is ignored and named.
- **Branch switches in the primary checkout** (3061, 3092, 3101, 3103, 3104): with `shared.git.worktreeGuard` on, the
  guards also refuse a switch written after another command or run through `env -C`, `nice`, `sh -c`, `--git-dir` or
  a `cd` back into the primary checkout, and `git checkout` of a qualified ref name. `cd $HOME/<worktree> && git
  switch` and `cd -P <worktree> && git switch` are no longer refused. Neither is text that only mentions a
  git command in a quoted here-document, written to a file or used as a commit or pull request message (3133).
- **`cq ops doctor`** (3059, 3094): `op-untyped-exit` also covers the `__main__` block, so a repository may see
  findings that were always there; an exit value the file does not show to be wrong is not reported.
- **Portal requests** (3078, 3128): a request that repeats `Host` or `Origin`, or with a header line ended by a bare
  LF or CR, is refused.
- **`cq git pr checks` and `pr merge`** (3140): the answer is about the pull request's current commit, named in
  `headSha`. Green checks of an earlier commit no longer let a merge through, on GitHub and on Azure DevOps.

**Findings** (3122): what a review or a build sees and nobody corrects on the spot has one place in the git store.
`cq specs findings` lists it, `finding-new` registers one after comparing it with those already there, and
`finding-set` gives it a destination. An agent does not dismiss or lower a `high` finding. A store that holds findings
is not moved to GitHub or Azure.

**Epics, features and stories** (3144): `/quenching-specs create` reads the level from the request, in English or
pt-BR, and offers the parent of a new story or feature. Nothing is linked without an answer.

**Releases** (3012): `shared.git.agentRelease: true` lets a repository's agents publish a release with no person's
confirmation. It is off by default and is read only from the remote's default branch, which must name the branch being published.

**Speed** (3081, 3109, 3110, 3113, 3116): listing or ranking the open specs no longer reads the archive, in a command
or in the MCP server, `cq git stale` no longer starts processes for each branch, and fetch stamps live in the clone's
git directory instead of the user cache. `cq specs agent-time` (3137) reads only the sessions of the repository and stops at 90 s by default;
`--time-limit 0` removes the limit.

**Upgrades** (3120): a release can ship upgrade actions. `cq deploy` lists the ones the skipped versions ask for,
consolidated, records the pending ones and runs none of them; `cq doctor` names what is pending and
`/quenching-align` handles it first. This version ships none.

**Portal** (3039, 3069, 3078, 3079, 3128): it speaks pt-BR or English, by `shared.portal.language`. A failed read no longer takes the open screen down, and one button reads
everything that failed again, keeping the text being typed. A form is not written twice when its answer was too large
to keep. A project can add its own panels, sections and screens through a host with its own contract version.

**Tests and proof** (3071, 3072, 3073, 3075, 3102, 3108): the test cost standard gains the nightly batch with a
bisect recipe. The proof align says which PR check already runs the gate, and the test reminder understands scopes
with a slot. `/quenching-specs execute` states the route for a task that needs the CI of its own PR.

**Dependencies** (3063, 3093, 3098): `cq toolchain outdated` lists newer versions and known vulnerabilities of `uv`,
npm and GitHub Actions, and says `not-measured` when it could not ask. `specs.release.blockVulnerabilityFrom` declares
from which severity a vulnerability stops a release. The name of a private package is not sent to a public service.

**OpenCode** (3064, 3065, 3097, 3103): the quota and prompt cache bands are back, both opt-in, and a chat is no longer
compacted after its cache expired while the machine slept. The guard judges a shell command as the model wrote it.

**Language** (3060, 3094, 3100): one key, `shared.artifactLanguage`, declares the language of every written artifact.

**Specs store** (3135, 3139): `cq specs push` no longer undoes what another clone wrote, and recognizes a push whose
answer was lost. A byte that is not UTF-8 in the activity feed no longer ends `cq` in a traceback.

**Git** (3082, 3085, 3111): giving a slot back no longer deletes the default, integration or release branch, and
`prune` refuses a protected branch by name. `cq git preflight` reads the build policy of the integration branch on
Azure DevOps.

**Known limits.** The protection of `cq specs push` (3135) holds once every clone of the store runs this version. The
findings registry lives on the git store only. The guards let a script written by here-document and run in the same call
pass (3133). Two high advisories of `parse5` remain in the packages of the opt-in OpenCode bands.

### Pull requests

- feat(specs): A central registry of findings in the quenching branch, one file per finding (#1568, spec 3122)
- feat(release): a repository may authorize its agents to publish a release (#1573, spec 3012)
- Skip a here-document body the call only writes or uses as a message (#1576, spec 3133)
- fix(specs): Give agent-time a limit and a smaller read of a large OpenCode store (#1575, spec 3137)
- feat(specs): The create flow understands epic, feature and story, and offers the parent of a new one (#1571, spec 3144)
- The slowest test of the suite stops reading the machine's session history (#1574, spec 3145)
- A byte that is not UTF-8 in an activity feed file gives a traceback (#1572, spec 3139)
- The release does not repeat locally the suite the CI already passed on the same commit (#1570, spec 3076)
- fix(git): Make cq git pr checks say which commit its answer is about (#1569, spec 3140)
- feat(portal): The portal speaks English or Portuguese, as the project declares (#1567, spec 3079)
- A push never undoes what another clone wrote, and a push that landed is never told as lost (#1566, spec 3135)
- One failed read in the portal takes the whole screen down, and the retry does not reach it (#1565, spec 3069)
- test_cq_import_budget fails under Python 3.14 since contextvars entered cq specs status (#1564, spec 3134)
- A deploy hands the agent the actions each version asks for, consolidated from the installed version to the new one (#1562, spec 3120)
- fix(components): follow cd options and $HOME before a branch switch (3104) (#1560, spec 3104)
- A form kept by the portal never writes twice, and a header check judges only headers (#1561, spec 3128)
- The portal loads panels and screens from the project it serves, under a versioned contract (#1510, spec 3078)
- specs list --json and next --front read the whole archive in every new process (#1558, spec 3116)
- fix(opencode-guard): A declared test scope is taken as run by any command that shares its first words, and two repaired tests can still miss their bug (#1559, spec 3102)
- Record the portal core extended in place as decision 0029 (#1508, spec 3078)
- fix(git): cq git stale starts hundreds of git processes, and each prune runs the whole report again (#1557, spec 3113)
- test(plugin): The TypeScript tests of the OpenCode plugins write their temporary repositories to the SSD (#1556, spec 3115)
- Stale, prune and retire still delete the remote's default branch and the release branch (#1554, spec 3111)
- Without the configuration file a guarded write reaches the tracker inferred from the remote, and a person without a usable id writes as unknown (#1552, spec 3105)
- test(tests): The test suite can run the machine's real gh, which leaves a detached telemetry process behind (#1553, spec 3114)
- The branch-switch guard misses a switch run through a wrapper, a nested shell or an explicit git directory (#1546, spec 3101)
- The portability test can fail removing its temp folder with Directory not empty (#1551, spec 3112)
- fix(specs): A task that needs the CI run of its own PR has no route: the PR verb refuses until the sweep of conclude (#1550, spec 3108)
- Three small gaps left by epic 3057: the price table's check, the user's language with no repository file, and exit values behind and/or (#1547, spec 3106)
- The wider test selector is slow on some files and one repaired test costs six times more (#1548, spec 3109)
- A git read that failed once stays in the MCP server's cached history (#1549, spec 3110)
- perf(toolchain): The two parts of the light gate take very different times because the stored weights are old (#1544, spec 3084)
- A repeated or emptied configuration key drops a protection in silence, and the dependency check leaves a registry token behind (#1542, spec 3098)
- fix(toolchain): The test selector skips tests that name a nested file in two parts, and three guards of epic 3070 can be passed by (#1545, spec 3107)
- perf(agents): Workers spend tokens finding again the tools and instructions they already have (#1543, spec 3083)
- fix(specs): Listing or reading one spec parses the whole archive for an estimate that is not shown or was just computed (#1541, spec 3081)
- fix(specs): The role policy still lets a write through when the file loses the store, vanishes during the check, or mistypes a person's handles (#1535, spec 3095)
- fix(opencode-guard): The OpenCode guard does not judge a command chained after another one (#1539, spec 3103)
- Releasing a worktree slot can delete the local branch of the release or of the integration (#1540, spec 3085)
- test(evals): The conclude eval fixture test fails once under load, and its setup output is lost (#1537, spec 3088)
- fix(config): A malformed artifactLanguage no longer hides a valid one, and create reads it before writing (#1538, spec 3100)
- perf(tests): A task proves only what it touched, and the four slowest single tests cost less (#1532, spec 3075)
- fix(git): The git preflight never reads the Azure build policy of the integration branch (#1534, spec 3082)
- CI skips the build and the checks of the two OpenCode band packages (#1533, spec 3099)
- fix(toolchain): The dependency check asks the wrong registry and can call a vulnerable package clean (#1528, spec 3093)
- fix(plugin): judge a branch switch run through env -C (#1531, spec 3092)
- fix(integrations): The cache band acts on a scheduled compaction that no longer applies (#1529, spec 3097)
- fix: The exit check accuses correct scripts and a malformed artifact language passes unnoticed (#1530, spec 3094)
- fix(plugin): The branch-switch guard misses qualified ref names (#1520, spec 3061)
- fix(specs): The role policy still opens in three cases, and two reports call a broken policy healthy (#1526, spec 3089)
- fix(toolchain): The Windows job of the full gate is red because one toolchain test needs pytest to load (#1527, spec 3091)
- feat(integrations): Bring back the OpenCode prompt-cache band (#1524, spec 3065)
- feat(proof): Run the full suite in batches on the integration branch and bisect a red batch to the spec that caused it (#1522, spec 3072)
- feat(toolchain): Check outdated and vulnerable dependencies at release instead of through Dependabot pull requests (#1523, spec 3063)
- The portal stops enforcing roles when the local configuration becomes unreadable while it runs (#1514, spec 3068)
- fix(portal): The portal asks again about an open PR once the kept answer passes the retry interval (#1521, spec 3039)
- Bring back the OpenCode band with the Claude 5-hour and weekly usage (#1519, spec 3064)
- A test that depends on the clock turns a loaded machine into a red gate, and one red test costs the whole suite again (#1518, spec 3077)
- chore(plugin): Upgrade the vulnerable dependencies of the OpenCode guard (#1517, spec 3062)
- feat(specs): Release notes, commits and specs come out in the conversation language, not in the declared artifact language (#1515, spec 3060)
- The affected scope selects a test that joins folder and file name, and records why it stays wide (#1512, spec 3073)
- The align points out a target that has a PR check and still closes its specs with a local gate (#1513, spec 3071)
- fix(checks): op-untyped-exit never judges `sys.exit(...)`, the most common way a script exits (#1516, spec 3059)
- fix(specs): Keep three lost signals: unread store config, a stuck test reminder and permissions behind a BOM (#1511, spec 3058)

## 12.2.0

Minor release: the portal gets better at reading, on phones and at permissions, and the checks stop approving what
they could not read and stop flagging what is correct. From this version on, release notes are written in English.

**Before you upgrade.** Run `cq deploy --write` from this version and reopen the agent sessions, OpenCode and the
MCP servers. What changes for existing users:

- **Branch switches in the primary checkout** (3050): with `shared.git.worktreeGuard` on, Claude Code and OpenCode
  now deny the agent a `git switch` or `git checkout` to another existing branch, a tag or a commit, including
  through `--force`, `-B`, `-C` and `--force-create`. The default, integration and release branches, creating a new
  branch, restoring files and anything inside a worktree stay allowed. The key is off by default.
- **OpenCode plugin installed through `uvx`** (3011): a deploy run through `uvx` left the repository without
  `quenching-guard`. The next `cq deploy --write` brings it back, and a source without it is refused with
  `ct-deploy-guard-missing`, writing nothing.
- **`okfValidate.warnAsError` written as text** (3014): a quoted `"true"` in `hooks-config*.json` no longer counts,
  so warnings stop failing the command. A warning names the file and the key; write `true` without quotes.
- **Audit and manifests** (3015, 3016, 3024): a repository may see findings that were always there and went
  unreported, such as workflow permissions written in quotes and manifests that cannot be read.

**Portal** (3027, 3028, 3029, 3030, 3031, 3032): a screen says when a read failed or came back incomplete, instead
of showing old cards as current, and offers a retry. A button the person's role cannot use is hidden, and the screen
says which role can. The Board also groups by person and by complexity, and a spec's position is one number on every
screen. The spec page highlights the next task and the commit of each finished one. The epic graph fits the screen,
its nodes can be reached from the keyboard, and the epic's health states its reason, in the Portfolio too: an epic
past its date now shows as "Atrasado" (late). On phones the menu collapses, and the search says how many results
were left out.

**Spec store** (3020, 3042, 3053, 3055, 3056): two pushes at the same time retry instead of giving up on the first
contention. When an abandoned `.lock` blocks the store, the refusal gives its path, its age and the command that
removes it; quenching never deletes it. A merge strategy that does not exist is refused before it is written. On
Azure Boards, linking an epic to its members uses the relation name `az` accepts.

**Configuration** (3017, 3026, 3038): `cq specs config --fields a,b` returns only the requested fields, which saves
tokens, and says when the file could not be read. `cq config export` refuses a document nested too deeply instead of
crashing.

**Checks** (3013, 3014, 3015, 3016, 3024, 3037, 3043, 3046, 3047): `cq ops registry` and `cq components registry
reindex` refuse a write that would erase a person's text. `cq toolchain doctor` no longer approves a manifest it
could not read. `cq security audit` reads quoted permissions and ignores text inside a script, and `cq security leak
--staged` works with submodules. `cq ops doctor` and `cq proof doctor` stop flagging two correct cases: an exit
through a function annotated `-> int`, and two fixtures that only share a name.

**Worktrees, guards and texts** (3019, 3036, 3041, 3044, 3048): when the repository folder moves, quenching reports
the broken slots and prints the repair command. The OpenCode reminder about pending tests appears only where it
knows when to clear. In the PDF `cq design` generates, two paragraphs no longer run into one. `conclude` no longer
points at a file the target repository does not have.

**Known limits:**

- Linking epics on Azure Boards was tested against a simulated `az`, not a real organization (3042).
- When a lock never leaves the remote, `cq specs new` waits about 30 seconds before it falls back to a provisional
  number (3056).
- If the repository folder is renamed, a repaired slot keeps the old name and is not reused (3048).
- The branch-switch denial also reaches a separate clone kept inside the guarded checkout; keep it outside (3050).
- If `.agents/quenching.json` becomes unreadable while the portal is running, the portal stops enforcing roles until
  the file is fixed; 12.1.0 behaves the same. `cq portal serve` refuses to start over an unreadable file. A fix is
  queued (3068).
- Only a wheel built straight from the checkout is supported; `uv build` without `--wheel` fails (3011).

### Pull requests

- fix(specs): An orphan `.lock` on the `quenching` ref blocked every spec commit, and the refusal gave no way out (#1505, spec 3055)
- fix(specs): The merge record accepted a strategy that does not exist and then could not be corrected (#1506, spec 3053)
- feat(portal): The epic graph fits the screen, any member shows its dependencies, and health states its reason (#1504, spec 3031)
- fix(proof): `pf-loose-fixture` reported a copy when two fixtures only shared a name (#1503, spec 3047)
- fix(ops): `op-untyped-exit` flagged `SystemExit(f())` even when `f` declares it returns `int` (#1502, spec 3046)
- fix(specs): Step 7 of conclude pointed at `generated-listings.md`, which target repositories do not have (#1501, spec 3044)
- fix(components): `registry reindex` replaced a filled trigger with a dash when the description had no quoted phrase (#1500, spec 3043)
- feat(portal): The spec page shows the next task, the commit of each one and what is left to write (#1499, spec 3030)
- fix(specs): On Azure, linking an epic's members passed `az` the internal relation name, which it refuses (#1498, spec 3042)
- fix(design): Two neighbouring paragraphs ran into one in the PDF generated by Typst (#1497, spec 3041)
- fix(git): Slots broke when the repository folder moved, and quenching did not say so (#1495, spec 3048)
- feat(portal): The board leads to the decision queue, groups by person and complexity, and priority is one number (#1496, spec 3029)
- feat(guards): Refuse an agent's branch switch in the primary checkout, where other sessions work (#1494, spec 3050)
- feat(portal): The portal hides a button the person's role cannot use (#1493, spec 3028)
- fix(specs): A simultaneous push to the store gave up on the first contention, as if permission were missing (#1492, spec 3056)
- feat(portal): On phones the menu collapses, and the search says how many results were left out (#1491, spec 3032)
- fix(specs): Asking for a few configuration fields hid that the file could not be read (#1490, spec 3038)
- fix(security): The audit counted text inside a workflow script as a permission (#1488, spec 3037)
- fix(portal): The board says when a read failed or came back incomplete, instead of showing old cards as current (#1489, spec 3027)
- fix(config): `config export` crashed with RecursionError on a deeply nested document (#1487, spec 3026)
- fix(guards): The pending-tests reminder never cleared in a repository with another gate (#1486, spec 3036)
- fix(ops): `ops` ignored a registry of the wrong type, and the audit reported as missing a permission it had listed (#1485, spec 3024)
- perf(specs): Reading the specs configuration returned whole catalogs to callers that need one field (#1483, spec 3017)
- fix(specs): `claim_renew` answered `lost` and no spec flow said what to do (#1484, spec 3020)
- fix(guards): The pending-tests reminder quoted a command the target repository does not have (#1482, spec 3019)
- fix(toolchain): `toolchain doctor` approved a manifest it could not read (#1481, spec 3015)
- fix(security): The audit missed quoted write permissions, and `leak --staged` crashed with submodules (#1480, spec 3016)
- fix(deploy): Installing through `uvx` left the target without the OpenCode `quenching-guard` plugin (#1479, spec 3011)
- fix(ops): `cq ops registry` erased a person's text, and `ops doctor` skipped scripts with a BOM (#1478, spec 3013)
- fix(knowledge): An `ignoreGlobs` written as text silently turned off docs validation (#1477, spec 3014)

## 12.1.0

Release menor: correções. O deploy e o bridge deixam de escrever ou apagar fora do lugar, os guards leem o que
escapava deles, o portal fica rápido num store grande, e o custo das sessões passa a ser contado direito.

**Antes de atualizar.** Rode `cq deploy --write` a partir desta versão e reabra as sessões de agente, o OpenCode
e os servidores MCP. O que muda para quem já usa:

- **Hook do git por um deploy** (2990, 2993): antes desta versão, um repositório com um link malicioso podia
  fazer `cq deploy --write` ou `cq components bridge --write` gravar um script na pasta do git, onde ele roda
  como hook. Não rode os dois com uma versão anterior em repositórios que você não conhece.
- **As suas recusas no OpenCode** (2947, 2954): um deploy ou bootstrap anterior pode ter posto um `allow` por
  cima de um `deny` ou `ask` seu, sem deixar sinal. Confira a ordem em `permission` no `opencode.json` do
  projeto e no config global.
- **Lint mais completo** (2987, 2989, 2991, 3002, 3006): `cq components lint` passa a ler os agentes de
  `.claude/agents/`, as listas YAML, as chaves entre aspas e os arquivos fora de UTF-8. Um repositório pode ver
  erros que já existiam e ninguém apontava.
- **Bloqueio aberto** (2913, 2927, 2931): uma linha `blocked: <motivo>` numa spec passa a segurá-la em `next`,
  no marco, no épico e no arquivamento, até a resposta de uma pessoa (`unblocked: <decisão>`).
- **`cq git pr merge`** (2937, 2969): só responde que mergeou depois de ler o PR como mergeado; um PR na fila de
  merge volta como `queued`. Ele recusa o PR de outra spec, também no Azure DevOps.
- **Custo das sessões** (2982, 2996, 2997): os totais mudam. Os agentes de workflow entram na conta, e o que uma
  sessão retomada copiou é contado uma vez.

**Deploy e bridge** (2948, 2971, 2972, 2979, 2983, 2985, 2988, 2992, 3000, 3001, 3007, 3008): um deploy
interrompido não deixa arquivo cortado, e o seguinte conclui. Nenhum dos dois grava através de um link que sai
do repositório, apaga a skill da pessoa ou sobrescreve um arquivo que não gerou. Uma configuração que não se
consegue ler é apontada pelo caminho, e nada é gravado por cima dela. Rodar um script Python de uma skill não
trava mais os dois, e uma rule com a lista de `paths:` sem recuo não bloqueia mais o deploy.

**Guards** (2922, 2926, 2959, 2976, 2980): o Claude Code e o OpenCode reconhecem o checkout primário e as
worktrees em mais formas, e leem o comando rodado por `/usr/bin/env`, `sudo`, `nohup` e afins como a forma
direta. Nada que era negado ficou permitido.

**Portal** (2919, 2941, 2942, 2960, 2970, 2973, 2994): numa cópia com 320 specs abertas, o Início passou de 11,0
s para 0,8 s; em outra, com 1.226 specs, abrir o portal até o Board passou de 171,9 s para cerca de 6 s. O botão
"Atualizar" substitui o ciclo de 30 s. Aprovar ou gravar é recusado quando a tela não mostra mais o que está no
store, e reenviar um formulário não duplica a spec.

**Specs** (2892, 2911, 2924, 2928, 2932, 2933, 2934, 2939, 2940, 2943, 2945, 2961, 2962): o número de uma spec
nova é reservado no remoto, e duas máquinas não recebem o mesmo id. `specs migrate` diz antes o que não pode
mover e lista o que criou se falhar. `shared.denylistFile` dá a cada repositório a sua lista privada de termos,
lida pelo store e pelo `cq security leak`. Um clone de rascunho dentro do checkout não grava mais no store de
fora.

**Worktrees e branches** (2935, 2951, 2952, 2953, 2956, 2957, 2974, 2975, 2981): `shared.worktreeSlots.location:
inside` põe as vagas em `.worktrees/`, dentro do repositório. Estar na branch de outra spec não conta mais como
isolamento, e uma vaga nunca troca de commit quando nada mais o guarda.

**Release e configuração** (2977, 2978): `cq git release tag` recusa quando um fragmento novo de `changelog.d/`
falta na entrada, salvo com `--allow-missing-fragments`, e `cq config set` recusa sem gravar quando o caminho da
chave passa por algo que não é objeto.

**Medição e provas** (2897, 2904, 2984, 2986, 2995, 2998): o custo reconhece o Opus 5.6 e o Sonnet 5.6. Uma
mudança de 100 linhas ou mais só é aceita depois de sondas de comportamento. `cq proof` não grava um piso de
cobertura errado nem altera o README fora do bloco gerado, e um comentário no workflow não conta como portão de
testes.

**Menos tokens e menos espera** (2914, 2946, 2967, 2968): a lista de ferramentas do servidor MCP cai de 21.662
para 15.612 caracteres no conjunto básico, a leitura da configuração cai de 53 para 19 ms, e um servidor já
aberto passa a responder pelo código novo depois de um deploy.

**Segurança** (2898, 2899, 2929, 2930): a revisão de PR trata o texto dos comentários como dado, `cq security
status` avisa quando a configuração libera um interpretador inteiro, e o `cq git audit` lista o que o OpenCode
executa ou autoriza.

**Textos das skills** (3003, 3004, 3005, 3009, 3010): dizem o que o código faz, e um teste recusa um código de
erro que nada emite.

**Limites conhecidos:**

- `cq components session cost`: a cópia de uma sessão cortada no meio de uma mensagem pode ser atribuída à sessão
  errada (2982, 2997).
- `cq deploy` corta no ` #` um caminho sem aspas de uma rule, também dentro de chaves (`{a, #b}/**`). Ponha o
  caminho entre aspas (3008).

### Pull requests

- fix(plugin): Rodar um script Python de uma skill já não trava o bridge nem o deploy (#1471, spec 3007)
- fix(delivery): O align de delivery cita o código delivery-generated-stale, que nenhum verificador emite (#1474, spec 3010)
- fix(deploy): Uma lista YAML sem recuo em paths: de uma rule bloqueia o cq deploy inteiro, e em sources: vira aviso falso (#1472, spec 3008)
- perf(portal): abrir o Board em até 10 s na primeira leitura de um store grande (#1468, spec 2994)
- fix(specs): Textos citam códigos e campos que o código não tem, e o construtor é orientado a ignorar a resposta que a pessoa deu no chat (#1473, spec 3009)
- fix(frontmatter): Uma chave entre aspas no frontmatter ("allowed-tools") fica invisível para o lint e para o router (#1470, spec 3006)
- cq deploy apaga a skill da pessoa quando .claude/skills é um link para .agents/skills (#1465, spec 2993)
- fix(specs): os modelos instalados mandam a tarefa para /quenching-specs create e saem as sobras das specs 3003 e 3004 (#1469, spec 3005)
- fix(frontmatter): O leitor de frontmatter perde itens de listas YAML comuns, e um Bash sem escopo passa pelo lint (#1464, spec 3002)
- fix(specs): a migração deixa as tarefas onde estão e a frente aberta é lida por todas as páginas (#1467, spec 3004)
- fix(skills): Sete instruções das skills mandam fazer o que o código não faz, e a revisão do autopilot olha a branch errada (#1466, spec 3003)
- fix(session): session cache --inflow conta duas vezes o que uma sessão retomada ou bifurcada copiou (#1462, spec 2997)
- fix(bootstrap): O bootstrap libera acesso no OpenCode mesmo quando não conseguiu ler o arquivo em que a pessoa o negou (#1463, spec 3000)
- fix(deploy): O deploy deixa por um instante uma cópia legível por outros usuários de uma configuração privada (#1461, spec 3001)
- fix(opensource): cq opensource diz que está limpo com uma lista salva com BOM e ignora o CODEOWNERS que a pessoa já tem (#1458, spec 2995)
- fix(components): O components bridge apaga e grava fora de .claude/skills quando o manifesto ou um link aponta para fora (#1454, spec 2990)
- fix(components): As permissões de um comando escritas em lista escapam do lint e quebram a migração (#1460, spec 2991)
- fix(session): session cache --inflow --since filtra por registro nas sessões do Claude (#1457, spec 2996)
- fix(plugin): session digest imprime inteiro o argumento de um comando, mesmo com --max-quote (#1459, spec 2998)
- O doctor --access manda rodar o bootstrap por uma regra que a própria pessoa negou (#1433, spec 2971)
- fix(access): cq doctor quebra quando um arquivo de configuração do cliente não está em UTF-8 (#1456, spec 2992)
- fix(components): o lint lê o corpo dos agentes numa superfície `.agents/` (#1455, spec 2989)
- fix(design): o cq design não sobrescreve arquivo escrito à mão nem apaga componentes no import (#1449, spec 2983)
- Denylist privada por repositório, não só por máquina (#1439, spec 2962)
- fix(git): não perder nem repetir mudanças nas notas do release (#1444, spec 2977)
- fix(session): A medição de custo das sessões deixa agentes de fora, conta pedidos duas vezes e erra preço (#1453, spec 2982)
- fix(components): O components lint aprova arquivo que não leu, e o hook de teste não reconhece nome com acento (#1451, spec 2987)
- fix(plugin): um comentário no workflow não conta como portão de testes na CI (#1447, spec 2984)
- fix(deploy): O cq deploy --remove quebra num __pycache__ que é link e sugere um passo que impede a remoção (#1452, spec 2988)
- fix(proof): O cq proof grava piso de cobertura errado e altera o README da pessoa fora do bloco gerado (#1450, spec 2986)
- fix(deploy): O deploy interrompido culpa a pessoa, e a trava contra voltar de versão nunca dispara (#1425, spec 2948)
- fix(components): O components bridge apaga um arquivo que a pessoa pôs na pasta gerada, e o components read quebra fora de UTF-8 (#1448, spec 2985)
- fix(git): cq git specs grava na marcação da branch um id que não é número (#1446, spec 2981)
- fix(guard): O guard deixa passar o git push chamado por /usr/bin/env ou /usr/bin/sudo (#1445, spec 2980)
- fix(config): O cq config set apaga um valor da pessoa, fecha a leitura do arquivo e quebra com texto que não é UTF-8 (#1443, spec 2978)
- fix(deploy): O deploy --remove quebra no meio quando a pasta de skills é um link dentro do alvo (#1442, spec 2979)
- fix(guard): O guard não vê o git clean -ff chamado por /usr/bin/env ou /usr/bin/sudo (#1440, spec 2976)
- fix(toolchain): O aviso de pacote que leva os slots não vê sdists que empacotam o .env, e acusa quem já excluiu pelo .gitignore (#1441, spec 2975)
- fix(git): Retomar uma spec empilhada é recusado, em vez de devolver o slot que ela já tem (#1438, spec 2974)
- fix(deploy): O deploy segue um link simbólico e grava num arquivo fora do repositório (#1437, spec 2972)
- Um clone de rascunho dentro do repositório grava specs no store real (#1434, spec 2961)
- Os testes leem a configuração do usuário e falham na máquina que mudou o lugar dos slots (#1422, spec 2958)
- fix(portal): No portal, uma nota recusada apaga o texto digitado, e o Gantt e o épico mostram dado errado (#1436, spec 2973)
- feat(toolchain): O alinhamento não aponta pacote que leva os slots internos (#1429, spec 2953)
- A tela de configuração do portal grava o valor da prévia, e não o que está no campo (#1435, spec 2970)
- O git clean -ff ainda apaga slots com o diretório do git separado ou com o comando embrulhado (#1426, spec 2959)
- fix(git): 2969 Recusar no merge do Azure o PR de outra spec e de outro repositório (#1432, spec 2969)
- perf(mcp): As ferramentas MCP agrupadas repetem cada verbo três vezes, e todo agente paga isso em todo turno (#1431, spec 2967)
- O spec-runner recarrega o router inteiro a cada fluxo, quando uma carga basta (#1430, spec 2968)
- fix(portal): reenviar um formulário de criação não cria uma segunda spec (2960) (#1428, spec 2960)
- fix(git): Retomar uma spec já registrada pega o slot sem conferir dependências e com a trava sem o id (#1427, spec 2957)
- A simulação do specs migrate aprova o que a gravação recusa ou deixa pela metade (#1423, spec 2940)
- fix(plugin): o bootstrap por usuário não troca um deny ou ask do OpenCode por allow (2954) (#1424, spec 2954)
- O CI da develop não escolhe o teste que varre a pasta de testes, e a develop fica vermelha com o CI verde (#1421, spec 2950)
- fix(tests): O test_access falha quando o TMPDIR fica dentro do HOME (#1420, spec 2955)
- perf(portal): Navegar no portal de specs sem travar e atualizar só quando a pessoa pedir (#1391, spec 2919)
- perf(specs): Os testes mais lentos do gate gastam minutos recalculando a mesma leitura (#1392, spec 2914)
- fix(deploy): O deploy anula um deny que a pessoa escreveu no opencode.json (#1417, spec 2947)
- fix(guard): No OpenCode, o gitDir do guard erra o gitdir absoluto e a worktree ligada fica sem branch e sem marcador (#1399, spec 2926)
- fix(portal): Uma captura recusada no portal deixa a spec criada, e corrigir o texto cria outra (#1418, spec 2942)
- fix(git): O acquire reaproveita um slot livre com commit órfão e o trabalho se perde (#1419, spec 2956)
- O passo 3 do /quenching-git branch trata o checkout primário em branch de outra spec como já isolado (#1404, spec 2935)
- fix(mcp): Um servidor MCP mais velho que a instalação grava pelas regras antigas e não avisa ninguém (#1416, spec 2946)
- fix(specs): O push não diz nada quando não consegue retirar o ref pendente, e o portal segue mostrando escrita não enviada sem motivo (#1412, spec 2945)
- fix(specs): O specs migrate declara igual uma cópia velha, some com o lado remoto de um conflito e se perde quando é interrompido (#1411, spec 2939)
- fix(agents): No OpenCode, o comando em segundo plano também morre aos 600 s, e o worker segue a instrução e perde o gate (#1413, spec 2944)
- fix(git): A limpeza do bootstrap apaga arquivos versionados e impede a retirada do slot (#1415, spec 2952)
- feat(plugin): Slots de worktree dentro do repositório, em .worktrees (#1414, spec 2951)
- fix(portal): O teste do envio do portal falhou uma vez com o remoto sem o texto, e a falha não diz por quê (#1410, spec 2936)
- fix(portal): Aprovar no portal carimba um texto que a pessoa não viu, e uma página velha sobrescreve o esforço e a configuração de outra (#1407, spec 2941)
- fix(git): o merge de PR só diz mergeado o PR da spec, deste repositório, lido como mergeado (#1406, spec 2937)
- fix(specs): section_write aceita um verify com pipe que o commit da task recusa depois, com a spec aprovada já congelada (#1409, spec 2943)
- fix(specs): A criação de spec não tem limite de tempo total, e o aviso de id provisório se contradiz (#1405, spec 2932)
- O verbo task do MCP não tem add-files, que o contrato do worker manda usar (#1408, spec 2938)
- fix(git): O audit não lista em grants o que o OpenCode executa ou autoriza fora de .opencode/plugins (#1402, spec 2930)
- fix(specs): A simulação do reconcile promete arquivar uma spec que a execução recusa (#1403, spec 2933)
- fix(git): Avisar interpretador liberado em mais duas formas e reconhecer a cópia do guard do OpenCode no audit (#1398, spec 2929)
- fix(specs): Os textos de conclusão ainda dizem que toda spec mergeada é arquivada (#1401, spec 2931)
- Criar uma spec reserva só o número no remoto e deixa o texto para o envio (#1397, spec 2928)
- fix(specs): Um bloqueio aberto ainda escapa pela rodada de marco, pelo arquivamento e por três telas do portal (#1400, spec 2927)
- fix(guard): O ponteiro do guard no OpenCode manda o subagente construir a spec do checkout primário (#1396, spec 2922)
- fix(specs): O verbo title muda o frontmatter e deixa o H1 da spec com o título antigo (#1393, spec 2924)
- fix(tests): Troca feita em setUpModule com addModuleCleanup vaza para os testes seguintes no pytest (#1394, spec 2925)
- fix(components): O summary.json do run_evals não conta os tokens dos subagentes, e o teto de gasto de uma medição sai subestimado (#1395, spec 2923)
- perf(ci): Dividir a suíte do Gate light em partes paralelas na CI (#1388, spec 2915)
- Medir no Sonnet se as proibições críticas funcionam melhor como instrução direta (#1390, spec 2906)
- feat(agents): Sondas de comportamento no spec-verifier antes do merge nas specs com 100 linhas ou mais (#1389, spec 2904)
- fix(specs): Uma construção que para esperando uma pessoa não aparece no que espera por alguém, e a próxima rodada a oferece de novo (#1385, spec 2913)
- fix(evals): No host, o braço sem skill dos evals lê o quenching instalado na máquina (#1387, spec 2918)
- fix(specs): specs artifact write mascara caminho do projeto no texto gravado sem avisar (#1384, spec 2911)
- Medir as skills de specs no Sonnet, o modelo que constrói, com e sem a skill (#1386, spec 2902)
- Duas máquinas com spec ainda não enviada recebem o mesmo id, e a reserva de uma recusa a da outra (#1380, spec 2892)
- docs(plugin): Medir quanto cada agente auxiliar custa e muda dentro de uma spec (#1383, spec 2907)
- Conferir se o orçamento de 150 mil tokens do condutor ainda ajuda (#1382, spec 2908)
- A auditoria de permissões aceita o interpretador Python inteiro liberado, e não sabemos o que o auto mode faz com isso (#1378, spec 2899)
- Medir as quatro promessas do quenching a um time: consistência, assertividade, documentação e piso com modelo mais fraco (#1381, spec 2903)
- Sessões em Opus 5.6 e Sonnet 5.6 saem sem preço no custo de sessão (#1376, spec 2897)
- fix(specs): Em branch fix/ ou feat/ o assunto que o conclude manda usar é recusado pelo commit-msg (#1379, spec 2894)
- fix(quenching-git): O pr-review não diz que o comentário do PR é dado, e não instrução (#1375, spec 2898)
- O runner de evals repete as rodadas, mostra a dispersão e separa falha de execução de resposta errada (#1377, spec 2901)
- feat(agents): Toda pendência deixada para o humano traz recomendação e o próximo passo pronto, também fora dos fluxos de specs (#1374, spec 2909)

## 12.0.0

Release maior: agentes e PO passam a trocar notas, o esforço e os objetivos entram no dia a dia, o projeto ganha
etapas humanas, e o que só uma pessoa decide (enviar, apagar, aprovar) deixa de passar por um agente sem ela.

**Antes de atualizar.** Atualize todos os clones de um projeto juntos, e reinicie as sessões de
agente e os servidores MCP abertos. O que muda para quem já usa:

- **`git push` e exclusão de branch** (2872): o `guard-shell` e o `opencode-guard` decidem antes de rodar. Perguntam
  no terminal interativo do Claude Code e negam onde ninguém responde (bypass, auto, headless,
  subagente, OpenCode), apontando o fluxo a carregar. `cq git push` recusa a branch principal e a
  base, salvo com `shared.git.protectBranches: false` ou quando o remoto ainda não tem a branch. O
  aviso de `git commit -a` sai.
- **Release por um agente** (2872, 2891): o envio exige o aceite de uma pessoa naquele momento. Sem ele, o
  agente entrega o comando pronto e retoma depois que a pessoa o rodar.
- **Aprovação** (2880, 2886): um agente não grava mais a aprovação de uma pessoa, nem pela CLI nem por um
  portal que ele abriu. Para aprovar no portal, abra-o no seu próprio terminal.
- **Limpeza de branches** (2872): um pedido em linguagem comum roda o fluxo `cleanup`, que só apaga o que
  está mesclado e nunca força.
- **Migração do store para um tracker** (2862): conta o que o GitHub ou o Azure não guarda e recusa sem
  `--accept-loss`; `--to git` não apaga mais chaves nem entradas do branch.
- **Composição** (2780, 2844, 2860): um épico ou feature só está completo quando nada abaixo dele está vivo, ausente ou
  ilegível, em qualquer nível, e um épico sem membros não é concluído. Specs abandonadas saem das
  contas em toda parte.
- **`session cost`** (2874, 2877): responde `null` com `overBudgetReason`, em vez de uma lista vazia, quando
  nenhum pico foi comparado com um orçamento.
- **MCP** (2766): leituras grandes saem encurtadas, com `rest` listando as chamadas que trazem o que falta.
  A CLI não encurta nada.
- **Changelog** (2895): `release tag` e `cq specs release` recusam uma entrada sem corpo.

**Notas entre agentes e PO** (2792, 2793, 2794, 2795, 2873): `cq specs note` e `notes` guardam notas curtas e públicas
sobre uma spec, um marco ou um projeto. Os agentes escrevem uma só quando ela muda o que a pessoa
decidiria, e uma gravação que põe um marco com data em risco devolve a chamada pronta. `po news`
revisa o que é novo de uma vez, e a tela Revisão do portal faz o mesmo. A falta de uma nota não quer
dizer que o marco está seguro.

**Etapas humanas** (2889): `cq specs step-set` e `steps` registram o que não é desenvolvimento, com responsável, data e o
que libera. A spec que depende de uma etapa espera por ela em `next`, na reserva e no worktree, e a
etapa entra no cronograma e no projeto. O agente propõe; confirmar, concluir e dispensar são de uma
pessoa. Uma construção com reserva viva continua, e um clone em versão anterior não respeita a espera.

**Objetivos** (2797, 2798, 2893): concluir uma spec registra a contribuição dela para cada resultado-chave, medida ou
estimada, com evidência, e a ferramenta lembra o agente quando ela falta. O painel OKRs mostra as
specs por trás de cada número.

**Esforço** (2801, 2802, 2803, 2856, 2887): `cq specs effort` estima o tempo do agente pelas specs já medidas, com a faixa
e a base. A atenção humana ganha um teto automático pelo número de tasks, que não é gravado nem
somado. Marcos, projetos e épicos mostram os totais em separado, e `cq specs waiting` lista o que
espera por cada pessoa.

**Previsão** (2791): `cq specs forecast --what-if` simula um marco novo, uma troca de ordem ou de data, ou mais specs, sem
gravar nada.

**Portal** (2790, 2795, 2798, 2803, 2876): telas Projeto, Revisão e OKRs, a fila como visão inicial do Board, a ordem dos marcos por
arrasto e a visão Esperando. O que se grava chega ao remoto em segundo plano, sem pedir senha, e um
envio que falha deixa a gravação no clone com o motivo na tela.

**Conflito no envio** (2888): a recusa lista o documento e os anexos que `cq specs push --drop` apagaria, com o comando
que recupera cada um. Salve antes: o `git gc` pode apagar o que foi descartado.

**Release** (2765, 2824, 2891, 2895): `cq git release status` pergunta ao `gh` antes de dar o GitHub Release por publicado e
aponta o passo pendente. A receita de um back-merge em conflito passa pela janela quando se prova, e
uma tag de outro repositório não trava o fluxo.

**Fechamento pela CI** (2811): onde o repositório nomeia o check que roda o gate, a conclusão de uma spec se apoia nele,
e só um `pass` conta.

**Pastas de build** (2675): `cq git builds` lista as de `shared.buildDirs` e só apaga as que a pessoa confirmar.

**CLI e MCP** (2842, 2865, 2866, 2867, 2869, 2870, 2871): argumentos e verbos com uma leitura só são aceitos, e as recusas trazem a chamada
que resolve; `task --add-files` acrescenta arquivos a uma task aberta; e uma reserva recusada por um
hook diz qual regra a barrou.

**Segredos e e-mails** (2845, 2847, 2854, 2863, 2881, 2885): mais formatos de chave e de senha saem mascarados, e os textos
que ficam públicos recusam e-mail.

**Gate deste repositório** (2850, 2853, 2858, 2864, 2884): a CI leve roda sem as refs do `origin`, todo arquivo de teste roda
seus casos quando chamado sozinho, e um comando sugerido sem aspas ou inexistente é recusado nos
formatos que a checagem lê.

**Limites conhecidos:**

- As proteções do shell evitam engano, não intenção: `find -exec`, `ssh`, aliases e afins passam, um
  comando de megabytes estoura o prazo do hook, e um agente que apague os próprios marcadores
  conta como pessoa (2872, 2886).
- Um arquivo de etapa ilegível não segura nada: a reserva e as leituras avisam, mas as telas do
  portal não (2889).
- `cq specs push --drop` numa spec sem conflito descarta o que está pendente e só lista depois (2888).
- Duas máquinas com specs ainda não enviadas podem receber o mesmo id; o envio recusa, sem
  sobrescrever (2892).
- Ligar specs em lote a um marco em risco não sugere a nota ao PO (2873).

### Pull requests

- feat(specs): Registrar no projeto as etapas que não são desenvolvimento, com responsável, data e dependência (#1367, spec 2889)
- Uma tag de versão local que não é release deste repositório trava o fluxo de release (#1368, spec 2895)
- O conclude pula a contribuição aos OKRs em parte das execuções, sem avisar (#1366, spec 2893)
- Depois que uma pessoa envia o release recusado a um agente, o GitHub Release e o back-merge se perdem (#1365, spec 2891)
- Teste sem unittest.main roda zero casos quando o verify o chama pelo caminho (#1359, spec 2884)
- fix(specs): Achados da revisão geral, parte 3: a dica de nota perde o root, cita spec abandonada, e status discorda de promote (#1364, spec 2890)
- 2872: pedir confirmação antes de git push e de apagar branch (#1351, spec 2872)
- A CLI dentro de um agente grava a aprovação de uma spec como se fosse de uma pessoa (#1361, spec 2886)
- Mostrar a atenção humana de cada spec sem pedir nada a ninguém (#1363, spec 2887)
- 2885: sobras dos verifiers da rodada 17, parte 5 (#1360, spec 2885)
- O caminho sugerido para um conflito no envio (--drop) apaga um anexo pendente sem avisar (#1362, spec 2888)
- Achados da revisão geral, parte 2: show encurtado perde texto, create guarda o aviso de corte e waiting discorda de notes (#1358, spec 2883)
- Os agentes não deixam a nota ao PO quando um marco está em risco (#1346, spec 2873)
- O portal grava no store e a escrita não chega ao remoto até alguém rodar push (#1354, spec 2876)
- sobras dos verifiers da rodada 17, parte 3 (#1352, spec 2878)
- Portal rodado por um agente aprova spec como se fosse uma pessoa (#1357, spec 2880)
- O digest de sessão conta como chamada cq o texto de um heredoc (#1356, spec 2879)
- Sobras dos verifiers da rodada 17, parte 4: nota do avaliador, tokens na máscara e respostas ok sem efeito (#1355, spec 2881)
- Portal: esforço do agente e humano, estimado contra real (#1353, spec 2803)
- Ler uma seção da spec pelo MCP falha quando o agente usa show, read ou section_read (#1350, spec 2866)
- fix(specs): A reserva recusada pelo hook pre-push diz só failed to push some refs e esconde a causa (#1339, spec 2869)
- Avaliações: rodar no host quando faltar o contêiner e escolher o avaliador por projeto (#1338, spec 2864)
- o MCP aceita argumentos de intenção única (#1340, spec 2865)
- Usar o esforço nos totais, na fila por pessoa e no WSJF (#1332, spec 2802)
- No Claude Code, agente com orçamento e sem pico medido é lido como dentro do orçamento (#1349, spec 2877)
- Migrar para GitHub ou Azure perde notas e contribuições sem avisar, e a pergunta de um marco removido nunca fecha (#1333, spec 2862)
- Verbo add-files para o files: de task aprovada (#1342, spec 2867)
- Sobras pequenas dos verifiers da rodada 17, parte 2 (#1348, spec 2875)
- Portal: tela de revisão com notas não lidas e encaixe em lote (#1345, spec 2795)
- pr_create devolve o erro cru do GitHub quando o branch ainda não está no remoto (#1344, spec 2871)
- No OpenCode o overBudget vazio do session_cost é lido como BUDGET: within sem nada ter sido medido (#1347, spec 2874)
- Um épico com story aberta sob feature abandonada aparece completo e pode ser encerrado como entregue (#1336, spec 2860)
- git audit recusa HEAD e exige o branch que o worktree já informa (#1341, spec 2870)
- No OpenCode o orquestrador nunca mede o próprio custo: a instrução passa self_marker, que session_cost recusa (#1343, spec 2868)
- Portal: painel de OKRs com as specs que contribuem (#1331, spec 2798)
- O teste de tempo da regra de e-mail falha quando o servidor da CI está carregado (#1335, spec 2863)
- Totais de OKR contam specs abandonadas, e gravações pelo MCP saem no nome de uma pessoa (#1334, spec 2861)
- O passo da CI que apaga as refs de origin não confere se elas saíram (#1337, spec 2858)
- Reduzir os retornos do cq acima de 10 mil caracteres e refazer a medição da decisão 0025 (#1322, spec 2766)
- Revisão do PO: o que é novo desde a última vez (#1327, spec 2794)
- Sobras pequenas dos verifiers da rodada 17 (#1328, spec 2855)
- fix(git): Limpeza apaga o clone de um worktree travado e ausente, e pontas soltas das notas ao PO (#1330, spec 2857)
- agent_time não atribui à spec a sessão do worker que a construiu (#1329, spec 2856)
- Estimar pelo histórico medido, sem perguntar ao agente quanto demora (#1326, spec 2801)
- A conclusão da spec registra a contribuição para os OKRs (#1319, spec 2797)
- feat(git): Cleanup covers builds and other leftovers, not only git (#1318, spec 2675)
- feat(specs): Agentes deixam ao PO o contexto que já têm da spec (#1325, spec 2793)
- fix(release): O {id} do release não é trocado em specs.release.run nem nos comandos da janela (#1324, spec 2824)
- A regra de e-mail em texto livre deixa passar um endereço colado a um número e recusa versões como 18.x (#1323, spec 2854)
- Gantt, Marcos e status ainda divergem do Portfólio sobre specs abandonadas (#1307, spec 2844)
- validate não avisa o verify com pipe em `grep -q`, que sai 141 sob pipefail (#1321, spec 2852)
- test_quenching_mcp_coverage falha de forma intermitente no CI dizendo que git_stale não tem o parâmetro remote (#1320, spec 2853)
- Canal de notas entre agentes e PO, com leitura por pessoa (#1313, spec 2792)
- As regras dos fluxos não chegam ao modelo quando o pedido não carrega o skill (#1314, spec 2628)
- Portal: gestão de marcos pela liderança e tela do projeto (#1312, spec 2790)
- fix(git): O PR da receita de um back-merge em conflito é retido pela janela do release, que só fecha depois do back-merge (#1316, spec 2765)
- Tirar do desenvolvimento do quenching o que resta do store em GitHub Issues (#1317, spec 2093)
- feat(specs): o gate de fechamento da spec roda na CI do PR (#1304, spec 2811)
- O autopilot encerra qualquer épico com os membros terminados (#1315, spec 2780)
- A máscara de segredos esconde da varredura uma credencial de URL com password: no usuário (#1306, spec 2847)
- task --reason e discover --text publicam e-mail sem aviso (#1305, spec 2845)
- Achados não bloqueadores da revisão da 11.0.0: NO_FETCH pula a política de papéis, e quatro menores (#1310, spec 2848)
- Chave specs.milestones retirada por outro clone volta com uma leitura antiga (#1308, spec 2846)
- Simular uma demanda ou mudança de marco antes de gravar (#1311, spec 2791)
- A cobertura MCP não confere as chamadas de escrita citadas nas skills nem o --remote do worktree (#1309, spec 2842)
- A CI leve faz checkout completo e não vê teste que depende das refs do checkout, que só quebra no promote (#1303, spec 2850)
- Isentar changelog.d da checagem de citação de comandos, como o CHANGELOG já é (#1302, spec 2810)

## 11.0.0

Release maior: marcos, objetivos e projetos passam a viver no store e a ordenar o trabalho, e várias respostas que
davam um palpite quando não conseguiam ler passam a recusar e a dizer por quê.

**Antes de atualizar.** Atualize todos os clones de um projeto juntos, e reinicie as sessões de
agente e os servidores MCP abertos (2826). O que muda para quem já usa:

- **Marcos** (2787, 2773): são elementos do store. Os declarados em `specs.milestones` continuam lidos
  e migram na primeira edição; a partir daí um clone no 10.0.0 deixa de vê-los. `milestone-set` com o
  remoto inacessível recusa, em vez de deixar a escrita pendente.
- **Fila** (2789): o número `tier` do contrato `management/v1` muda de sentido mesmo sem nenhum marco:
  2 é a spec em um marco, 3 é WSJF sem marco, 4 é intangível. Quem lê o número precisa se ajustar.
- **Fluxo de git ilegível** (2815, 2833): `integrationBranch` ou `releaseBranch` que não é texto e
  `promotion` diferente de `merge` e `selective` são recusados, em vez de lidos como o padrão, e as
  guardas negam o PR para a primária até a chave ser corrigida e `cq deploy --write` rodar.
- **Configuração** (2783, 2833): `cq config check` recusa chave repetida, e `cq deploy` recusa
  (`ct-deploy-config`) uma configuração que existe e não se lê.
- **Worktrees** (2832, 2835): `release --path` recusa o slot que outra sessão viva segura; diga o
  que quer soltar com `--spec` ou `--branch`, ou use `--force`.
- **Permissões** (2831, 2839): um clone que não conseguiu ler a política de papéis recusa a gravação
  protegida (`sp-role-policy-unread`), em vez de seguir como se não houvesse política.
- **Só leitura** (2830): `QUENCHING_SPECS_READ_ONLY=1` vale também para o store git, e os verbos que
  agem e carimbam depois recusam antes de agir.
- **MCP** (2751, 2763): uma leitura com achados não responde mais como erro (`isError`); `move` e
  `autonomous` recusam o que não é booleano.
- **Previsão de épico** (2788): `forecast --epic` conta as stories do escopo do épico, com as
  dependências; uma feature entra pelas suas stories, e um épico declarado sem membro local conta um
  item. Quem só está ligado pela chave antiga `epic:` sai da conta: ligue em `## Tasks` (o `doctor`
  aponta `sp-epic-key-deprecated`).
- **Sem fetch** (2774): `QUENCHING_SPECS_NO_FETCH=1` vale também para o portal, que deixa de renovar o
  store sozinho.
- **Tipos** (2757): `epic` deixa de ser aceito como tipo em spec nova.

**Marcos, objetivos e projetos** (épico 2786; 2775, 2787, 2788, 2789, 2796, 2818, 2825, 2841): `cq specs
milestone-set` guarda motivo, texto e histórico, `milestone-order` faz a ordem dos marcos dirigir a
fila, com as dependências na frente, e `milestones <id>` lista o que o impede. `cq specs okr-set` e
`okrs` registram objetivos com resultados-chave de medida ou de participação, e `project-set` e
`projects` juntam épicos, features, marcos e specs num projeto, com o escopo calculado; `list`,
`rank` e `forecast` aceitam `--project`. Dois clones que editam o mesmo elemento não perdem nada em
silêncio: a resposta traz `discarded` e `replaced`, e o histórico guarda o que saiu. A ordem dos
marcos só existe no store git.

**Execução por escopo** (2759): `cq specs next`, `orchestrate` e `autopilot` aceitam feature, épico e
marco (`--milestone <id>`). Entra só o que está aprovado, e o que fica de fora sai com o motivo.

**Esforço e tempo** (2799, 2800, 2822, 2843): `cq specs agent-time` mede o tempo ativo do agente por
spec, e `cq specs effort` registra os minutos do agente e a atenção humana em campos que nunca se
somam. A previsão de datas não os usa. O motivo escrito em `effort --why` fica público onde o store
é, e recusa e-mail.

**Portal** (2757, 2760, 2769, 2774, 2777, 2778, 2814, 2840): a tela Marcos, o Gantt por marco,
épico, time e carga, o board agrupável, os selos de nível e tipo e as escritas de marco, épico e
feature. Concluída é a spec entregue agora, uma abandonada sai das contas, e um release não conta
como story. O membro de outro repositório de um épico acompanha o store dele enquanto o portal está
em uso.

**Leitura que falhou é dita** (2818, 2819, 2825, 2831, 2834, 2839): toda resposta JSON de `cq specs` e a
API do portal trazem `storeRead` quando o store não pôde ser lido, um elemento ilegível é nomeado sem
esvaziar a lista, e o aviso sai quando o remoto volta.

**Release e promoção** (2764, 2772, 2776, 2779, 2785, 2816): sob `promotion: selective`, patch igual
não prova mais que uma spec foi promovida; ela aparece em dúvida, com os comandos que a resolvem,
inclusive quando a cópia trouxe só parte do commit. Um promote revertido deixa de passar por
concluído, `release status` não encerra um release que não terminou, e `cq git release draft` junta
os fragmentos de `changelog.d/`, que acabam com os conflitos no `CHANGELOG.md`.

**Mensagens de erro** (2836): tokens, senhas e PATs nomeados saem ocultos também no que o git, o `gh` e
o `az` devolvem, e o caminho do home é abreviado.

**Git e worktrees** (2708, 2750, 2768, 2770, 2832, 2835): `shared.git.branchNaming: semantic` nomeia
branch, commit e PR pelo tipo da spec; `cq git commit --spec --task` grava o commit e marca a task
numa chamada, e `--renew` renova a reserva; retomar uma branch já registrada não é mais erro.

**CLI e MCP** (2743, 2747, 2748, 2749, 2752, 2763, 2771, 2817, 2826): o `cq` aceita as formas que os
agentes tentam, um erro de uso mostra só o verbo chamado, `specs status --fields` devolve o que foi
pedido, e as tools aceitam argumento que chega como string. Uma variável do git herdada não vence
mais o `root` da chamada.

**Azure DevOps** (2806, 2807, 2820): a pipeline é reconhecida pelo conteúdo, em qualquer pasta, com
os templates que inclui; o preflight avisa quando a branch de integração não tem build policy; e o
`delivery` para de acusar o que o Azure já dá por padrão.

**Execução das specs** (2742, 2784, 2808, 2809, 2823): os fluxos perdem as frases que se
contradiziam, `validate` avisa a task de gate sem caminhos, e a cadeia de tasks trocadas é seguida
até a viva.

**Gate deste repositório** (2754, 2783, 2804, 2812, 2813, 2821, 2827, 2828, 2837, 2849): a seleção afetada
enxerga leitores que escapavam, os gates que esperam são atendidos por ordem de chegada e tomam no
máximo metade dos slots, cada push do `develop` tem a sua CI, e `cq specs status` carrega 26 módulos
a menos.

**Correções** (2782, 2805): `cq specs list` responde sobre um cache gravado por código anterior, e um
`cq mcp` de vida longa não deixa mais o seu cache antigo passar por atual.

**Limites conhecidos**, a corrigir depois desta versão:

- `QUENCHING_SPECS_NO_FETCH=1` num clone que nunca baixou o store grava sem ler a política de papéis,
  como na 10.0.0 (2848).
- Promoção seletiva: uma cópia que resolveu conflitos pode aparecer em dúvida mesmo inteira; o comando
  impresso resolve. Um movimento feito por dois commits e perdido na cópia que os junta não é visto (2776).
- Portal: quando o store de outro repositório para de responder, os membros dele no épico aparecem
  como "Sem spec" (2848), e uma feature abandonada com stories vivas dá números diferentes no Gantt e
  no Portfólio (2844). Projetos ainda não têm tela (2790).
- `task --reason` e `discover --text` gravam um e-mail sem avisar que o texto fica público onde o
  store é (2845).
- O PR da receita de um back-merge em conflito é retido pela janela, que só fecha depois dele (2765).

### Pull requests

- Dois testes de record branch dependem de origin/develop no checkout e derrubam a CI do promote (#1300, spec 2849)
- Projeto: reunir épicos, marcos e specs num elemento do store (#1298, spec 2788)
- O portal acompanha o membro de outro repositório de um épico (2774) (#1292, spec 2774)
- Erros de gh e az: mascarar token solto, e orientar quem tem git antigo e gravação pendente (#1291, spec 2836)
- A gestão dos marcos direciona a fila de trabalho (#1290, spec 2789)
- `effort --why` recusa e-mail, e os minutos do agente têm teto (#1297, spec 2843)
- okr-set quebra com specs.okrs que não é lista, e o histórico da entrada retirada se perde (#1295, spec 2841)
- fix(specs): Servidor MCP mantém o aviso de leitura recusada depois que o remoto volta, e a política é pulada quando o fetch é pulado (#1288, spec 2839)
- Portal: o Portfólio conta como entregue a story abandonada de uma feature (#1296, spec 2840)
- O portal conta e rotula um release aberto como story (#1293, spec 2814)
- Registrar o esforço do agente e o humano, com valor fixável (#1261, spec 2800)
- A cobertura MCP confere opções de `specs status` contra `specs_epic_progress` (#1294, spec 2817)
- OKRs no store: o que cada resultado-chave pede da spec (#1264, spec 2796)
- Portal: a raia Concluídas mostra spec reaberta e conta abandono e reencerramento como entrega (#1289, spec 2777)
- As tools agrupadas do MCP recusam argumento que chega como string: objeto, lista, booleano e inteiro (#1251, spec 2763)
- Folga no teto de módulos do `specs status`: não carregar html, promote e push na leitura (#1286, spec 2837)
- Promoção seletiva: reconhecer a spec promovida só em parte sem devolver à lista a que já foi inteira (#1285, spec 2776)
- specs validate e specs doctor quebram na instalação padrão, sem o módulo quenching-proof (#1287, spec 2838)
- Com releaseBranch de tipo errado, o guard-shell deixa passar um PR para main que o plugin do OpenCode nega (#1282, spec 2833)
- O seletor de testes afetados deixa passar testes que a mudança quebra (#1273, spec 2812)
- Chave duplicada em .agents/quenching.json descarta em silêncio o hook guard-test-scope (#1263, spec 2783)
- cq git commit marca a tarefa da spec e põe no índice os caminhos nomeados, numa chamada (#1266, spec 2750)
- Portal: tela Marcos, Gantt por marco e selos de nível e tipo (#1232, spec 2760)
- Executar por feature, épico ou marco (#1237, spec 2759)
- Avisos de leitura incompleta: orientação que falta, aviso que some no portal e caminho pessoal com home por link (#1284, spec 2834)
- Num clone sem a ref do store, um fetch recusado é lido como repositório sem regras de papel e a gravação proibida passa (#1280, spec 2831)
- No teto de slots, acquire toma o worktree de uma sessão viva cuja spec já foi mergeada (#1283, spec 2835)
- Um promote revertido na primária some do inventário e o release ainda manda carimbar a data (#1279, spec 2816)
- cq git worktree release solta o slot que outra sessão acabou de pegar, sem avisar (#1278, spec 2832)
- fix(specs): Elemento sem conteúdo no clone esvazia a lista de marcos, e o erro do git mostra o caminho do home (#1281, spec 2825)
- O store git ignora QUENCHING_SPECS_READ_ONLY e grava mesmo assim (#1275, spec 2830)
- fix(git): Um valor de tipo errado em shared.git.promotion, releaseBranch ou integrationBranch é lido como o padrão (#1271, spec 2815)
- O delivery acusa numa pipeline do Azure a falta de checkout e de gatilho que o Azure já dá por padrão (#1277, spec 2820)
- Um marco que está no elemento e na lista antiga perde os valores da lista, e uma leitura recusada esconde os elementos (#1259, spec 2818)
- fix(git): a cópia sem trailer continua promovida depois do back-merge (#1268, spec 2764)
- test_cq_import_budget falha na develop com o Python local: 231 linhas de import contra o teto de 230 (#1274, spec 2828)
- O teste de quebras de linha CRLF do deploy falhou uma vez sob carga e a causa não foi apurada (#1276, spec 2827)
- No Azure, nada avisa que a branch de integração não tem política de build e o auto-complete mergeia sem validação (#1272, spec 2807)
- O push do store recusa quando o git não responde sobre o ref pendente, em vez de dizer unchanged (#1262, spec 2819)
- Três frases dos fluxos de execução ainda se contradizem: gate do hotfix, README de provas e escopo do passo 7 (#1270, spec 2784)
- A medida de tempo do agente é trocada pela de outra máquina e conta a espera por permissão (#1267, spec 2822)
- git_write commit com root de worktree responde que nada está staged (#1269, spec 2826)
- Trocar o destino de uma task já descopada é impossível, e a spec fica com sp-dropped-target (#1265, spec 2823)
- Pipelines do Azure fora de azure-pipelines*.yml escapam do audit, do delivery e do proof (#1258, spec 2806)
- A fila de slots dos gates não tem ordem, e um gate ocupa todos os slots (#1252, spec 2813)
- Merges seguidos cancelam a CI do develop, e a árvore juntada fica sem verificação (#1260, spec 2821)
- Prefixos semânticos de branch como convenção de primeira classe do quenching (feat, fix, hotfix, refactor…) (#1234, spec 2708)
- O cq aceita as formas de intenção única que os agentes tentam (#1248, spec 2748)
- Medir o tempo real do agente por spec, com o histórico (#1249, spec 2799)
- `uv run` de dentro de quenching/ falha antes do teste, e um verify: escrito assim só aparece quebrado no execute (#1256, spec 2804)
- Uma task que só roda o gate, com files: tests/**, reprova no verifier e não tem conserto depois do approved (#1257, spec 2809)
- Um teste sem estimativa apaga do test-cost o custo de todos os outros (#1254, spec 2808)
- Uma linha no CHANGELOG faz o escopo afetado rodar a suíte inteira (#1255, spec 2754)
- Linha do cache enxuto com derivação antiga é aceita sob o fingerprint atual (#1253, spec 2805)
- Marcos como elementos do store, com metadados próprios (#1247, spec 2787)
- cq specs status --fields e pipe fechado sem traceback (#1250, spec 2752)
- Promote não completa o outcome de uma spec já arquivada, e o remédio do sp-no-outcome não tem comando (#1246, spec 2743)
- No MCP, leitura com achados e pr_merge pendente deixam de ser erro (#1244, spec 2751)
- release status dá por encerrado um release que não terminou e lê config errada como trunk (#1245, spec 2772)
- cq config não mostra o valor em vigor de uma chave aninhada declarada no projeto (#1243, spec 2769)
- Uma spec de release conta como segunda feature e todo release comum levanta sp-feature-shared (#1242, spec 2779)
- Um cq 9.x no mesmo clone apaga sem aviso um milestone-set ainda não enviado pela 10 (#1241, spec 2773)
- O teto das descrições de propriedades do MCP está sem folga para um verbo novo (#1240, spec 2771)
- Toda spec escreve a linha do CHANGELOG no mesmo lugar, e dois PRs em paralelo sempre conflitam (#1239, spec 2785)
- Um caminho de logo com caractere nulo derruba o portal inteiro e o cq doctor (#1238, spec 2778)
- worktree acquire --spec sai ok: false ao retomar uma branch cujo registro branch já é o pedido (#1233, spec 2768)
- cq specs list quebra com KeyError level sobre um cache enxuto sem o campo (#1236, spec 2782)
- A lista de tools do MCP traz a assinatura de cada verbo e aceita os nomes de argumento que variam (#1235, spec 2749)
- O spec-runner sem a frase de corte autorizado é recusado pelo branch quando a base está suja (#1231, spec 2742)
- O erro de uso do cq mostra o uso do verbo certo e sugere o nome do MCP (#1230, spec 2747)
- Back-merge main → develop (2026-12-22) (#1229)
- Tipo da spec: alterar depois, filtrar e tratar hotfix como urgente (#1226, spec 2757)

## 10.0.0

Release maior: o portal antigo sai, e o release passa a ser conduzido por estágios.

**Removido** (épico 2689; 2695): `cq portal add|list|info|recent|remove|bench` e as opções
`--sessions`, `--chat` e `--chat-budget-usd` do `serve`. `cq specs serve` continua como alias do
portal novo, `cq portal serve`, que abre sobre o projeto atual.

**Muda o nível das specs** (2756): story é a spec, feature é toda spec com item de spec, em qualquer
número de ondas, e épico é só o declarado com `level: epic` (`cq specs level <id> epic`,
`cq specs new --level epic`). Nada é reescrito no store, mas os agrupamentos de duas ou mais ondas
passam de `spec:epic` a `spec:feature` nos cartões: quem filtra um quadro por `spec:epic` deixa de
vê-los até declarar o épico. O portal lê o nível, não `workItemType`.

**Release por estágios** (épico 2702): `/quenching-git release` conduz selecionar, testar, promover,
publicar e voltar, conforme a configuração liga cada um; `cq git release status` diz o que está
feito e qual é o próximo, e qualquer sessão retoma dali (2701). Várias specs vão numa spec de
release, e o merge na primária pede declaração própria. A trava de custo dos testes lê a estimativa,
o real e a cobertura (2697, 2715), e a cadência e a idade máxima de uma spec na integração são
declaradas (2700). Release, changelog e tag usam o que GitHub e Azure DevOps oferecem (2630). Chaves
novas: `specs.release.executorRoot`, `run`, `publish` e `workItemType`.

**Janela do release** (2698, 2739, 2762): enquanto um release está em teste, um merge na integração
só espera quando muda um arquivo que o release também muda; os gerados e os globs de
`specs.release.window.ignore` ficam fora. `cq git window check` dá a mesma resposta a um passo de
CI, e o que não dá para julgar é retido com `release-window-unreadable`: config ou `window.json` de
tipo errado e, no `check`, uma base que o remoto não tem. Fora de um repositório git, só é retido
sempre quando nenhuma branch de integração está declarada.

**Promoção seletiva** (2696, 2730, 2734, 2755), sob `promotion: selective`: `cq git inventory` lista
o que a primária ainda não tem, e `cq git promotion-branch` copia as specs escolhidas na ordem de
develop, com retomada por `--resume`. Uma spec com revert no histórico, em qualquer das duas
branches, é recusada, com os shas para a promoção à mão. Um trailer de `cherry-pick -x` herdado da
mensagem da fonte não dá mais outra spec por promovida.

**Hotfix** (2699, 2718): uma branch `hotfix/<id>-…` é cortada da primária, fecha sob o gate completo
e volta à integração por `cq git back-merge`, que também atende o promote e o release. O
`guard-shell` e o guard do OpenCode leem mais formas de levar um PR à primária.

**Portal novo** (épico 2689; 2691 a 2694, 2712, 2717, 2744, 2753): Início, Tarefas, Portfólio, Gantt com
caminho crítico, Configuração e Deploy num shell só, com as escritas do PO. As páginas não esperam a
rede, mover um cartão grava só o que muda, e o visual segue a referência do dono, com logo e marca
pela configuração.

**Marcos** (2758): uma spec aceita vários marcos, o escopo de um marco inclui composição e
dependências, e `cq specs milestones <id>` responde o que falta para a data. O contrato
`management/v1` passa a 1.14.0, só com campos novos.

**MCP e agentes** (2643, 2645, 2655, 2672, 2673, 2679, 2680, 2686, 2703, 2706, 2710): chamadas em
lote no `link_add`, argumento desconhecido com sugestão do nome certo, `specs list` e `validate` só
nas specs abertas por padrão, e os agentes do OpenCode com o modelo fixado e sem guard em duplicidade.

**Gate e conhecimento** (2634, 2637, 2638, 2641, 2664, 2667, 2714, 2722, 2737, 2740, 2741): a seleção
afetada enxerga mais leitores e não para por arquivo não rastreado, a saída do gate encolhe, e
`cq knowledge validate` acusa o snippet do glossário atrasado sem errar em checkout CRLF.

**Correções** (2642, 2653, 2654, 2659, 2670, 2674, 2683, 2713, 2719 e mais): a branch do store de
specs protegida no `pre-push`, o espelho órfão de uma fonte renomeada apagado pelo deploy, uma spec
arquivada com merge lida como concluída, e workers em paralelo sem rascunho compartilhado.

**Limites conhecidos**, a corrigir depois desta versão:

- Promoção seletiva: uma cópia parcial que carrega o trailer da spec conta como inteira, sem aviso. É o
  caso do commit de outra spec, do hotfix que entra por squash ou por uma branch sem id, e do arquivo
  deixado de fora por conflito. Confira à mão a spec que teve só parte de um commit levada para a
  primária. Na promoção à mão, um sha que outro commit listado já cita vai num commit próprio, ou
  promover a spec de novo pode duplicar código (2776).
- Uma spec que um hotfix levou à primária sem trailer volta ao inventário depois do back-merge, e
  promovê-la restaura o que foi apagado (2764).
- O PR da receita de um back-merge em conflito é retido pela janela, que só fecha depois dele (2765).
- Janela: um `integrationBranch` escrito `origin/develop`, ou que nomeia uma branch inexistente,
  responde livre; um `window.json` ilegível só sai apagando a ref à mão (2762).
- `cq git release status` dá por encerrado o release de uma spec reaberta ou com a publicação no
  provedor pendente, lê como trunk uma `integrationBranch` de tipo errado e exige o remoto `origin`.
  Sob `promotion: selective`, trata como já promovido o membro revertido na integração: confira a
  lista `reverted` do `cq git inventory` antes de carimbar `released` (2772).
- Rode `cq specs push` antes de usar um cq 9.x no mesmo clone: ele apaga um `milestone-set` ainda não
  enviado (2773).

## 9.0.0

Release maior: saem superfícies que um repositório instalado podia usar.

**Removido** (#1097, #1098, #1118, #1122): o app desktop (`quenching-desktop`) e o `cq app open`
(2608); os plugins acessórios: vitrines, HUD, cache e quota (2609); o site Zensical, os comandos
`documentation-*`, o template de CI `azure-pipelines-docs.yml` e as checagens do site (2624); os
padrões `mlops` do bundle padrão (2625). O portal servido pela CLI passa a ser a única interface de
configuração e board (2610).

**Diretivas enxutas** (épico 2605, a partir da 2588): um critério único para o texto de instrução,
proibição vira mecanismo ou prescrição, `/surface-tighten` e o `/quenching-align components` leva o
corte ao projeto-alvo com OK próprio (2602). Todas as frentes foram varridas (2596–2600). A varredura
geral contra a linha de base não achou delta negativo além do ruído (2601). A camada
`direcionamento` do `cq components bench` agora tem orçamento: 1.075.489 caracteres e 862 proibições
(2603).

**Testes de estrutura** (2618): os testes que fixavam a redação das diretivas viraram asserções de
estrutura (`quenching/tests/_surface.py`), contrato com leitor nomeado ou caso de eval. As frases
fixadas caíram de 475 para 94, e entraram doze casos de eval novos.

**Fluxo e specs** (2594, 2613, 2591, 2587): specs acompanhadas pelo tempo até produção (`released`),
fluxo contínuo estilo Kanban como padrão quando agentes executam, separar conversa de pedido antes
de agir, e branch/commit semânticos declarados reconhecidos como trabalho de spec. Um hook
SessionStart verifica bootstrap e deploy (2611).

**Correções** (2606, 2614, 2619, 2623, 2626, 2629 e mais): `worktree_acquire` com a work ref só no
origin; o gate afetado não cai mais para a suíte inteira por causa da UI do portal; git anterior ao
2.36 e em outro idioma (2582); o portal com seis abas ou mais (2584) e a credencial na URL de
`origin` (2586); a pasta do Claude Code em caminho com acento (2565); a pergunta pendente de repositório
aninhado (2558); exclusões de `site` removidas do código; testes de caminho POSIX no Windows.

**Visão** (2627): `docs/vision/` ganhou as visões por área (plugin, specs, proof, knowledge).

## 8.5.0

**Pendências viram perguntas** (#2421): o que pede uma decisão ou um próximo passo chega ao humano
como sequência de perguntas na ferramenta de perguntas do cliente, com opções concretas, a
recomendada primeiro e uma linha de impacto por opção; sem ferramenta, a folha sai em prosa. Isso
inverte o padrão da 1754, que só mostrava o menu a pedido. O que é só informativo continua no
relatório.

**Fluxo de integração e deploy** (#2422, #2420, #2396, #2401): o `execute` e o `branch` nunca adotam a
`main` como branch de trabalho, e `record branch` recusa gravar o branch de release
(`sp-record-branch-release`). O `cq deploy` a partir de uma cópia vendorizada, sem `skills/`, não
entrega mais uma superfície sem as skills em silêncio. O aviso de hooks de identidade some onde eles
já rodam, e um hook que só menciona os nomes num comentário não conta como ativo.

**MCP e claims** (#2392, #2400, #2406, #2413): o servidor MCP relê os claims em vez de congelá-los
pela vida do processo, e o snapshot é invalidado depois de acquire/renew/release. Durante uma
confirmação (elicitation), os outros pedidos e as linhas malformadas recebem resposta em vez de serem
descartados.

**Release, slots e gate** (#2405, #2391, #2412): `cq specs release` não sai com 2 depois de já ter
gravado o bump ou o commit. O bootstrap local acompanha o bump e o gate não fica vermelho depois de
uma release. `.quenching/gate-<id>.exit` é regenerável, e o slot não fica preso depois do merge.

**Spec store e CLI** (#2381, #2390, #2393, #2395, #2407, #2415, #2417, #2403, #2404): a regra de dois
ids diferentes volta à reference e é aplicada também em `section` e `discover`. `cq specs list`
aceita `--no-fetch`. `specs show --full` não devolve o comentário-guia do template. `validate` deixa
de sair com 1 por causa de specs arquivadas. `files:` entre colchetes é lido como lista, sem o `]` no
último caminho. Os standards deixam de situar o spec store em `/.specs/`, e a reference de
`shared.autonomy` lista `claimMinutes`.

**Glossário e testes** (#2419, #2385, #2387, #2388, #2394): `glossary-order` ordena letras acentuadas
pela letra base (`épico` como `epico`). O teste intermitente de `PrStatesTarget`, o fallback do
baseline escopado e os limites de 5 s das suítes do desktop e do claude-cache foram corrigidos.

## 8.4.0

**Autopilot lê a fila de épicos e respeita o teto de workers** (#2368, #2372): épicos abertos de
rodadas anteriores entram na fila através do próprio épico (ondas reaproveitadas), os épicos com todos
os membros terminais são fechados, e o número de workers vem de `shared.autonomy.maxWorkers`.
`--max-workers` só vale dentro de 1–8.

**Slots e retomada de runner** (#2357, #2360, #2382, #2365, #2355): `worktree_acquire` não entrega o
mesmo slot a dois chamadores ao mesmo tempo, `worktree release` não reseta um slot recém-adquirido
por outra sessão, e o `reconcile` deixa de publicar um slot mantido sob `slots.released`. O runner
retomado tem regra para fechar a tarefa que ficou num commit WIP e para um `index.lock` antigo.

**Execute, develop e verifier** (#2353, #2356, #2359, #2361, #2362, #2377, #2378, #2380, #697): o
`verify:` de tarefa que o bash não parseia ou que cita um teste inexistente é recusado antes do
`approved`. O execute ganha um passo de inspeção entre um `verify` que regenera evidência e o stage.
A prova RED no worktree da base não importa mais o código corrigido. O baseline deixa de rodar o
`verify:` inteiro antes do código. A varredura do develop procura os testes que afirmam o contrato que
o Design inverte. Uma tarefa descartada passa no check de commits do verifier, e o passo 5e volta a
nomear o verbo que grava a linha `decision:`.

**MCP e CLI** (#2366, #2363, #2350, #2287, #767, #2326, #2358): as tools de specs do MCP não levantam
mais ImportError numa sessão de runner. Os verbos aceitam o id da spec no mesmo formato, posicional
ou `--spec`. `session_context` acha a sessão viva do OpenCode. `specs_read section` aceita headings em
lista, `session_digest` aceita o cap inteiro, e o roteador lê a reference com o leitor de arquivos.
`cq git pr create` grava a seção do PR como texto, e não como JSON cru.

**Deploy, Windows e superfície** (#2290, #693, #2354, #692, #2379): o servidor quenching é registrado
no OpenCode com o protocolo atual. O deploy adota a cópia órfã do bridge em `.claude/skills`. O lease
de claim volta a ser legível no Windows (sem CRLF no `mktree`). O cli da recusa `se-no-live-session`
põe `--self`/`--agent` entre aspas.

**Spec store, lint e glossário** (#689, #771, #2383, #2278, #736): a seção `## Tasks` com mojibake
antigo volta a aceitar escritas, e um id duplicado é recusado na entrada em vez de congelar a seção.
O registro `reviewed` é invalidado quando o branch é reconstruído. `sk-dangling-citation` deixa de
ler barra depois de crase como rota e passa a varrer `docs/` e `AGENTS.md`. A projeção do glossário
mantém o asterisco dos caminhos.

**Testes e desktop** (#776, #2279, #2374, #2375, #2280): testes que dependiam do ambiente (e-mail do
git exportado, `python3` do PATH, `gh` real, carga do host) ficam herméticos. O quenching-desktop
renderiza o markdown no detalhe da spec.

## 8.3.0

**Área de trabalho declarada** (#2351): a chave `shared.workArea` (escopo de projeto) declara uma
pasta ignorada no checkout principal, compartilhada por todo worktree e organizada por assunto:
`specs/<id>/`, `handoffs/`, `improve/<AAAA-MM-DD>/`, `etc/<AAAAMMDD_HHMMSS>_<descrição>/` e qualquer
outro assunto em kebab-case. O verbo novo `cq git workarea [assunto] [--spec] [--slug]` (MCP
`git_write(verb="workarea")`) resolve e cria a pasta e o link na primeira gravação; a área declarada
conta como caminho compartilhado do `worktree link`. O fallback local do handoff grava em
`<área>/handoffs/`, o `improve` e o `spec-runner` usam a área, e o padrão `ephemeral-writes.md`
ganha §The work area. O `components doctor` avisa (`sk-harness-workarea-line`) quando a área está
declarada e o `AGENTS.md` raiz não tem a linha `Ephemeral writes:`. Sem a chave, nada muda: o
handoff segue em `.quenching/handoff/`.

**Compactação automática no opencode-cache** (#2349): opcional e desligada por padrão. Com
`shared.cache.autoCompactMinutes` (escopo `machine`) e `shared.cache.autoCompactMinTokens`, o plugin
avisa antes de o cache de 1h expirar e compacta a sessão ociosa 60 s depois, com cancelamento pelo
pill ou por `/quenching-cache nocompact`.

## 8.2.2

**Slots presos por log de gate** (#2348): o `/quenching-git cleanup`, o `worktree release` e o
`reconcile` contam como regeneráveis o diretório `.quenching/gate/` inteiro (antes, só o
`record.json`) e os logs `.quenching/gate.log` e `.quenching/gate-<id>.log` da raiz. O mesmo nome
fora da raiz continua protegido, e as regras de `shared.regenerablePaths` não mudam. O bench de carga
do opencode-cache grava o handoff num diretório temporário e deixa de largar
`integrations/opencode-cache/.quenching/handoff/draft-*.md` na árvore a cada gate. Também se corrige
o `classify`, que quebrava com `TypeError` na entrada seguinte a um diretório ignorado sem arquivo.

## 8.2.1

**Slots presos pela semente do VS Code** (#2347): o `/quenching-git cleanup`, o `worktree release` e o
`reconcile` contam como regeneráveis o `.vscode/settings.json` e o `.vscode/tasks.json` da raiz
quando são, byte a byte (CRLF lido como LF), a semente que o `cq deploy` grava. Antes, esses dois
arquivos prendiam todo slot reaproveitado com `ignored-content-unrecognized`. Um arquivo editado,
de outro nome ou fora da raiz continua protegido.

## 8.2.0

**Guardas de sessão em três harnesses** — as regras que os hooks aplicam passam a morar num arquivo
declarativo (`rules.json`) com um corpus de conformidade compartilhado (#2299), e o plugin OpenCode
`quenching-guard` as aplica em processo (#2300, #2332):
  - **Git hooks enviados.** `commit-msg` valida o subject contra `shared.git.subjectPatterns`
    (#2292); `pre-commit` e `pre-push` recusam commit e push direto nas branches protegidas (#2293)
    e checam a identidade; num repositório sem `.agents/quenching/bin/cq` — um `core.hooksPath`
    injetado pelo ambiente do guard alcança repositórios temporários — saem 0 sem julgar (#2346).
  - **Guardas de shell e de edição.** Push forçado (inclusive `+refspec`, `--mirror` e opções longas
    abreviadas), base de PR, merge cru, nome de branch e comandos caros (#2295, #2331, #2337, #2342);
    edição bloqueada na superfície gerada, no `.specs/` e nas regras de segurança (#2294, #2312);
    padrões genéricos de vazamento na escrita (#2297, #2306).
  - **Worktrees.** A sessão numa worktree não edita o checkout primário (#2296), worktrees fora do
    pool de slots são recusadas (#2305), e as criadas pelo `worktree_create` nativo do OpenCode são
    vistas e recolhidas (#2307, #2308); slot reutilizada não guarda bootstrap obsoleto (#2303).
  - **Diagnóstico.** O relatório e o `doctor` dizem se o `quenching-guard` está instalado e se os
    githooks estão ativos de verdade (#2309, #2324, #2328, #2333, #2334, #2338).
  - **Custo.** Hooks de shell só sobem o Python quando o comando casa com o `if` (#2291, #2321,
    #2327, #2311); o Copilot foi medido quanto a `if`, `args` e `mcp_tool` (#2301).

**Fluxo de specs:**
  - **Folha de residuais.** O fim de `execute`, `conclude`, `orchestrate`, `autopilot` e da autonomia
    declarada entrega as pendências numa folha de decisão, com a opção A recomendada, o porquê e o
    próximo comando exato (#2345).
  - Lembrete de deploy e gate pendentes no fim do turno, ponteiro da spec após compactação e
    relatório dos subagentes conferido (#2298); runners autônomos registram `swept` (#2313); o
    espelho gerado de uma tarefa que edita a fonte do deploy é aviso, não tarefa extra (#2336).
  - Bootstrap reconhece o Copilot Chat embutido no VS Code (#2288).

**Gate e testes:** a seleção afetada escolhe os testes que leem a fonte como texto, sem reparsear a
AST a cada chamada (#2322, #2329); o gate e o CI compilam e testam `integrations/opencode-guard`
(#2310, #2341); correções de testes (#2320, #2323).

## 8.1.2

**Hooks e MCP no Windows sob antivírus** (#2286), a partir do relato de um alvo em que o WMI e o
  antivírus reagiam a cada processo criado pelos hooks:
  - **Sem hook órfão.** O despachante ganha um prazo interno (`--deadline`, 5 s abaixo do timeout do
    harness): no prazo escreve `{}` e encerra, mesmo com o stdin que nunca fecha, então nenhum
    `dispatch.py` sobrevive ao timeout. O PreToolUse passa de 5 s para 30 s, configurável em
    `shared.dispatch.timeout`. Um corpo que levanta `SystemExit` não derruba os outros.
  - **Python por máquina para o MCP.** Com prefixo de uma palavra, o `.mcp.json` chama
    `${QUENCHING_PYTHON:-<prefixo>}`. O `bootstrap --write` acha um interpretador que roda (`uv
    python find`, `py -3`, `python`, nunca o alias da Microsoft Store) e grava `QUENCHING_PYTHON` no
    ambiente do usuário. Com um prefixo literal de várias palavras (`py -3`), ele não propõe a
    variável. A linha de hook, o OpenCode e o Codex mantêm o prefixo literal: o PowerShell e o cmd
    não leem `${X:-y}`.
  - **Hooks do repo no mesmo processo.** Corpos `.py` do próprio repositório com `decide(raw)`,
    declarados em `shared.dispatch.bodies` (`path`, `event`, `matcher`, `timeout`), entram na
    entrada do quenching do mesmo evento e matcher: uma cadeia de processos por chamada de
    ferramenta. Um caminho fora do repositório recusa o deploy com `ct-deploy-dispatch`.

## 8.1.1

**Correções do quenching-desktop achadas no primeiro uso real no Ubuntu:**
  - O app abria com `sp-portal-token`, porque o WebKitGTK não enviava o cookie depois do 303 que
    troca o nonce. O portal agora responde 200 com o cookie e uma página de meta refresh, e o cookie
    continua `Strict` e de uso único (#805).
  - O `cq portal serve` ficava órfão quando o app recebia SIGTERM. Agora ele é encerrado por handler
    de sinal, `PR_SET_PDEATHSIG` no Linux e Job Object no Windows (#806).
  - A entrada de início no login apontava para o executável antigo depois de trocar o AppImage. Ela
    agora é regravada a cada início (#807).

## 8.1.0

**quenching-desktop: o board vira app de bandeja, opcional, para Linux e Windows** (épico #732, ADR
  0026). É uma casca Tauri 2 que roda `cq portal serve`. Tem bandeja, janela criada no início,
  instância única e início no login sem admin (#788), e é distribuída como AppImage, `.deb`,
  instalador NSIS por usuário e zip portátil, com atualização automática (#792). A interface é nova,
  com menu lateral, leitura (#789), escrita (#794), troca de projetos pelo Ctrl+K e recentes na
  bandeja (#795), deploy, módulos e atualização (#791), gravação de configuração (#798) e um guia
  offline (#797). Por trás estão o serviço central com índice persistente (#784, #787) e o bloqueio
  de escrita em projeto de outra versão maior. O fluxo `board` agora abre o app pelo comando novo
  `cq app open` e, sem app, cai no navegador; a página antiga do portal sai (#799). A vitrine fica
  só com specs (#793). A publicação dos binários na release depende de `QUENCHING_DESKTOP_PUBLISH`,
  desligado por padrão.

**Branch de desenvolvimento configurável** (#790): as specs integram na `develop` com CI leve, e só
  o promote e o release levam à `main`.

**Specs e PO:** épico #749, gestão ágil multi-time e o agente PO digital (#774); a aprovação humana
  dada na conversa (#748); o conclude autônomo transforma achados em specs e prova o sweep (#708);
  um achado repetido propõe virar check (#765); o card já ocupado não bloqueia mais a captura (#780,
  #786).

**Components e align:** o `components doctor` confere o AGENTS.md do alvo (#773); o align lista
  as skills sem uso (#785); o `command-eval` mede um fluxo isolado (#770); o `command-retro`
  aponta o front que causou a falha (#769); o glossário traz a correspondência para harness (#766).

**Correções:** o verifier não reprova a branch só por estar atrás da base (#721) e trata o
  inconclusivo de forma uniforme (#720); o reconcile e o `git prune` liberam slots (#701, #704);
  o `git push` mantém o pre-push (#696) e o lease nasce com e-mail aceito (#698); o gate local roda
  as guardas do functional-checks (#700, #695); o VS Code Copilot monta o MCP (#722); o HUD acha o
  `cq` do alvo (#727); as pílulas de cota e cache cabem no desktop (#719, #734); o
  `regenerablePaths` com barra final (#716); o AppImage não vaza o próprio ambiente para o `cq`
  (#803); o teste de tempo do índice não derruba o gate sob cobertura (#802).

## 8.0.0

**Major: a superfície instalada cai de 13 para 5 skills** (épico #673). Ficam `quenching-align`,
  `quenching-components`, `quenching-git`, `quenching-knowledge` e `quenching-specs`. Os routers
  `quenching-{design,ops,proof,toolchain,delivery,security,opensource}` e `quenching-handoff`
  saem; o próximo `cq deploy --write` os apaga do alvo (salvo pasta com edição local). Os módulos
  das frentes continuam, sem skill, donos dos pacotes `cq`, hooks, referências e perfis.

**O align conduz todas as frentes, com a frente como argumento** (#676, ADR 0023). Dois fluxos:
  `/quenching-align [frente]` e `/quenching-align status [frente]`, que inclui a auditoria de
  segurança. O texto de cada frente mora em `.agents/quenching/references/<frente>-align/`,
  publicado pelo módulo da frente.

**O components vira a régua de construção** (#677): fluxo novo `rules [peça]`, só leitura, e os
  fluxos de criação `entrypoint-new`, `layer-new` e `genre-new` vindos das frentes.

**O handoff vira fluxo de specs e o git ganha `conflict-resolve`** (#678).

**O lint acha citação a rota que não resolve e o status mostra o uso de cada skill** (#675). O
  `sk-dangling-citation` passa a pegar router removido, a forma hifenizada `/quenching-<router>-<fluxo>`
  e `/skill` do alvo que sumiu, e a mensagem traz a rota nova. O `components status` conta o uso
  por skill e fluxo nas sessões e marca `sk-unused` (info) o que está sem uso e sem citador.

**Atualização — rotas que mudam** (o lint do alvo aponta cada citação antiga com a nova):

| Antes | Agora |
| --- | --- |
| `/quenching-<frente> align` (design, ops, proof, toolchain, delivery, opensource, knowledge, components) | `/quenching-align <frente>` |
| `/quenching-<frente> status` (as mesmas, mais security) | `/quenching-align status <frente>` |
| `/quenching-components harness-align` | `/quenching-align components` |
| `/quenching-ops entrypoint-new`, `/quenching-proof layer-new`, `/quenching-design genre-new` | `/quenching-components <fluxo>` |
| `/quenching-handoff` | `/quenching-specs handoff` |

**Correções desde a 7.19.0:** o deploy apaga os arquivos gerados que perderam o dono no
  manifesto (#662); não desfaz commits locais ao implantar de fonte mais antiga que o runtime do
  alvo (#671); não apaga o texto após `[mcp_servers.quenching]` no `.codex/config.toml` (#672); o
  `worktree_acquire` aceita base qualificada pelo remoto (#669); o push do store de specs tenta de
  novo em repositório grande (#670); preflight do login do Azure Boards (#674); `ct-bench-skill-duplicate`
  revisto após a ADR 0022 (#661); a sonda funcional do align prova a frente pela referência lida
  (#685).

## 7.19.0

**O deploy atende todos os harnesses por padrão, com o `codex` de volta.** Sem `--harness` e sem
  manifesto para reaproveitar, o `cq deploy` declara `claude,codex,opencode` (#658, ADR 0022).
  - O harness `codex` recebe as skills em `.agents/skills` e a tabela `[mcp_servers.quenching]` em
    `.codex/config.toml`, mesclada ao arquivo do usuário. Não recebe subagentes nem hooks, e o
    executor Codex continua removido (ADR 0020).
  - `.agents/skills` volta a ser a fonte de toda skill gerada, qualquer que seja o harness. Com
    `claude`, o deploy projeta a skill em `.claude/skills` pela regra do bridge (mesmos bytes mais
    o marcador), e as duas cópias citam `.agents/skills/<name>/`.
  - **Atualização:** um alvo 7.18.x só com `claude` ganha a fonte `.agents/skills` das skills
    geradas no próximo `cq deploy --write`; o `--check` mostra antes essas criações como `create`.

**Os fluxos de specs carregam um arquivo por passo.** `create`, `develop`, `execute` e `conclude`
  viram um índice enxuto mais um arquivo por passo, lido só quando o passo roda. Cada estágio cabe
  em 15 mil tokens (antes, de 13,7 mil a 27 mil), sem mudar passos, `Done when:` nem invariantes
  (#652, #653, #654, #655).

**Uma bancada mede o custo do quenching instalado.** `cq components bench` mede o custo fixo por
  harness (instruções, skills, agentes, catálogo MCP), o teto de instrução por fluxo e por estágio,
  as citações que não resolvem e o ciclo create → develop → execute → conclude numa fixture
  descartável. Também trava os orçamentos, e o `/release` passa a rodá-la antes do plano (#645).

**O medidor de sessão dá o custo equivalente.** `cq components session cache` deixa de contar duas
  vezes a sessão do OpenCode que roda pelo harness do Claude Code. Agora dá o custo equivalente por
  spec e por origem, separa a saída de shell por comando e mede o prefixo de cada harness e agente
  (#644). A régua de quando delegar a um subagente fica em `context-discipline.md` (#646).

**Prefixo menor.** O `cq components bridge` projeta as skills do próprio alvo só para o harness que
  não lê a fonte, e as descrições das skills `quenching-*` cabem em 250 caracteres (#647).

**`specs_read(verb="validate")` sem spec devolve um resumo.** O retorno resume por código e
  severidade, com as specs afetadas sob demanda (`--with-specs`, `--full`), e a exceção carrega o
  resumo em vez do relatório do store inteiro (#643).

## 7.18.3

**O MCP publica uma tool por pilar e classe.** O servidor `quenching` deixa de listar uma tool por
  verbo e passa a publicar `<pilar>_read`, `<pilar>_write` e `<pilar>_external`, com o argumento
  obrigatório `verb` (#632). O `tools/list` completo cai de 115 tools e 75 KB para 23 tools e 23 KB,
  e o mount `specs,git,components` fica com 8 tools e 11 KB, o que cabe em clientes que não listam
  centenas de tools, como o Copilot.
  - `verb="help"` (com `of=<verb>`) devolve os schemas dos verbos. Um argumento errado devolve o
    schema do verbo, e um verbo desconhecido devolve `mcp-unknown-verb` com a lista.
  - **Troca de nomes, sem aliases:** `git_state` vira `git_read(verb="state")` e `specs_push` vira
    `specs_external(verb="push")`. Um alvo que roda `cq deploy --write` recebe as skills, as
    references, os agentes e os grants já na forma nova. Quem chama as tools pelo nome antigo fora
    dessa superfície precisa trocar a chamada.
  - Os grants passam a valer por pilar e classe: um grant de um verbo abre a tool do grupo e os
    outros verbos da mesma classe. Nunca abre outro pilar nem outra classe, e um agente read-only
    continua read-only.

**Timeout configurável dos comandos git.** `QUENCHING_GIT_TIMEOUT_S` (em segundos, positivo)
  substitui o limite fixo de 60 s dos comandos git do `cq` e das sondas do `cq git preflight`. Um
  comando que estoura o limite sai com 124 e uma mensagem que nomeia o limite e a variável (#633).

**CI mais rápido.** O gate com coverage e piso passa a rodar na célula 3.13, com todos os workers do
  runner, e a célula 3.11 roda a suíte inteira sem coverage. A parede do CI cai da mediana de 415 s
  para cerca de 191 s, sem tirar garantias do gate (#634).

## 7.18.2

**Slots de worktree no Windows sem privilégio de symlink.** O link de diretório dos `sharedPaths`
  passa a ser uma junção, criada por `_winapi.CreateJunction` sem o `cmd`, com `mklink /J` e o
  symlink como recursos seguintes; quando tudo falha, o erro cita cada causa em vez de só o
  WinError 1314 (#626). As falhas deixam de se disfarçar:
  - um link que falha vira `git-worktree-link-failed`, sem traceback e sem deixar o slot preso;
  - um `git worktree add` que falha vira `git-worktree-add-failed` com o stderr do git, e não mais
    `git-worktree-slots-full`; o timeout do lock de criação vira `git-worktree-slots-lock-timeout`.

**O deploy avisa quando o Python do MCP não roda na máquina.** Quando o prefixo declarado ou gravado
  (ex.: `python3` caindo no alias da Microsoft Store) não roda aqui, o deploy e o `--check` avisam,
  sugerem o candidato que roda e como declarar `shared.mcp.command`, sem trocar o prefixo (#626).

**Correções.**
  - `cq git pr checks` aceita a URL de PR do Azure que o `pr create` grava (#620).
  - `cq mcp` não zera o `tools/list` por um pacote de módulo removido que só deixou cache (#621).
  - O `worktreeSetup` roda quando o `acquire` vem pelo MCP (#622).
  - `.quenching/bootstrap` não prende mais o slot no `release` (#623).
  - `cq deploy` e `cq components bridge` gravam o mesmo generator no `.generated-files.json` (#624).

## 7.18.1

**Um portal de gestão, só de leitura, ao lado do quadro de specs.** O portal ganha três abas:
  - **Configuração:** as chaves do schema agrupadas por categoria, com busca, valor efetivo, camada
    e arquivo de origem e a descrição em pt-BR (#577).
  - **Módulos e atualização:** os módulos instalados e os disponíveis, a versão do alvo comparada à
    da fonte e o plano do `cq deploy`, mostrado sem ser executado (#583).
  - **Docs:** links para o manual, o padrão de configuração e o catálogo de comandos, que agora
    também funcionam num alvo instalado (#591, #608).

  `cq config schema` filtra por `--category` e `--key` e mostra a camada e o arquivo de cada valor
  (#575). Um `--key` que não corresponde a nenhuma chave é recusado com remedy (#610).

**Bootstraps para o que o deploy não configura.** O deploy gera `.quenching/bootstrap/bootstrap.sh` e
  `bootstrap.cmd`, que o usuário roda à mão. Eles cuidam do lançador `cq` no PATH, da
  configuração global do OpenCode, dos plugins do Claude Code e da vitrine, das extensões e
  configurações de usuário do VS Code/Copilot e da aprovação do MCP. Com `--check` (o padrão), só
  leem. Com `--write`, listam cada escrita fora do repositório e fazem backup de cada arquivo antes de
  alterá-lo (#611, #618). O caminho no Windows ainda não foi exercitado numa máquina real.

**Menos tokens por sessão.** O catálogo MCP montado em toda sessão passa de 73.111 para cerca de
  50.000 caracteres. A explicação de `root` aparece uma vez só (#573), cada propriedade traz apenas a
  primeira frase do help (#578) e os verbos `git_worktree_*` mostram só as flags do próprio subverbo
  (#581). Também ficam enxutas por padrão, com o detalhe atrás de uma flag:
  - `specs validate`, que resume os avisos do arquivo morto (#584);
  - `git stale`, que deixa de devolver 152 mil caracteres (#604);
  - `specs list --json`, que pagina e sai lean (#605). As vitrines pedem `--full` (#619).

**Gestão de specs e correções.**
  - Um épico com membro abandonado fecha sem `--force` (#603), e `specs_promote` aceita `dry_run`
    (#607).
  - `specs fetch` repete a atualização do ref remoto quando perde a corrida para outra sessão (#589).
  - O check de deploy do próprio repositório deixa de divergir entre o lançador e a fonte (#576).
  - O teste de startup do MCP mede a mediana (#580), e o README de prova regenera quando uma prova
    muda (#579).
  - O hook `warn-git-add-all` detecta mais formas de pular os hooks do git (#582, #602).
  - A descrição da `skill-map` aponta para a rota que existe (#574), e as skills publicadas citam os
    fluxos onde eles moram (#555, #558).
  - A vitrine do OpenCode ganha LICENSE (#612). A skill `/release` e o `source-layout.md` cobrem
    todos os plugins (#609).
  - Uma avaliação do oh-my-opencode-slim fica em `docs/external/tools/` (#590).

## 7.18.0

**O quenching passa a funcionar no VS Code com o GitHub Copilot.** Uma bancada de testes mede o
  quenching no cliente (#468). A montagem do MCP fica enxuta para caber no orçamento de ferramentas
  dos clientes (#469). Os subagentes podem ser usados em qualquer harness (#487), e a projeção do
  Copilot recebe as ferramentas declaradas no frontmatter, com a regra "sem MCP, use o `cq` pela
  linha de comando" em todo agente publicado (#525). As regras por caminho chegam a todos os
  clientes (#503). O workspace ganha configurações que reduzem o ruído de busca e as interrupções
  (#470), e os slots ficam visíveis e protegidos no VS Code (#523). O acesso aos slots e ao store
  irmão deixa de pedir confirmação em qualquer cliente (#474, #530). Há também medição de custo das
  sessões do Copilot (#475), specs delegáveis ao agente de nuvem do Copilot com `cq specs delegate`
  (#526) e a avaliação de uma extensão do VS Code (#536).

**Cada skill é publicada uma vez só.** Com `--harness claude`, as skills geradas pelo deploy ficam
  apenas em `.claude/skills` (o OpenCode também lê dali), e as cópias de `.agents/skills`
  desaparecem. Com `--harness opencode` sozinho ou `none`, continuam em `.agents/skills`. O harness
  `codex` e o executor Codex foram removidos (#295, #505).

**O autopilot e o orchestrate perdem menos ciclos.** Um worker que morre por erro do provedor, ou
  é cancelado sem relatório, passa a ser retomado pelo status, sem virar parada humana (#540). O
  `specs next --epic --autonomous` lista como `needs-develop` os membros capturados (#535).
  `cq git pr checks` diz se os checks estão verdes, vermelhos, pendentes ou ausentes, e por quê, e
  o orchestrator re-integra a base nas irmãs antes de verificar (#544). O harness adota o worktree
  que já criou em vez de cortar outro (#485), e o prefixo do prompt fica estável sob os hooks
  (#481). O ruler do verifier separa reforço de rebaixamento do gate: acrescentar um token a uma
  linha não reprova, mas comentar ou neutralizar a linha continua reprovando (#538, #553). O
  develop pede antes do execute a autorização de épico para hook, settings, workflow, grant e gate
  (#538). A guarda de co-autoria cobre trailers de outros agentes (#480).

**O merge e o conclude ficam mais rígidos.** Com `shared.ci.enforce` relaxado, o merge lê o
  registro que o gate gravou para o head do PR em vez de aceitar um exit declarado (#493, #529,
  #531), e este repositório declara `when-present` (#548). O conclude commita docs e correções sem
  tarefa, e o check 4 do verifier não reprova mais esses commits (#496). Conflitos no manifesto do
  deploy e no README de prova têm receita (#500, #537). Uma task descopada pelo store não reprova
  mais o check 2 (#502). O `verify:` de uma task não pode ser canalizado por `tail` ou `head` (#498).

**O deploy fica mais seguro.** O deploy não apaga arquivo possuído que foi editado (#542). Também
  não apaga arquivo sem commit quando a remoção falha (#552). O `--write` preserva os padrões do
  `opencode.json` do checkout (#511), e o merge do manifesto preserva o `opencodeConfig` (#516). O
  `--check` acusa espelho rastreado fora da seleção (#497).

**O servidor MCP fica mais estrito e mais rápido.** Ele recusa argumento não declarado (#486), as
  tools `specs_*` aceitam o id como texto ou número (#519) e o processo vive entre chamadas (#512).
  O `cq specs record approved` pela CLI grava a data como o MCP (#533), e o `cq git pr create
  --spec` grava o registro `pr` (#508).

**Também:** o develop declara em `files:` os arquivos derivados (#495). A Validation não carrega
  figura medida que nenhum verify recalcula (#506). O detector de mojibake aceita `?` em code span
  de crase dupla (#507). O worktree de RED é removido sem `--force` (#534). A suíte isola o
  `COPILOT_HOME` (#510), um timeout instável dos evals foi corrigido (#509) e o escopo `affected`
  seleciona o teste de encoding (#547). A trajetória autônoma ganhou medição (#514), os testes do
  quenching-cache rodam no Windows (#304), e o setup-uv, o ruff e o zensical foram atualizados
  (#221, #222, #223).

## 7.17.0

**Duas máquinas podem rodar o autopilot no mesmo repositório sem pegar a mesma spec.** O execute
  reserva a spec com um lease em `refs/quenching/claims/<id>` no origin, gravado com
  `--force-with-lease`, que é atômico. O lease vale 45 min (`shared.autonomy.claimMinutes`), é
  renovado enquanto o trabalho anda e expira sozinho. Uma spec nunca fica presa porque ninguém a
  liberou. Só o build reserva: desenvolver uma spec e passá-la para outra pessoa executar não prende
  nada. O dono do lease é um id aleatório da máquina mais a sessão, nunca hostname ou e-mail. O
  `specs next`, o `list` e o `status` mostram as reservas. O `take`, que toma uma reserva viva, é só
  humano e não está em nenhum grant de agente. O preflight é só leitura por padrão; testar a
  reserva no origin exige `--probe-claims` (#408, #411, #414, #424, #428).

**O gate abre muito menos processos git.** Os fixtures das specs abrem 60% menos processos, e o
  `cq git audit` 52% menos (#409, #412).

**O quenching passa a trabalhar só por MCP onde isso é possível.** O deploy troca as permissões
  `Bash(cq …)` dos agentes pelas ferramentas `quenching.*` correspondentes. O retorno à CLI
  (`shared.mcp.cliFallback`) é opt-in e vem desligado. Num repositório instalado sem o servidor
  `quenching` registrado, ligue essa chave ou registre o servidor antes de atualizar. Os corpos de
  comandos, agentes e references citam a ferramenta (`specs_show(spec=…, full=true)`). Um lint
  recusa citações `cq` sem motivo declarado e opções que a ferramenta não tem. O servidor ganhou o
  que faltava para a paridade: `full` no `specs_show`, gravação atômica de várias seções, `by` no
  `specs_record` e `root` por chamada. O gate, o CI, os hooks e os scripts continuam na CLI (#423,
  #425, #433, #436, #439, #443, #446).

**Dois plugins novos para o OpenCode.** O `opencode-cache` leva para o OpenCode a faixa de cache de
  prompt, o handoff e as estatísticas do `claude-cache`, sobre um núcleo compartilhado gerado por
  `scripts/cache_plugin_sync.py`. O TTL é lido de cada escrita do provedor. O `opencode-quota`
  mostra o uso de 5 horas e o semanal do Claude sem passar pelo modelo. O token é só lido e vai
  apenas para `api.anthropic.com`. O plugin deriva de `slkiser/opencode-quota` (MIT) (#434, #440,
  #444).

**Também:** o painel do OpenCode faz o deploy a partir da última release remota, sem depender de
  um clone local (#410). O escopo `affected` do gate seleciona os testes que leem corpos de prosa
  (#448). Uma tarefa abandonada pode ser marcada `(dropped → <id>)`, e o check 2 do verifier a
  aceita quando a substituta foi entregue (#449). Um executor sem `Task` roda o develop e a
  varredura de dependências sem sub-agente (#451).

## 7.16.0

**O MCP do quenching passa a ser o caminho obrigatório, e completo, em cada harness.** O deploy liga
  o servidor `cq mcp` inteiro, não só as specs, para OpenCode, Claude Code e Copilot, com timeout
  adequado e `enabledMcpjsonServers`, e os agentes usam as tools `quenching.*` no lugar do `cq`
  pela shell. Uma leitura de status cai de 0,58 s para 0,02 s, e o servidor sobe em 0,13 s
  (#316–#325, #328, #334, #352, #367).

**Os hooks rodam num processo só, sem `uv run`.** Quatro hooks deixam de abrir um `uv run …
  python` cada, e um `.venv` sem `pyvenv.cfg` não bloqueia mais nada. O deploy por harness grava a
  profundidade de subagentes do OpenCode a partir da configuração do projeto e libera os
  diretórios dos worktrees (`external_directory`), para que os slots não travem em permissão.

**O fluxo de specs fica mais barato e mais rápido.** No autopilot, um único runner faz execute e
  conclude, e o verifier roda uma vez. O preflight cai de 4,8 s para cerca de 2,5 s, `specs list` a
  frio de 2,3 s para 0,64 s, `specs create` de cerca de 6 s para cerca de 30 ms, e o gate `affected`
  com diff vazio de 50,7 s para 21,5 s (#333, #340, #342–#350, #353, #361, #363–#366, #368,
  #372–#377).

**Menos carga de antivírus.** O deploy pré-compila o bytecode do payload, então a primeira chamada
  ao `cq` num alvo recém-instalado grava 0 `.pyc` em vez de 44, e os caches do quenching ficam sob
  uma raiz só. O `cq doctor --antivirus` lista os caminhos exatos a excluir (repositório, slots e
  caches) e imprime os comandos para o Defender, sem aplicar nada. Ele recusa rodar fora de um
  repositório e nunca sugere a raiz do disco, a home, um ancestral dela ou o temp do sistema. Ele
  reconhece repositórios com `--separate-git-dir` e o checkout principal a partir de um slot, mesmo
  com edições não commitadas. O doctor também recomenda `core.untrackedCache` (#387, #388, #391,
  #394, #397, #400).

**Também:** o plugin OpenCode vitrine volta a carregar (`first()` restaurado) e ganha um bench de
  warnings no gate (#381). O `cq git audit` passa a reportar o executor Codex efetivo para a check
  11 do verifier (#382).

## 7.15.0

**A exigência de CI verde passa a ser configurável.** `shared.ci.enforce` (`required`, que é o
  padrão e o comportamento de antes, `when-present` ou `off`) decide em um só lugar se o
  `cq git pr merge`, o `/release` e o fluxo de specs exigem CI. Check vermelho, pulado ou ilegível é
  recusado com qualquer valor; quando o CI é relaxado, o merge exige o gate local verde no lugar. A
  chave só é lida da camada do projeto, e o `/quenching-security status` a reporta (#274).

**A suíte de testes roda no Windows.** Os testes que dirigem ferramentas falsas e processos filhos,
  os de git, worktrees, slots e limpeza, e os de specs, portal, sessão, deploy e conhecimento deixam de
  depender de caminhos POSIX, de symlink com privilégio de administrador e do `bash` do WSL; o
  registro de projetos do usuário fica isolado nos testes. Somado à 7.14.0, o gate local no Windows
  cai de 276 falhas e 12 erros para 2 falhas (#265, #266, #267).

## 7.14.0

**`## Tasks` aprovadas não perdem mais o que foi combinado.** Depois de `approved`, o `--write` da
  seção `Tasks` é recusado quando uma task some ou muda o `verify:`, o `files:`, o `cwd:` ou o texto:
  a seção passa a aceitar só acréscimos, regra declarada em `artifacts.md` (#263).

**O `cq components session cache` mede o que antes ficava de fora.** Os subagentes do Claude Code
  entram na conta, uma coluna nomeia o host, o contrafactual mostra o custo com o outro TTL de escrita,
  e `--inflow` conta o que entra no contexto por origem, com tamanho e releituras, para Claude Code e
  OpenCode (#261).

**O execute e o verify provam pela base e pela superfície real.** A primeira execução roda uma
  linha de base (o `verify:` da primeira task) antes de qualquer código, e um vermelho ali vai direto
  para a rota da base (#270); o `verify:` passa a ser orientado a provar o comportamento pela
  superfície que o usuário usa (#271).

**O gate local roda no Windows.** `.gitattributes` fixa LF (CRLF só em `*.cmd` e `*.bat`), o gate
  resolve o `python3` do `.venv` e roda o citation-check com o `bash` certo, o citation-check passa
  no Git Bash, e os helpers de teste (`_tools.py`) cobrem bash e ferramentas falsas (#273).

**Também:** o check de escopo do spec-verifier não reprova mais os arquivos que o deploy regenera de
  uma fonte alterada (#272).

## 7.13.0

**Cada leitura do `cq` abre metade dos processos git, e os agentes preferem o MCP.** Dentro de uma
  chamada, o ref resolvido, a URL do remote e a árvore da store por sha são reaproveitados: `cq specs
  status` cai de 15 para 8 processos git, e `show`, `next` e `section` de 9 ou 10 para 5 ou 6, com
  saída idêntica. Quando as tools `quenching.*` estão presentes, os agentes as usam no lugar da shell:
  num ciclo de cinco leituras, 1 processo Python e 8 git contra 5 e 31 (#246).

**O autopilot filtra por relevância e lê uma orientação por projeto.** O `shared.guidance.<flow>`
  (autopilot, improve, develop, execute, review) entra no schema; o autopilot lê
  `shared.guidance.autopilot` e o scout classifica cada spec como `relevant`, `superseded`, `stale` ou
  `needs-human`, incluindo membros abertos de épicos de rodadas anteriores (#224). O conclude lê uma
  vez o digest dos atritos da sessão (cerca de 800 tokens) e propõe a correção mínima de cada spec que
  captura, sem custo quando não acha a transcrição (#2217).

**O `opensource` pega mais antes de abrir um repositório.** O `readiness` reconhece tenants de SaaS
  como identificador interno, varre `HEAD`, diffs e mensagens do histórico contra uma lista de termos
  do dono (`--denylist`, sem nunca ecoar o termo) e exige a proveniência do código (#1962); o `status`
  avisa quando o README de um projeto com interface não mostra imagem e quando vendor ou templates
  distorcem a linguagem que o GitHub exibe (#1965).

**Também:** o `estimate` nomeia os três arquivos que mais pesam em cada seção e não conta o manifesto
  do deploy (#2165); o `handoff facts` traz o estado git em voo, com arquivos sujos, commits sem push,
  stashes e worktrees (#227); o citation-check passa a varrer `docs/standards/`, com 20 citações `§`
  mortas corrigidas (#2253); e o padrão de vazamento `home-slug` não acusa mais `--root` nem
  `temp-root` quando o `HOME` é o do usuário root (#2201).

## 7.12.0

**O quenching funciona no Windows.** O lançador `cq` gerado pelo `cq deploy` não re-divide mais
  argumentos com espaço (`cq specs new "<título>"` funcionava só pelo `cq.cmd`); o despachante lê e
  escreve stdin, stdout e stderr em UTF-8, em vez de corromper em silêncio corpos com acento ou
  quebrar numa seta; as chamadas a `git`, `gh` e `az` com `text=True` passam a declarar o encoding,
  com um lint que impede a regressão; o `cq deploy` com `core.autocrlf` não acusa mais como editados
  arquivos limpos; e o job Windows do CI falha quando um passo roda zero testes (#225, #226, #228,
  #229, #2221).

**O `cq deploy` registra sempre o servidor MCP `quenching`**, para Claude Code, Codex e OpenCode,
  sem exigir `shared.mcp`, que agora só sobrescreve o mount e o prefixo do Python (#235).

**O `cq` pesa menos a cada chamada.** O pilar specs importa só o subcomando chamado, e a leitura de
  config não arrasta mais o pacote `codex` nem `statistics`: `cq specs status` cai de 280 para 176
  módulos e `cq specs --help` de 281 para 172, sem `http.server`, `email` nem `socket`. Um teste de
  orçamento de import impede a regressão; o piso continua Python 3.11 (#231).

**Também:** o ledger da vitrine passa a classificar como escrita os verbos `cq` que gravam (#208), e
  o citation-check resolve os pares `cq` e mais alvos `§`, sem cair calado no arquivo que cita
  (#2249).

## 7.11.1

**O `cq git pr merge` aceita PR sem checks sob `--allow-no-checks`** e carimba o `--spec` no Azure,
  para provedores sem CI; a conclusão de PR no Azure vai pela rota do repositório (`az rest`), não
  pela do projeto, que recusa PATCH; e um slot sem linha no reconcile se libera com
  `cq worktree release` (#220).

## 7.11.0

**O `cq specs` pega o que antes passava calado.** O `validate` acusa um fence não fechado dentro de
  uma seção e um `after:` de task que nomeia rótulo inexistente ou forma ciclo (`sp-after-unknown`,
  `sp-after-cycle`), e o `next` marca essas linhas em vez de responder `blocked` para sempre; o
  `section --write` recusa um fence aberto e um corpo vazio, que antes apagavam seções; o
  `cq specs parallel` respeita o `after:` dentro do grupo; e o `cq knowledge nav` recusa um
  `nav = [` sem fechamento (`nav-unclosed`) e não congela num colchete desbalanceado (#161, #164,
  #169, #176, #188, #213, #215, #219).

**O git deixa de tratar branch sem trabalho próprio como mesclada.** A evidência de merge, os slots,
  o `stale` e o `prune` usam a mesma regra (`has_own_work`): uma branch recém-cortada ou só
  avançada por fast-forward não é apagada nem dada como mesclada; o `cleanup` recupera slots; o
  `cq git base` aceita branch padrão com barra (`team/main`); o `refresh` distingue base remota
  ausente de fetch que falhou; e os `sharedPaths` com `.` e a descrição do PR no Azure foram
  corrigidos (#89, #142, #155, #156, #159, #160, #162, #163, #167, #178).

**O pre-push examina só o que vai publicar, e falha fechado.** O leak e o identity no pre-push não
  reexaminam commits que o remoto já tem, validam o `local_sha`, reconhecem o sha de deleção em
  sha256 e não recusam com exit 2 um sha remoto ausente do clone (#168, #180, #185).

**O executor do Codex endurecido.** A guarda recusa quando o `git status` ou a leitura de refs
  falha (`refsUnreadable`), um caminho `./docs/…` não contorna mais a recusa de `docs/`, o
  `implement` usa o mesmo modelo pequeno que o `eligible` reporta, e o `probe` lê um erro em texto
  puro (#194, #197, #200, #202, #204, #214).

**Correções:** o servidor `cq mcp` responde erro a `params` que não é objeto em vez de cair (#198);
  o `cq delivery doctor` aceita CI válido (`"on":`, Azure sem `trigger:`, GitLab sem `rules:`,
  `container:`) (#201); o digest de sessão atribui a correção ao estágio certo e devolve a janela
  das execuções diretas (#173, #186); o `session cost` mede a sessão atual (#177); o `cq deploy
  --modules all` sai em ordem determinística e não deixa skills órfãs (#147, #154); o toolchain
  reconhece `yarn.lock` e `pnpm-lock.yaml` e o `doctor` nomeia o que falhou (#148, #152); o
  `proof ratchet` diz o que gravou (#149, #158); o `--affected` segue imports indiretos (#146); a
  configuração nomeia uma folha desconhecida em namespace conhecido (#153); a listagem e a nav do
  knowledge ignoram docs privados `_` (#172, #187); o check de glossário lê o molde documentado
  (#171); a ponte OpenCode restringe o `task` do orquestrador (#157); o corpo do orquestrador trata
  `stamp-failed` e `checks-unreadable` no merge (#217); e o README do `quenching-hud` aponta a
  instalação certa (#216). Dependências do `uv.lock` atualizadas (#166).

## 7.10.0

**Chega o `quenching-cache`, a faixa do cache de prompt.** Um plugin novo do marketplace
  (`integrations/claude-cache/`, derivado do cache-maxxing, MIT) mostra acima do prompt quanto tempo
  o cache segue quente, quanto custa a próxima mensagem e o que fazer. O `/quenching-cache handoff`
  escreve o handoff da conversa e o guarda ao lado da spec da branch, e o `/quenching-cache stats`
  lê o `cq components session cache --usd`. A tabela de preços e as chaves `shared.cache` são do
  `cq`, e o handoff ganhou um verbo só, `cq specs handoff`, com um template (#115).

**O `cq deploy` distingue edição local de mudança upstream e ganhou `--remove`**, e as salvaguardas
  da revisão ECC entraram juntas: o leak gate pega tokens de provedor prefixados e Unicode oculto, um
  hook avisa quando um comando de shell pula os hooks do git, e o pilar de segurança aponta grants de
  agente arriscados já commitados (#124).

**A revisão cruzada do Codex saiu.** O `cq codex review` e a guarda git exclusiva dele foram
  removidos; `shared.codex.crossReview` e `shared.codex.model` deixam de ser lidos, e um valor
  remanescente é ignorado e nomeado em `warnings`, sem recusar a configuração. O executor do Codex
  continua (spec 2199, #123).

**Um erro preexistente encontrado durante a execução tem rota própria:** provado vermelho na base,
  ele vira uma task `[fix-preexistente]` quando cabe na spec ou uma spec capturada quando não cabe;
  um vermelho não contido continua FAIL, e a supressão dentro de uma task de correção é FAIL no
  `spec-verifier` (spec 2203, #125).

**O run_evals mede uma mudança contra uma ref de base** (`--arms with,baseline --baseline-ref`),
  com `deltaVsBaseline` no benchmark (#116).

**Correções:** o autopilot reconfere um worker parado antes de encerrá-lo (spec 2198, #122); o gate
  do repositório fixa TZ e locale em toda execução (spec 2197, #121); o preflight distingue uma
  branch atrás do remoto de um remoto que recusa escrita (spec 2193, #117); o `warn-git-add-all`
  avisa só num `git add` que roda, não num texto que o menciona (spec 2196, #120); o status de
  segurança reporta `write-all` como sem limite (spec 2195, #119); e o drift de runtime do toolchain
  lê uma restrição `>=` como piso, não como pin (spec 2194, #118).

## 7.9.0

**Os hooks implantados rodam no harness do GitHub Copilot, em qualquer shell.** O Copilot (a janela
  Agents do VS Code e o Copilot CLI) lê o `.claude/settings.json` e o `.mcp.json` do alvo como seus,
  e no Windows roda o comando do hook pelo PowerShell ou pelo cmd: a linha em bash falhava, e a
  falha num `preToolUse` negava a ferramenta. Cada hook que o `cq deploy` instala é agora uma linha
  só, `<prefixo python> -I -c "…"`, sem `$`, crase, `%`, `!` nem aspas internas, que bash, PowerShell
  e cmd entregam iguais ao Python. O prefixo é o `shared.mcp.command` declarado, ou `python3`.
  `deny-claude-coauthor` e `warn-git-add-all` viraram corpos Python (`assets/hooks/<nome>.py`), leem
  o `tool_input` do Claude e o `toolArgs` do Copilot, e casam também com o PowerShell. Uma entrada
  `.sh` antiga é reescrita no lugar no próximo deploy. O manual orienta abrir a sessão do Copilot em
  **Branch**: a worktree é do `cq git worktree add` (spec 2192, #113).

**O painel de specs chega ao Claude Desktop** como mod instalado à parte, com o grafo de
  dependências, os épicos e a configuração (spec 2191, #114).

**A página de configuração do OpenCode lembra o projeto** quando o Settings abre fora da sessão, e
  o painel de specs ganhou o atalho para ela (spec 2189, #103).

**O Codex nasce desligado em projeto novo:** `shared.codex.crossReview` passa a `off` e
  `executor.enabled` a `false` quando o repositório não declara nada (spec 2190, #104).

**A estimativa ficou mais fiel.** O `cq specs estimate` desconta caminhos que o repositório declara
  gerados ou editados por ferramenta (#109), encontra o corpo do execute no layout instalado (#110) e
  usa o orçamento padrão de worker de 200000 tokens (#112).

**O deploy adota o arquivo sem dono que já tem os bytes gerados**, em vez de recusar a execução
  inteira com `ct-deploy-unowned` (#111).

## 7.8.0

**A spec só é arquivada depois do merge, as worktrees viram slots reaproveitáveis e a configuração
  se edita pelo OpenCode.** O `cq specs promote --to archive --outcome done` recusa
  `sp-not-merged`, sem `--force`, até o trabalho estar provadamente mergeado (tip ancestral de
  `origin/<base>`, registro `merge:` ou PR MERGED). O novo `cq specs reconcile [--write]` é o único
  verbo pós-merge: busca uma vez, arquiva cada spec mergeada que já tem `## Outcome`, aponta
  `needs-human` para as demais e libera o slot da spec. O `conclude` escreve o `## Outcome` antes do
  PR e arquiva no passo 8, depois do merge, e o `next --front` lista `mergedNotArchived`. O
  `cq git worktree acquire | release | slots` mantém worktrees reaproveitáveis em
  `../<repo>-slot-<n>`: a spec troca de branch numa árvore já aquecida, com a `.venv` intacta, em vez
  de o antivírus reescanear uma árvore nova. O `git worktree lock` é o mutex. O
  `shared.worktreeSlots.max` (12) é o teto, que recusa nomeando quem segura cada slot ou espera com
  `--wait`. O `min` (4) é o piso que o `stale`/`prune` mantêm. O `worktreeSetup` roda a cada acquire
  e precisa ser idempotente (`sp-config-setup-idempotence`). A configuração ganhou um registro único
  de chaves (`cq config schema [--values]`) e uma camada local `.agents/quenching.local.json`, fora do
  git, aplicada por escopo. O `cq config set|unset --layer project|local` é o escritor. A vitrine do
  OpenCode, agora no SDK 2.3.0, traz uma página **quenching** nas Configurações, com categorias,
  tooltips, selo da camada de origem e "restaurar padrão". O gate faz o typecheck da vitrine. Também
  entram neste release: o `conclude` retira a worktree da spec depois de confirmado o merge (#101), e
  uma renomeação passa a varrer o corpus e o `conclude` revisa o próprio fluxo (#100).

## 7.7.0

**O painel do OpenCode mostra onde uma spec está: o que ela espera, quem espera por ela, o que o
  épico compõe e de que épico ela é membro.** A aba **Dependências** do detalhe lê o grafo inteiro
  numa chamada só — `cq specs schedule --all`, que agora alarga a seleção para todo o store,
  arquivadas e sem aresta incluídas, e recusa `--spec` junto com ela (`sp-conflicting-selection`) —
  e lista, acima, as specs que o `dependsOn` nomeia e, abaixo, as que nomeiam esta, cada linha
  clicável, com a etapa de arquivo, o caminho crítico, o atraso e a janela que o `schedule` já
  derivava. Num épico, a mesma aba mostra o bloco **Specs deste épico**: os membros na ordem
  declarada, com o estado de cada um, o que ele espera dentro do épico e o progresso do conjunto,
  sem uma leitura a mais — a composição já vinha no `status --spec` que o painel lia e descartava. A
  outra ponta veio junto: o `schedule --all` passa a emitir `composites`, o índice inverso de quem
  nomeia quem, e um membro ganha o bloco **Parte de** com o épico e o rótulo que ele lhe deu —
  composição lida de trás para frente, porque o `epic:` do frontmatter é depreciado e o vínculo mora
  no `## Tasks` do composto. Um grafo é uma leitura em massa por checkout, em cache por 30 s e
  compartilhada em voo; um `cq` anterior degrada para o grafo aberto em vez de falhar, e a lista
  marca com o chip `épico` a linha cujo `workItemType` é épico.

## 7.6.0

**O alvo declara o custo do run, e o doutor cobra a diferença entre as três provas.** O
  `proof.cost` em `.agents/quenching.json` nomeia a raiz temporária (`isolated` ou `system`), o
  orçamento de workers (`auto` ou um inteiro) e os três escopos — o que uma task paga, o que o
  fechamento paga e o que o CI paga. O `cq proof doctor` reporta `pf-cost-undeclared` para a chave
  que falta, `pf-temp-shared` para raiz no disco da máquina, `pf-scope-wide` quando o fechamento é o
  CI e `pf-task-wide` quando a task é o fechamento: uma task paga a prova **dirigida** — o arquivo ou
  diretório que ela tocou —, o fechamento paga a **seletiva** do diff dentro do gate, e o CI e o
  release pagam a **inteira**. Como a cadência não mora no comando, ela continua onde já morava: na
  política `verification` da spec (`per-task`, `per-section` ou `end-of-plan`). A declaração é
  renderizada na zona gerada do README de provas, então o que o alvo lê e o que ele declara não
  divergem; a norma `ci-cd/test-cost.md` acompanha o plugin e explica a adoção sem os helpers deste
  repositório. Nada disso instala runner: a frente ensina o contrato e gradua a declaração.

## 7.5.0

**A suíte e o gate deixam de escrever centenas de megabytes no disco.** O gate resolve um único
  temp root em RAM (`$XDG_RUNTIME_DIR`, `/dev/shm` ou um Dev Drive no Windows, com o temp do sistema
  como último recurso e um `NOTICE`) e o remove no fim, inclusive em SIGINT/SIGTERM; a suíte com
  `-n auto` caiu de 688,6 MB e 54.538 escritas para 1,7 MB e 1.536, e o gate inteiro de 723,2 MB para
  36,3 MB. O mesmo bootstrap dá a todo `git` um arquivo de configuração do run
  (`GIT_CONFIG_GLOBAL`), então hooks, assinatura e `init.defaultBranch` da máquina não entram num
  teste. Um orçamento de workers em arquivos com lock de kernel divide os núcleos entre gates
  concorrentes, e uma execução aninhada roda serial dentro da cota do pai em vez de enfileirar.
  **Três camadas, um gate:** `scripts.toolchain.test --affected` para a task, o gate com
  `QUENCHING_TEST_SCOPE=affected` no fechamento (piso de cobertura `SKIPPED`) e a suíte inteira no CI
  e no `/release`; `QUENCHING_FULL_GATE=1` força a camada completa mesmo com um escopo exportado no
  shell, e a skill de release passa essa flag para que uma tag nunca seja decidida sobre um
  subconjunto. Os testes das próprias ferramentas rodam no job Windows.

## 7.4.0

**`cq git stale` separa cache regenerável de ignorado que pode guardar trabalho.** Cada worktree
  avaliado passa a carregar `ignored: {regenerable, unrecognized}` e motivos granulares
  (`tracked-changes`, `untracked-files`, `ignored-content-unrecognized`) no lugar do rótulo único
  `dirty-or-ignored-content`. O conteúdo que o repositório recompõe — a lista embutida de caches de
  Python somada ao `shared.regenerablePaths` declarado — não bloqueia nem alerta; qualquer outro
  ignorado é listado por caminho e mantém o worktree preservado. Um worktree mesclado, limpo,
  destravado e sem ignorado não declarado vira `candidate` e `recommended: true`; a remoção continua
  exigindo a confirmação do dono e nunca usa `--force`.
  **`worktree retire` lê a mesma fonte** (`quenching/git/ignored.py`), então o `.venv` que travava o
  cleanup orquestrado também deixa de travar o `retire`. A lista embutida cobre caches inequívocos
  (`.venv`, `__pycache__`, `.pytest_cache`, `.ruff_cache`, `*.egg-info`, `.coverage`, `.coverage.*`,
  `node_modules`, …) e deixa `build/` e `dist/` para o alvo declarar. O `cleanup.md` ganha a decisão
  D3, separada das branches, com as duas classes e os caminhos exatos.
  **Compatibilidade:** o rótulo `dirty-or-ignored-content` sai de `blockers` — quem casava a string
  passa a ver `tracked-changes`, `untracked-files` ou `ignored-content-unrecognized`.

## 7.3.0

**A home `communications/` entra na árvore canônica e `type: communication` dispensa `resource`.**
  O aviso já enviado a um público — incidente, mudança, release — passa a ter casa própria no
  bundle: uma página por aviso, datada no caminho (`<ano>/<aaaa-mm-dd>-<slug>.md`) e na ficha, com
  `index.md` reservado na home e em cada ano. O tipo `communication` entra na tabela por home e em
  `TYPES_WITHOUT_RESOURCE`: um aviso operacional muitas vezes não aponta para ativo nenhum, e o
  `resource` que ele **tem** continua sendo resolvido. O roteiro do `/quenching-knowledge add`
  ganha a linha e o desempate contra `documentation/`; o caminho do `/quenching-knowledge align`
  deixa de tratar a home como fora da árvore.

## 7.2.0

**`cq git worktree add` roda o `worktreeSetup` declarado.** Logo depois do corte e do link, o
  próprio verbo executa uma vez o setup declarado em `.agents/quenching.json`, com cwd dentro do
  worktree novo, e todo chamador (skill, subagente, humano) recebe um worktree pronto. A declaração
  é lida da base cortada, nunca da árvore de quem chama. O comando é impresso literalmente e a saída
  vai para stderr, de modo que `--json` segue parseável (`setup`: `command`, `exit`, `ok`). Uma falha
  do setup é exit 1 e não desfaz o worktree. `--no-setup` pula a etapa.
  **Segurança:** quem tem o grant do verbo passa a rodar o setup do repositório sem novo prompt; a
  declaração rastreada é o consentimento (`git/isolation.md`).

## 7.1.0

**Uma skill roteadora por vertical ou front, e a invocação `/quenching-<vertical> <fluxo>`.**
  Cada fluxo é uma reference da skill da vertical (`quenching-specs`, `quenching-git`,
  `quenching-knowledge`, `quenching-components` e uma por front), que escolhe o fluxo pela própria
  tabela e concede a união dos grants dos fluxos. **O deploy do tag `7.1.0` reescreve a superfície do
  alvo**; num repositório que ainda carrega a família antiga de comandos,
  `cq components migrate --write --router` agrupa a família sob o roteador com as references dentro
  (ADR 0019).

**A fonte é escrita no dialeto do alvo, nas raízes `quenching/` e `integrations/`.** `plugins/` sai.
  O `cq deploy` reescreve só o frontmatter, o cabeçalho gerado, os grants e o launcher, e recusa uma
  fonte que ainda carregue marcador de plugin; o HUD do Claude e o vitrine do OpenCode passam a viver
  em `integrations/`. Os módulos acompanham: `quenching-git`, `quenching-knowledge` e
  `quenching-components` entram, e `quenching-align` vira apelido de `knowledge,components`. O layout,
  o modo de deploy e os perfis de instalação estão em `source-layout.md`, `deploy-mode.md` e
  `install-profiles.md`.

**O deploy instala os hooks.** Cada módulo declara seus hooks em `assets/modules.json` e o `deploy`
  mescla o `.claude/settings.json` do alvo, preservando as linhas de atribuição; um `settings.json`
  que não é arquivo é recusado em vez de sobrescrito.

**Allowlist de identidade no git.** `shared.gitIdentity.allowedEmails` recusa em exit 2 o commit ou o
  push cujo autor não casa a lista exata ou o padrão `fnmatch` declarado. Ausente a chave, nada é
  julgado.

**O orçamento de 100k do worker vira estimativa de tamanho.** O `spec-runner` não devolve mais
  `STATE: continue` com `NOTE: budget:`: ele termina a spec e reporta o pico, e `execute` sob
  `autonomous` imprime e segue. O orçamento do conductor (150k) continua o único stop, entre waves; o
  da sessão principal (200k) continua oferta. `context-discipline.md` §Measured context budgets passa
  a separar estimativa de tamanho de limite de parada, e `cq specs estimate --worker-budget` continua
  usando o número para recomendar decomposição.

## 7.0.2

**A cor transparente dos tokens vira cor Typst.** O `tokens.typ` projeta `srgb`, `srgb-linear`,
  `hsl`, `oklab` e `oklch` como construtor de cor do Typst, `alpha` incluso, para o template consumir
  o token em `fill:` ou `stroke:`; um espaço que o Typst não constrói mantém a string CSS portátil, e
  o adaptador nunca converte wide-gamut por conta própria. A linha do `srgb` opaco mantém os bytes que
  os repositórios instalados já carregam.

**O ciclo de spec para de pagar contexto que já está quente.** Um `needs-human:` respondido volta ao
  MESMO agente por `SendMessage`, dentro da janela medida em `cq components session cache`, em vez de
  um relançamento frio — que continua sendo a resposta honesta para `budget:`, host sem canal,
  `agentId` perdido, decisão fora da janela e repetição de uma decisão já registrada. A resume conta
  em `resumes:`, nunca em `launches`, e vale também para o `spec-runner` em economy mode.

**O relatório fixo carrega o exit do gate em campo próprio.** `GATE_EXIT:` fica ao lado de `GATE:` em
  todo STATE, e o verifier lê o código como claim, sem garimpar número em prosa; linha omitida é
  inconclusiva, nunca passe.

**Task que não escreve arquivo se declara `files: (operational)`.** O marcador é o `files:` inteiro —
  `validate` recusa misturado com caminho (`sp-files-operational`), a operacional sem `verify:` avisa
  (`sp-operational-no-verify`), o grupo `[P]` fica inelegível e o Codex não a recebe. `next` e
  `show --task` entregam `operational: true` com `files: []`, e é o flag — nunca a lista vazia — que
  dispensa o sha no verifier; o scope check continua cobrando qualquer arquivo que a task escreveu. O
  template e o schema documentam a anotação em lockstep byte a byte.

**Sob `autonomous` o `conclude` abre o PR.** O run publica sozinho depois do gate verde, em qualquer
  complexidade, porque a publicação não pode depender de um orquestrador que talvez não exista; o
  `spec-orchestrator` adota esse PR no PASS do verifier em vez de abrir um segundo.

**O corte de worktree aceita a base suja sob autorização explícita.** O passo 1 do autopilot decide o
  checkout sujo e grava a decisão no round record e no `## Design` do épico antes do lançamento que
  depende dela; o corte autorizado parte de `origin/<base>` e reporta os caminhos que ficam na base,
  nunca dentro da worktree. O formulário Branch, que roda `git checkout -b` no próprio checkout,
  continua recusando.

**O `## Design` do épico passa a ser leitura, append e uma escrita.** `cq specs section --write`
  substitui a seção, então as decisões do dono delegado viram bullets datados escritos antes do
  lançamento; o brief do passo 5 abre com o prefixo fixo e fecha com as variáveis, e o develop
  pergunta na composição quais testes a task toca, para declará-los em `files:` junto da
  implementação.

## 7.0.1

**Painel Specs do OpenCode sem depender do `cq` no PATH.** O `quenching-vitrine` passa a rodar o
  `cq` do checkout de onde é carregado (`plugins/quenching/assets/bin/cq`) para a checagem de versão e
  o deploy, na ordem `QUENCHING_CQ` → checkout do plugin → PATH; as leituras de spec continuam
  preferindo o `.agents/quenching/bin/cq` do projeto. Scripts Python rodam pelo interpretador
  (`python3`; `py -3` ou `python` no Windows) e o shim do `--runtime uvx` pelo `cq.cmd` via `cmd.exe`,
  o que destrava o painel no Windows. Requisito do painel: Python 3.11+ e git. Para atualizar, basta
  atualizar o checkout e reiniciar o OpenCode.

**Delivery reconhece `rustup toolchain install` como setup do job.** Um job que instala a toolchain
  Rust por `rustup` deixa de ser acusado de `delivery-setup-missing`.

**Deploy por clone deixa de vendorizar o `quenching_launch.py`**, como o deploy por uvx já fazia; a
  documentação explica o placeholder `<tag>` do uvx e o `--modules` no upgrade.

**Dependências**: `actions/setup-python` 7.1.0, `astral-sh/setup-uv` 10.3.3, `ruff` 0.17.3,
  `coverage` 7.17.0, `pytest` 9.2.0, `zensical` 0.0.73.

## 7.0.0

**Quebra: o quenching deixa de ser distribuído como plugin e passa a ser servido só por instalação
  no repositório alvo (`cq deploy`).** Saíram os oito plugins de módulo do Claude e o
  `quenching-specs-reader`, o plugin Codex com seu marketplace (`.agents/plugins/marketplace.json`),
  a distribuição OpenCode em `~/.opencode/`, os seis geradores e validadores dessas árvores,
  `cq components translate` e a checagem de upgrade do Codex no gate e na CI. **Quem instalou pelo
  marketplace** deve desinstalar os plugins `quenching-*` (menos o `quenching-hud`, se quiser a faixa)
  e rodar, a partir de um clone deste repositório no tag `7.0.0`,
  `python3 plugins/quenching/assets/bin/cq deploy --target <repo> --write`; os comandos passam a se
  chamar `/quenching-<front>-<verb>`. Ficam como plugin só o `quenching-hud` (único item do
  marketplace), o `quenching-vitrine` — painel Specs do OpenCode Desktop, adotado nesta versão — e o
  agente operador do Omnigent. `assets/modules.json` vira o manifesto do deploy (schema 2), o lockstep
  de versão cobre a fonte, o HUD e o marketplace, e as checagens de carga da superfície e o braço
  `with` das evals medem alvos instalados por `cq deploy` (ADR 0017, que supera o 0013).

**Skills roteadoras por vertical.** Specs, knowledge, components e git ganham um ponto de entrada
  cada (`quenching-<vertical>-<vertical>`), com os fluxos em references e os atalhos fora da lista do
  modelo; o align dos repositórios alvo propõe o roteador da família e estende verticais sem editar os
  agentes do pacote.

**Contrato de confiança no intent.** Os gears deram lugar a profundidade calculada e autonomia
  declarada: o desenvolvimento roda na sessão principal com perguntas em lote e refino escolhido por
  necessidade, e a execução aprovada segue sozinha, registrando decisões e parando só em bloqueio
  real.

**Cinco agentes de spec** — runner, verifier, reviewer, scout e orchestrator; git e decomposição
  viraram fluxos das verticais.

**Medição por harness.** `cq components session cache` publicado, `session context` mede sessões do
  OpenCode, o worker do OpenCode ganhou orçamento, e a medição por harness foi refeita e registrada em
  `context-discipline.md`.

## 6.14.2

**A regra do `AGENTS.md` para no PR quando o humano não declara autonomia.** O molde do harness
  raiz mandava um pedido omisso rodar o fluxo inteiro — PR/merge e deploy inclusive. A fronteira
  agora é o **PR**: um pedido que nomeia a mudança ("implemente X melhoria") vai até o PR aberto sem
  parar para perguntar, e **merge e deploy só rodam quando o humano declara autonomia no próprio
  pedido** ("faça de forma autônoma", "PR e merge", "até o deploy"); sem essa palavra o run termina
  no PR, nomeado para o humano decidir. A skill `components:harness:align` mantém a linha como KEEP
  e diz a mesma fronteira.

## 6.14.1

**Um membro de épico com a branch renomeada depois do carimbo deixa de aparecer `unverified`.** O
  `epic status` só aceitava o estado do PR quando o head era igual ao `branch.work` gravado, e o
  `branch:` é write-once: uma branch renomeada depois do stamp — como as specs 984570 e 1018611
  fizeram — ficava com o nome velho no registro e a entrega provada pelo merge virava "PR #N state
  could not be read". Agora o estado é aceito quando o membro carrega um record `merge:` que nomeia
  **o mesmo** PR e esse PR está `MERGED`; `merge.pr` diferente, PR aberto e membro sem record
  `merge:` continuam fora, e a derivação segue marcando `unverified`.

## 6.14.0

**Arquivar uma spec não pede mais aprovação ao humano.** `specs_promote` e os registros `reviewed`,
  `merge` e `outcome` deixaram de abrir `elicitation/create` na superfície MCP: num fluxo autônomo
  — e em qualquer cliente sem `elicitation`, onde a resposta era `mcp-confirmation-unavailable` — a
  conclusão parava no pedido de aprovação e o agente voltava ao humano no meio do processo. A
  decisão humana continua recolhida **uma vez**, no registro `approved` (`by=human`, e só numa spec
  que cumpriu o gate de pronto); o que o fluxo conclui depois disso roda como os verbos do CLI, que
  nunca pediram confirmação. O `promote` segue recusando (exit 2) o que o gate de conteúdo recusa —
  `## Outcome` vazio, tarefa aberta sob `done` —, e continua sem `--force` pela superfície.

**`outcome` saiu do enum de `specs_record`.** A ferramenta o listava e sempre falhava com
  `sp-record-not-writable`; `specs_promote` é o único escritor do carimbo, e agora a descrição diz
  isso.

**Um pedido de desenvolvimento é um pedido para rodar o fluxo inteiro.** O molde do `AGENTS.md`
  raiz, que a skill `components:harness:align` escreve, passa a carregar a regra: "implemente X
  melhoria" é um pedido para construir — develop, execute, conclude, PR/merge, deploy —, e só "crie
  uma spec para X" para na spec. A linha é KEEP onde o repositório tem store de specs, e a skill a
  mantém em toda realinhagem.

## 6.13.0

**The knowledge front reads and writes OKF v0.2.** A bundle may declare
  `okf_version: "0.2"`; `0.1` is still read under the spec's fallbacks. The validator now
  checks the optional v0.2 families when they are present — `generated` (`by` actor + `at`
  ISO 8601 datetime), `verified`, `status`/`stale_after`, `sources`/`usage_window`, and the
  `Attested Computation` type — and reports a malformed value without rejecting a bundle that
  omits the family. The actor convention is `human:<id>`, `process:<id>` or
  `<producer>/<version>`.

**`generated.at` supersedes `timestamp`; the legacy key stays readable.** Templates, the
  alignment molds and the capture commands now write `generated: { by, at }`. A doc that still
  carries only `timestamp` is not a finding: it is the v0.2 fallback, and rewriting it without
  an evidenced actor would fabricate provenance. `cq knowledge status` and `--activity` read
  `generated.at` first and fall back to `timestamp`.

**`generated: true` is the projection marker, not the family.** The generated-glossary marker
  keeps its name; the validator only reads the v0.2 family when `generated` is a mapping.

**The reference is the canonical v0.2 text.** `knowledge-align/okf-spec.md` now condenses
  `GoogleCloudPlatform/open-knowledge-format/SPEC.md` (the old `knowledge-catalog/okf/` copy is
  a frozen v0.1 snapshot), including the `Attested Computation` contract and the
  `sources` footnote attribution.

## 6.12.0

**Spec store writes accumulate locally, and the store branch keeps one commit.** A write to the
  git-backed store lands in the local ref `refs/quenching/pending/<branch>` instead of pushing. That
  ref holds one commit, replaced on each write, and reads see it. The pending change reaches the
  remote only at a sync point:
  - create, archive or restore, import, and `write_config`;
  - the new `cq specs push [--drop <id>…]`;
  - the end of `cq git push`, `pr create` and `pr merge`.

  A sync sends one parentless commit under `--force-with-lease`. It falls back to a fast-forward
  when the remote refuses rewrites. Conflicts are judged per spec id at the sync. Card transitions
  fire once per sync, and `cq specs status` reports unsent local writes. ADR 0016 records the
  decision.

**Every module is visible to the router again.** Claude Code 2.1.312 puts a plugin's `bin/` on
  `PATH` only when the directory exists. Every principal module except `quenching-specs` now ships a
  non-executable `bin/README` marker, so the router discovers its siblings. Without it, a bare
  `cq knowledge …` refused with "module not enabled".

**One suite run per gate.** `scripts/verify_repo.sh` runs the randomized suite in parallel under
  coverage, once. CI drops the duplicate suite step.

**Deploy completes its own surface.** An upgrade with `cq deploy --write` reuses the module
  selection recorded in the manifest. The `opencode` harness writes OpenCode subagents. The gate
  checks the repository's installed surface against its source.

## 6.11.0

**Deploy selected quenching modules directly into a target repository.** `cq deploy` creates
  the generic `.agents/skills/` surface, a manifest-owned payload under `.agents/quenching/`,
  and the generated Claude skills bridge. The default runtime is vendored and offline;
  `--runtime uvx` uses a shim pinned to the release tag. Module selection, drift checks and
  ownership conflicts are deterministic. Existing target instructions, configuration and
  authored skills are preserved, and installation does not run alignment or choose a backend.

**`AGENTS.md` is the native instructions source.** Harness templates, migration, the shipped
  knowledge skeleton and documentation use `AGENTS.md` directly for Claude Code 2.1.277+.
  Migration removes redundant legacy pointers instead of creating them. Generated deploy skills
  are reported separately from the target's authored components. Claude, Codex and OpenCode
  distributions carry the regenerated runtime and instructions.

## 6.10.1

**The shipped prose cites the generic `.agents/` layer, Omnigent reads references as MCP
  resources, and the OpenCode upgrade path is explicit.** `components:command:eval` writes the case
  set beside the skill at `.agents/evals/<name>/`; the plugin README, standards, references,
  templates and the OKF skeleton name `.agents/quenching.json`, with `.claude/quenching.json` kept
  as the documented legacy read. The MCP server rewrites a served reference's plugin-root sibling
  links to `quenching://references/`, and the Omnigent operator replaces the 23 `cq components read
  quenching://...` shell blocks with the resource URI they should read. The OpenCode distribution
  documents the 6.9.0 → 6.10.x upgrade: remove the old `~/.config/opencode` copy before installing
  under `~/.opencode`. The verifier protocol records that the orchestrator stamps
  `verifier=pass|fail` from a verifier verdict; the verifier itself stays read-only.

## 6.10.0

**`plugins/` is organised by harness, target repositories align on the generic `.agents/` layer,
  and the `cq` core is served over MCP.** The Claude modules live under `plugins/claude/`, the
  Codex package under `plugins/codex/quenching-codex/`, the OpenCode distribution under
  `plugins/opencode/quenching-opencode/` (installed at `~/.opencode/quenching`), and Omnigent gets
  one operator-agent bundle at `plugins/omnigent/quenching/` with the seven sub-agents and the MCP
  server launched by `uvx` from the tag; under OpenCode `skills: none` does not hide the host's
  `~/.claude/skills` or `~/.agents/skills`. `cq mcp` serves the whole catalog (specs reads and
  gated writes, `git_pr_merge`, `git_worktree_retire`, configuration, standards and the glossary),
  and the Claude plugin's `.mcp.json` names it `quenching`. In a target repository, skills are
  authored in `.agents/skills/<name>/SKILL.md` with `AGENTS.md` as the instructions source and
  `CLAUDE.md` reduced to `@AGENTS.md`; `cq components bridge` generates the Claude copy under
  `.claude/skills/` with a sha256 manifest and fails on drift, and `cq components migrate` plans
  and applies the move from the old layout, classifying an old translation by its content and
  reporting anything hand-written as a conflict, with no writes. `cq components translate` refuses a
  migrated target. The configuration home is `.agents/quenching.json`, but `.claude/quenching.json`
  is still the file read while it exists, so an upgrade changes no repository's configuration.
  The specs store gains a GitHub Issues adapter with native dependencies, Azure Boards predecessor
  links, a migration from the git store onto Azure Boards, a local Azure DevOps cache, a Gantt view
  in the specs service and `--root` on `cq specs` and `cq git` for cross-repository checks.
  `quenching.json` is read through a configuration provider. OpenCode receives the command surface
  with per-agent `cq` grants. Windows runs without administrator rights, with a Windows job in the
  PR gate. The leak gate covers every project repository. The orchestrator, spec-runner and
  verifier protocol is tightened: only the orchestrator stamps `verifier=pass|fail` from a
  verifier verdict (the verifier itself stays read-only), and `cq git pr merge` records the merge.

## 6.9.0

**The Codex package is published through the Git marketplace and its upgrade is measured before
  every release**, and **the `components` verbs judge the target they are given**. A new
  `.agents/plugins/marketplace.json` lists `quenching-codex` under the existing `quenching`
  identity, so installations from 6.4.0 keep their update route; `assets/modules.json` declares
  each package under `distributions`, and `distribution_findings` refuses a release whose catalogs
  miss, misplace or misname a package. `scripts/check_codex_upgrade.py` installs the published 6.4.0
  package in an isolated home, upgrades it through a disposable Git marketplace and checks the
  installed skill and bundled `cq --version` without a model call; CI runs it, and the gate runs it
  under `QUENCHING_DISTRIBUTION=1`, which `/release` requires. Generated Codex shell blocks resolve
  the host-provided root or the single enabled installation, never the first or newest cache
  directory. `cq components lint` and `cq components cost` now judge the path passed (citations,
  a nested command file named by its full nested path, agents, a surface with no commands refused
  with `sk-no-commands` before any ratchet); the agent autocheck keeps every error of the agent
  itself; a removed command still cited elsewhere is a finding; `cq components registry reindex`
  stops at the target repository's root. `cq git pr merge` re-reads the provider state before
  reporting a refusal, so a concurrent merge is reported as merged; `cq codex implement` no longer
  returns `fallback: true` on a `codex-git-guard` refusal. The repository gate runs
  `cq knowledge doctor`, the validator warns `sp-generator-no-files` on a generator task with
  `files: []`, and the verifier's scope rule covers such tasks.

## 6.8.0

**`git cleanup` assesses registered worktrees and works from one dated manifest**, and **Azure
  DevOps pull requests complete through `cq git pr merge`**. `cq git stale` now assesses every
  registered worktree (dirty, unpushed, locked, merged) next to the branches, dates each item by its
  tip's committer date, and emits a manifest of stable ids with the exact action per item and
  recommended groups; `/git:cleanup` offers grouped local and remote choices over that manifest and
  stops only when it is empty, so a clean detached candidate worktree is offered too; `cq git prune`
  takes `--id`/`--expect-tip` and refuses an item whose tip moved since the report, and a live
  worktree only with `--confirm-inactive`. The merge route accepts modern and legacy Azure browser
  URLs, requires an approved build-validation policy, pins the verified source commit and completes
  no-fast-forward without bypassing policies, deleting the source branch or transitioning work
  items, confirming completion before cleanup. The Codex review guard fails closed on any
  file-system error while taking its snapshot (the run folder is removed before the run) and sees
  writes through tracked and ignored symlinks to files; a symlink to a directory stays a declared
  residual risk. The ops registry reads the lifecycle only from hand-written lines, never from its
  generated zone, so a component can move to `archived`; the opensource front writes and audits
  community artifacts in English through a declarative `language: en` per template, whatever the
  repository's declared language; and the repository no longer carries employer identifiers in
  code comments, docs or test fixtures.

## 6.7.0

**Azure DevOps pull requests are read wherever `cq` judged them through `gh` alone**, and **Codex
  runs only under bypass with a git guard**. On an Azure origin the epic derivation (`status
  --epic`, `next --epic`, `promote`) reads member PRs with `az repos pr show` instead of marking
  every merged member `unverified`; the new read-only `cq git pr view --number N` gives the
  verifier's delivery check one route on GitHub and Azure; `cq git stale`/`prune` keep an Azure
  branch with an open PR; and `cq git preflight` probes the `az` route under `ghAuth`. The native
  Codex sandbox path is gone: review and executor run under bypass behind a git guard that now
  also catches the index, refs outside `HEAD`, ignored files, a failing `git status`,
  assume-unchanged/skip-worktree entries and ignored symlinks, and `cq git worktree retire` no
  longer refuses the `.quenching/codex/` artifacts (Windows paths included). A plugin-wide hook
  denies Claude co-authorship in commit and PR messages; the portal's sessions panel shows the
  pending question's `pendingTool`; `files:` must name derived mirrors from develop on; and `cq
  specs doctor` warns when the `github` backend is only inferred from the remote.

## 6.6.0

**Codex became a per-task executor, on by default**, and **configuration became one visible home**.
  `/quenching-specs:specs:execute` hands a task to Codex when `cq codex eligible` admits it — small
  by its declared `files:`, or carrying a runnable `verify:` — one dispatch at a time, behind a quota
  reserve and a stop-loss, through `cq codex implement` (bypass by default, native sandbox opt-in),
  with a git guard and the session model correcting on top of the Codex diff when `verify:` fails.
  The model policy now admits the small tier — `haiku` and `gpt-6-luna` — on a task with a protected
  `verify:` oracle projected under 80k (`cq specs estimate --task`), provisional until the pilot (ADR
  0014); judgment never moves down. Configuration gained a user layer
  (`~/.config/quenching/config.json`, the repository wins key by key), `cq config show --effective`
  with each value's origin, `cq config init` seeding every tunable default, `shared.autonomy`
  (which complexity runs unattended, merge, parallelism, stops), `shared.workHost` for heavy work
  over SSH, and the context budgets, launch ceiling and portal chat limits as keys. `cq specs
  release` now regenerates the module copies and commits the changelog entry.

## 6.5.0

the plugin **split into installable modules** (`quenching-specs`, `-align`, `-design`, `-ops`,
  `-proof`, `-toolchain`, `-delivery`, `-security`, `-opensource`), generated from one source,
  and **Codex became an independent reviewer by default when quota allows**: a `cq codex` pillar
  (`probe` reads the quota, `review` runs read-only), a Codex pass beside the opus review in the
  autopilot and in conclude with a reported fallback, and an optional per-task hook in execute.
  The autopilot gained cost control — one round by default (`--until-dry` drains the queue), a
  measured launch ceiling, an orchestrator that returns `continue` past its own budget, an
  economy mode without an orchestrator for small epics, and a deterministic `cq git preflight`.
  The portal became multi-project (`cq portal serve`, `cq portal add/remove/list`) with a live
  sessions panel behind `--sessions`, a read-only chat tab, an HttpOnly cookie in place of the
  URL token, and the spec-runner's last record on the board. Every human question became a text
  decision sheet; the verifier tells relocation from widening and accepts byte-identical generator
  output; the git-steward no longer fires two merges for one PR; `session cost --self` scopes cost
  per orchestrator; and `opensource` controls with `SECURITY.md` bring the repository to OSPS
  level 1.

## 6.4.0

specs **left the issue body**. A spec now lives on the git branch `quenching` (`specs/`,
  `specs/archive/`, `quenching.json`), written by plumbing without a worktree, with the push as the
  compare-and-swap; the GitHub issue or Azure work item becomes a thin card written only at
  lifecycle transitions (`cq specs new --card <n>` adopts an existing one). `cq specs migrate --to
  git` moves a tracker-backed repository; the tracker backends keep working and `doctor` flags them
  deprecated. Also new: epics (`workItemType: epic`, `status`/`next --epic`), a local portal
  (`cq specs serve`, `/quenching:specs:board`), plugin agents with `/quenching:specs:orchestrate`,
  and `AGENTS.md` as the single harness. Non-core fronts (design, ops, proof, toolchain, delivery,
  security) and human-only leaf commands are now typed-only (`disable-model-invocation`), and every
  description fits 250 characters.

## 6.3.0

the ranked front became **native to the tool**. `cq specs next --front --table`
  renders the ordered listing itself instead of every caller re-deriving it, with `summary:` as its
  own column — one line saying what a spec is, written at capture and refreshed by every
  `/quenching:specs:develop` pass, and the only short description a ranked listing prints. Four
  command bodies dropped their hand-rolled renderers onto it.

## 6.2.0

`cq` stopped depending on how it was invoked. The tool resolves per call — bare on the
  PATH or at `${CLAUDE_PLUGIN_ROOT}/assets/bin/cq`, the same file either way — which removed the
  `PATH` assumption every body used to carry. Commands were also re-allocated by category, so a
  command's path names the front that owns it.

## 6.1.0

**`/.docs/` became `/docs/`.** The bundle, the commands, the standards, the
  skeleton and every citation moved together; `type` follows the home a doc sits in, and that rule
  became a standard rather than a convention people remembered.

## 6.0.1

the section squash — a build commits one commit **per `## Tasks` section**, not one per
  task, with the per-task subjects repaired onto the squashed commit afterwards. `/quenching:specs:execute`'s
  steps f/h/i were tightened to fit the body cap.

## 6.0.0

**the tooling modularized.** Three standalone tools from the pre-modularization
  layout became one binary, `cq`, over a `quenching` package with a pillar per front —
  `cq specs`, `cq knowledge`, `cq components`, `cq git`. The `skills` pillar was renamed
  `components` with it. Every command body drives the pillar, and nothing installs a copy of
  anything any more.

## 5.0.0

the Azure Boards backend stopped costing one `az` call per field. Writes batch into a
  single PATCH, the board column is resolved and diffed rather than written blind, and
  `architecture/spec-backend.md` was written to hold the placement and granular-reading rules the
  work revealed.

## 4.13.0

the specs front's preamble citations were aligned to the bodies that actually carry
  them, and the Azure Boards backend was positioned honestly — shipped, but without an end-to-end
  run against a real project, which `doctor`'s `sp-backend-unproved` finding names on every
  selection.

## 4.2.0

**nothing is written after the thing it describes, so the merge is last.** The
  task→commit anchor inverted from the commit's **sha** to its **subject** — known *before* the
  commit exists — which let two writes move ahead of the events they record. `/quenching:specs:execute` now
  ticks the box with `cq specs task --check --subject` and commits code and box together, so one
  task is literally one commit and the per-task bookkeeping commit is gone. `/quenching:specs:conclude`
  reordered: the branch review, the emergent `/docs/`, the archive, the distillation and the
  `merge: {strategy, subject}` stamp all land on the work branch, and **the merge is its last
  action** — one merge carries the spec's whole footprint and nothing is committed to the base
  after it. Rebase stops destroying the record, since a subject survives a rewrite; the squash
  caveat stands. A **25th command** (an isolation command, since retired) extracts the git *action* — branch or
  worktree, at **any** stage rather than only at build time — and `cq specs next --front` became
  branch-aware, so the front router (since retired) returned the spec whose branch you were standing on and demoted
  one alive elsewhere. `parse_frontmatter` learned block mappings (indent-scoped), which is what
  lets an explicit-none merge record wrap or carry a comma. The ordering check (now retired)
  asserted the ordering on a real history — the one claim no in-process check can see. The always-on
  ceiling fired on the 25th command exactly as designed and was re-measured to **12,726**.

## 4.1.0

**the capability layer got proved, applied and closed.** Both new mints were measured
  by `/quenching:components:command:eval` — `/quenching:components:agent:new` at +0.364 pass rate for 182,367 fewer tokens,
  `/quenching:components:hook:new` at +0.5 for 52.5% cheaper — and each gained an intent-shaped trigger plus a
  sandboxed routing probe, taking `functional-checks.sh` to **9 assertions across 7 sandboxed
  sessions**. `cq components` closed its two blind spots: `lint` now reads a **frontmatter `hooks:`
  block** (the scope ladder's narrowest rung, the mold's shape only, fail-open via
  `sk-hook-unparseable`) and serves both rungs from one implementation, and the cost report counts
  `agents/*.md` descriptions as its own breakdown line; the ceiling was re-measured and re-set to
  **11,565** from a run. The profile doctrine was then applied to its own author: five inline
  `effort:` pins dropped for the prompt-cache trap, `Bash` scoped on the specs-front align,
  `/quenching:components:harness:align` and `/quenching:knowledge:glossary-backfill` and priced in the body of the two that keep it,
  frontmatter `hooks:` blocks on `/quenching:knowledge:add`/`/quenching:knowledge:learn`/`/quenching:knowledge:define`, and a collection-only
  `Task` for `/quenching:components:align`'s doctrine audit — `sk-unscoped-bash` 8 → 5, every survivor stating
  its reason. `/docs/standards/automation/hooks.md` graduated to `authority: current` on that
  adopting surface; `agents.md` stayed `background` because there is no `.claude/agents/` anywhere
  to follow it. A proposed `components package` verb was **dismissed on a real packaging run**: four mechanical
  operations, then six fields that came back requiring a human. Still twenty-four commands.

## 1.0.0

**the middle front went fully native — the external OpenSpec CLI is gone.** The
  `openspec/` workspace this plugin used to *drive* (`@fission-ai/openspec`, `openspec init`,
  `config.yaml`, a main-spec store, delta specs) is replaced by a **native `specs` front** the
  plugin owns end to end. There is **no `npm i -g`, no Node prerequisite, no delta format**: the
  deterministic rails are the new bundled stdlib **`assets/bin/cq specs`**
  (`new`/`list`/`status`/`next`/`task`/`backlog`/`validate`/`archive`/`doctor`, uniform `--json`,
  exit codes `0`/`1`/`2`), the second self-contained tool beside `cq knowledge validate`, installed by
  the specs-front align into a target's `.claude/hooks/`. The **unit of work is a plan**
  (`/.specs/<plan-name>/`: `proposal.md`, `design.md`, `tasks.md`, `.specs.json`), not an
  "OpenSpec change" — and because a plan writes its durable rule **straight into
  `/docs/standards/`**, honestly `authority`-graded, there is nothing to sync: isolation-while-building
  is a real git **branch or worktree** (offered by `/specs:apply`), not a markdown delta. The
  `specs`-front conductor pipeline drops to **3 stages** (align → plan-archive → backlog-triage) —
  the old sync stage and `openspec-sync-specs` skill are **removed**. Commands moved from `/opsx:*`
  to **`/quenching:specs:*`** (plan skills under `/quenching:specs:develop`, inbox under `/specs:capture`), the inbox
  from `openspec/backlog/` to **`/.specs/backlog/`**, and every finding code from `os-*` to `sp-*`.
  All twenty-seven skills now share **one `quenching-<front>-<object>-<verb>` taxonomy** — no
  separate `openspec-*` family, no `metadata.generatedBy` anywhere. New
  **`/specs:from-claude`** turns a `~/.claude/plans/*.md`
  file into an archivable plan so ad-hoc work gains the archive-time distillation. That align
  **migrates a legacy `openspec/` workspace one-way** (flatten, fold main specs into
  `/docs/standards/`, drop `config.yaml`/deltas, clear the CLI shadow copies) — interop with the
  external CLI is lost by design. Still **twenty-seven** skills; the skill↔wrapper bijection holds
  at 27↔27.

## 0.19.0

**the `openspec/` front's lifecycle closed, and the sweep contract given one
  owner.** Two new quenching-native skills complete the front. **`/quenching:specs:status`**
  is its only read-only view — changes with progress and state, the backlog by
  priority, the three verifier results, split into what the specs-front align would fix, what
  `/specs:align-and-update` would drive, and what neither closes; it reports in the sweep's own
  `os-*` vocabulary, so it is an honest dry run of the sweep you are about to authorize.
  **`/specs:archive`** is the exit `archive-change` could not give: a
  change that will **not** be built is archived with an `ABANDONED.md` and **no spec sync**, its
  seed backlog task is offered back (untriaged), and the harvest is capped at
  `authority: background`. That closes the one real hole in the task lifecycle — `/quenching:specs:develop`
  retires a seed task at **apply-ready** (*developed*, not *done*), so a change dropped afterwards
  used to leave the archive/ record claiming work that no longer existed; that state now has a
  name (`os-ledger-orphan`, with `os-ledger-in-flight` for its healthy sibling) and a command that
  prevents it. Abandonment is never inferred: no sweep and no conductor may invoke it, at any
  authorization level.
  **Redundancy removed.** The three aligns' shared doctrine — convergence over accommodation, one
  plan → one OK with code-coupled items gating individually, the cycle-authorized narration
  exception, blast radius, MERGE-never-clobber, never-delete-on-a-guess,
  align-conformance-report-the-cycle — now lives once in
  [`align/sweep-doctrine.md`](assets/references/align/sweep-doctrine.md),
  and each align states only its own front's deltas. The `openspec/` ↔ `/docs/` boundary is
  declared normatively once, in the specs-develop skill's `openspec.md` §Boundary (retired along
  with `openspec/` support itself in 1.0.0). The backlog's
  prose "self-check" is gone: `cq knowledge validate` gained **`--listing-root`** and now checks
  `openspec/backlog/` for real (`type: task` is also exempted from the `resource` recommendation,
  since the mold omits it on purpose) — the same checker that guards `/docs/`, pointed at a tree
  the bundle root never covers.
  **Performance.** `/specs:align-and-update` hands its assessment inventory down to
  the specs-front align instead of making it re-collect against an untouched disk (a pass paid for
  `doctor`/`validate`/`list --json` three times); `status --json` is scoped to full-progress
  changes rather than run per active change; the rename blast-radius sweep is **two** repo scans
  for the whole set instead of two per rename; `/specs:archive` invokes
  `openspec-sync-specs` directly via `Skill` with the delta analysis it already built, instead of
  spending a `general-purpose` sub-agent to re-derive it; and the task-capture hot path drops the
  glossary tail step, which was an expected no-op costing two bundle reads on a path whose whole
  contract is "seconds".
  **Defects fixed.** Eleven references to three commands that do not exist (`/opsx:implement`,
  `/opsx:archive`, `/opsx:revise` — CLI names that survived the adaptation) now point at the real
  wrappers. Six skills instructed tools their `allowed-tools` did not grant (`AskUserQuestion`,
  `TodoWrite`, `Task`/`Skill` in archive, `Bash` in both backlog skills). The two backlog
  descriptions said "OKF backlog", contradicting every other statement that the inbox is outside
  the bundle.
  **The documentation site got an owner.** New **`quenching-knowledge-documentation-build`**
  (`/quenching:knowledge:documentation:build`) owns the mkdocs-material **site layer** over the `documentation/`
  home end to end: install, config **merge** (missing required keys only, shown as a diff),
  `.pages` nav regeneration as sections come and go, `site/` gitignore, the opt-in Pages workflow,
  and a real `mkdocs build --strict` verification that says `unverified` rather than lying. Until
  now that layer was stamped **once** by `quenching-knowledge-align` step 7 and then drifted with no command
  to fix it: a section added later had no `.pages`, and a customized `mkdocs.yml` had nowhere to be
  merged forward. The new skill touches the **site layer only** — page-level drift is reported with
  the command that fixes it, never repaired — and align's step 7 now names it as the owner it hands
  off to. It is an on-demand tool, deliberately **not** a stage of `quenching-knowledge-align-and-update`'s
  loop (like `quenching-knowledge-import`): a site build is a publishing act, not part of reaching an OKF
  fixpoint. Twenty-four skills → **twenty-seven** (fifteen `quenching-*` + twelve `openspec-*`);
  the skill↔wrapper bijection holds at 27↔27.

## 0.18.0

**the interface completed — one 2×4 matrix, and `converge` renamed.** 0.17.0 gave
  every front an `align`; this release gives every front an **`align-and-update`** and renames
  the concept so it says what it does. `quenching-converge` → **`quenching-knowledge-align-and-update`**
  (`knowledge:converge` → `knowledge:align-and-update`, both retired since) — clean cut, no compatibility alias. New
  **`specs:align-and-update`** (retired since) drives the cycle actions
  the specs-front align only reports: align → archive each complete change (syncing specs and
  distilling into `/docs/`) → sync leftover deltas → triage the inbox, looped; **each archive
  confirms on its own**. New **`quenching-components-align-and-update`** (`components:align-and-update`, retired since)
  adds the one thing the align is forbidden to do — a **read-only doctrine audit of every skill
  body**, reported with the `/quenching:components:command:new` that fixes it, never rewritten. New
  **`quenching-align-and-update-all`** (root `/align-and-update`) loops all three fronts,
  because they feed each other (an archive's distillation is glossary work; the skill front's
  registry is a `/docs/` listing). **Architectural fix:** the cycle-authorization + convergence
  contract left `quenching-converge/references/cycle.md` — where it had become misplaced, being
  cited by every conductor — for its own neutral owner,
  `quenching-align-and-update-all/references/convergence.md`; each front's `cycle.md` now holds
  only that front's pipeline and routing. The contract also grew a second never-covered class
  beside code-coupled items: **irreversible cycle actions** (an OpenSpec archive, a backlog
  removal) always gate individually, and authorization **nests one level** so the cross-front
  run still costs exactly one OK. Twenty-one skills → **twenty-four** (fourteen `quenching-*` +
  ten `openspec-*`); the skill↔wrapper bijection holds at 24↔24.

## 0.17.0

**one interface across the three fronts.** The plugin acts on three surfaces —
  `/docs/`, `openspec/`, `.claude/` — but only two had an align sweep. A new **specs-front align**
  (quenching-native) gives the `openspec/` workspace the same
  install-and-force-conformance entry point: scaffold via `openspec init`, doctor/validate,
  canonical change + archive names, the `backlog/` inbox and its derived zone, `config.yaml`'s
  `context:` thinned into a pointer at `/docs/`, and removal of the CLI-generated
  `.claude/skills/openspec-*` + `.claude/commands/opsx/` shadow copies — with cycle actions
  (archive, triage, sync, boundary smells) **reported, never driven**. Its contract lives in
  the new `specs-align/references/conformance.md`; `quenching-components-align` now explicitly
  leaves the `openspec-*`/`opsx/` surface to it. New **`quenching-align-all`** (root `/align`)
  is the second conductor: the three aligns in dependency order (`/docs/` → `openspec/` →
  `.claude/`) on **one** confirmation, orthogonal to `quenching-knowledge-align-and-update` (which loops the
  `docs` front alone to a fixpoint). The cycle-authorization contract in
  `quenching-knowledge-align-and-update/references/cycle.md` is now the shared normative home for **both**
  conductors. Nineteen skills → **twenty-one** (twelve `quenching-*` + nine `openspec-*`), and
  the skill↔wrapper bijection is preserved.

## 0.16.0

**verb-first command surface, honest namespaces.** Renamed the command wrappers
  so each names its action, and split the `quenching-*` surface by the artifact it touches.
  `opsx:` keeps its namespace and every `openspec-*` skill name (upstream alignment); only the
  commands change: `apply`→`implement`, `update`→`revise`, `sync`→`sync-specs`,
  `backlog`→`backlog-add`. The seven quenching-native `docs:` skills rename in lockstep with
  their command: `insert`→`add`, `enrich`→`import`, `knowledge`→`learn`, `glossary`→`define`,
  `knowledge-scan`→`glossary-backfill` (the name no longer lies), `memory-to-docs`→`import-memory`,
  `cycle`→`converge`. `align`/`harness` stay. A new **`skill:` namespace** carries the two
  `.claude/`-automation skills out of `docs:` — `quenching-components-command-new` → `/quenching:components:command:new`,
  `quenching-components-align` → `/quenching:components:align` (skill names unchanged, namespace honest). Clean
  cut, no compatibility aliases; the 19-skill/19-wrapper bijection is preserved.

## 0.15.0

every skill is now `user-invocable: false` (hidden from the `/` menu) and paired
  with a thin **command wrapper** — `/opsx:*` for the eight `openspec-*` skills, `/quenching:knowledge:*` for
  the eleven `quenching-*` skills; Claude still auto-routes by `description`, the wrappers are the
  explicit user entry points. **Renamed** the backlog pair into the OpenSpec family — capture
  and triage, quenching-native — they own the `openspec/backlog/` inbox and carry
  no `metadata.generatedBy`. **Removed** `quenching-visualize` and the offline HTML diagram
  generator it drove (`assets/tools/okf-visualize.py` + the vendored `viewer/` — Cytoscape.js +
  marked). Twenty skills → **nineteen** (eleven `quenching-*` + eight `openspec-*`).

## 0.14.0

added the **automation family** — `quenching-components-command-new` (mint/edit ONE
  conformant skill: single-axis classification domain-bound × generic, flattened-path
  naming, mirrored command wrapper, writing doctrine, OKF tail) and
  `quenching-components-align` (migrate the existing `.claude/skills/` + `.claude/commands/`
  surface to the taxonomy in one plan → one OK). Two OKF artifacts now maintained in
  target repos: the rule `/docs/standards/automation/skills.md` (born
  `authority: background`) and the registry `/docs/project/automation.md`
  with a GENERATED zone only the pair writes. New `assets/templates/automation/` molds
  (skill, command wrapper, registry, standard). Fourteen quenching skills → **twenty** in
  all.

## 0.13.0

straightened the work pipeline to `openspec/backlog/` (task) →
  `openspec/changes/…` (design records the decision) → `/docs/standards/` (proven rule), with no
  middle element. **Moved the backlog out of the OKF bundle** to `openspec/backlog/` — a
  quenching-managed sibling of `/.specs/`/`changes/`, no longer scanned by `cq knowledge validate`, and
  `type: task` left the OKF `type` vocabulary; `quenching-backlog`/`-triage` still own capture,
  triage, the derived index zone, and an on-write self-check (the new
  `quenching-backlog/references/backlog-zone.md` is its single owner). **Retired the standalone
  `decisions/` ADR home**: an agreed-but-unproven decision is now a `standards/` doc with
  `authority: background`, a proven one `authority: current`; a change's rationale/alternatives
  live in its `design.md` while active and distill to a `standard` at archive time.
  `migration.md` gains rules (§1e/§1f) to relocate an existing bundle's `backlog/` home → `openspec/backlog/`
  and restamp its `decisions/` ADRs into `standards/`. Still **eighteen** skills.

## 0.12.0

narrowed the OKF taxonomy from eleven homes to **nine** — retired the
  `communications/` and `presentations/` homes (and dropped the leftover empty
  `superpowers/` folder), removing the `communication`/`communication-template` types from
  the vocabulary (the `sidecar` type stays, now scoped to `reference/regulations/` extracts).
  Same release: added an optional **`complexity`** field to backlog tasks — a rough size in
  development hours, stamped only when stated (like `priority`/`tags`), surfaced as a column
  in `backlog/index.md`'s derived zone and proposable by `quenching-backlog-triage`.

## 0.11.0

absorbed the OpenSpec spec-driven cycle — six `openspec-*` skills (adapted
  from OpenSpec 1.6.0's generated skills, with OKF knowledge bridges) plus thin `/opsx`
  commands; the backlog lifecycle now seeds `/quenching:specs:develop` (the previous
  brainstorming-based flow is retired). Same release: renamed the backlog item `idea` →
  `task` (optional `priority`/`tags`; derived GENERATED zone in `backlog/index.md`;
  "Developed" → "Completed" ledger) and added `quenching-backlog` (capture) +
  `quenching-backlog-triage` (triage sweep) — ten quenching skills → twelve, eighteen in
  all.

## 0.9.0

retired the `guides/` home into `documentation/how-to/`; added the `documentation/`
  home (Diátaxis product docs) and a shippable mkdocs-material site setup (`assets/mkdocs/`).
