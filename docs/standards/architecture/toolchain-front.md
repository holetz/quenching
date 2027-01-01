---
type: standard
title: Toolchain front
description: The target repository's toolchain surface — manifests, locks, language pins and tool configuration, with explicit ownership boundaries and stable tc-* findings
resource: quenching/assets/bin/quenching/toolchain/**, quenching/assets/bin/quenching/common/ecosystems.py, .agents/quenching.json, pyproject.toml, uv.lock, AGENTS.md, .github/workflows/**
tags: [architecture, toolchain, dependencies, build, configuration]
timestamp: 2026-12-26
audience: both
authority: current
source: spec 1067 (task 1.1, 2026-08-31) — the admission evidence, cross-file surface and ownership boundaries were measured in the current repository; specs 3063 and 3093 (the dependency check)
maintainer: quenching
---

# Toolchain front

The toolchain front is the repository surface that keeps build manifests, dependency locks,
language versions and the tool configuration carried by those artifacts coherent. It is a front,
not a pillar: its tree can be probed and its static relationships can be reported or repaired,
while target-specific policy remains with the owner of the build.

<!-- rules -->

## Admission evidence

This front was admitted from measured seams in the current repository, not from a promise about a
future implementation:

- `pyproject.toml` declares Python `>=3.11`, while `.github/workflows/ci.yml` runs a Python 3.11 and 3.13 matrix; no
  `.python-version` is present.
- The development dependency group declares `pytest>=8.0`, while the repository harness in
  `AGENTS.md` runs `unittest` discovery.
- `pyproject.toml` is read by the `ops` and `proof` fronts, including `[project.scripts]`,
  `tool.coverage` and `tool.pytest`, but ownership is declared by the shared arbiter rather than
  by the toolchain front.

These are structural seams in repairable artifacts. They establish that the surface is measurable;
they do not select a Python version, a test framework, a formatter, a ruleset, an upgrade cadence,
or whether a target should adopt a lock.

## Mold adoption and name

The toolchain front adopts the common minimum from
[`front-mold.md`](front-mold.md). Its applicability signal is a target's declared `toolchain`
namespace; its future read model and verifier are downstream implementation decisions that must
preserve the common `status`/`doctor` floor. Its domain-specific reference is
`quenching/references/toolchain-align/bands.md`.

The name is `toolchain`, not `config`: `.agents/quenching.json` is the plugin configuration home,
and treating it as a toolchain artifact would recreate competing sources of truth. The `tc-`
prefix is reserved for this front's findings and must not be reused by configuration or a
neighbouring front.

## The virtual canonical tree

The front is a cross-file surface, not a new directory. A target may contain only a subset of the
candidate families; the verifier must establish applicability from artifacts that exist rather
than requiring every ecosystem:

```text
toolchain surface
├── manifests: pyproject.toml, setup.cfg, package.json, Cargo.toml
├── locks: uv.lock, poetry.lock, package-lock.json, yarn.lock, pnpm-lock.yaml, Cargo.lock
├── language pins: .python-version, .nvmrc
└── tool-configuration blocks carried by those manifests
```

The list is a candidate family, not an inventory of files the target must create. A later
implementation may extend it only after measuring a real target corpus and adding the extension to
the verifier's declared contract. `.agents/quenching.json` is never a member of this tree.

`yarn.lock` and `pnpm-lock.yaml` joined the family after a measured false `tc-tool-unpinned` on yarn
and pnpm targets (spec 2228): each is a lock for `package.json`, and the inventory reads both as
text, never as JSON or TOML — a readable, non-empty file parses `ok`, an empty one is `empty`, and
neither format's internal structure is audited.

## Configuration and ownership boundaries

The toolchain front consumes the shared arbiter-by-key contract. It may read a key to establish
toolchain evidence, but it does not become the owning writer merely because the key is physically
inside a manifest. One semantic key has one declared writer; an ambiguous key is reported rather
than selected by file order.

The neighbouring-front boundaries are fixed as follows:

| Artifact or key | Owner | Toolchain relationship |
| --- | --- | --- |
| `project.scripts` and operations entry points | `ops` | Read as build evidence; never claimed or repaired by this front. |
| `tool.pytest`, `tool.coverage` and CI gate invocation | `proof` | Read as evidence of the verification surface; never turned into toolchain ownership. |
| Workflow triggers, jobs and stages | `delivery` | Read runtime declarations as evidence; workflow control remains delivery-owned. |
| Permission inspection | `security` | Remains a read-only pillar concern, outside the toolchain tree. |
| `.agents/quenching.json` | shared configuration loader | Names front configuration; it is not a toolchain source. |

CI runtime declarations may therefore be evidence for toolchain version agreement while CI gate
invocation is proof evidence. Multiple readers do not create multiple writers.

## Disposition bands

A disposition band answers who may decide closure; it is independent of severity:

| Band | Decider | Allowed closure |
| --- | --- | --- |
| Mechanical | A deterministic source and its generated artifact | Regenerate or normalize without a per-item policy question. |
| Structural | The declared contract under one run authorization | Apply a bounded shape repair and re-run the verifier. |
| Judgement | The human who owns the target's build risk | Report evidence and an executable closing action; never drive the policy change. |

No judgement finding is introduced merely for an unmeasured heuristic. Choices such as formatter,
ruleset, upgrade policy, build-backend selection where the ecosystem does not identify one, or
adopting a lock stay as target-owner decisions until a contract makes them statically decidable.

## Finding vocabulary

The stable `tc-*` vocabulary is closed at nine findings. Severity and disposition remain separate:

| Code | Band | Severity | Meaning | Closure shape |
| --- | --- | --- | --- | --- |
| `tc-lock-stale` | Mechanical | `error` | A lock artifact is desynchronized from the manifest declarations it records. | Regenerate the lock from the declared ecosystem source and re-run the verifier. |
| `tc-config-duplicate` | Mechanical | `error` | The same toolchain key is declared in more than one configuration home. | Apply the declared arbiter and remove the duplicate source; never choose an owner from file order. |
| `tc-generated-stale` | Mechanical | `error` | A generated tool-configuration block no longer matches its deterministic source. | Regenerate the block from its source while preserving authored text outside the generated zone. |
| `tc-runtime-drift` | Structural | `error` | A language version disagrees across the manifest and the language pin file (`.python-version`, `.nvmrc`): two exact versions differ at the precision both state (`20.x` covers `20.11`; `^20.5` and `~20.5` alone are compared only by the major version), two floors differ, or a pin sits below a manifest floor (the version led by `>=`, `>` or `~=`). An upper bound is not read, and a value outside these forms (alternatives with `||`, a hyphen range, an alias such as `lts/*`) is never compared. CI and container declarations are not read. | Align declarations under the target's chosen version source, or hand the version choice to the target owner when none is declared. |
| `tc-tool-unpinned` | Structural | `error` | A declared development tool has no reproducible version pin. | Add the pin in the declared toolchain home; selecting a version where none is evidenced remains a target-owner decision. |
| `tc-build-backend-missing` | Structural | `error` | A buildable manifest lacks the build-backend declaration required by its ecosystem contract: a `pyproject.toml` with a `[project]` table and no `[tool.uv] package = false`, or one that cannot be parsed. A file that only configures tools is not buildable. | Add or repair the backend only when the target's build contract identifies it; otherwise report the missing decision. |
| `tc-manifest-unreadable` | Structural | `error` | A recognized manifest was not read: the message names the file and the reason (`unreadable`, `invalid-json`, `invalid-toml`, `invalid-ini`, `not-object`). The four manifests are read with or without a byte-order mark, and a `pyproject.toml` that carries one is still reported, because Python's `tomllib` (`pip`, `hatchling`) rejects it. Locks and `hatch.toml` are read without that tolerance. | Repair the file the finding names, then re-run the verifier. |
| `tc-key-unarbitered` | Structural | `error` | A manifest or toolchain key is read by multiple fronts without one declared owning writer. | Apply the shared arbiter-by-key contract; report ambiguous ownership rather than selecting it by the front. |
| `tc-slots-packaged` | Judgement | `warn` | Under `shared.worktreeSlots.location: inside`, a packager at the root lets `.worktrees/` in: a hatch sdist that neither excludes the slots (`"/.worktrees/**"` in `exclude`, or `/.worktrees/`, `/.worktrees` or `/.worktrees/**` in the root `.gitignore` without `ignore-vcs = true`) nor selects around them (`only-include`, else `packages`, listing neither the root nor `.worktrees`; else every `include` item anchored in `/` with a first segment that has no `*`, `?` or `[` and is not `.worktrees`), or a root `Dockerfile` whose ignore file is missing or lacks the rule. A context declared elsewhere, and a root with no recognized manifest, are not read; neither are hatch's `force-include` and `artifacts`, nor a `.gitignore` negation. | The owner of the build adds the anchored rule to the named file. |

The complete one-band mapping is:

| Band | Codes |
| --- | --- |
| Mechanical | `tc-lock-stale`, `tc-config-duplicate`, `tc-generated-stale` |
| Structural | `tc-runtime-drift`, `tc-tool-unpinned`, `tc-build-backend-missing`, `tc-key-unarbitered`, `tc-manifest-unreadable` |
| Judgement | `tc-slots-packaged` |

The remedy named for a finding is capability-shaped. A future verifier must prove that the
concrete regeneration, bounded repair or handoff exists before presenting the finding; "fix the
lock" without an available action is not a complete closure.

## The dependency check

`cq toolchain outdated` (`toolchain_read(verb="outdated")`) lists the newer versions and the known
vulnerabilities of what the repository depends on. It writes nothing, and it runs on demand and at
the start of a release ([release-flow.md](../workflows/release-flow.md) §The dependency check). It is
the suggested default for a target; Dependabot and Renovate stay valid choices.

| Ecosystem | Read from | Newer versions | Vulnerabilities |
| --- | --- | --- | --- |
| `uv` | every tracked `uv.lock` | `uv pip compile --exclude-newer`, for what the lock takes from PyPI | OSV |
| `npm` | every tracked `package-lock.json` with `packages` | `npm view`, on the target's own registry, never past the `latest` tag | `npm audit` |
| `github-actions` | actions pinned by SHA, placed by the version tag on that commit | the action's GitHub releases (`gh`) | OSV |

- **State.** `measured` means every question about the ecosystem was answered. Anything else is
  `not-measured` with its `reasons`, and never reads as up to date; what was found is still listed. A
  declared ecosystem outside the table is `not-measured`.
- **`unchecked`** lists what was not checked for vulnerabilities, apart from `reasons`: ecosystem,
  lock or manifest, dependency names (the file, where they cannot be read) and reason. It counts an
  unanswered source, an ecosystem no reader covers, a manifest without a lock, an action pinned by tag
  or branch or without a version tag, a package from git, a file or a path outside the repository, and
  a private registry or action. The project's own path packages (inside the repository) do not count,
  nor does a failed lookup of newer versions only. A name declared in
  `specs.release.uncheckedExceptions` leaves the list and is reported under `exceptions`
  ([release-flow.md](../workflows/release-flow.md) §The dependency check).
- **`notCompared`** names what has no exact version to compare: a manifest without a lock, an action
  pinned by tag or branch, a package from git or a local path. It does not change the state; the names not asked about
  (below) do.
- **Updates cover direct dependencies**: the newest within the current major, and the newest beyond
  it (`level`: `patch`, `minor`, `major`). **Vulnerabilities cover every locked package.** Neither
  covers a package that is not asked about (below).
- **The wait is 7 days**, a constant: a version published later is not proposed. A vulnerability's
  `fixedIn` ignores the wait.
- **A request carries package names and versions only.** `npm` runs over a throwaway lock rebuilt
  from them; the names of the project and of its workspaces are never sent.
- **The target's `.npmrc` is read in place**, through a symbolic link in the throwaway folder, so no
  copy of its token exists. Where a link cannot be made, the copy is created readable by its owner
  alone and takes the mode of the source. SIGTERM removes the folder.
- **`--rev <revision>` (`rev` on the tool) judges a commit** instead of the checkout. The files the
  check reads, its configuration included, are copied out of the commit's tree into a temporary folder
  that is its own repository top, and the same readers run there; which names those are is declared in
  `common/ecosystems.py`. Nothing is fetched or checked out, replace refs are not followed, and the
  payload names the sha in `commit` (null when the checkout was read). A file the commit lists and that
  cannot be read (missing object, symbolic link, a path that leaves the folder) is an `unchecked` entry
  whose dependency is its path; a configuration file in that state refuses (`tc-revision-unreadable`,
  exit 2). Submodules are not followed. A configuration provider other than the file one is asked about
  the repository.
- **Under `--rev`, the commit's `.npmrc` at the lock's folder wins.** Else the checkout's file there is
  used when git does not track it: linked in place, never copied, printed or reported. Where no
  symbolic link can be made (some Windows setups) it is not used, and the run says why: what only it
  reaches is `unchecked`. A file with a credential tied to no registry host is not used either, so a
  token goes only to the host it names.
- **Nothing `npm` or a registry says is copied into what the run returns**, with `--rev` or without:
  either may repeat the token it was sent, and no value is searched for and hidden. A vulnerability
  keeps the name and version of the lock, and an advisory id, a severity and a `fixedIn` only in their
  known shapes: else the word `unknown`, which still blocks. A newer version is proposed only when it
  is a plain release or a usual pre-release word. A failed call is a fixed sentence with npm's error
  code, when it is a known one, and the command that shows the rest to the person. No registry that
  `npm` reports is named. The limit: `npm audit` drops an advisory whose version range it cannot read
  and reports no vulnerability, so `cq` never sees it.
- **What another registry serves is not asked about, and neither is what cannot be placed.** Each such
  name is a line of `notCompared` with its reason, and makes the ecosystem `not-measured`:
  - `uv`: a package the lock takes from a registry other than PyPI;
  - `npm`: a package whose `resolved`, or whose scope, names a registry other than the default one npm
    reports for the lock's folder (`npm config list`, so the person's own `.npmrc` and the environment
    count), and one whose `resolved` the lock omits (`omit-lockfile-registry-resolved`).
    `registry.npmjs.org` ties nothing, because npm itself rewrites that host to the default registry.
    When npm does not tell its registry, nothing is asked;
  - `github-actions`: an action goes to OSV only when GitHub says its repository is public.
- **A range that cannot be ordered against the version holds.** Two pre-releases of one version follow
  SemVer precedence; a wildcard or an unknown suffix counts as affected.
- **A newer version tag without a dated release** makes the action `not-measured`, with the tag named,
  a major one (`v5`) included. A tag on the commit of a dated release has its date. A tag counts only
  in a shape the action publishes, taken from its dated releases and the pinned version: a major
  of up to three digits, or a longer one, as a date or a build number has. The leading `v` does not
  count, so `5.0.0` after `v4.1.0` is a reason. An action that moves from `v4.1.0` to an undated
  `v2024.1.0` gives none.
  A pinned commit that carries both is read by its version.
- **A contradictory range holds what the contradiction is about.** An end (`fixed` or
  `last_affected`) closes the interval open where it is met. One that meets none open contradicts the
  events before it, and the versions between it and the end before it count as affected.
- **OSV is asked at its own host only.** A redirect to another scheme, host or port is a reason and
  is not followed.
- **An OSV answer counts only whole**: outside its documented shape, with a repeated page, or not
  finished in 120 seconds for the whole exchange, it is a reason and never a clean result.
- **Exit** 0 is a report, whatever it lists; 1 is a vulnerability the declared policy
  (`specs.release.blockVulnerabilityFrom`) blocks, or, with it declared, an `unchecked` dependency; 2 is an invalid policy, a configuration that
  cannot be read, or a `--rev` that names no commit.
- Folders named `fixtures`, `testdata` or `node_modules`, and what `cq deploy` installed, declare
  nothing.

## Mold and implementation boundary

This standard owns what `toolchain` is, the tree it covers, the neighbouring ownership seams and
the meaning of its bands and vocabulary. The runtime reference owns the command-facing disposition
table and report-ready closure shapes. A later C2 implementation may add the route, probe,
inventory, verifier, align and status only as consumers of this contract; this declaration creates
none of them and does not repair the measured seams.
