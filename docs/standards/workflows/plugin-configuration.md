---
type: standard
title: Plugin configuration contract
description: "`.agents/quenching.json` is the plugin's single configuration home, with `.claude/quenching.json` read as legacy; provider selection is derived from the repository remote, while placement, Azure mappings, lifecycle hooks, profiles, proposal catalogues and the `git` pillar's per-artifact writing directives remain explicit target settings"
resource: .agents/quenching.json, quenching/assets/bin/quenching/common/config.py, quenching/assets/bin/quenching/specs/config.py, quenching/assets/bin/quenching/specs/store.py, quenching/assets/bin/quenching/ops/**, quenching/assets/bin/quenching/proof/**, quenching/assets/bin/quenching/git/base.py, quenching/assets/bin/quenching/common/git.py, quenching/assets/bin/quenching/git/conventions.py, quenching/assets/bin/quenching/git/ignored.py, quenching/assets/bin/quenching/config/**, quenching/assets/bin/quenching/common/identity.py
tags: [workflows, specs, configuration, provider, plugin]
timestamp: 2027-01-02
audience: both
authority: current
source: specs 1065, 1075, 1405, 1907–1912, 2092, 2118, 2164, 2175, 2190, 2199, 2022, 1020213, 2231, 416, 430, 627, 458 — lineage in decision 0004; specs 656, 2349, 2516, 2580, 2613, 2739, 2744, 3063, 3093, 3159, 3177, 3250, 3376, 3379, 3419
maintainer: quenching
---

# Plugin configuration contract

<!-- rules -->

The target repository has one configuration file; the layers around it (user, `quenching` branch) and the few settings read outside it are named below. It is a plain JSON object whose root carries
provider-neutral metadata and explicit namespaces for settings owned by a front or shared by more
than one pillar. The file is configuration, not a second specs store: specs remain
on the `quenching` branch.

## One configuration home

Every projection reads:

```text
.agents/quenching.json
```

The file sits in the target repository's generic layer, beside `.agents/skills/`
([deploy-mode.md](../architecture/deploy-mode.md) §Surface translation). The loader
(`common/config.py`, `config_path`) resolves exactly one repository file:

- `.claude/quenching.json` present → the legacy file is read, unchanged, exactly as before the
  generic layer existed, so an upgrade never swaps a repository onto a stale `.agents/` copy.
- Absent → `.agents/quenching.json` is read.
- Both present → the legacy file is still read, and the loader's payload (`load_config`) reports
  the home as `shadowedPath`. The two are never merged; `cq components migrate` is what moves the
  home: it removes the legacy file when both are identical and reports a conflict when they differ.

Whoever writes (`cq config init`, `cq doctor --setup`) writes the file that was read, so a legacy
target is never split across two files. Every other module resolves the path through
`common/config`, never by literal. A message names the file that was read, or the one to create when
there is none, through `config_name(path)` or `config_name_for(root)`; the JSON `path` and `config`
fields that carry the constant keep their value. A leftover `/.specs/config.json` is diagnostic residue and is
never merged with this file.

There is no per-front configuration file. One repository file and one namespace owner keep a
declaration visible to every reader that needs it.

## The user layer

A second file, `~/.config/quenching/config.json` (overridden by `$QUENCHING_USER_CONFIG`), carries
the same envelope for the person rather than the repository. `load_config` reads it and merges it
under each namespace **key by key, the repository winning**: a key the repository declares
replaces the user's value whole, never merged into it, and a key only the user declares fills in.
The merged result is what `namespace()` and `data` return, so no reader changes.

Only the namespaces (`shared`, `specs`, `ops`, `proof`, `delivery`) count there. The root `backend`
and the pre-envelope flat keys describe one repository, and `rolePolicy` (under `specs` or `shared`)
is the team's, so they are ignored and listed in `userConfig.ignoredKeys`; `cq config show --effective`
also warns about the `rolePolicy`. A missing file is a no-op; an unreadable one is reported in
`userConfig.unparseable` and never fatal. A namespace the repository declares as a non-object
stays invalid. `present` and `path` still describe only the repository file.

## The branch layer and the effective view

A third file counts: `quenching.json` on the `quenching` branch, whose
`specs` namespace may declare `subjects`, `tagCatalog`, `workItemTypes`, `azurePlacement`,
`azureColumns`, `azureStates`, `artifactLanguage`, `card`, `cardAt`, `people`, `teams`, `areas`, `milestones`, `classesOfService`, `flow`, `rolePolicy` and `hostWrites`. Each key present there
replaces the same key from the other layers, whole. Any other key on the branch is ignored, and
where `backend` still names a tracker the branch is not read at all. `iterations` left with the sprints (spec
2613): a leftover `specs.iterations`, on the branch or here, is ignored and `cq specs doctor` warns
`sp-iterations-removed`.

The precedence, lowest to highest, is `default` < `user` < `repository` < `branch`, with the
`local` layer placed per key by its scope (below).
`cq config show --effective [--json]` prints every key with its effective value and the layer that
supplied it, plus each layer's path, `present` and `unparseable` state (the branch layer also
carries `applies`). A key is one row per `namespace.key`, because layers replace a key whole; the
exception is a key whose default lives in code as data (`shared.autonomy`,
`shared.worktreeSlots`, `shared.workHost` and `shared.contextBudgets`), shown leaf by leaf
with `default` where no layer declares the leaf. A key absent from every layer and without a
default in code does not appear. The verb only reads: an unreadable layer is reported on its row of
`layers` and never fatal.

## `specs.hostWrites` has no effect

The portal no longer ranks (spec 3263): it shows the order and the autopilot writes it. A host opens the
other writes in its own code (spec 3380), never in this file. A declared `specs.hostWrites` is still read without error, grants nothing, and
`cq specs doctor` warns `sp-host-writes-no-effect`.

## The local layer and the key scopes

`.agents/quenching.local.json` is a fourth file: this repository on this machine. It holds the same
envelope (namespaces only) and stays out of git through `.git/info/exclude`, which
`cq config set --layer local` writes on its first write — no tracked `.gitignore` changes. A missing
file is a no-op; an unreadable one is reported in `localConfig.unparseable` and never fatal.

Where a local value lands depends on the key's **scope**, declared once in the key registry
(`quenching/config/schema.py`, printed by `cq config schema`):

- `project` — the team's contract (`backend`, `shared.worktreeSetup`, `shared.gitConventions`,
  `shared.git`, `shared.ci`,
  `shared.hooks`, every `specs`, `ops` and `proof` key, …). A local value is ignored and listed in
  `localConfig.ignored`, and `show --effective` names it in `warnings`; an editor shows the key
  locked to the project layer.
- `machine` — a property of the machine the checkout runs on: `shared.worktreeSlots` (all but
  `setupIdempotent`), `shared.workHost`, `shared.contextBudgets`, `shared.cache.ttlMinutes`, `shared.quota.intervalSeconds`. The
  local value wins over every file.
- `either` — a preference the team may fix: `shared.autonomy`,
  the rest of `shared.cache`, the rest of `shared.quota`, `shared.okfValidate`. The repository wins; the local value fills a leaf the
  repository leaves out, and beats the user layer.
- `private` — one person's, on one machine, and a leak or wrong for others if committed: `shared.denylistFile` and
  `shared.quenchingCheckout`. The local
  layer wins, then the primary checkout's local layer, then the user layer. In the versioned file `set`
  refuses both; for the denylist `cq config check` also exits 2, `show` leaves the value out and names the key in `warnings`,
  and every store write stops ([security-pillar.md](../architecture/security-pillar.md) §The leak
  gate). `shared.machineGuard` is `private` too, because it describes a machine: the same three
  layers, and a block in the versioned file is ignored ([machine-guard.md](machine-guard.md)).

`shared.quenchingCheckout` names what a report about quenching runs, so its one reader,
`cq config checkout`, is stricter: it takes a layer file only when git ignores it and every symlink of the
repository on the way to it, never reads the versioned file or the store branch, and refuses a folder anywhere
inside the git repository (not only under the configured folder), a shallow or partial clone, and an `origin`
other than quenching's.

The local layer merges **leaf by leaf** at the registry's granularity — a local
`shared.worktreeSlots.max` changes that leaf and keeps the repository's `min` — unlike the user
layer, whose key the repository replaces whole.

## A repeated, emptied or unreadable key

JSON keeps the last of two equal keys, so a repeated key drops a declaration. `cq config check`,
`cq doctor` and `cq specs doctor` (`sp-config-layer`) name every repeated key of the repository, user
and local files. **Only the reader of a protection refuses over one**; every other command goes on
with the last declaration. The repetition counts when it is of the key, of one below it, or of one
above it when some declaration, a dropped one included, holds the key. The parsed keys decide, so a
key written with an escape (`\u0064enylistFile`) counts, and a repeated `shared` that never holds the
denylist stops no write.

| Protection | Repeated | Emptied, or not a readable file |
| --- | --- | --- |
| `shared.denylistFile`, in any layer | the store write, the sync and the leak gate refuse `leak-denylist-invalid` | a user or local layer that is there and is not a readable file refuses the same way |
| `people` and `rolePolicy`, in the store branch or the repository file, and `people` in the user layer | the guarded writes refuse `sp-role-policy-unread`; reads go on. A declaration the store branch makes does not depend on the file | the repository file and the store branch refuse the same way |
| the `shared.git` keys of `rules.json` | `cq deploy` refuses `ct-deploy-config`, and the installed rules stand. `cq git push` warns, and does not honour a `protectBranches: false`, also over the user file while the repository declares no `shared.git` | a configuration that is there and is not a readable file refuses the deploy; a null key, or a `shared` or `shared.git` that is not an object, is a deploy warning |
| `specs.release` | every reader of the block refuses `sp-selective-config-invalid` | §The release block |

A file that is **missing**, or that names no `backend`, never sends a write to a tracker: the store is
the `quenching` branch, unless `HEAD` names `postgres` for a file that is gone, which refuses; and what happens while it does not exist yet is in
[spec-backend.md](../architecture/spec-backend.md) §The git store is the source of truth.

"There and not a readable file" is a directory, a broken link (of the file or of its
folder), or a path a permission hides. A device (`/dev/null`) reads as a file left empty.

## Writing a key

`cq config set <key> <value> --layer user|project|branch|local` and `cq config unset <key> --layer …` are the
only writers. The value is JSON when it parses (`6`, `true`, `["a"]`) and text otherwise; it is
validated against the registry's type, range and choices, and, for a structured key, against the fields its guide
names (`cq-config-value-invalid`). An unknown key is refused (`cq-config-key-unknown`). Every other key keeps its
value and its place; `unset` also removes the blocks it leaves empty.

**The layers of a key come from its scope** (`layers_of`, in `cq config schema` as `layers`, the weakest first): `project`
takes the project layer, and the branch one too for the keys that layer may declare; `machine` takes user, project and
local; `either` takes user, local and project; `private` takes user and local
(`shared.gitIdentity.allowedEmails` is a `project` key the user layer takes too). Any other pair is refused:
`cq-config-scope-project` for a `project` key in the local layer, `cq-config-scope-private` for a `private` key in the
project layer, and `cq-config-scope` for the rest. `unset` still removes a declaration from the user, the local and the project
layers, where an older file may hold it.

- **A file that would lose something is not rewritten**: one that is not a JSON object (`cq-config-unparseable`), or that
  repeats a key (`cq-config-duplicate-key`).
- **The branch layer goes straight to the store's remote**, through the store's own write, with its leak gate. A branch
  that could not be read is never taken for an empty one (`cq-config-branch-unread`), and a repository with no such
  layer refuses (`cq-config-no-branch`). `specs.milestones`, `specs.okrs` and `specs.projects` are elements there, each
  with a file and a history, so the branch refuses them (`cq-config-elements`) and names the verb.
- **`specs.people` and `specs.rolePolicy` are a person's to write**: a run of an agent is refused in every layer
  (`cq-config-role-agent`).

`cq config schema --values` adds each key's effective value, the source layer and the `path` of the file that supplied it
(`null` for a default), what each layer declares (`declared`), the file of each layer (`layerPaths`) and the
`warnings` of `cq config show`. The OpenCode settings page and the portal read it. `--category <id>` and `--key <prefix>` narrow the listing, and the values with it, to
one category or one dotted prefix; an unknown category is refused (`cq-config-category-unknown`),
and so is a `--key` prefix that matches no key (`cq-config-key-unknown`, exit 2, its `remedy` naming the
closest keys).

## The guide of the keys

`quenching/config/guide/` says where each key sits on the configuration screen and what it does: `layout.json` holds the
groups, sections and parts, each key's editor and when a change takes effect, and `pt-BR.json` and `en.json` hold the
words. **A registry key without a place and without words in both languages fails `test_config_guide.py`**, so a new key
arrives explained and editable. An editor names fields, never the whole shape: a field it does not know stays in the
file as it was, and the validation judges only the fields it names.

The one interactive editor is the Configuração screen of the portal (`cq portal serve`, `#/configuracao`), which edits
every key in every layer it takes, structured catalogs included, and writes through the same functions as `set`
([specs-portal.md](../architecture/specs-portal.md) §The project portal).

## The settings of an extension

`extensions.<name>` holds the settings an extension of the portal declares, in the user, project and local files and
never on the branch. `cq config` accepts the block and says nothing about what is in it, because no command imports the
code of a project. The portal, which has the declaration, validates and writes it, and `setting_values` of
`quenching.portal.host` reads it ([specs-portal.md](../architecture/specs-portal.md) §The extension contract).

## The `shared.worktreeSlots` block

`{min, max, waitMinutes, pollSeconds}`, positive integers, `setupIdempotent: boolean` and
`location: "sibling" | "inside"` — defaults `4`, `12`, `30`, `30`, `false`, `sibling`, completed
leaf by leaf; `max` never drops below `min`. `location` says where a new slot goes (beside the
primary or in its `.worktrees/`); under `inside`, a repository that packages from its root excludes
`/.worktrees/` in its own packager configuration and `.dockerignore`.
`max` is the ceiling `cq git worktree acquire` never cuts past, `min` the floor of free slots
`cq git stale` keeps out of cleanup, and the wait pair paces `acquire --wait`. A free slot keeps the
pool lock `quenching: available`: `git worktree remove`, which a client's own cleanup runs without
`-f -f`, refuses a locked tree, so the warm caches survive; `stale` treats that lock as free, and
`prune` unlocks the slot only for the removal it reports and re-locks it on failure. `setupIdempotent`
is the target's word that its `worktreeSetup` survives a second run in a reused slot, which
silences `cq specs doctor`'s `sp-config-setup-idempotence`. See
[isolation.md](../../../quenching/references/git/isolation.md) §Worktrees are slots.

## The seed and the missing-keys check

`cq config init [--write]` creates the configuration file (`.agents/quenching.json` unless the legacy file is the one read) with every adjustable default spelled
out: `shared.autonomy`, `shared.contextBudgets`,
`shared.okfValidate`, `shared.workHost` (its leaves with a non-null default; `target`,
`dockerContext` and `runner` stay absent because the loader warns on a null),
`specs.estimate.writeOnly` (empty)
and the detected `shared.profiles.installed`. Without `--write` it prints the document
and writes nothing. The document is built from the owning modules' own default constants
(`config/seed.py`), so it cannot drift from the code; the two defaults that live where the
`quenching-specs` module cannot import them are restated and pinned to their owners by a test.

`init` refuses an existing file (exit 2, `cq-config-present`) and never merges into a file a human
edited. `cq config check` flattens the file to dotted leaves and lists the seeded leaves it lacks
(`missing`) and the leaves inside a known namespace that nothing reads (`unknown`), and names under
`malformed` an `artifactLanguage` that is not a BCP-47 tag, which every reader treats as undeclared
— exit 1 when one of these lists is non-empty (`ignored`, which names a `backend: git`, does not count), exit 2 when the file is absent or not an object — and reads only the
repository file. With a key, `cq config check <key>` answers about that key alone: exit 0 the file
declares it, 1 it does not (an absent file declares nothing), 2 the file cannot be read; it is the
check an upgrade action about one key uses. `cq config unset` removes a registered key, and also
what `check` reports as `unknown` in the chosen layer, or a block whose every declared leaf it
reports so; anything else unregistered is read by some code and stays. `set` refuses every
unregistered key. A leaf is read when the key registry knows it or a catalog above it, when it sits
under a key `cq specs` reads from its merged `shared`+`specs` view, or under `specs.store`; a typo
such as `shared.autonomy.maxWorker` or `specs.backend` is therefore named instead of silently
yielding the default. `cq doctor` prints the same list as a `config` block and a line in its
report, but only reports: a missing key is information, never a failed prerequisite.
`/quenching-align` runs `check` before the fronts and, under its one authorization, seeds an
absent file.

## The envelope and its owners

The root-level envelope is deliberately small:

```json
{
  "shared": {
    "worktreeSetup": "./scripts/wt-setup.sh",
    "sharedPaths": [".cache"],
    "regenerablePaths": ["__pycache__", ".quenching/coverage"],
    "hooks": {
      "after_specs_execute_task": [
        {"command": "/my:security-review", "optional": true}
      ]
    },
    "profiles": {"installed": ["knowledge", "specs", "components"]},
    "gitConventions": {"commitSubject": "Prefixe o subject com o ticket entre colchetes."}
  },
  "specs": {
    "azureStates": {"plans": "New", "archive": "Closed"},
    "azurePlacement": {"areaPath": "Project\\Specs"},
    "azureColumns": {},
    "subjects": {},
    "tagCatalog": {},
    "workItemTypes": {}
  },
  "ops": {
    "opsRoot": "scripts",
    "router": "pyproject.toml",
    "registry": "scripts/registry.md"
  },
  "proof": {
    "proofRoot": "tests",
    "layers": {},
    "measuredRoots": ["src"],
    "proofExclusions": [],
    "ratchetPath": null,
    "orderProof": null,
    "cost": {
      "tempRoot": "isolated",
      "workers": "auto",
      "scopes": {"task": "…", "close": "…", "ci": "…"}
    }
  }
}
```

`shared.regenerablePaths` is read by three verbs: `cq git worktree retire` discards the ignored paths
it covers without `--discard-ignored`, `cq git stale` classifies them as `ignored.regenerable` and
keeps the worktree eligible for pruning, and `cq git worktree adopt` symlinks each declared
directory the primary checkout holds into the linked worktree it adopts. Any other ignored file — a
`.env`, a `.tmp`, an ignored notebook — is `ignored.unrecognized` and blocks the two verbs that
classify it.

A built-in list of unambiguous Python caches applies before the key and cannot be removed by it:
`.venv`, `venv`, `__pycache__`, `*.py[cod]`, `.pytest_cache`, `.ruff_cache`, `.mypy_cache`,
`.pyright`, `.tox`, `.nox`, `htmlcov`, `.coverage`, `.coverage.*`, `*.egg-info`, `.eggs`,
`pip-wheel-metadata`, `.cache`, `.ipynb_checkpoints`, `.hypothesis` and `node_modules`, plus the two
root caches `cq` writes itself, `.quenching/git-base-cache.json` and `.quenching/git-ci-cache.json`, the
gate's own output at the root — `.quenching/gate/`, where `cq proof run` rewrites the gate
record `record.json` on every run, the logs `.quenching/gate.log` and `.quenching/gate-<id>.log`
(`.quenching/gate*.log`) and the exit file a detached gate writes beside them (`.quenching/gate*.exit`) — and the three bootstrap forwarders `cq deploy --write` regenerates, `bootstrap.py`, `bootstrap.sh` and
`bootstrap.cmd` in `.quenching/bootstrap/`, so a slot that only holds them is released clean. The
`backups/` an earlier version left beside them are the person's files, and no rule covers them. `build/` and
`dist/` are deliberately absent because they can hold a file written by hand; a target that
regenerates them declares them. The key adds to the defaults and never replaces them, so an absent
key still lets the built-in caches go.

The slashes mean what they mean in `.gitignore`. An entry without a leading or inner slash names a
component at any depth, and a `*` in it matches with `fnmatch` (`*.egg-info`). A leading or inner
slash anchors the entry at the repository root and keeps it literal — itself or anything under it
(`/data/`, `output/data`). A trailing slash only restricts the entry to directories, so `.databricks/`
covers `databricks/.databricks/` too, and never a file named `.databricks`; write `/.databricks/`
to keep it at the root. An entry carrying `..` or a drive, or nothing but slashes, is dropped. A
shared path `cq git worktree link` materialised is a symlink into a store that survives the
worktree's removal, so it is never counted as ignored content.

Ownership follows the meaning of the key, not the module that happens to read it:

| Namespace | Owned declarations | Boundary |
| --- | --- | --- |
| root | `backend` | `git` is the default and changes nothing; `postgres` declares a Postgres store (§The Postgres store); a tracker name is refused by every spec command, and until it is changed it still says which host an SSH alias stands for |
| `shared` | `artifactLanguage`, `worktreeSetup`, `sharedPaths`, `workArea`, `regenerablePaths`, `hooks`, `profiles`, `gitConventions`, `gitIdentity`, `git`, `ci`, `guidance`, `autonomy`, `workHost`, `workspace`, `okfValidate`, `contextBudgets`, `cache`, `projections` | settings used by more than one local surface or by isolation |
| `specs` | Azure state and placement mappings, `subjects`, `tagCatalog`, `workItemTypes`, `estimate`, `artifactLanguage`, `card`, `cardAt` | provider-owned plan lifecycle and proposal conventions |
| `delivery` | `provider` | the delivery front's explicit provider declaration; it chooses no pipeline policy |
| `ops` | `opsRoot`, `router`, `registry` | operations inventory, router and generated registry |
| `proof` | `proofRoot`, `layers`, `measuredRoots`, `proofExclusions`, `ratchetPath`, `orderProof`, `cost` | verification inventory, layers, coverage evidence and the run's declared cost, `cost.rerun` (the command that repeats only what failed) included |

The shared loader discovers the home, parses JSON, derives provider metadata, and classifies the
envelope. It does not interpret a front's values. Each adapter validates and resolves only its own
namespace. `ops`, `proof`, and `git` consume the common boundary directly; they do not import the
specs adapter to obtain shared configuration.

**A registered key is read by code or by a flow body.** A key nothing reads lets a project believe it
declared something, so `test_config_schema.py` refuses one; it leaves the registry with an upgrade
action instead of staying declared. `shared.guidance.<flow>` is prose, so only a flow body that names
the key counts as its reader. How a flow weighs that prose against its own rules is stated once, in
[the shipped table](../../../quenching/references/specs-align/plugin-configuration.md).

## The `specs.workItemTypes` catalogue

The type is the nature of a spec's work, independent of its level: `{"<key>": {description, name,
classOfService, default, azure, github}}`. Only `description` is required, and an entry without one
is dropped at the read. Each project declares its own keys; quenching declares none, and treats no
key name specially.

- `name` is the label the portal shows; the key stands in without it.
- `classOfService` (`expedite`, `fixed-date`, `standard`, `intangible`) is the class a spec of that
  type reads when it declares none ([management-model.md](management-model.md) §Classes of service,
  due dates and the cost of delay). Another value is dropped and `cq specs doctor` warns
  `sp-type-class-unknown`.
- `default` marks the entry `cq specs new` records when no `--type` is given.
- `azure` and `github` name the tracker's own type, applied when the item is created. Changing a
  spec's type later leaves the item's type as it is.

`cq specs type <id> [type] [--clear]` reads and changes the type of an existing spec (`specs_write
(verb="type")` over MCP), refusing a key outside the catalogue (`sp-type-unknown`) as `new --type`
does. `--type` on `cq specs list` and `rank` keeps one type, before any paging, and the portal's
board filters by it. Specs that carry no type are left without one.

`epic` is a level derived from the document ([spec-composition.md](spec-composition.md)), not a
type: a catalogue that still declares it keeps specs typed `epic` readable, `new` and `type` refuse
it (`sp-type-reserved`), and `cq specs doctor` warns `sp-type-epic-reserved`.

A suggested catalogue to copy and adapt:

```json
"workItemTypes": {
  "funcionalidade": {"description": "Something the product does not do yet."},
  "melhoria": {"description": "Something it does, done better.", "default": true},
  "bug": {"description": "Behavior that contradicts what was specified."},
  "hotfix": {"description": "A defect hurting users now.", "classOfService": "expedite"},
  "investigacao": {"name": "investigação", "description": "A question to answer before deciding."},
  "manutencao": {"name": "manutenção", "description": "Upkeep: dependencies, tooling, debt."}
}
```

## The removed `shared.codex` block

`shared.codex` configured the Codex executor, which was removed ([ADR 0020](../../decisions/0020-remove-the-codex-executor-and-harness.md)).
A leftover block in a target's configuration is accepted and named in the warnings as obsolete for
one version; it is never seeded, never read and never refused.
`delivery.provider` is read by `delivery/config.py`; `specs.artifactLanguage`, `specs.card` and
`specs.cardAt` by `specs/config.py` (the last three may also sit on the `quenching` branch).
The card client is resolved from that configuration on every capture, never kept for the life of
the process, so `specs.card.provider: none` takes effect at once. A card created for a capture
whose spec write is then refused is closed as not planned (best effort, GitHub only); when the
close fails the refusal names the orphan card.

## The `shared.gitIdentity` block

`shared.gitIdentity.allowedEmails` declares which emails may author or commit in the repository: a
non-empty list of exact addresses or `fnmatch` patterns, matched case-insensitively.

```json
{"shared": {"gitIdentity": {"allowedEmails": ["you@example.org", "*@users.noreply.github.com"]}}}
```

An absent block or key declares nothing, and nothing is judged. Unlike a limit read through
`setting`, a malformed value never falls back to a default: the identity gate fails closed with
exit 2, because a typo that silently disabled it would defeat the declaration. It is read through
the merged envelope, so a user layer may hold a machine-wide list and the repository's own key
replaces it whole. `cq config init` does not emit it. What reads it, and where it refuses, is owned
by [security-pillar.md](../architecture/security-pillar.md) §The identity allowlist.

## The `shared.git` and `shared.ci` blocks

`shared.git` declares the branch flow and, under the integration flow, how the primary is
promoted; every key is a project key, read by `cq git base` and every
caller of the base chain ([branching.md](../git/branching.md) §The two flows):

```json
{"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"},
            "ci": {"enforce": "required", "integrationEnforce": "when-present"}}}
```

- `shared.git.integrationBranch` — declared, every spec is cut from that branch and opens its PR
  against it, and only `/quenching-git promote` reaches the primary; absent is the trunk flow. A
  branch `origin` does not carry refuses `git-flow-branch-missing` (exit 2).
- `shared.git.releaseBranch` — the primary, where a release lands; absent resolves
  `origin/HEAD → init.defaultBranch → main`. Equal to the integration branch refuses
  `git-flow-collision` (exit 2).
- `shared.git.promotion` — `merge` (default) carries the whole integration branch to the primary;
  `selective` makes `/quenching-git promote` copy only the chosen specs onto a promotion branch
  cut from the primary (`cq git inventory`, `cq git promotion-branch`). `selective` without
  `integrationBranch` refuses `git-promotion-needs-integration` (exit 2); `cq git base` reports it
  as `promotion` ([branching.md](../git/branching.md) §The selective promotion). A `promotion`
  other than these two, or an `integrationBranch` or `releaseBranch` that is not text, is never read
  as the default: the flow reader refuses `git-config-value-invalid` (exit 2), naming the key, the
  expected type and the file; `null`, absent and empty text are the default. The one exception
  is the release window, which `cq git pr merge`, `window check` and `specs context` read: an
  `integrationBranch` of empty text, or with one declared an empty `releaseBranch`, is held as not
  judgeable, because reading a half-written flow as trunk would let a held PR merge
  ([branching.md](../git/branching.md) §The release window); remove the key to declare the
  default.
- `shared.git.generated` — globs of the files a command regenerates; a selective promotion keeps
  the branch's version on a conflict there and regenerates them in the same commit. Absent:
  nothing is regenerated.
- `shared.git.regenerate` — the command that rewrites them, run without a shell at the repository
  root with a timeout, only from the repository's own file (a project key: the local layer never
  supplies it). Absent: nothing runs. On Windows a bare name is looked for in `PATH` alone: write
  `./regen.cmd` for a file at the top (inside a git hook or `shared.dispatch.bodies`, `.\regen`).
- `shared.git.hotfix` — `{"preflight": [{"paths": ["jobs/**"], "run": "make preflight"}]}`: when a
  hotfix's diff against the primary touches a `paths` glob (`*` stays inside a path segment, `**`
  crosses them), `cq git hotfix-checks` lists its `run` and the conclude announces it to the agent
  before the PR. `cq` never executes it. An entry without `paths` or `run` is named in `malformed`
  and matches nothing. Absent: nothing is announced ([branching.md](../git/branching.md) §Hotfix and
  the return to the integration branch).
- `shared.ci.enforce` — `required` (default), `when-present` or `off`: whether `cq git pr merge`
  demands green CI. A relaxed value needs the gate record `cq proof run` wrote for the
  PR's head; a red, skipped or unreadable check refuses under every value.
- `shared.ci.integrationEnforce` — the same values, applied only to a PR whose base, as the provider
  reports it, is the integration branch, where an `affected` gate record also proves; absent
  inherits `enforce`. A PR into any other base keeps `enforce` and a `full` record, so the
  inheritance never relaxes the primary.

`shared.ci` is read raw from the repository document, never the merged envelope: no user or local
layer can widen what merges. `cq config init` emits neither block.

## The `shared.git.protectBranches` key

`shared.git.protectBranches` is a boolean, off by default. `true` makes the shipped `pre-commit`
and `pre-push` githooks refuse direct work on the branches the repository only moves by pull
request. It is a project key, read by the hook from the repository file only, like
`subjectPatterns`; a value that is not a boolean is warned about and protects nothing. What the
hooks refuse, and the `QUENCHING_RELEASE=1` exemption, is owned by
[hooks.md](../automation/hooks.md) §The branch protection githooks.

## The `shared.git.subjectPatterns` key

`shared.git.subjectPatterns` is a non-empty list of Python regexes; a commit subject must match at
least one of them (`re.search`). It is opt-in: absent, the shipped `commit-msg` githook judges
nothing. It is a project key, read by the hook from the repository file only
(`.agents/quenching.json`, else the legacy `.claude/quenching.json`), never from a user or local
layer. A pattern that does not compile, or a value that is not a non-empty list of strings, is
warned about on stderr and the subject is let through, so a typo never locks every local commit.
What the hook judges is owned by [hooks.md](../automation/hooks.md) §The `commit-msg` githook.

## The `shared.git.agentRelease` key

`shared.git.agentRelease` is a boolean, off by default and a project key. `true` lets an agent's
`cq git release push` publish without a person's confirmation. The verb reads it only from
`.agents/quenching.json` of the remote's default branch, so it takes effect once it has landed there
and no local edit turns it on
([versioning-release.md](../ci-cd/versioning-release.md)).

## The `shared.git.testRequired` key

`shared.git.testRequired` is an object, opt-in and a project key like `subjectPatterns`: `code` and
`tests` are non-empty lists of globs (`*` and `?` stay inside a path segment, `**` crosses them) and
`mode` is `warn` (the default) or `block`. The shipped `commit-msg` githook then judges a spec
task's commit that stages a `code` file and no `tests` file. The deploy carries it into `rules.json`,
so a change takes effect at the next `cq deploy --write`; `cq git conventions` shows it. A value that
cannot judge is warned about and judges nothing. What the hook judges is owned by
[hooks.md](../automation/hooks.md) §The test-beside-code check.

## The `shared.git.leakCheck` key

`shared.git.leakCheck` is `warn` (the default) or `block`: what the shipped `pre-commit` and `pre-push`
do when what is being committed or pushed looks like a leaked secret. It is a project key, read from
the repository file only, so no user or local layer relaxes a declared `block`, and it takes effect
with no new deploy. Another value, or a file that cannot be read, warns and says so, and a file lost from
the working tree is judged by its version at `HEAD` ([hooks.md](../automation/hooks.md) §The leak check
of the shipped githooks). `cq doctor`
reports a declared `block` whose hooks do not run in the clone. What the hooks judge is owned by
[hooks.md](../automation/hooks.md) §The leak check of the shipped githooks.

## The `shared.git.branchNaming` key

`shared.git.branchNaming` is `plan` (the default) or `semantic`, a project key. `semantic` declares
the whole convention at once: `cq git conventions` answers, in `config`, the directives
`branchName` (`<type>/<id>-<handle>`), `commitSubject` (`<type>(<scope>): <task-id> <task title>`),
`prTitle` (`<type>(<scope>): <spec title>`) and `mergeSubject` (`<branch>: merge (<strategy>)`) that
the target did not write itself in `shared.gitConventions`; a directive it wrote wins. The type is
the spec's main effect, and `hotfix` is chosen only when a human asked for a hotfix, because it
changes the base ([branching.md](../git/branching.md) §Hotfix and the return to the integration
branch). A `plan/<id>-…` branch already cut keeps its name and its subjects.

The key widens no hook: `branchPattern` and `subjectPatterns` accept what they declare and nothing
else. A pattern that would refuse the convention is named in `namingRefusedBy`, and the target edits
it. An unknown value is reported in `configBad` and reads as `plan`.

## The `shared.git.branchPattern` key

`shared.git.branchPattern` is one Python regex a new branch name must match (`re.search`, so anchor
it). It is opt-in and a project key, read by the `guard-shell` hook from the repository file only: a
branch created outside it is warned about, never refused. Absent, or a pattern that does not
compile, nothing is judged. The same hook reads `shared.git.subjectPatterns` to warn on a
`git commit -m` before git runs.

## The `shared.git.worktreeGuard` key

`shared.git.worktreeGuard` is a boolean, off by default and a project key like `branchPattern`.
`true` makes the `guard-shell` hook **deny** a raw `git worktree add` whose destination is not a
`<repo>-slot-N` slot of the repository and any `--detach`, and makes the OpenCode `quenching-guard`
plugin refuse the native `worktree_create` tool; absent or `false`, the same cases only warn, so a
repository without the key already gets the signal without being blocked. For the native tool only
the plugin refuses: no OpenCode permission key does (OpenCode v2.4.4), so the deploy writes none,
and in a target without the plugin the path is to detect and collect that worktree (spec 2308),
never to refuse it. The same `true` also makes `guard-shell` and the plugin **deny** a `git switch`
or `git checkout` that moves the primary checkout off its branch, a new branch it enters included
once the repository has a registered slot (the free forms and the passes are listed in
[hooks.md](../automation/hooks.md), `guard-shell`); without the key nothing is said. A worktree cut that way has
no slot lock, no `branch:` record and no `worktreeSetup`, which is why the message points at
`/quenching-git branch`. A `.env*` copied out of the checkout is warned either way. What the hook
reads and how is owned by [hooks.md](../automation/hooks.md), in its `guard-shell` entry.

## The `shared.mcp` block

`cq deploy` registers the whole quenching MCP server in the target's harnesses with no
declaration — `.mcp.json` for `claude`, `.codex/config.toml` for `codex`, `opencode.json` for
`opencode`; `shared.mcp` only overrides how. It is `{mount, command, cliFallback}`, every key
optional: `mount` is `all` (the default, the whole server), `specs` (the specs-only mount), a named
set of pillars (`core`: `specs`, `git` and `components`, the table `mcp/catalog.py` carries) or a
comma list of pillar names (`specs,git`), and `command` is the non-empty list of strings that finds
Python — for example `["python3"]` or `["py", "-3"]`. Deploy appends the vendored entry point and
the mount, so the generated argv is `<command...> .agents/quenching/assets/bin/cq
mcp`, `<command...> .agents/quenching/assets/bin/cq specs mcp` under `mount: "specs"`, and
`<command...> .agents/quenching/assets/bin/cq mcp --only <pillars>` for a named set or a list, the
name expanded into the pillars it publishes. The source repository of the plugin is the one
exception: it carries no runtime copy, so its argv, launcher and bootstrap forwarders run
`quenching/assets/bin/cq`. A target is that exception only while the deploy that runs is its own
`quenching/` folder, a folder and no link: what a repository holds there never makes the deploy
point at it. Any other deploy installs the runtime, and says so when the folder looks like a source.
The forwarders a worktree slot gets at acquire also run the source when the `cq` writing them runs
from a checkout of the same git repository. A mount naming no pillar the router has is refused
before anything is written (`ct-deploy-mcp`), and
`cq config set` and the Configuração screen refuse it at the write (`cq-config-value-invalid`). Without a
`command`, deploy takes the prefix the last deploy recorded, else the first of `python3`, `python`
and `py -3` that runs a Python 3.11 or later on the deploying machine, else `python3`; no version is
pinned, and the same prefix starts the Claude Code hooks. A `command` through `uv` or `uvx` is
replaced by a direct interpreter for both, with a warning
([hooks.md](../automation/hooks.md)).

`cliFallback` (boolean, default `false`) keeps the CLI door open beside the server. With the whole
server registered and no fallback, the generated grants drop every `Bash(cq …)` an MCP tool
replaces and keep only the verbs with no tool; `true` restores both doors for a harness that runs
without the server. A narrower mount narrows no door — it keeps both — and filters the names
instead: the MCP tools a grant enumerates are only the ones the mount publishes
([deploy-mode.md](../architecture/deploy-mode.md#mcp-registration)).

The key is read through `repository_document`, not through the merged envelope: the user layer
(`_apply_user_layer`) would otherwise make a generated file vary by machine, and a generated file
belongs to the repository. A key of the wrong shape, an unknown leaf, a mount outside `all` and
`specs` or a `cliFallback` that is not a boolean refuses with `ct-deploy-mcp` before anything is written. A declared key requires `--runtime vendor`,
because the `uvx` runtime does not carry the vendored entry point; without a declaration that
runtime registers nothing and warns. `cq config init` does not emit the key: absence is the
default. See [deploy-mode.md](../architecture/deploy-mode.md#mcp-registration).

## The `shared.projections` block

`shared.projections` is the list of client file families `cq deploy` writes from the same source;
an absent key writes no client projection. `github` is the family that writes four artifacts:
`.github/agents/quenching-<name>.agent.md` from `quenching/agents/*.md` in the Copilot custom-agent
format — the tool aliases, the model band and `include-custom-instructions`
([deploy-mode.md](../architecture/deploy-mode.md#copilot-agents)) —,
`.github/instructions/<name>.instructions.md`, the `applyTo:` projection of the target's
`.agents/rules/<name>.md` ([deploy-mode.md](../architecture/deploy-mode.md#path-scoped-rules)),
`.github/workflows/copilot-setup-steps.yml` from the target's Python, the `uvx` runtime and
`shared.worktreeSetup`, and it **seeds** `REVIEW.md` when the target carries the standards index
([deploy-mode.md](../architecture/deploy-mode.md#copilot-setup-steps-and-the-review-seed)).
The key is read through `repository_document`, not the merged envelope, for the same reason
`shared.mcp` is: a generated file belongs to the repository and must not vary by machine. A value
that is not a list of known client names refuses with `ct-deploy-projection` before anything is
written, and every generated file is in the manifest, so removing the value removes the files on
the next `--write`. The review file is the exception: a seed in the target's hand, outside the
manifest, never removed. It is `project` scope: the team decides. A target without Copilot carries
no second register.

## Settings read outside the file

Three things configure the plugin without being keys of the configuration file, and none is a
second home for those keys:

- `.claude/hooks/hooks-config.json` and `hooks-config.local.json` carry the checker's `okfValidate`
  block; `shared.okfValidate` wins key by key (`knowledge/config.py`). In every layer a value of the wrong type is
  ignored with a warning naming the file or the key, and the layer below keeps the key.
- Constants in code: the `git` and `gh` timeouts and the probe's app-server deadline are not keys.
- `$QUENCHING_GIT_TIMEOUT_S` (seconds, a positive number) overrides, per process, the 60 s default of the
  `git` commands `cq` runs through `common/git.py` and of every `cq git preflight` probe; absent or
  invalid, the default stands. A timed-out command answers 124 and names the limit and the variable
  (`common/git.py`).

`cq doctor --setup` previews a minimal configuration file from the detected
fronts, and `--write` confirms it. It needs an `origin` (`cq-setup-remote-missing`), on any host.
`cq config init` (above) is the seed to use, because it writes every default.

## The autonomy block

`shared.autonomy` holds six keys whose defaults live in code (`config/autonomy.py`) and reproduce the
behavior before the block existed. A partial block completes leaf by leaf; `cq config show --effective`
lists each leaf with its value and layer.

| Key | Values | Default | Read by |
| --- | --- | --- | --- |
| `runAloneUpTo` | `none` · `low` · `medium` · `high` · `xhigh` | `low` | `/quenching-specs orchestrate` and the `orchestrator`: the highest `complexity` (the depth the session computed) that runs without `approved`; it caps depth, it grants nothing and never replaces declared autonomy |
| `merge` | `policy` · `never` · `dependencies` · `all` | `policy` | the `orchestrator`: `policy` defers to the composite's dated text, `never` merges nothing, `dependencies` only specs with a dependent, `all` every leaf |
| `maxWorkers` | integer 1-8 | `3` | the `orchestrator`'s and `/quenching-specs autopilot`'s parallelism |
| `maxLaunches` | integer ≥ 1 | `40` | `/quenching-specs autopilot`, when `--max-launches` is absent |
| `livenessMinutes` | integer ≥ 1 | `20` | `/quenching-specs autopilot`'s liveness stop |
| `claimMinutes` | integer ≥ 1 | `45` | `cq specs claim`: how long a build's reservation lives after its last renewal (`spec-claims.md`) |
| `executeVia` | `session` · `runner` | `runner` | `/quenching-specs execute`: `session` builds a single spec in the main session; `runner` launches the `spec-runner` with the pointer brief and relays its fixed report, the decision dialogue staying with the human in the main session |

A value of the wrong shape falls back to the leaf default and is named in the `warnings` of the
effective view; it is never applied silently. An explicit flag wins over the key. No value grants a
permission, removes a sandbox or loosens a verifier check: `merge: all` applies only under
`autonomous`, still on green CI and a verifier PASS.

## Limits and checker settings

These optional keys carry a limit or a checker setting whose default lives in code. An absent key, or a
leaf of the wrong shape, leaves the default and names the ignored value in a warning on stderr; an
explicit flag wins over the key.

| Key | Values | Default | Read by |
| --- | --- | --- | --- |
| `shared.quenchingCheckout` | an absolute path or one starting with `~`; `private` | absent | `cq config checkout` (§The local layer and the key scopes) |
| `shared.workArea` | one repo-relative path (`.tmp`) | absent — the legacy `.quenching/` of the current checkout | `cq git workarea` resolves it in the primary checkout and creates one subject folder (`specs/<id>/`, `handoffs/`, `improve/<date>/`, `etc/<YYYYMMDD_HHMMSS>_<slug>/`); `cq git worktree link` links it beside `sharedPaths`; `cq specs handoff write` falls back to its `handoffs/`; `cq components doctor` warns (`sk-harness-workarea-line`) when the root `AGENTS.md` does not name it — see [ephemeral-writes.md](../agents/ephemeral-writes.md#the-work-area) |
| `shared.okfValidate` | `{warnAsError: boolean, ignoreGlobs: list of strings}` | `false`, `[]` | `cq knowledge validate`; wins key by key over `.claude/hooks/hooks-config.local.json` and `hooks-config.json` |
| `shared.contextBudgets` | `{main, worker, conductor}`, positive integers | `200000` / `200000` / `150000` | `cq components session context` per role: the worker number is a **size estimate**, measured and never a stop, the conductor's is a stop checked between waves, and the main number is an offer; `cq specs estimate --worker-budget` uses `worker` |
| `shared.components` | `{usageWindowDays}`, a positive integer | `60` | `cq components status`: a skill no session invoked in that many days and no other body cites is listed as `sk-unused` (info) — a candidate to retire, never deleted; it is emitted by `status` alone, never by the doctor, because it reads the machine's transcripts |
| `shared.cache` | `{rebuildLimitUsd, warnMinutes, ttlMinutes: auto \| 5 \| 60, costStyle: dollars \| times, autoCompactMinutes, autoCompactMinTokens}` | `0.5` / `15` / `auto` / `dollars` / `0` / `100000` | the `quenching-cache` plugin's bar, through `cq config show --effective`; its long-chat line is `shared.contextBudgets.main`. `autoCompactMinutes` > 0 makes the `quenching-cache` OpenCode plugin compact an idle chat that many minutes before its 1-hour cache expires, when the prefix holds at least `autoCompactMinTokens` (spec 2349) |
| `shared.quota` | `{warnPercent, dangerPercent: integers 1–100, intervalSeconds: integer ≥ 60, showSonnet: boolean}` | `70` / `90` / `300` / `true` | the `quenching-quota` OpenCode plugin's 5-hour and weekly band, through `cq config show --effective`; one usage reading is reused for `intervalSeconds`, never under 60 s |
| `shared.autonomy.maxLaunches` | integer ≥ 1 | `40` | `/quenching-specs autopilot` (see the autonomy block); the launch ceiling lives only there |
| `shared.workHost` | `{target, dockerContext, runner, remoteRoot, syncFlags, syncExclude, pullBack, protectedPaths, minFreeGb}` | disabled | `cq config host --plan`; see [work-host.md](work-host.md) |
| `shared.machineGuard` | `{enabled, waitSeconds, ioPressurePercent, memoryPressurePercent, cpuPressurePercent, minMemoryMb, minDiskMb, minRamDiskMb, maxTemperatureC, maxGpuPercent}` | on | `cq config machine`; see [machine-guard.md](machine-guard.md) |
| `shared.mcp` | `{mount: "all"\|"specs"\|"core"\|<pillars>, command: [strings], cliFallback: boolean}` | absent; the whole MCP server (`all`) is registered with a resolved direct Python prefix, and the grants keep only the `cq` verbs no MCP tool replaces (`cliFallback: false`) | `cq deploy`; read from the repository document only, never the merged envelope |
| `shared.dispatch` | `{timeout: integer ≥ 6, bodies: [{path, event: PreToolUse \| PostToolUse \| SessionStart \| Stop \| SubagentStop, matcher, timeout?, if?}]}` — `if`, on `PreToolUse` and `PostToolUse` only | absent; `PreToolUse` waits 30 s with the dispatcher's deadline 5 s under it, and no repository body | `cq deploy`; read from the repository document only; a `path` outside the repository refuses `ct-deploy-dispatch` — see [hooks.md](../automation/hooks.md) |
| `shared.projections` | a list of client families; `github` today | `[]` — no client projection is written | `cq deploy`; read from the repository document only, `github` writes `.github/agents/` from the same agent source |
| `shared.workspace.vscode` | boolean | `false` | `cq deploy` seeds `.vscode/settings.json` (`files.exclude` for the four generated trees, `chat.agent.maxRequests: 100`) and `.vscode/tasks.json` (the zero-token tasks of `common/workspace.py`) when true, and `cq doctor` reports both; read from the repository document only |
| `shared.portal.language` | `pt-BR` or `en` | `pt-BR` | `cq portal serve`: the language of the portal's own words, dates and numbers, unless a host gives another; an unsupported value leaves pt-BR, and the page and `cq doctor` say so; see [specs-portal.md](../architecture/specs-portal.md) §The language |
| `shared.portal.brand.logo` | a repo-relative SVG or PNG path, up to 256 KB, drawn for a dark background | absent — the name as text | `cq portal serve` serves it at `/brand/logo`; a path that leaves the repository (a symlink included), another type or a larger file is refused, the portal shows the name and `cq doctor` says why |
| `shared.portal.brand.name` | a non-empty string | absent — the project folder | `cq portal serve`: the name shown and the logo's alternative text |
| `shared.portal.brand.accent` | `#rrggbb`, checked by the schema and again before it is written into CSS | absent — the default blue | `cq portal serve` generates `/brand/brand.css`; the text over it is the first of white, graphite and black with a contrast of 4.5:1; see [specs-portal.md](../architecture/specs-portal.md) §The brand |
| `shared.portal.board.doneDays` | an integer, 0 or more; 0 turns the rule off | `7` | `cq portal serve`: the Concluída step and the home count keep what was concluded in the last this many days; see [specs-portal.md](../architecture/specs-portal.md) §Concluded specs |
| `shared.portal.board.keepUnreleased` | boolean | `true` | `cq portal serve`: they also keep a delivered spec with no `released` record closed on or after the day of the latest release the store records; with no release recorded it keeps nothing |
| `shared.portal.gantt.showDone` | boolean | `false` | `cq portal serve`: the starting state of the Gantt's "Mostrar concluídas" |
| `shared.portal.gantt.doneDays` | an integer, 0 or more | `7` | `cq portal serve`: the rule of days of the Gantt's concluded lines |
| `shared.portal.gantt.keepUnreleased` | boolean | `true` | `cq portal serve`: the rule of release of the Gantt's concluded lines |
| `specs.estimate.writeOnly` | a list of repo-relative paths, exact or `fnmatch` globs | `[]` | `cq specs estimate`: a task file it matches is listed with `writeOnly: "declared by repo"`, keeps its size and adds no bytes; an Impact standard is always counted; `--task` applies it too, names what it left out, and always counts the `pattern:` file |

The internal timeouts of `git` and `gh` stay in code; only the `git` one yields to
`$QUENCHING_GIT_TIMEOUT_S` (§Settings read outside the file).

## The release block

`specs.release` holds the keys of the staged release `/quenching-git release` conducts. Unlike the
limits above, its keys are **project** keys read from the repository file only, and a
wrong shape **refuses** rather than falling back: they name commands that run or that the flow
announces, or dates a typo would silently move. A file that does not parse, whose `specs` is not an
object, that is there and is not a readable file, or that declares `specs`, `specs.release` or a key
below it twice, refuses the same way (`sp-selective-config-invalid`, exit 2) in every reader of the block, so
a broken file never reads as an undeclared key; `cq specs doctor` reports it as a finding.

The reader of `blockVulnerabilityFrom` alone also refuses what would leave it off with no word: a null
`specs.release` or key, a key anywhere in the file that looks like it and is read by nothing, and a
`.claude/quenching.json` without it over an `.agents/quenching.json` that has any of these, declares it,
repeats it or cannot be read.

| Key | Values | Default | Read by |
| --- | --- | --- | --- |
| `specs.release.testCost` | `{threshold: number ≥ 0, currency: 3-letter code, estimate: command, actual?: command, timeoutSeconds?: integer ≥ 1}` — an unknown sub-key or a bad value refuses `sp-selective-config-invalid` (exit 2) | absent — no gate (`sp-test-cost-undeclared`); `timeoutSeconds` `600`. On Windows write `./estimate.cmd` for a file at the top: a bare name is looked for in `PATH` alone (inside a git hook or `shared.dispatch.bodies`, `.\estimate`) | `cq specs test-cost`; see [release-flow.md](release-flow.md) |
| `specs.release.testIndex` | a repo-relative path carrying `{id}` (`tests/specs/{id}/tests.txt`) | absent — `--tests <file>` is required (`sp-test-index-missing`) | `cq specs test-cost` |
| `specs.release.maxAgeDays` | an integer ≥ 1 | absent — no age alert | `cq specs flow`, `context`, `doctor` (`sp-integration-over-age`); see [release-flow.md](release-flow.md) §Age and cadence |
| `specs.release.cadence` | `{days: integer ≥ 1, anchor: "YYYY-MM-DD"}`, no other key | absent — no reminder | `cq specs flow` and `context` (`nextRelease`, `releaseDue`) |
| `specs.release.window` | `{open?: command, close?: command, ignore?: [glob]}` — an unknown sub-key or a blank value refuses `sp-selective-config-invalid` (exit 2) | absent — nothing is announced, and only `shared.git.generated` is left out of the comparison | `cq git window show` (`commands`, `notCompared`); the commands are announced, never run by `cq`: see [release-flow.md](release-flow.md) §The window commands. `open` and `close` accept `{id}` (below). `ignore` is read by `cq git window open`, `window check` and `cq git pr merge`: see [branching.md](../git/branching.md) §The release window |
| `specs.release.executorRoot` | a repo-relative path carrying `{id}` (`tests/releases/{id}/`), with no `..` — a bad value refuses `sp-selective-config-invalid` (exit 2) | absent — the flow asks where | `cq git release status` (`settings`); where the flow writes the executor |
| `specs.release.run` | a command; accepts `{id}` (below) | absent — nothing is announced | `cq git release status`; turns the test stage on; announced, never run by `cq` |
| `specs.release.publish` | `true` or `false` | absent — on when `CHANGELOG.md` is on the base or the primary | `cq git release status`; the publish stage |
| `specs.release.workItemType` | a type name | absent — the target's default type | `cq git release status` (`settings`); the type of the release spec. See [release-flow.md](release-flow.md) §The conductor |
| `specs.release.afterDeploy` | `{confirm: command, steps?: [{name, preview, apply, on?: ["release", "hotfix"]}], specSteps?: path with {id}, runner?: "flow" or "pipeline", results?: command, timeoutSeconds?: integer ≥ 1}` — an unknown sub-key or a bad value refuses `sp-selective-config-invalid` (exit 2); `confirm` is required; `results` goes with `runner: "pipeline"` and only then, where `preview` and `apply` are optional | absent — nothing runs after a deploy; `on` covers both, `runner` `"flow"`, `timeoutSeconds` `600` | `cq git release status`, `steps`, `confirm` and `step`, from the commit on the primary and not the checkout; see [release-flow.md](release-flow.md) §The steps after a deploy |
| `specs.release.blockVulnerabilityFrom` | `low`, `moderate`, `high` or `critical`; another value refuses `sp-selective-config-invalid` (exit 2) | absent — a vulnerability is only reported | `cq toolchain outdated`: from this severity, or with an unknown one, or with a dependency it could not check, it exits 1 and the release stops, with `select` on or off; a release reads it, and the exceptions, from the commit being released (`cq toolchain outdated --rev`); `cq git release status` says when the check is due and on which commit (`vulnerabilityCheck`, `vulnerabilityCommit`) and refuses an invalid value in that commit; see [release-flow.md](release-flow.md) §The dependency check |
| `specs.release.uncheckedExceptions` | a list of `{dependency, reason}`, both non-empty and no other key — anything else refuses `sp-selective-config-invalid` (exit 2) | absent — nothing is let through | `cq toolchain outdated`, only with `blockVulnerabilityFrom` declared; see [release-flow.md](release-flow.md) §The dependency check |

**Where `{id}` is accepted.** `testIndex` and `executorRoot` require it. `run`, `window.open` and
`window.close` accept it: a bare `{id}`, and nothing else, becomes the release's id, only when
the id is all digits, with no quoting or expansion of the command. `${id}`, a shell variable, and
`{{id}}` are left alone, and a command carrying only those comes back as declared. The release is the one of
`cq git release status --spec <id>` (`run`) and the one holding the open window (`cq git window
show`, `open` and `close`). With no such release, the command carrying `{id}` comes back `null`
and its declared text under `templates`: a template, never a command ready to run.

The commands of `afterDeploy` accept four placeholders, by the same rule: `{id}` (the conducting spec's or
the hotfix's; in a step a spec declares, that spec's), `{sha}` (the commit deployed), `{version}` (the
release's tag) and `{kind}` (`release` or `hotfix`). One with no value for the delivery leaves the command
`null`, with its text under `templates`, and its step cannot be applied.

## Provider-derived selection

The provider is the code host, for pull requests, CI and the card. It never selects where specs are
kept, and it is derived from the repository's `origin` remote:

- a `github.com` host selects GitHub;
- an Azure DevOps host selects Azure DevOps;
- an unrecognized host in an SSH `origin` (an SSH alias, `git@github-work:org/repo.git`) takes the
  provider the repository declares with `specs.card.provider: github`;
- a command that needs the host refuses with exit 2 when it recognizes none, never a silent switch to
  another provider. For an SSH host the refusal names the key to declare. Specs need no known host.

The declaration for an SSH alias is bounded:

- a recognized host wins over it, and `gitlab.com`, `bitbucket.org`, `codeberg.org` and every HTTPS
  host ignore it;
- the path of `origin` must have the provider's shape: `<owner>/<repo>` for GitHub,
  `v3/<org>/<project>/<repo>` for Azure;
- on Azure, the `az` pull request calls take the organization from `origin`, and the ones that name a
  repository take the project and repository from it too;
- the GitHub card, and the reader of an old GitHub store, resolve only when `gh repo view` places the repository on
  github.com; when `gh` cannot say, they refuse before any write. A GitHub Enterprise is refused with
  `sp-gh-host-unsupported`, unless `specs.store.github.repository` names a github.com repository.
  Only an `origin` on `github.com`, `ssh.github.com` or `www.github.com`, compared whole, needs no
  proof;
- an Azure alias has no key: `origin` must use `ssh.dev.azure.com`.

A root `backend` that names a tracker is refused by every spec command, and an unsupported value too
([spec-backend.md](../architecture/spec-backend.md) §The git store is the source of truth).

<!-- rationale -->

The alias is never resolved with `ssh -G`: reading the SSH configuration runs its `Match exec`
commands. `az --detect` recognizes no alias and falls back to the machine's default organization,
which is why the target is read from `origin`.

<!-- rules -->

## The Postgres store

```json
// .agents/quenching.json
{"backend": "postgres",
 "specs": {"store": {"postgres": {"host": "localhost", "port": 5432, "database": "quenching",
                                  "repository": "<owner>/<name>"}}}}

// ~/.config/quenching/config.json (user layer)
{"specs": {"credential": {"postgres": {"source": "env", "user": "<role>", "env": "<VARIABLE_NAME>"}}}}
{"specs": {"credential": {"postgres": {"source": "databricks", "profile": "<profile>", "host": "<host>"}}}}
```

- **`specs.store.postgres`** takes `host`, `port` (5432 when left out), `database` and `repository`, and
  `endpoint` for the source `databricks`. `host`, `port`, `database` and `endpoint` also take `env:<NAME>`
  (`sp-store-env-missing` when unset). `host` is one name, address or socket folder. `repository` is written
  as `<owner>/<name>`.
- **`specs.store.postgres.idleSeconds`** is how long a connection with no request stays open: a whole number from
  0, which keeps it open, to 86400, written as a number and never `env:<NAME>` (`sp-store-invalid` otherwise). Left
  out, it is 60 with the source `databricks` and 0 with any other login, a host's included
  ([spec-backend](../architecture/spec-backend.md) §A Postgres store).
- **`specs.credential.postgres`** takes `source` (`env` or `databricks`) and `rootCert`, the path of a
  private authority, absolute or from `~` (a relative one is `sp-credential-source`). With `env`: `user` (also `env:<NAME>`) and `env`, the variable that holds the password.
  With `databricks`: `profile`, a profile of the Databricks CLI, and `user` only for a service principal or
  a group. `databricks` is a source of Postgres alone: `azure` and `github` refuse it.
- **`databricks` asks the CLI for a token**: `databricks postgres generate-database-credential <endpoint>
  -o json --profile=<profile>`, and `databricks current-user me` for the user when none is declared. The
  program comes from an absolute entry of PATH outside the repository and every checkout of its clone, and runs with no shell, its input closed, in the person's
  home (a `databricks.yml` of a clone would name its own workspace), for at most 30 s, and of the
  `DATABRICKS_*` variables only `DATABRICKS_CONFIG_FILE` and `DATABRICKS_AUTH_STORAGE`; what it prints is never shown. The endpoint is refused unless it reads
  `projects/<p>/branches/<b>/endpoints/<e>`, so the repository passes no flag to the CLI.
- **A token is asked for and sent only to a host the person wrote**, this machine included: `host` is
  required with `databricks`, and the host is checked before the CLI runs.
- **Each failure of `databricks` has its code and way out:** `sp-databricks-no-cli`, `sp-databricks-login`
  (`databricks auth login --profile <profile>`), `sp-databricks-failed`, `sp-databricks-answer`,
  `sp-databricks-role` (the SQL an owner runs) and `sp-databricks-permission` (`prepare --grant`).
- **The token stays in the memory of the process** and reaches `psql` in the environment of that child
  alone, as a password does.
- **A credential serves only the host the person wrote beside it.** `specs.credential.postgres.host`, one
  name or a list, each also `env:<NAME>`, is a key of the user layer alone; without it the credential serves
  this machine (`localhost`, loopback, a socket folder). A declared host outside it is refused
  (`sp-credential-host`) before any connection, naming both and the command that writes it. Names compare
  without case or final dot and nothing is resolved. A `database` or `user` that reads as a connection string
  is refused. No flag and no repository file turns it off.
- **No message shows what a variable the repository chose holds.** A `host`, `port` or `database` read from
  `env:<NAME>` is shown as written, in refusals, `database status` and `doctor`, and in place of the words of
  `psql` and Postgres only known phrases are said: a long name comes back cut and a host as its address, so
  replacing the value would not find it. `user` is shown as written too.
- **An agent does not write `specs.credential`.** In an agent's run every door of the user layer refuses the
  key, whatever the tool, with `cq-config-role-agent`; a person in a terminal writes it, and reading goes on.
- **An agent's edit tools do not write the user layer's file**, on Claude Code, Copilot and OpenCode: the
  default path, the ones `XDG_CONFIG_HOME` and `QUENCHING_USER_CONFIG` give, by a link, another letter case
  or a `..` too; `cq config set --layer user` goes on writing the keys an agent may write. **A shell command
  that writes the file is not covered**, and neither is a variable set for `cq` alone.
- **TLS is required unless the host is this machine**, and the certificate is checked with the roots of the
  system or `rootCert`; `SSL_CERT_FILE` and `SSL_CERT_DIR` do not reach `psql`. Nothing turns the check off.
- The rules of a secret below hold: refused in the repository file, read or minted at the call, never printed.

The `specs` namespace does not name a local specs root, archive, or storage branch.
The retired `specsBranch` key is no longer read.

## The store and its credential

<!-- rules -->

Location is data of the repository; the credential is data of the person. The repository file may
say which store the specs live in; it never carries anything that authenticates.

```json
// .agents/quenching.json
{"specs": {"store": {"azure": {"organization": "https://dev.azure.com/<org>", "project": "<project>"},
                     "github": {"repository": "<owner>/<name>"}}}}

// ~/.config/quenching/config.json (user layer)
{"specs": {"credential": {"azure":  {"source": "login", "configDir": "~/.config/azure-<name>"},
                          "github": {"source": "env",   "env": "<VARIABLE_NAME>"}}}}
```

- **Declared wins, then `origin`, then the machine.** Nothing declared, an Azure `origin` gives the
  Boards their organization and project, and the defaults of `az devops configure` serve only when
  `origin` is not on Azure. A default that is set and names another organization or project than an
  Azure `origin` is refused as `sp-az-destination-conflict` before any Boards read or write, for the
  store and for the card; each field is compared alone, ignoring case, `%20` and the
  `dev.azure.com`/`visualstudio.com` spelling. `cq git push` and `cq git pr create` still publish the
  code and report that refusal under `boards`. Half an Azure pair is `sp-store-invalid`, never
  completed from elsewhere. A declared Azure pair is returned
  without `az devops configure --list` and without the project-name round trip; a declared GitHub
  repository is returned without `gh repo view` (the open-issue count is then unknown). A bare
  organisation name is normalised to `https://dev.azure.com/<name>`.
- **The repository layer is read raw** from the configuration file, because the merged view hides
  which file a key came from. `specs.credential` there, or any `specs.store` key named like a secret
  (`token`, `pat`, `password`, `secret`, `key`, case-insensitive, any depth), is refused as
  `sp-store-secret`; any other unknown store key as `sp-store-unknown-key`; a wrong shape or value as
  `sp-store-invalid`.
- **Sources** are `login` and `env`. `login` optionally sets `AZURE_CONFIG_DIR` / `GH_CONFIG_DIR` from
  `configDir` (expanded; a path, not a secret). `env` reads the named variable at call time and sets
  `AZURE_DEVOPS_EXT_PAT` / `GH_TOKEN`. Any other source, `keyring` included, is `sp-credential-source`
  (a keyring is reached through the CLI's own login); an unset variable is
  `sp-credential-env-missing`, naming the variable only.
- **The secret travels only in the environment of the one `az`/`gh` subprocess.** It is never put in
  argv, a refusal, a cache file or the config view; `cq specs config --json` prints the declared
  `store` and a `storeRefusal`, never a credential.
- Every refusal is an exit-2 `BackendRefusal` with nothing read or written; the leak gate stays in
  force on every write.

## A narrow read keeps the read signals

`cq specs config --fields` (`specs_read(verb="config", fields=[…])`) answers only the asked paths,
except when the whole answer carries `unparseable`, `migrationRefusal`, `storeRefusal`,
`configProviderRefusal` or `configUnread`: each one with a value follows the asked paths, so empty values never read
as "nothing declared" over a file that could not be read. The exit code stays 0, and a sound
configuration adds no key.

## No flat fallback and no merge

The old root-level front keys are migration evidence, not a compatibility API. If a configuration
contains one of them — whether alone or alongside a namespace — the common loader returns the
dedicated `sp-config-unscoped` refusal with exit `2`. The payload names every offending key, its
destination namespace, whether the document is pure-flat or mixed, and the direct migration
instruction.

```json
{
  "code": "sp-config-unscoped",
  "exit": 2,
  "shape": "mixed",
  "keys": ["opsRoot"],
  "destinations": [{"key": "opsRoot", "namespace": "ops"}]
}
```

The front must not read a flat key as an absent namespace, merge flat and namespaced values, or let
the namespaced value silently win. The absence of a front-owned declaration is a different state:
it uses the adapter's documented default or its existing required-key refusal.

Unknown namespace and invalid namespace-shape diagnostics remain visible at the envelope boundary.
An unknown namespace is not treated as a new front, and an array or scalar where a namespace object
is expected is not flattened into one. Unknown keys inside an accepted namespace remain that
namespace adapter's responsibility; no other adapter may claim them. They are still reported, never
refused: `cq specs doctor` emits one `sp-config-unknown-leaf` warning per leaf of the repository
file that nothing reads (the same set as `cq config check`'s `unknown`), and the default applies
as before.

## The `git` pillar's writing directives

`shared.gitConventions` is how a target tells the plugin how to word the texts the `git` pillar
writes, without publishing a standard that also governs its humans. Five recognised sub-keys, one
per artifact — `commitSubject`, `branchName`, `prTitle`, `prBody`, `mergeSubject`:

```json
{
  "shared": {
    "gitConventions": {
      "commitSubject": "Prefixe o subject com o ticket entre colchetes; imperativo, sem ponto final.",
      "branchName": "feat/<ticket>-<handle-kebab>.",
      "prTitle": "O subject do primeiro commit, sem o prefixo do ticket.",
      "prBody": "Tres blocos: o que muda, como provar, o que fica de fora.",
      "mergeSubject": "Merge <branch> (<strategy>)."
    }
  }
}
```

It is `shared` for the same reason `worktreeSetup` and `hooks` are: the `git` pillar runs inside
every front's build loop, and it consumes the common boundary directly rather than through the
specs adapter.

Every value is prompt material, exactly as `subjects.<key>.description` and `tagCatalog` values
are: an agent reads the directive and writes the text. **The core never interpolates a placeholder,
expands a template, or judges the text that came out** — `<ticket>` above is the target's own
notation for its own reader, not a field the plugin fills.

Resolution is **per artifact**, and the artifacts never move together:

| Order | What governs |
| --- | --- |
| 1 | the caller's explicit value |
| 2 | `shared.gitConventions.<artifact>` |
| 3 | `docs/standards/git/**`, for what the doc covers |
| 4 | the plugin's own default |

The configuration outranks the target's own git standard because it is addressed to the plugin by
name and is narrower — one artifact per sub-key, against a document that governs humans too — and
because a key that lost to any `docs/standards/git/**` would be dead in exactly the repositories
most likely to declare both. The standard still governs every artifact the configuration does not
name.

`cq git conventions --json` is the one reader of both declared layers: `config` carries the
directives, `configUnknown` the sub-keys nothing reads, and `governs`/`declared` answer the docs
layer and only it. A single word over three layers would have to lie in the ordinary case, where
the configuration names two artifacts and the target's own doc covers the rest.

`cq git conventions --audit [--since DATE] [--ref REF]` measures the adherence instead: over a local
`git log --no-merges` it counts, per author (the git name), the commits whose subject matches a
`shared.git.subjectPatterns` regex, and returns the total, the adherent count, the percentage and up
to three off-pattern subjects per author. Authors whose name ends in `[bot]` (`dependabot[bot]`)
leave the average and the total: they come in a separate `bots` field of `--json` and on their own
line of the text, with their own count. It reads only, sends nothing, and refuses (exit 2) when no
`subjectPatterns` is declared. The examples are subjects from the repository's own history.

`git_read(verb="conventions")` reports the two shapes of a directive which never applies, so it is
named rather than silent: `configUnknown` for a sub-key outside the five, and `configBad` for a
value that cannot direct anything. A `gitConventions` declared at the root instead is neither — it
is the envelope's own `sp-config-unscoped` refusal, which names `shared` as its destination.

**No command writes `gitConventions` into a target.** A directive the plugin authored stops being
the target's, which is the prohibition the `git` pillar's own `conventions.md` already carries for
`docs/standards/git/**`. The pillar reads this key and never repairs it, which is why it takes no
arbiter row under
[configuration-arbitration.md](../architecture/configuration-arbitration.md).

## Defaults and refusals

Defaults apply only after the document has passed the envelope boundary. In particular:

- `ops` refuses `op-config-missing` when either `opsRoot` or `router` is absent; it never guesses
  `scripts/` or a router, and refuses `op-config-invalid`, naming the key, when either of them, or a
  declared `ops.registry`, is not text;
- `proof` keeps its documented proof-root and ratchet defaults, and refuses malformed declarations
  at its own boundary;
- `specs` keeps its provider, Azure, catalogue, hook and profile semantics without
  importing values from `ops` or `proof`;
- `git` derives its base branch from the declared `shared.git` flow, else from git facts
  (`origin/HEAD`, then `init.defaultBranch`, then `main`), and does not use a front-owned flat key
  as a fallback.

<!-- rationale -->

The command result vocabulary remains uniform: `0` means the requested state is valid, `1` means
the command found reportable drift, and `2` means it refused to guess, migrate, or operate without
an unambiguous declaration.

## Migration is diagnostic

The plugin does not rewrite an installed target's file, create a migration command, or choose a
release boundary for this breaking change. To migrate, move each listed root key into the
destination namespace named by `sp-config-unscoped`, then run the owning front's verifier. A
configuration is ready only when the refusal disappears and the front-specific defaults or
required declarations are evaluated normally.

This standard defines the contract for every projection: every projection preserves the same
ownership, refusal payload and no-fallback rule and reads the same configuration file.
