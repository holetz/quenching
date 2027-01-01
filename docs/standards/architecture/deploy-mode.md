---
type: standard
title: Deploy mode — install the surface in a target repository
description: "`cq deploy` materializes the selected quenching modules in a target's generic layer — AGENTS.md, .agents/skills and a vendored runtime — while Claude Code receives only a generated bridge under .claude; install is not alignment and never calls a model."
resource: quenching/assets/bin/quenching/deploy/**, quenching/assets/bin/cq, quenching/assets/modules.json, quenching/pyproject.toml, quenching/assets/bin/quenching/components/commands/bridge.py, quenching/assets/bin/quenching/components/commands/migrate.py
tags: [architecture, deploy, installation, agents, skills, bridge]
timestamp: 2026-12-29
audience: both
authority: current
source: deploy-mode implementation (2026-10-28); specs 2126, 2160, 2168, 2174 (absorbs surface-translation.md), spec 314 (harness approvals), spec 416 (MCP replaces the covered cq grants), spec 539, spec 656, spec 740, spec 3350; lineage in ADR 0017, ADR 0019 and ADR 0022
maintainer: quenching
---

# Deploy mode — install the surface in a target repository

<!-- rules -->

## Two modes, one source

Deploy is the only mode: since [ADR 0017](../../decisions/0017-install-only-by-deploy.md) no
plugin carries the command surface, and `cq deploy` materializes the selected surface from
`quenching` in a target repository. It never edits a target's knowledge or code by itself.

`cq deploy` is a **top-level command**, not a front. `delivery` and `ops` keep their own meaning
for deployment; this verb installs the tool surface. It never invokes a model, never aligns
`/docs/`, never chooses a provider and never runs a target pipeline.

## The target layout

| Path | Kind | Owner |
| --- | --- | --- |
| `AGENTS.md` | instructions | target; seeded only when absent |
| `.agents/quenching.json` | configuration | target; seeded only when absent |
| `.vscode/settings.json` | VS Code workspace settings: the generated trees out of search and the semantic index, and room for long agent runs | target; seeded only when absent and `shared.workspace.vscode` is true |
| `.vscode/tasks.json` | VS Code tasks: the gate, the deploy check, the spec status and the slot report run in the terminal, with no model turn | target; seeded only when absent and `shared.workspace.vscode` is true |
| `.agents/skills/quenching-<command>/SKILL.md` | one-segment skills: the source of every generated skill, whatever the harnesses | generated |
| `.agents/quenching/` | vendored payload: runtime, references, templates, commands, agent protocols | generated, read-only |
| `.agents/.quenching-deploy.json` | manifest: version, modules, profiles, hashes, skills | generated; one blank line separates each entry of `files` |
| `.claude/skills/<name>/` | the Claude projection: generated skills written directly when `claude` is declared, plus the target's own skills copied from `.agents/skills/` | generated |
| `.agents/rules/<name>.md` | path-scoped rule source: `paths:` globs and a markdown body | target; the deploy projects it, never owns it |
| `.claude/rules/<name>.md` | Claude rules, the source's `paths:` frontmatter | generated when the `claude` harness is selected |
| `.github/instructions/<name>.instructions.md` | Copilot path-scoped instructions, the same globs as one quoted `applyTo:` | generated when the repository declares `shared.projections: ["github"]` |
| `.claude/agents/quenching-<name>.md` | Claude subagents | generated when the `claude` harness is selected |
| `.opencode/agents/quenching-<name>.md` | OpenCode subagents, `mode: subagent` | generated when the `opencode` harness is selected |
| `.github/agents/quenching-<name>.agent.md` | Copilot subagents, the native custom-agent format | generated when the repository declares `shared.projections: ["github"]` |
| `.github/workflows/copilot-setup-steps.yml` | Copilot cloud-agent setup: the target's Python, `uv` on the `uvx` runtime or for a setup that calls it, and `shared.worktreeSetup` verbatim | generated when the repository declares `shared.projections: ["github"]` |
| `REVIEW.md` | Copilot code review's instruction: points at `/docs/standards/index.md` and `/docs/glossary.md` | target; seeded only when absent, with the `github` projection and an OKF standards index |
| `.mcp.json` | Claude Code project MCP registration | target; the `quenching` entry merged when the `claude` harness is selected |
| `.codex/config.toml` | Codex MCP registration, the `[mcp_servers.quenching]` table | target; the table merged when the `codex` harness is selected, every other table left as it is |
| `opencode.json` | OpenCode MCP registration, subagent depth and shell grants | target; the `quenching` entry, `experimental.subagent_depth` and the `permission.bash` allows merged when the `opencode` harness is selected; the sibling directories are per machine (§Access to the slots and the sibling stores) |
| `CLAUDE.md` | legacy pointer to `AGENTS.md` | never created; removed only by `--prune-legacy` |
| `.claude/commands/`, `.claude/references/` | legacy layout | refused; the refusal prints the `cq components migrate` lines to run first |

`AGENTS.md` is read natively by Claude Code 2.1.277+ when no `CLAUDE.md`/`CLAUDE.local.md` exists
in the working directory or above it (§Surface translation below). Claude
does **not** read `.agents/skills/`; the generated `.claude/skills/` projection is the only reason
it is present. A repository therefore never authors `.claude` for quenching.

**`.agents/skills` is the source of every skill, and each harness gets a projection only when it
does not read the source.** The deploy writes each generated skill in `.agents/skills`, as a
target's own skill is authored there, and projects it into `.claude/skills` when `claude` is
declared (§Source and projection).

**The hash manifests merge textually.** `.agents/.quenching-deploy.json` and `.claude/skills/.generated-files.json`
are tracked and regenerated by every change to the source, so two parallel branches rewrite them
together. Both are written by `dumps_hash_manifest`, which puts one blank line between the entries
of `files`: git treats changes in neighbouring lines as a conflict and changes with an untouched
line between them as a clean merge, so only two branches that change the same file's hash still
conflict (and its deployed copy conflicts with it). JSON admits the blank lines, so every reader
parses the file unchanged.

**The source repository's manifest records no content hash.** When the target tracks the plugin's
own source (`quenching/assets/modules.json` is present), every entry of `files` records the
constant `"source"` instead of a sha256. There every generated file is a function of a tracked
source, and two branches that change the same file would otherwise conflict on its manifest line
on every merge (spec 520 measured 54 such conflicts in 150 syncs). The decision is the target's,
never the launcher's, so the source `cq` and the vendored one write the same manifest. The proof
README's generated block carries no test count and no test path for the same reason: every branch
adds tests.

## Selection and the manifest

`--modules` selects principal modules, not fronts. `core` means `specs,git,knowledge,components`
(the modules `quenching-specs`, `quenching-git`, `quenching-knowledge` and `quenching-components`; the
alias `align` is `knowledge,components`); `specs` is always included because it
owns the one `cq`. `--profiles` overrides the `shared.profiles.installed` seed; otherwise the
fronts of the selected modules are derived. `specs` is kept in that list as the provider axis.

`--harness` takes `claude`, `codex` and `opencode` (or `none`); omitted, with no manifest to reuse,
it declares every harness — `claude,codex,opencode`.

A target that already carries a manifest reuses its recorded `modules`, `harnesses`, `runtime` and
`profiles` for every flag the caller omits, so `cq deploy --write` upgrades what is installed
instead of reinstall `core`. An explicit flag always wins; the manifest is a default, not an
authority over the plan.

The recorded version also selects the [upgrade actions](upgrade-actions.md) the deploy asks about;
it records the pending ids in the manifest (`upgradePending`), where they are no drift, and runs
none of them.

The manifest is the authority for what deploy owns. A generated file must be listed before it may
be overwritten; a file at a generated path that the manifest does not own is a conflict
(`ct-deploy-unowned`, exit 2) and nothing is written. Drift is content and the executable bit —
the only part of the mode git carries — so a checkout that creates files group-writable
(`umask 0002`) is clean. A target's own skills, references, `AGENTS.md` and configuration are never
in the manifest's write set.

The deploy builds its rules from the repository's configuration (`.claude/quenching.json` while it
exists, else `.agents/quenching.json`), so one that exists and cannot be read — not valid JSON, not
UTF-8, or a root that is not an object — refuses the plan, `--check` and `--write` alike
(`ct-deploy-config`, exit 2), naming the file and, for bad JSON, the line and column. Nothing is
written and the installed rules stand: writing them would empty the `shared.git` block and switch the
guard of the primary off. `--force` does not override it. A missing file is the defaults, unless
`HEAD` tracks the target's own: then the plan refuses the same way (`ct-deploy-config-lost`, exit 2),
naming the command that restores it, until the file is back or its deletion is committed. `--remove`
does not read the file.

The plan is **three-way**: the bytes on disk, the sha256 the manifest recorded, the new bytes. An
owned file that still holds its recorded bytes and differs from the new ones is an `update` (the
source moved on); one whose bytes no longer match the record is `edited` (someone changed it in the
target). `--check` reports both (exit 1). `--write` applies updates but refuses an `edited` file
(`ct-deploy-edited`, exit 2) and writes nothing, because regenerating it would discard work; the
edit belongs in a target-owned skill or in the quenching source, and `--force` discards it on
purpose. A manifest entry without a hash cannot tell the two apart and is read as `update`; so is
an entry recording `"source"`, where `--check` still reports a stale copy by its bytes. On the
delete path — an owned file leaving the tree, and `--remove` — a `"source"` entry has no source
left to compare with, so the commit is the record: a file git reports as differing from `HEAD`
(modified, staged or untracked) is `edited`, and one equal to `HEAD` is a `delete`. A git that
cannot answer — absent, timed out, no repository, an unreadable `HEAD` — proves nothing, so the
file is `edited` and kept: only a clean answer lets it go. One exception: an uncommitted file the
manifest lists, still holding the bytes the last write recorded in the git-ignored
`.quenching/deploy-written.json`, is a `delete` — the orphan mirror of a renamed source. A symlink
standing where a file was written is `edited` on the delete path, in every target; one that leaves
the target is a conflict (below).

A folder the deploy **writes whole** — each generated skill's folder in every skill directory it
publishes, and each payload subtree copied whole from the source (`references/`, `agents/`, `bin/`,
the templates, translation, git hooks and hook bodies, the selected modules' assets, and
each vendored or mirrored package) — holds nothing but the new tree. A file in one that neither
the new tree nor the previous manifest carries — left behind when a merge took another branch's
manifest while git kept the files — goes the same delete path: equal to `HEAD`, a `delete` that
`--check` reports and `--write` removes; uncommitted, or with no git to answer, `edited` and kept.
Bytecode is never a stray, and a folder the deploy writes only in part (the target's own skills, a
deselected module's assets) is never swept.

A **tracked mirror of a module outside the selection** is kept in step with the source. A skill
folder carrying its `SKILL.md`, or a package carrying a `.py`, that the target already holds for a
module the selection left out and that the previous manifest did not own is built from the source
like a selected module's. A stale copy is an `update` (never `ct-deploy-unowned`): `--check`
reports it (exit 1) and `--write` refreshes it. The manifest lists those folders under `mirrors`,
so the next run still treats them as mirrors; a folder the manifest owns without a `mirrors` entry
is a deselected module and leaves with the write. A module the target never carried adds nothing. `cq modules` reports `enabled` only for a module the manifest's `modules` lists, so a mirrored package in the tree never reads as an installed module.

A selected module's skill is built from the source's `skills/<name>/`, or re-asserted from the copy
the target already holds (a vendored payload carries no skill source). When neither copy provides
its `SKILL.md`, the plan, `--check` and `--write` all refuse `ct-deploy-source` (exit 2), name the
missing skills and point at the plugin's checkout or wheel, and write nothing: the manifest never
lists a skill the deploy did not provide, and a surface without one is never conformant.

A generated path is written, deleted or given a mode only when it **resolves inside the target**,
the file itself included: a symlink there or above it, a chain or a dangling link too, that takes it
outside is a conflict in the plan naming the link and its destination. `--check` reports it,
`--write` and `--remove` refuse (`ct-deploy-unowned`, exit 2), with `--force` too, before touching
anything. It covers the manifest, a seed about to be created and a `__pycache__` beside a generated
`.py`. A link that resolves inside the target is followed. The files where the deploy only merges
keys (`.claude/settings.json`, the MCP configs) are the person's and may link to a dotfile.

Two links inside the target are refused all the same, exit 2 with `--force` too, by the plan,
`--check`, `--write` and `--remove`, before anything is read for a merge or written:

- **`ct-deploy-git-folder`: a path of the run is really in git's own folder**, where a copied script
  would run as a hook. It covers every path the run may create, change or delete: the generated
  tree, the harness configs and settings, the manifest, the pending, written and marker files, a
  seed to create, the bootstrap, leftovers, a linked `__pycache__` and each key a deploy record
  names. The rule is the bridge's (`_in_git_dir`, in `common/links.py`): the git and common
  directories by identity, and any `.git` in the path in any letter case. The directories are what
  one git call per run answers plus, always, what the checkout's own `.git` names (a folder, a link
  to one, a `gitdir:` file and its `commondir`), so an absent git, one that does not trust the
  checkout or a `GIT_DIR` naming another repository opens nothing. A checkout cut inside a git
  folder (a worktree of a bare repository) is an ordinary target; one that is itself the git folder
  is refused.
- **`ct-deploy-same-file`: a link puts a path of the run under `.claude/skills` inside
  `.agents/skills`, under any skill name**, where deleting the copy would delete the person's skill. The
  bridge refuses the same case (`ct-bridge-escape`). A run with nothing to write or delete in
  `.claude/skills` leaves the link alone.

Each refusal names the link to remove, or the record entry to delete.

Each file is written to a `.cq-tmp` temporary beside it and swapped in with `os.replace`, keeping
its mode, so a killed write leaves the old bytes or the new ones; a symlink stays a symlink and the
file it names is replaced. Before the first file, the write adds the hashes it means to leave to the
git-ignored `.quenching/deploy-pending.json` and drops it after the manifest. The next run, from a
newer source too, reads a file that matches it as the deploy's own, never as `edited` or unowned,
and deletes a temporary left in a folder written whole, only one named `.<file>.<8 hex>.cq-tmp`
beside a `<file>` the deploy writes there (one left elsewhere stays on disk and refuses nothing);
a file that matches no recorded hash is still refused.

The manifest records the `version` that wrote it. When it differs from the source's, the plan
carries `installedVersion` and a warning naming both, so release lag reads apart from content drift.

The manifest of a target (never of the source repository itself) also records `sourceCommit`, the
HEAD of the source checkout that wrote it (the `.git` of the source repository's root, one level
above `quenching/`); a source that is no git checkout, such as a wheel, records none. Before `--write`, the deploy checks that commit is an ancestor of the current source HEAD. When
it is not, the source would take back what the target already carries (a vendored runtime with local
commits, deployed from an older tag): `--write` refuses `ct-deploy-regress` (exit 2), listing in
`lost` the commits the target's source had and this one lacks, and `--allow-regress` accepts the loss.
`--check` only warns. A recorded commit the source does not know cannot be compared, so it warns and
never refuses. `sourceCommit` moves with every source commit, so it is not drift: the plan ignores it.

## Remove

`cq deploy --target <repo> --remove` plans removing the whole surface (exit 1 while there is
something to remove); `--remove --write` does it. Each owned file that still holds its recorded
bytes is deleted, and directories it leaves empty go with it; an `edited` file is **kept** and
reported, becoming the target's own file, unless `--force` — in the source repository too, where
an edit is read against `HEAD` (§Selection and the manifest). Only the hooks and keys a past deploy
merged leave `.claude/settings.json`, which is deleted only when that leaves it empty. The manifest
goes last. Seeds — `AGENTS.md`, `.agents/quenching.json` — the target's own skills and `/docs/`
are never owned, so never removed. A target without a manifest refuses (`ct-deploy-remove`, exit 2):
nothing is owned there.

## Runtime

`--runtime vendor` copies the selected Python packages and the entry point into
`.agents/quenching/assets/bin/` and **generates** the launcher `.agents/quenching/bin/cq` (with its
`bin/cq.cmd` for Windows), a shim that re-executes `../assets/bin/cq`; it is offline and
self-contained. The source ships no `bin/` of its own. `--runtime uvx` omits the
packages and writes `.agents/quenching/bin/cq` as a shim pinned to the release tag, so the target
needs network and `uvx` at call time.

Every deployed command body uses the target-local path `.agents/quenching/bin/cq`; the generated
grant is `Bash(.agents/quenching/bin/cq:*)`.

## MCP registration

Deploy always registers the whole quenching MCP server, with no declaration. It writes the
`quenching` entry into one file per selected harness — `.mcp.json` for `claude` (which the GitHub
Copilot harness reads too), `.codex/config.toml` for `codex` (a `[mcp_servers.quenching]` table with
`command` and `args`), `opencode.json` for `opencode` — the `.mcp.json` entry declares
`"type": "stdio"` (the portable form the Copilot harness lists), and `.vscode/mcp.json` is not
written because the Copilot harness reads `.mcp.json` and the Local form is deprecated — with
the same argv: `<command...> .agents/quenching/assets/bin/cq mcp`, every catalogued tool of the
pillars present. `shared.mcp` (`{mount: "all"|"specs"|"core"|<pillars>, command: [...]}`, see
[plugin-configuration.md](../workflows/plugin-configuration.md#the-sharedmcp-block)) only overrides
the mount and the Python prefix: `mount: "specs"` registers the specs-only
`<command...> .agents/quenching/assets/bin/cq specs mcp` instead, `mount: "core"` registers
`<command...> .agents/quenching/assets/bin/cq mcp --only specs,git,components` (the pillars a spec
cycle reaches through MCP, the `MOUNTS` table in `mcp/catalog.py`), and a comma list of pillars
registers exactly those. The name is expanded in the argv, so the registered file says which pillars
it publishes, and `cq mcp --only` refuses a pillar the router does not have (`ct-mcp-only`). The
mount comes from the declaration alone, never from the manifest, so a target deployed under the old
`specs` default moves to the whole server on its next `--write`.

**The prefix is a direct interpreter, found without pinning a version.** Declared
`shared.mcp.command`, else the `mcp.command` the last deploy recorded in the manifest (so two
machines never flap), else the first of `python3`, `python` and `py -3` that runs a Python 3.11 or
later here, else `python3`. A prefix through `uv` or `uvx` never reaches the server: `uv run`
resolves the project before the server answers, which is what timed a harness out at 30 s. The MCP
server and the Claude Code hooks run one and the same direct prefix
([hooks.md](../automation/hooks.md)), recorded as `mcp.command` and `claudeSettings.command`, and
the deploy warns when it replaced a `uv` one.

**`QUENCHING_PYTHON` names the interpreter per machine, in `.mcp.json` only.** The tracked
`.mcp.json` carries `"command": "${QUENCHING_PYTHON:-<prefix>}"` when the prefix is one word: Claude
Code expands `${VAR:-default}` in `command` (code.claude.com/docs/en/mcp) and so does the Copilot
CLI in its MCP configuration values, so a machine where `<prefix>` does not run — on Windows, the
Store alias or uv's extensionless `python3` script, which a direct process start never reaches —
sets the variable to an absolute interpreter path and every other machine keeps running
`<prefix>`. `cq bootstrap` reports it (item `python`): `--check` only shows,
`--write` on Windows sets `HKCU\Environment\QUENCHING_PYTHON` to what `uv python find`, then
`py -3`, then `python` returns — never a WindowsApps path — and an empty or broken value is
reported. A prefix of several words (`py -3`) stays literal, because an absolute path would not
take its `-3`. `opencode.json` (`{env:VAR}` has no default) and `.codex/config.toml` (no expansion
in `command`) keep the literal prefix, and so does the hook line
([hooks.md](../automation/hooks.md)). The warning for a kept prefix that does not run here names
the variable first. `initialize` plus `tools/list` of the whole server
answer within one second (`quenching/tests/test_quenching_mcp_startup.py`).

**The registered server closes the CLI door it replaces.** With the whole server (`all`) registered
and `shared.mcp.cliFallback` absent or `false`, the grants a harness reads — a skill's
`allowed-tools`, a Claude Code agent's `tools:`, an OpenCode agent's `permission.bash` — carry the
MCP tools a `Bash(cq <prefix>:*)` covers *instead of* that grant: only the verb paths under the
prefix with no tool survive as shell grants, on both launchers, collapsed to the shortest path with
nothing covered below (`coverage.cli_residue`). The `coverage.EXCEPTIONS` verbs (`deploy`,
`specs serve`, …) stay shell; `specs claim take` is reached by no grant, tool or shell. A prefix
that names no verb is kept whole, so the narrowing never widens and never guesses. The payload's
`.agents/quenching/agents/` copy keeps the source grants, because a target-local deploy re-reads
it; `cliFallback: true`, a narrower mount (`specs`, `core`, a list) and a runtime that registers no
server keep both doors. A narrower mount narrows no door but does filter the names: the MCP tools a
grant enumerates are only the ones the mount publishes (`mcp_tools(names, mount)`), so a skill's
`allowed-tools` and an agent's `tools:` never name a tool the server does not serve. The names are
the published `<pillar>_<class>` tools (`catalog.tool_names`), so a grant of one verb reaches its
whole pillar-and-class group, and a re-read copy that still carries a per-verb name the server no
longer publishes loses it at the next deploy. The narrowed
residue is computed against the mount too (`coverage.cli_residue(prefix, mount)`): a verb whose MCP
tool the mount hides keeps its shell grant, so a pillar outside the mount never loses both doors.

**The files stay the user's: merged, never owned.** Like `.claude/settings.json`, they are not in the
manifest's `files`; the manifest records `mcp` and `mcpFiles`, and only the `quenching` entry is the
deploy's, and inside it only the deploy's own keys: `type`, `command`, `args` (`.mcp.json`), `type`,
`command`, `protocol` (`opencode.json`) and `command`, `args` (`.codex/config.toml`) are written over
whatever the entry holds; every other key the user added (`env`, `timeout`, subtables, comments,
quoted keys, inline tables) stays, and `--check` accepts it. `enabled` in `opencode.json` is only
defaulted to `true` when absent: a server the user turned off stays off. A key an earlier deploy
wrote and this one no longer does (`RETIRED` in `deploy/mcpfiles.py`) is dropped on the next write.
JSON keeps every other key and entry (`$schema` is added to `opencode.json` only when absent); TOML
edits the owned lines of `[mcp_servers.quenching]` in place and keeps its other lines and subtables.
`--remove` takes the whole entry, the user's keys in it included. A file that is not a JSON object
(a JSONC `opencode.json`, say) or not valid TOML, or an entry spelled in a form the TOML merge
cannot edit in place (an inline `quenching = {…}` or dotted keys), is left untouched and reported
as a warning; for a valid TOML in that form the warning says so and names the
`[mcp_servers.quenching]` table the user must write, and for a broken one it says the file is not
valid TOML. A comment at the end of a replaced `command` or `args` line stays; one inside a
multi-line array does not. `--check` reports a merge
that would change a file as `mcp` drift; selecting fewer harnesses, or `--remove`, takes the entry
out of the files it left and deletes a file only when nothing else remains in it.

**A merge changes the entry, never the file around it.** `deploy/keep.py` writes every merge back over
the user's own text, in `.mcp.json`, `.codex/config.toml`, `opencode.json` and
`.claude/settings.json`: a line the merge did not change keeps its bytes, with its line ending,
indentation and inline arrays; a new line takes the file's predominant ending (LF on a tie). Line
endings, formatting and key order are therefore no drift, and an entry already in the file stays
where the user has it. The order counts only under `permission` in `opencode.json`, where the last
rule that matches applies: there every rule stays where it is (§The `opencode.json` permission).
`--remove` follows the same rule; what it does not give back is the end of `.codex/config.toml` (a
missing final line break, or blank lines after the last content), an object that was empty before
the entry, which leaves with it, and the added `$schema`, which stays. A file the deploy writes
whole stays LF. A file that is not valid UTF-8 is never rewritten: a warning names the MCP file, and
`.claude/settings.json` refuses the deploy (`ct-deploy-settings`). The per-user bootstrap uses the same module for the global JSON it edits.

**The runtime.** The command points at the vendored entry point, which a `uvx` runtime omits: with
a declared `shared.mcp` that runtime refuses (`ct-deploy-mcp`); without one it registers nothing
and warns.

**The registered server is approved, so it starts without a prompt.** With `claude` among the
harnesses and the server registered, deploy adds `quenching` to `enabledMcpjsonServers` in
`.claude/settings.json`, keeping every other name. Claude Code honours that project approval only
in a trusted folder (code.claude.com/docs/en/mcp, "Project server approvals and workspace trust").
A `disabledMcpjsonServers` that names `quenching` stays as the user wrote it and becomes a warning.
The manifest records `claudeSettings.mcpjson` only when deploy added the name, and removal takes
out only that name.

**OpenCode gets the depth and the `cq` shell rules.** With `opencode`, the `opencode.json`
merge also writes:

- `experimental.subagent_depth: 4`, the conductor → orchestrator → runner → child chain (OpenCode
  defaults to 1). A higher project value stays. When the user's global config has other
  `experimental` keys, the project block would hide them, so the depth is not written. The deploy
  then warns only about a global file whose own depth is missing or below 4, naming the current
  value when there is one.
- `permission.bash` set to `allow` for exactly the `cq` entry point: `.agents/quenching/bin/cq`
  and its argument form, the `./` form and the `python3`/`python` forms. The list is the same on
  every machine, so it is written on every deploy and recorded.
- `permission.bash` set to `ask` for `cq specs finding-return` with `--write`, which publishes
  outside the repository: one pattern per spelling above, `<spelling> *specs
  *finding-return*--write*`, written right after the last of those allows, so it beats them and a
  rule of the user's that follows beats it. The `*` before the verb covers an option between
  `specs` and it, and a second space. The dry run matches no pattern. The accepted cost: a command
  that only quotes the send in an argument matches too, as in
  `specs finding-new --title 'finding-return with --write'`. It is recorded in
  `opencodeConfig.ask`, and a recorded pattern the source no longer ships leaves.
- The same `ask` for `cq bootstrap` with `--write`, which edits the person's own files (§The per-user
  bootstrap): `*bootstrap*--write*`, one pattern for every way in, because a client that allows by
  default needs no allow of the deploy to run it. It takes `cq` by any path, the verb in quotes and the
  forwarders, also called from their own folder (`sh bootstrap.sh --write`). The accepted cost: any
  command with `bootstrap` before a `--write` asks too, a repository's own script included. Without
  `--write` none does. What it does not catch is in that section.

No `permission.external_directory` pattern is written: the slot and store patterns name one
machine's checkout, so a committed copy grants nothing on a clone at another path. The per-user
bootstrap writes them into that machine's global config (§Access to the slots and the sibling
stores). A pattern an earlier deploy recorded in `opencodeConfig.externalDirectory` is stripped
while it still says `allow`; one the user wrote and the manifest does not record stays.

`--check` reuses the depth the manifest records (`opencodeConfig`) instead of deriving it again:
it names the deploying machine's global config, so a committed `opencode.json` read on another
machine is not drift. `--write` reuses it too when `opencode.json` already carries every recorded
value (the depth and each shell rule at `allow`), so a deploy never swaps a checkout's own for this
machine's. The shell rules are never reused: they are the source's on every machine, so a recorded
one the source no longer ships leaves.

### The `opencode.json` permission

OpenCode reads `tools`, then `permission` in the order of its keys, then `permissions`, and the last
rule whose action and resource match decides (v2.4.5). So **a deploy never turns a `deny` or an
`ask` of the user's file into `allow`**:

- A rule already in the file stays where it is. A file that holds every wanted value keeps its bytes.
- An allow is written only where its key is absent. A `deny`, an `ask` or an `allow` the user set on
  that very pattern is theirs and is not recorded. An allow the user removed comes back.
- A new allow goes before every rule of the `bash` object, and a new `bash` object goes first in
  `permission`.
- An allow that could only be read after a `deny` or `ask` matching one of its commands (a `"*"`
  key ahead of `bash`, `tools.bash: false`) is not written.
- A `permission` or `permission.bash` written as a string leaves the whole file untouched, with a
  warning.
- The output names the user's rules that prevail over an allow of the deploy, and those allows.

The `ask` follows the same care. Two things leave one out:

- **An `allow` of the user's file that covers the whole write**, for the send
  (`cq specs finding-return --write`) as for the setup (`cq bootstrap --write`), with only `*` read as
  a wildcard; `--root`, and a `*` before `--write`, leave the write whole. One for every `cq` command,
  for the dry run, for a narrower write or for a forwarder does not, and neither does a rule with a
  comment or a second line. A `deny` or an `ask` of the user's that
  names the verb settles nothing and keeps the deploy's `ask`, since it leaves the other spellings
  open.
- **An earlier `deny` that overlaps its pattern,** so that no `deny` becomes an `ask`. `*bootstrap*--write*`
  overlaps a `deny` for another command too, such as `rm *`; it counts only when OpenCode reads it before
  the last of the deploy's allows.

**A generated agent whose `tools:` hold an unscoped `Bash` denies the same patterns**
(`quenching-spec-runner`): `"*": allow`, then `deny`. An agent's rules are read after the
project's, so the project `ask` would not reach it, and `opencode run --auto` approves an `ask`.
OpenCode's documentation says that an agent with any `shell` deny also refuses a command it cannot
analyse (`eval`, malformed syntax).

The guarantee is about the project's own file. OpenCode reads it after the global config, so a
project allow prevails over a global rule whatever the order here. The deploy names, in its output
only, each global `deny` or `ask` its allows prevail over and the file that holds it. A file an earlier deploy already
reordered is not detectable and is not repaired.

Nothing else is granted or asked. The permission uses the V1 object form, which OpenCode still reads and
which the generated agents use.

A project `experimental` block replaces the user's global one instead of merging with it
(anomalyco/opencode#60410). So when the global config (`$OPENCODE_CONFIG`, then
`$XDG_CONFIG_HOME/opencode/`, read as JSONC) sets an `experimental` key that the project lacks,
deploy writes no depth and warns with the keys and the line to add by hand. A project block that
already exists hides nothing new, so the depth goes into it.

The manifest records what was written as `opencodeConfig`. A later run takes out only what it no
longer wants. A value still equal to the recorded one leaves when the harness is dropped or on
`--remove`.

## The `.claude/settings.json` merge

With `claude` among the harnesses, deploy installs the hooks of the selected modules into the
target's `.claude/settings.json`, which stays the user's file, as the MCP harness files do: it is
merged, never owned, so it is not in the manifest's `files`.

- **Own entries only.** An entry is quenching's when its `command` points under
  `.agents/quenching/assets/hooks/`; that path is the marker, valid even without a manifest.
  Everything else in the file (keys, groups, hooks, order) is left as written. A wanted entry that
  already exists is updated in place; a missing one is appended in a new `{matcher, hooks}` group.
- **`attribution`.** Deploy writes `commit: ""` and `pr: ""` only for keys that are absent. A value
  the user set stays and becomes a warning, not drift. Removal deletes only the keys that are still
  `""` and that the manifest records (`claudeSettings.attribution`) as written by deploy.
- **`permissions.allow`.** Deploy appends the `Bash(…cq:*)` rules for the entry point — the same
  on every machine — only when the rule is absent, and records the ones it added in
  `claudeSettings.permissions`. A rule the user already wrote is theirs and is not recorded; `deny`
  is never touched. The `Read/Edit/Write` rules for the slots and the stores name one
  machine's checkout, so they are the per-user bootstrap's (§Access to the slots and the sibling
  stores); a recorded rule this deploy no longer wants leaves while it is still in the list.
  `--check` and `--write` want the same rules, so a committed file is not drift on another
  machine. A target outside git gets no rule.
- **`permissions.ask`.** Beside the allows, one `Bash(… *specs *finding-return*--write*)` rule per
  spelling of the entry point and the one of `cq bootstrap --write`, recorded in
  `claudeSettings.ask`: Claude Code reads `ask` before `allow`, so the write asks and the dry run does
  not. When a rule of the user's in `allow`, `ask` or `deny` names the send, or one in `allow` covers
  `cq bootstrap --write` by name (`Bash(cq bootstrap:*)`, never `Bash(cq:*)`), none is added for it. Their other `ask` entries stay, and only a
  recorded one ever leaves. A `permissions.ask` that is not a list is `ct-deploy-settings`.
- **`--check`.** The merge result differing from the file is `settings` drift (exit 1).
- **Removal.** Selecting fewer modules drops the hooks of the module that left; a harness list
  without `claude` (`opencode`, `none`) wants nothing, so only deploy's own entries leave,
  including the `permissions.allow` rules still equal to the recorded ones. A file reduced to `{}`
  by that removal is deleted.
- **Refusal.** Invalid JSON, a root that is not an object, or `hooks` / `hooks.<event>` /
  `permissions` / `permissions.allow` of the wrong type is `ct-deploy-settings` (exit 2) and nothing
  is written. A successful merge rewrites the file once with two-space indentation; later runs are
  idempotent.

## Access to the slots and the sibling stores

The slots (`<parent>/<repo>-slot-*`, or `<primary>/.worktrees/<repo>-slot-*`) and the sibling
stores (`<primary>.*`) live outside the folder a session works in, and each client asks for them in its own artifact. One derivation, in
`quenching/common/access.py`, reads the family from the git common directory — so a command run
inside a slot names the primary's family — and renders every declaration; a target outside git has
no family and no grant.

**The family is per machine, so its grants never go into a versioned file.** The patterns name the
checkout's own path (`~/Projetos/<repo>-slot-*` on one machine, `~/src/<repo>-slot-*` on another),
and neither client documents a pattern relative to the project. A grant committed from one machine
is dead weight on every clone at another path. The project files carry only the `cq` entry point,
the same everywhere; the per-user bootstrap writes the family into that machine's user files, which
each client merges with the project's:

| Client | Project file (deploy) | User file (bootstrap item) |
| --- | --- | --- |
| OpenCode | `opencode.json`: `permission.bash`, recorded in `opencodeConfig` | the global config (`$OPENCODE_CONFIG`, then `$XDG_CONFIG_HOME/opencode/`): `external_directory` allows, in the V2 `permissions` list when the file has one, else the V1 object (`opencode-access`) |
| Claude Code | `.claude/settings.json`: the `Bash(…cq:*)` rules, recorded in `claudeSettings.permissions` | `$CLAUDE_CONFIG_DIR/settings.json` (default `~/.claude/settings.json`): `Read/Edit/Write(<family>/**)` in `permissions.allow` (`claude-access`) |
| VS Code | `.vscode/settings.json`: nothing — `cq doctor --access` prints the block | — |
| Copilot CLI | the invocation: nothing — `cq doctor --access` prints `copilot --add-dir …` | — |

The user file covers the primary and every slot at once, since the patterns are absolute or `~/`.
Claude Code applies a user-file `allow` without the workspace trust a committed one waits for.

**In the global OpenCode config, `opencode-access` never turns a `deny` or an `ask` into `allow`**
(§The `opencode.json` permission: the same reading order, last matching rule):

- A new allow goes before every rule of the `external_directory` object, or of the V2
  `permissions` list.
- It is not written for a pattern the user denied or asks about by that very name, where it would be
  read after a matching `deny` or `ask` of the file, or where another global config file holds one
  (their merge order is not relied on). `~/` and `$HOME/` compare as the home.
- The output names the user's rules that prevail and the patterns left without effect; the item is
  not pending for them.
- While an existing global file could not be read (not UTF-8, invalid JSON, no read permission) or
  its root is not an object, nothing is written: a refusal in it would go unseen. The item is
  `manual`, naming each such file with its reason; with nothing to add it stays `ok` and names them.

**`cq doctor --access` is the read-only report and the paste-ready block.** It names, per client,
the path, the state and what is missing, reading the project file and the user files together
(Claude Code also `.claude/settings.local.json`), since each client combines them; a missing family
grant names the bootstrap as the remedy. An `external_directory` pattern that a `deny` or `ask` of
the user's global config refuses whole (case counting, except on macOS and Windows), with no `allow`
giving part of it back, is reported as their
choice (`userRules`), naming the rule, and is neither missing nor sent to the bootstrap. A rule that
refuses only part of it, and any doubt, leaves the pattern missing, with the rule named beside it
(`partialRules`); the remedy is left out for one the bootstrap would not write
(`unwrittenPatterns`). With an unreadable global file that is every missing pattern, and the remedy
is to repair the file first. Both read the one decision of `deploy/opencode_rules.py`. A held pattern whose directory before the first glob no
longer exists is `stale`: in `opencode.json` `cq deploy --target . --write` strips a recorded one,
and in a user file it is the user's to remove. It prints the VS Code
block — `chat.tools.terminal.autoApprove` with the three `cq` forms, a `false` rule for
`specs finding-return --write` and one for a `bootstrap` followed by `--write` (a safeguard, not a
barrier: §The per-user bootstrap says what passes it) and
`chat.tools.terminal.blockDetectedFileWrites: "never"`, the only value that stops the
outside-workspace write block — and the Copilot CLI invocation, one `--add-dir` per existing slot or
store. The file stays the user's: the deploy never writes or rewrites `.vscode/settings.json`, and
the block is pasted into the workspace by whoever opts in. The CLI accepts no permission or
directory key at the repository level, so the invocation is the only path.

## The `.vscode/settings.json` seed

The VS Code workspace settings that keep the flow quiet are a **seed**, opted in by the
repository's own `shared.workspace.vscode` (`true`/`false`, scope `project`, read from the
repository document and never from the merged envelope, so the file does not vary by machine). The
key is off by default: a target that does not use VS Code never receives the file.

- **The block.** `files.exclude` for `.agents/quenching` and `.claude/skills`, all
  root-relative, plus `chat.agent.maxRequests: 100`. `files.exclude` is the
  setting that excludes from the Explorer, from text search and from the semantic index; the
  client's `search.exclude` would only narrow text search and grep. The default ceiling is 25 and
  the long flows (`execute`, `orchestrate`, `autopilot`) need more. `common/workspace.py` is the one
  source of the block, the snippet and the per-key report.
- **Created only when absent.** The file is a seed like `AGENTS.md`: it is written only when the
  target does not carry one, it is not listed in the manifest's `files`, `--check` does not compare
  its contents, and `--remove` never deletes it. An edit made in the target survives every later
  deploy.
- **`--check`.** A declared key with no file is a `seed` change (exit 1) until the first write; a
  file that exists is never drift, whatever it carries.
- **Suggestions, never a rewrite.** `cq deploy` reports three cases as `suggestions`, which are
  advice and never a drift finding: a `.vscode/` workspace that does not declare the key, a declared
  seed whose file lacks a recommended key or carries a lower ceiling, and a file that cannot be read
  as JSONC. The deploy never edits an existing `.vscode/settings.json`; rewriting it would discard
  the JSONC comments and formatting that belong to the user.
- **Reporting.** `cq doctor` prints one `workspace:` line when the file exists, when the key is
  declared or when the target carries a `.vscode/` directory, and `cq doctor --workspace` prints the
  per-key state and the block. Both only report: neither writes, and a missing key is information,
  never a failed prerequisite.

## The `.vscode/tasks.json` seed

The zero-token half of the same opt-in: `shared.workspace.vscode` also seeds a tasks file, created
only when absent, never listed in the manifest, never drift-checked and never removed.
`common/workspace.py` is the one source of the document and of its report.

- **The tasks.** `quenching: gate` (`cq proof run ci`, the default test task),
  `quenching: deploy check`, `quenching: specs status` (prompting for a `specId`),
  `quenching: worktree slots`, `quenching: slots workspace` (writes the machine-local
  `.code-workspace`), `quenching: open slots` (depends on the previous task and opens that file
  in a new window) and `quenching: portal` (`cq portal serve --open`, which stays in its terminal
  until that terminal closes). Each runs in `${workspaceFolder}` with an empty `problemMatcher` and a
  dedicated panel; the `cq` tasks use the target-local `.agents/quenching/bin/cq`, with `cq.cmd`
  in the `windows` override. A task runs in the client's terminal and spends no model turn.
- **Created only when absent.** Like the settings file: `--write` seeds it when the file does not
  exist, `--check` reports the seed change until the first write, an edit survives every later
  deploy, and `--remove` never deletes it.
- **Reporting and suggestions.** `cq doctor` prints a `tasks:` line when the file exists, when the
  key is declared or when the target carries a `.vscode/` directory; `cq doctor --workspace`
  prints both blocks and their per-key state. A declared file missing a recommended task is a
  suggestion naming the labels, never a drift failure and never a rewrite.

## The per-user bootstrap

<!-- rules -->
What lives outside the repository (the user's `cq` launcher, the global OpenCode config, the Claude
Code plugins, the VS Code user settings) cannot be written by a deploy that stays inside the
target. `cq bootstrap`, a top-level verb beside `cq deploy`, writes it. It runs from the versioned
runtime, so a pull updates it and a fresh clone has it; nothing of it is generated. A person starts it:

- **The first run** has no `cq` on the `PATH`, so it goes by the path of the deployed launcher:
  `.agents/quenching/bin/cq bootstrap --write` (`.agents\quenching\bin\cq.cmd` on Windows). It installs
  the per-user `cq`, and the next runs are `cq bootstrap`.
- **The repository** is `--root`, else the one that carries the running `cq`, else the current
  directory; one with no deployed launcher is refused (exit 2). The version, the harnesses and the
  VS Code declaration are read from its manifest and configuration on each run.
- `--check` (the default) only reads: it prints each item as `ok`, `todo`, `manual` or `n/a` and
  exits 0 when nothing is pending, 1 when something is, 2 on an error. A malformed command line
  exits 3, as in every `cq` verb.
- `--write` is explicit. It first prints every write outside the repository, backs up each existing
  file it will change into `${XDG_DATA_HOME:-~/.local/share}/quenching/backups/<date-time>/`, a folder
  only the person can read, then applies. A second run
  with everything done writes nothing. Each run that changes a file gets a folder of its own
  (`<date-time>-2` when the name is taken): a backup never reuses or overwrites one, and a backup
  that fails stops the run before any change.
- **An agent asks first, for the command as it is usually written.** The deploy writes an `ask` for
  `--write` into the project's permissions of Claude Code and OpenCode (§The `opencode.json`
  permission, §The `.claude/settings.json` merge), and a generated OpenCode agent that runs every
  command gets a `deny`. It is no MCP tool and no generated grant reaches it.
- **That is a safeguard, not a barrier.** These rules match the text of the command, so they do not
  stop:
  - a flag or a verb split by quotes or a backslash (`cq bootstrap --wr""ite`);
  - a command built from a variable, or a file name from a glob;
  - a script that holds the command. A repository's own setup script that a person started depends on
    this: it runs the verb as a subprocess, with no terminal and no question.

  In VS Code the ask exists only after the person pastes the block of `cq doctor --access` into the
  workspace settings: the deploy never writes it. The deploy writes no such rule for any other client.
- One `--write` plans and applies at a time for the person, across repositories: it holds
  `~/.local/share/quenching/bootstrap.lock`, waits up to 60 s for another one, then exits 2 with
  nothing written. The system releases the lock when the process ends, even killed; the empty file
  stays. The dry run and `--check` take no lock.
- The items follow the declared harnesses: the `cq` launcher always; `claude-access` (the family's
  `Read/Edit/Write` rules in the user's Claude Code settings) for `claude`; the global
  `subagent_depth` and `opencode-access` (the family's `external_directory` allows in the global
  OpenCode config) for `opencode`, both `n/a` outside git (§Access to the slots and the sibling
  stores); the user's `chat.agent.maxRequests` and the Copilot
  extensions when the repository declares `shared.workspace.vscode` or the `github` projection.
  With `opencode` it also installs the two OpenCode plugins (§The OpenCode plugins of the
  bootstrap). The opt-in `--cleanup-plugins` adds, for what it finds, the
  `claude-cleanup` item (`claude plugin uninstall` of the retired accessory Claude Code plugins)
  and the `opencode-cleanup` item (the retired accessory OpenCode entries unlisted from the global
  `plugins` array); without the flag a
  run that sees one prints a hint and keeps its exit code.
- An OpenCode configuration with comments is edited in place: every comment, trailing comma and
  untouched line stays. An edit that would lose a comment, or a file that does not parse, is not
  written: the item is `manual` and prints the exact snippet, and the snippets of one file print
  together. Any other JSON file with comments is always `manual`. Nothing edits a shell profile.
- The `cq` launcher falls back to one checkout. A launcher whose checkout still has a `cq` is `ok`
  in every repository, and a rewrite keeps that fallback, so two repositories never take turns.
- `opencode-access` is `ok` for a pattern a broader `allow` covers (`{"action": "*", "resource":
  "*"}` included), unless a `deny` or `ask` read after it, or held by another global file, refuses
  part of the pattern.

Nothing calls it: no hook, no CI step and no `allowed-tools` entry. The
Claude Code approval of the `quenching` MCP server needs no item: the settings merge already writes it.

**The forwarders, until the next major.** The bootstrap was a script the deploy generated into
`.quenching/bootstrap/`. For the callers of that path, `--write` still writes `bootstrap.py`,
`bootstrap.sh` and `bootstrap.cmd`, the same bytes in every repository and with no logic: they run
`cq bootstrap` on their own repository with the same arguments, return its exit code and name it on
stderr. They are not in the manifest's `files`, because `.quenching/` is not versioned and a clone
would read their absence as drift; the manifest's `bootstrap` list names them, `--check` reports a
present copy that differs only as a warning, and `--remove` deletes them. The backups an earlier
version left in `.quenching/bootstrap/backups/` are the person's: no deploy, `--remove` or slot
release deletes them.

### The OpenCode plugins of the bootstrap

<!-- rules -->
With `opencode` among the harnesses, the payload carries `assets/opencode-cache` and
`assets/opencode-quota` (their sources in `integrations/`), and the item `opencode-plugins` installs
them as `quenching-cache` and `quenching-quota`. The deploy turns neither on: running `--write` is the
person's opt-in, and each plugin has its own line saying what it reads and does. The quota plugin
reads the Claude subscription token and sends it only to its provider; a test holds the line to the code.

- **Where.** Each is copied to `${XDG_DATA_HOME:-~/.local/share}/quenching/plugins/<name>/` and that
  path is listed in the global `plugins`, so it outlives the repository. A marker holds the version:
  a newer repository updates the copy, an older one leaves it. A folder the bootstrap did not write is
  never replaced.
- **Leaving one out.** `--without-plugin <name>` with `--write` is remembered in `state.json` beside
  the copies, and so is an entry the person removes later: neither comes back until
  `--with-plugin <name>`. An entry with a leading `-` always counts as turned off.
- **What the person already has stays.** A plugin listed another way (a checkout, a package, the
  `plugin` key, options) is `ok` and not touched. A path that no longer exists is pointed to the copy,
  its options kept; beside a live entry it is `manual`. So is a plugin listed more than once: the
  line names every entry, and the person removes the extra ones.
- **The guard.** `quenching-guard` travels in the project. A global entry of it that names no
  folder, or loads it a second time beside the project's, is reported as `opencode-guard` and
  removed by the person.

## What deploy does not do

- It does not run the per-user bootstrap or edit anything outside the target. The one exception is a `/.quenching` line in the repository's
  `info/exclude` (the common git directory, which a linked worktree keeps elsewhere), added by a
  `--write` when git does not ignore that folder yet; the target's `.gitignore` is never edited.
- It does not install `/docs/` or call an align; the target runs its own
  `quenching-knowledge` skill (flow `align`) after the surface exists. `AGENTS.md` names that next step when the bundle is absent.
- It does not touch `.claude/settings.local.json` or the user's `~/.claude`, and edits
  `.claude/settings.json` only through the merge above.
- It does not choose the specs backend, license, release provider or any product policy.
- It does not merge a content-bearing `CLAUDE.md`; the `harness-align` step of
  `/quenching-align components` owns that, with or without skills and `/docs/`, and a pointer-only file is removed only on
  `--prune-legacy`.

## Surface translation

The source, `quenching/`, is written in the target dialect: `/quenching-<vertical> <flow>` ids and
`.agents/quenching` citations, with no `${CLAUDE_PLUGIN_ROOT}` and no `:` in an id
([source-layout.md](source-layout.md)). **`cq deploy`** rewrites only the frontmatter, the generated
header, the grants (and the OpenCode permissions) and the `cq.cmd` launcher; a source that still
carries a plugin-root marker or a plugin-surface id is refused. It writes a target repository's
generic layer — `.agents/skills/` (read by OpenCode and Codex), the payload under
`.agents/quenching/`, the Claude bridge under `.claude/skills/`, the rules under `.claude/rules/`,
the subagents under `.claude/agents/` and `.opencode/agents/`, and — when the repository declares
`shared.projections: ["github"]` — the Copilot projections under `.github/agents/` and
`.github/instructions/`, the setup workflow under `.github/workflows/` and the `REVIEW.md` seed,
all from the target's own declarations and generic sources (§The target layout above). No Codex package ([ADR 0020](../../decisions/0020-remove-the-codex-executor-and-harness.md); the `codex` harness returned with [ADR 0022](../../decisions/0022-codex-harness-returns-agents-skills-source.md)) and no
user-level OpenCode distribution exist since [ADR 0017](../../decisions/0017-install-only-by-deploy.md).
A target's `.claude/commands/` is the legacy layout, which `cq components migrate` converts; the
`cq components translate` that once copied it into `.agents/` is retired, and a copy it wrote beside
its `.claude/` source is, to `migrate`, a second editable copy and a conflict for the human to settle.

`integrations/opencode-guard/` is outside every translation: a hand-written OpenCode plugin that
carries no skill body and no generated byte ([source-layout.md](source-layout.md)).

This section retired with surface-translation.md (spec 2174, 2026-11-03): the standard that held the
translation is gone because the deploy does the translating, so the rules live beside it.

### Target repositories and the generic layer

A target repository's single editable source is the generic layer. Each artifact has one home:

| Artifact | Home | Why there |
| --- | --- | --- |
| skill | `.agents/skills/<name>/SKILL.md`, sibling files in the same folder | read by OpenCode; the name is one segment ([command-surface.md](../naming/command-surface.md)) |
| reference | `.agents/references/**` | cited by the skills beside them |
| eval | `.agents/evals/<name>/` | beside the skill it scores |
| instructions | `AGENTS.md` at the root; subfolder `AGENTS.md` loads with that folder | read natively by Claude Code 2.1.277+ and OpenCode |
| rule | `.agents/rules/<name>.md`, one flat file per rule | projected to the directories the clients read; no client reads `.agents/` itself (§Path-scoped rules) |
| configuration | `.agents/quenching.json`, `.claude/quenching.json` read as legacy ([plugin-configuration.md](../workflows/plugin-configuration.md)) | one editable file |

There is no root `CLAUDE.md` in a conformant target: Claude Code reads `AGENTS.md` itself when
no `CLAUDE.md`/`CLAUDE.local.md` exists in the working directory or above it. The Claude interface
carries only what the facts below require: `.claude/skills/<name>/` as a **generated copy** of
`.agents/skills/<name>/`; and `.claude/agents/`, `.claude/hooks/`, `.claude/settings*.json`, which
have no generic home Claude Code reads. `.claude/commands/`, `.claude/references/` and
`.claude/CLAUDE.md` do not exist in a conformant target. A pointer-only `CLAUDE.md` (`@AGENTS.md`)
is legacy, kept only for hosts before Claude Code 2.1.277, and `cq components migrate` removes it.

#### Verified facts

Probed on Claude Code 2.1.312 and OpenCode 1.18.35 (2026-10-28), with real `claude -p` sessions in
throwaway repositories against a positive control, and by reading the installed binaries:

| Question | Answer |
| --- | --- |
| Does Claude Code discover a skill only under `.agents/skills/<n>/SKILL.md`? | **No.** `.agents/skills` appears only in its Cursor importer, which copies into `.claude/skills/` |
| Does it discover a nested `.claude/skills/<a>/<b>/SKILL.md`? | **No**; only the flat sibling skill is listed |
| Does it load `AGENTS.md` alone as project instructions? | **Yes**, by default since 2.1.277 (`claude-md-or-agents-md`): with no `CLAUDE.md`/`CLAUDE.local.md` in the working directory or above it, every `AGENTS.md` and `.claude/AGENTS.md` in that path loads. With both files, only `CLAUDE.md` loads unless the setting is `claude-md-and-agents-md`. Nothing under `.agents/` is read as instructions. |
| Does it read a subagent under `.agents/agents/`? | **No** |
| Does OpenCode read `.claude/skills` and `.agents/skills`? | **Yes, both**, in that order; a repeated name logs `duplicate skill name` and the `.agents` copy wins, so the listing does not duplicate |

Re-probed on 2026-11-25 for the same layout:

| Question | Answer |
| --- | --- |
| Does Claude Code 2.1.332 read a skill that exists only under `.agents/skills`? | **No.** A `claude -p` session in a throwaway repository listed the skill only when it was under `.claude/skills` |
| Does Codex 0.165.0 read a skill that exists only under `.claude/skills`? | **No.** `codex debug prompt-input` listed only the `.agents/skills` root |
| Which directories does VS Code + Copilot Chat discover? | `.agents/skills`, `.github/skills` and `.claude/skills`, plus the user's own; 34 local `SKILL.md` files for 17 names in two copies, deduplicated by name afterwards |

A newer host version may change any row; the bridge manifest records the version it was verified
against (`verifiedClaudeCode`), and a row is re-probed before the layout is relaxed.

#### Source and projection

`cq deploy` renders each generated skill once, writes it in `.agents/skills` and projects it into
the directory of each declared harness that does not read the generic layer:

| Harnesses (`--harness`) | Directories that receive the generated skills |
| --- | --- |
| any set with `claude` | `.agents/skills` (source) and `.claude/skills` (projection) |
| `codex`, `opencode`, both, or no harness | `.agents/skills` |

**The projection is the bridge's rule.** The `.claude` copy of a generated skill is its
`.agents/skills` copy byte for byte, with the marker line after the `SKILL.md` frontmatter. Both
copies cite the skill's files at `.agents/skills/<name>/`, which always exists, so no citation is
rewritten per directory. The rule follows from the read sets (§Verified facts): Claude Code reads
only `.claude/skills`, Codex only `.agents/skills`, OpenCode reads both and keeps the `.agents`
copy of a repeated name, and VS Code + Copilot Chat deduplicates by name — the second copy costs no
client a duplicate skill ([ADR 0022](../../decisions/0022-codex-harness-returns-agents-skills-source.md)).

**Changing the harness set is an ordinary three-way update.** Dropping `claude` reports the
projection as `delete` in `--check`; `--write` deletes the copies that still hold their recorded
bytes and refuses (`ct-deploy-edited`) a copy someone edited. A target a 7.18.x deploy wrote for
`claude` alone has the generated skills only in `.claude/skills`; the next `--write` creates their
`.agents/skills` source. Nothing is written without `--write`.

#### The bridge

`cq components bridge --target <repo> [--write|--check] --json` copies every `.agents/skills/<name>/`
folder to `.claude/skills/<name>/` byte for byte, inserting one marker line right after the
`SKILL.md` frontmatter — `<!-- generated from .agents/skills/<name>/SKILL.md by cq components bridge;
edit the source -->`. The manifest `.claude/skills/.generated-files.json` records one sha256 per
copied file and `verifiedClaudeCode`; freshness is a byte comparison, with no aggregate digest.
`--check` exits 1 on drift (an edited copy, a new source, an orphan — a file the manifest records and
the source no longer has). Only what the manifest records is ever deleted: a file in a bridged folder
that the manifest does not record and the source does not have stays on disk, reported as
`unrecorded` by `--check` and `--write`, with exit 0 — no `--write` would change it. A removed skill
loses its recorded files; the person's file and its folder stay. A `.claude/skills/<name>/` the
manifest does not list is the human's: the bridge refuses (exit 2, `ct-bridge-unowned`) rather than
overwrite it; a folder with no file in it is no one's. A file it does not record where the source has
one is adopted when it holds the generated bytes (`adopt`, drift until `--write` records it) and
refuses the whole run otherwise (`ct-bridge-unrecorded`). Neither exception holds when `.claude` or
`.claude/skills` is a link: there any existing folder or file the manifest does not record is refused.
With no skill to copy and none recorded, `--write` writes nothing, the manifest included. No symbolic link is used ([windows-support.md](../platform/windows-support.md)).

**Python bytecode is never a skill's content.** Running a skill's script writes `.pyc` files
beside the source and the copy, so neither writer copies, records or refuses anything under
`__pycache__` or ending in `.pyc` or `.pyo` (`is_bytecode`, one predicate for both), a `.pyc` git
tracks included. A `.pyc` or `.pyo` an older version recorded leaves on the next write and never
counts as edited. Any other file it recorded under `__pycache__` leaves only while it holds the
recorded bytes: edited, the deploy refuses or keeps it like any edit (`--force` discards it), and
the bridge leaves it and stops recording it. Retiring a `.py` takes its bytecode files along, and
bytecode beside a file the run does not own stays.

**The marker alone is no edit.** An older version could write the marked copy through a link into
`.agents/skills/`. A generated `SKILL.md` there that differs from the recorded bytes only by the
marker line, where the bridge puts it, is updated, not refused (`ct-deploy-edited`); any other
difference is an edit. So the `ct-deploy-same-file` remedy (below) leads to a run that works.

**The bridge never leaves `.claude/skills/`.** `--check` and `--write` refuse the whole run (exit 2,
`ct-bridge-escape`, each path named) before any write or delete when a manifest key or a source path
is not a plain relative UTF-8 one (`..`, absolute, `\`, `C:`, `./x`), when `.claude/skills` resolves
outside the repository or into git's own folder (the git and common directories git names, and any
`.git` in the path: a copied script there would run as a hook), when it or the manifest's place is
blocked (a file, a dangling or looping link, a folder), or when a link sits below it on the way to a generated file: the bridge writes no
link, so that one is the person's. `.claude` or `.claude/skills` may be a link inside the repository,
except one that makes the copy and the source the same files: an orphan there would delete the source.
The path rule is the deploy's own (`_safe_relative`, `_outside`, in `common/links.py`).

**The bridge owns the target's skills; the deploy owns the generated ones.** The names in
`.agents/.quenching-deploy.json` under `skills` are the deploy's: it writes their `.claude` copy
(marker included) and hashes both copies in its own manifest; a skill of a module outside the
selection that the deploy keeps as a mirror (`mirrors` in the manifest) is the deploy's too. The
bridge skips those names in its `expected` set, its conflicts and its orphans, although their
source sits in `.agents/skills` beside the target's own; a stale `.generated-files.json` entry for
one is ignored, never reported.

#### Migration and conformance

**A refusal prints its way out in text too.** The text of a `cq deploy`, `cq components migrate` or
`cq doctor` refusal carries the `remedy` of its `--json` and the files that remedy names. A command in
it is whole (the running Python and `cq`, the absolute target), because before the first deploy the
target has no `cq` and none is on PATH. `migrate` moves only what git tracks, so the remedy for the
legacy layout first stages each untracked file by name, never a folder. It never stages a file git
ignores, which may hold a secret: it names each one and leaves the choice to the person. It also names
what the migration leaves in place. A printed command that carries a path, a branch or a name is built
by `shell_line` (`common/output.py`), never with a hand-written quote. The
proof runs each printed line in a refused repository (`quenching/tests/test_deploy_remedies.py`).

`cq components migrate --target <repo> [--write] --json` plans the move from the legacy layout and
applies it with `git mv`/`git rm`, preserving history: `.claude/commands/<a>/<b>.md` becomes
`.agents/skills/<a>-<b>/SKILL.md` (replacing a generated translation of the same command),
`.claude/references/**` becomes `.agents/references/**`, a hand-written `.claude/skills/<n>/` moves
to `.agents/skills/<n>/`, the old translation manifests are removed, `.claude/quenching.json` moves to
`.agents/quenching.json`, and `CLAUDE.md` content moves to `AGENTS.md`. A pointer-only `CLAUDE.md`
(`@AGENTS.md`) is removed, never recreated: Claude Code 2.1.277+ reads `AGENTS.md` directly. Moved bodies have `/a:b`
invocations rewritten to `/a-b` and `.claude/references/` citations to `.agents/references/`. A
conflict (two divergent configurations, two harness files with their own content) is reported in
the plan (exit 1), and `--write` refuses it (exit 2, `ct-migrate-conflict`) and writes nothing.
Before the first move, `--write` reads every file it rewrites and checks every move and
removal. A source in merge conflict or missing on disk, a destination already taken, a file to delete
that has a pending edit and a `.agents/` that is a link are `ct-migrate-git`, with nothing written. A target is
**conformant** when `migrate` reports an empty plan (`conformant: true`) and `bridge --check` exits 0.

### Model pins

Deployed skills carry no model pin: `cq deploy` drops `model` and `effort` from their
frontmatter. Source Claude model pins remain intact. The shared configuration file
(`.agents/quenching.json`, or the legacy `.claude/quenching.json`) remains the configuration home.
The Codex executor and its quota guard were removed ([ADR 0020](../../decisions/0020-remove-the-codex-executor-and-harness.md)).

Import-memory may read existing Claude-format memory files as data, with the original source path
explicit.

### OpenCode agents

With the `opencode` harness selected, `cq deploy` writes each source agent to
`.opencode/agents/quenching-<agent>.md` as `mode: subagent`. No model is pinned: the source tier
and effort survive as prose. Permissions are mapped deny-only from the source `tools:` — no edit
tool → `edit: deny`, no `WebFetch` → `webfetch: deny`, no `Agent`/`Task` → the task tool off,
unrestricted `Bash` → `bash: allow`, no `Bash` → `bash: deny` — with one decided exception: scoped
`Bash(cq <verbs>:*)` grants give a `bash` map that opens with `"*": ask`, then one
`"cq <verbs> *": allow` pattern per grant, in source order, followed by one `"<command> *": allow`
pattern per scoped non-cq `Bash(<command>:*)` grant (`git worktree list`, `gh pr view`). OpenCode
applies the last rule that matches, so a catch-all written last would override every allow: the
order is the policy, and a `Bash` grant with no scope form → `bash: ask`. Only the commands the source grants are allowed, so a
read-only agent never runs `cq git push` or `cq specs record` unasked. Per-agent permission sets
beyond this mapping and hooks are not generated; they widen or reshape grants and stay a human
decision.

### Copilot agents

With `github` in `shared.projections`, `cq deploy` writes each source agent to
`.github/agents/quenching-<agent>.agent.md`: `name`, `description`, `tools`, `model`,
`reasoning-effort`, `include-custom-instructions: true` and `target: github-copilot`. The tool list
is the Claude grant re-spelled in the client's aliases — `read`, `search`, `edit`, `web`, `todo`,
`agent`, `execute`, and `quenching/<tool>` (or `quenching/*` for a bare `Bash`) — so it is never
wider than the grant the Claude projection carries; `Skill` has no alias and is dropped, and an
unmapped head refuses the deploy (`ct-deploy-source`). `model` is an ordered band of the client's
model ids derived from the source's `model`, with `effort` as `reasoning-effort`; the small tier is
refused. `include-custom-instructions` carries the repository's `AGENTS.md` into the subagent, and
`target: github-copilot` pins the schema. The key is read from the repository document only; an
unknown value refuses with `ct-deploy-projection` before anything is written. The same `github`
projection also writes `.github/instructions/` from the target's `.agents/rules/` (§Path-scoped
rules).

### Copilot setup steps and the review seed

The same `github` key writes `.github/workflows/copilot-setup-steps.yml`: one job named
`copilot-setup-steps`, `contents: read`, `workflow_dispatch` plus the file's own path triggers, and
the steps that make a cloud session usable — checkout, the Python the target declares
(`.python-version`, else a `pyproject.toml` with `requires-python`, else the 3.11 floor), `uv` when
the deploy runtime is `uvx` (its launcher needs it) or the declared setup calls `uv` or `uvx` (the
runner carries neither), and the declared `shared.worktreeSetup` verbatim. A setup that calls `uv`
gets the action pinned by commit SHA, the one this repository's CI runs; the call is read in command
position, past keywords and assignments and never inside a comment or a quoted string, so
`pip install uv` adds no step; a `uv` inside `bash -c '…'` or a script is not read. The step changes no `permissions:`. It is a projection of
declarations, not a harness: the path and the job name are dated client facts, and the file is in the manifest, so `--check` owns its drift and removing the key
deletes it on the next `--write`. The client only runs it from the default branch.

The key also **seeds** `REVIEW.md` at the root when the target carries the OKF bundle
(`docs/index.md` with `okf_version` and `docs/standards/index.md`). It is a seed like `AGENTS.md`,
not a projection: created only when absent, never in the manifest, never drift-checked, never
removed with the key, and a target's own `REVIEW.md` is preserved. The file points the Copilot code
review at the repository's standards and glossary instead of copying them; the review policy stays
the target's. No `.github/copilot-instructions.md` is generated — the root `AGENTS.md` is the
shared instruction and the code review reads it ([agents.md](../automation/agents.md) §The client
projections).

### Path-scoped rules

A path-scoped rule is authored once, in the target's generic layer: `.agents/rules/<name>.md`, a
flat file whose frontmatter carries `paths:` — a non-empty block list of globs — and an optional
`description`, with a markdown body. No client reads `.agents/rules/` itself; the deploy writes one
generated copy per client directory a declared client reads:

| Client | Generated copy | Gate |
| --- | --- | --- |
| Claude Code | `.claude/rules/<name>.md`, the same `paths:` list | the `claude` harness is selected |
| VS Code + GitHub Copilot | `.github/instructions/<name>.instructions.md`, the same globs in one quoted `applyTo:` | the repository declares `shared.projections: ["github"]` |

The projection translates the frontmatter and nothing else: `paths:` stays a list in the Claude
copy, and the Copilot copy joins the same globs with commas into the client's quoted scalar form.
`description` crosses both. A source with no frontmatter, no `paths:`, an inline `paths:`, an empty
or non-list item, an unknown key, or a file name that is not a flat slug refuses the deploy
(`ct-deploy-source`) before anything is written: an always-on instruction belongs in `AGENTS.md`,
which every client reads.

The copies are generated with the deploy header and their hashes are in the manifest; the source
never is. `--check` reports an edited copy as drift, `--write` refuses it (`ct-deploy-edited`), and
removing a source — or the `github` projection — deletes the copy on the next `--write`. A copy the
manifest does not own is `ct-deploy-unowned`, never overwritten; `cq components migrate` moves a
target's tracked `.claude/rules/**` to `.agents/rules/**` first, skipping the copies the deploy
already owns, and reports two editable copies as the usual conflict.

## Verify

```bash
cq deploy --target . --modules core --check --json   # 0 clean, 1 drift, 2 refusal
cq deploy --target . --remove --json                 # the removal plan; --write applies it
python3 .agents/quenching/bin/cq --version
python3 .agents/quenching/bin/cq components status --json
python3 .agents/quenching/bin/cq components bridge --target . --check --json
```

The target's `components` surface excludes the skills listed in the deploy manifest and reports
them as `generated`; only the target's own skills are audited.
