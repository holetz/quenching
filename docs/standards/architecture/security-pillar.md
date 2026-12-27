---
type: standard
title: Security pillar
description: A read-only pillar that reports workflow permissions, secret and ignore coverage, advisory dependency configuration and access ownership without owning a converged tree
resource: .github/workflows/**, .gitignore, pyproject.toml, .agents/quenching.json, quenching/skills/**, quenching/assets/bin/quenching/security/**, quenching/assets/bin/quenching/controls/**, quenching/assets/bin/quenching/common/leak.py, quenching/assets/bin/quenching/common/leak_patterns.py, quenching/assets/bin/quenching/common/remote.py, quenching/assets/hooks/guard-edits.py, quenching/assets/bin/quenching/common/identity.py, quenching/assets/bin/quenching/git/identity.py, quenching/assets/githooks/**, scripts/githooks/**
tags: [architecture, security, pillar, read-only, permissions]
timestamp: 2026-12-27
audience: both
authority: current
source: specs 1071, 2097, 2164, 2251, 2268, 2586, 3063; spec 211 — an integration never runs the repository's launcher; spec 3219
maintainer: quenching
---

# Security pillar

<!-- rules -->

`security` is a read-only pillar. It answers live questions about a target repository's security
posture while the authoritative artifacts remain owned by their respective fronts or by the
target owner. It does not own a canonical tree that this plugin can converge.

## Live questions

The pillar reports one structured result per question. Each result carries a stable question key,
an honest state (`present`, `missing`, `not-measured` or `refused`) and the path or paths that
support it. An empty or unavailable source is evidence about measurement, not permission to invent
a secure value.

| Question | Evidence read | Ownership boundary |
| --- | --- | --- |
| Are workflow and job permissions explicit and bounded? | Provider workflow files and their workflow/job permission declarations; a `write-all` grant is reported `unbounded`, and scopes granted `write` are listed as evidence without changing the state | `delivery` owns pipeline shape; the target owner decides whether a permission is safe. |
| Do ignore rules cover the secret classes the repository exposes? | Repository ignore patterns and the secret-bearing paths they cover | The target owns secret policy; the pillar never adds or edits an ignore rule. |
| Is advisory dependency configuration present? | Dependabot (the ecosystems it lists), Renovate (all), an auditor named in `pyproject.toml`, and `cq toolchain outdated` for what it can compare; `details.uncovered` names each declared ecosystem none of them covers, and makes the state `missing` | `toolchain` owns dependency declarations; the pillar only reports advisory coverage. |
| Who may touch the relevant security surface? | Access-ownership declarations such as CODEOWNERS or an equivalent provider artifact | The provider and target owner own access policy; the pillar does not grant or revoke access. |
| Are the agent harness grants committed to the repository bounded? (`agent-grants`) | The shared `.claude/settings.json` and `.mcp.json` — never `settings.local.json`, which is one person's machine | The target owner decides which grants it means; the pillar names each risky one and edits nothing. |

`leak-check` answers whether the git hooks of this clone look for leaked secrets: `missing` when the
hooks git runs do not call the check (`details.remedy` turns them on), `relaxed` when they only warn,
`present` when `shared.git.leakCheck: block` makes them refuse, `not-measured` where no hook is
deployed. It reads `core.hooksPath` and the text of the two hooks, and runs neither.
`details.declared` says the repository file holds the value: the align then offers nothing, and the
state stays `relaxed`.

`agent-grants` names six findings, each with its file and value: `bypass-permissions-default`
(`permissions.defaultMode: bypassPermissions`), `unbounded-shell-allow` (an allow rule of `Bash`,
`Bash(*)` or the PowerShell equivalent), `all-project-mcp-enabled` (`enableAllProjectMcpServers`),
`unpinned-mcp-server` (a server launched through `npx`, `bunx`, `pnpm dlx`, `uvx` or `pipx` whose
package carries no version, or `@latest`), and `network-hook` (a hook command calling `curl`, `wget`
or `Invoke-WebRequest`). Any of these five makes the state `missing`. The sixth,
`interpreter-shell-allow` (an allow rule that hands a whole interpreter over, such as
`Bash(python3:*)`, `Bash(node *)`, `Bash(.venv/bin/python:*)` or `Bash(python -I:*)`;
variable assignments and `env` with its options before the program are skipped, and with no program
after them, as in `Bash(env:*)` or `Bash(FOO=1 *)`, the rule hands over any;
`Bash(python3 <path>:*)` is bounded and silent, and a launcher such as `uv run …` is not read), carries `severity: warning` and alone leaves the state `present`, so a target already using
the broad form is told without being failed; no committed configuration is
`not-measured`; a file that is not a JSON object is `refused`. A runner without a pinned version
installs whatever the registry serves on the next session start, which is the supply-chain path an
agent configuration opens that no lock file records.

### Catalog controls

Beside the five questions, the payload carries a `controls` block: every control the open source
controls catalog routes to `security`, each requirement with its id and a state (`present`,
`missing`, `not-measured`, `refused` or `retired`) and its evidence paths, computed by the shared
evaluator `quenching/controls/evaluate.py`. `present` is candidate evidence, never conformance.
A requirement that needs a provider fact is `not-measured`; the pillar reads no provider. The
block never changes `ok` or the exit code (spec 1638).

<!-- rationale -->

The route may report `not-measured` when a target provider has no comparable static source. It must
preserve the distinction between a source that is absent, a source that cannot be read, and a
source that was read and contains no matching declaration.

<!-- rules -->

## The leak gate

`cq security leak` is the pillar's only verb that refuses: it answers whether content may leave
the machine, and its exit code is the answer — `0` clean, `1` findings, `2` configuration (no mode,
or the private denylist absent). Each finding carries the file or commit, the line and the label
of the pattern it matched. Exactly one mode is required:

| Mode | Scans | Caller |
| --- | --- | --- |
| `--staged` | the index's content and the configured `user.email`; with an allowlist declared, the author and committer the commit will carry | a person, or a hook of the target's own |
| `--pre-push [--remote <name>]` | the commits named on stdin by git: added lines, messages, author and committer emails (patterns, and the allowlist when declared). A new ref is judged against the destination's remote-tracking refs only (`--remote`, the hook's first argument), or whole without it; an existing ref excludes its old tip and, with `--remote`, the destination's remote-tracking refs too, so a merge of an already published base is not judged again | the `pre-push` hook of this repository |
| `--all` | every tracked file | the repository gate, which CI runs |

Three pattern sets feed one scanner, from one module (`quenching/common/leak.py`) that the specs
store guard imports too ([`spec-backend.md`](spec-backend.md) §Every store write passes the leak
guard):

- **Generic patterns**, safe to publish: Brazilian CPF and CNPJ, Azure Databricks workspace hosts,
  Databricks personal access tokens, classic cluster ids, private-key headers (RSA, EC, DSA,
  OpenSSH, encrypted, PGP), and provider tokens with a fixed prefix — GitHub (`ghp_`, `gho_`,
  `ghu_`, `ghs_`, `ghr_`, `github_pat_`), AWS access key ids (`AKIA`, `ASIA`), Anthropic
  (`sk-ant-`), OpenAI project keys (`sk-proj-`), Slack (`xox?-`) and GitLab (`glpat-`). Only
  prefixed formats qualify: a generic `password=` or `token:` pattern refuses ordinary prose, and a
  refusal nobody can act on teaches the reader to bypass the hook.
- **Hidden Unicode** (`hidden-unicode`), in the same generic set: zero-width characters (except the
  emoji joiner U+200D), bidi controls, the Unicode tag block, and a BOM anywhere but the start of a
  file. Command bodies, references and imported docs load straight into an agent's context, so an
  invisible character there is an instruction no human reviewer sees.
- **Path patterns**, built at run time from `$HOME` and `%USERPROFILE%` (a Windows shell may set
  only the second): the home directory, with either separator for the Windows one, and the slug
  Claude Code derives from it. No user name is written into the repository, so a machine with another
  home finds nothing that only exists on this one. The store guard rewrites a `%USERPROFILE%` path
  only when the rest of the text passes, so a denylist term inside it still refuses the write.
- **A private denylist** outside the repository, one case-insensitive regex per line. `cq security leak` fails
  closed without it (exit 2), the shipped hooks do not require it; `--generic-only` skips it, for CI, which never sees it.

**A file holding a NUL byte is read too, and one that is not read is named.** UTF-16 and UTF-32,
with a mark or without, and UTF-8 with stray NUL bytes are decoded and judged, in all three modes; in
`--pre-push` this covers every file git shows as binary, and only the lines no parent holds. Any
other such file (an image, an archive), a symlink `--all` cannot follow, a blob a push cannot read and
whatever passes 2 MiB of these files in one scan are listed (`unread` in the payload, one warning line
otherwise). The list never refuses and never changes the exit code. The limit keeps the hooks' scan
inside its 60 seconds, past which it judges nothing.

**One resolver finds the denylist**, for `cq security leak`, the store write and the store sync
(`denylist_source`). The first that answers wins:

1. `$QUENCHING_DENYLIST_FILE`, which a test or a one-off run sets.
2. `shared.denylistFile` in the local layer, then in the primary checkout's local layer (a linked
   worktree or slot has no copy of its own), then in the user layer.
3. `~/.config/quenching/denylist.txt`, with nothing declared.

A repository that declares the key requires the list in force, the variable's included: missing
(`leak-denylist-missing`), unreadable, with a line that is not a valid expression, with a NUL byte
(UTF-16 with no mark) or with no term (empty, or comments alone) (`leak-denylist-unreadable`), it
refuses with the path and the remedy. With no key declared, a file with no term still judges nothing. The path is absolute or starts
with `~` (`leak-denylist-invalid`), and inside the repository it is taken only when git ignores it
(`leak-denylist-inside`). In the versioned file the key itself is refused, whatever the variable says
(`leak-denylist-versioned`), and the message does not repeat the path. No refusal prints a term: a bad
line is named by its number. A leading byte order mark is ignored, so it never hides the first term.

**The hooks a target receives warn, and refuse only where the repository says so.** The shipped
`pre-commit` and `pre-push` run `cq git leak --staged` and `--pre-push` (`pre-commit` through
`cq git identity --staged --leak`, [hooks.md](../automation/hooks.md) §The leak check of the shipped
githooks): the same scanner and the same patterns, in the `git` package because this module is optional in a target. `shared.git.leakCheck`
([`plugin-configuration.md`](../workflows/plugin-configuration.md)) is `warn` by default, so an upgrade
never stops a team on an old finding, and `block` refuses. The private denylist counts when it exists
or is declared, and is never required. A check that is missing, fails or passes 60 seconds is one line
on stderr and the operation goes on. Only exit 10 of `cq git leak` means "refuse": a Python that breaks
exits 1. Behind the identity, nothing the leak half raises leaves as 1 or 2. The scan runs in a process of its own, ended with its children at the limit. The verb serves only the hooks, so no
generated grant names it (`HOOK_ONLY` in `mcp/coverage.py`).

The generic patterns live alone in `quenching/common/leak_patterns.py` (`re` only), which
`leak.py` imports and the `guard-edits` hook loads by path, so a write is judged **at write time**:
the hook denies an Edit or Write that introduces a generic match, naming the label and never the
text, and, under test and fixture paths (`EXEMPT_PATH`: `tests/`, `fixtures/`, `testdata/`), lets through
only a match marked as an example (`fake`, `dummy`, `example`, `placeholder` in the value, or `leak-ok`
on its line; the value stops at whitespace, quotes and `= , : ; ? & / @ ( ) [ ] { } < >`, so a mark on a
neighbouring variable name, column or host does not count). The marks are the hook's only; `cq security leak --all` still scans every tracked file.

The verb reads and never corrects: the hook refuses the commit, and a finding is fixed by removing
the content, never by weakening a pattern or passing `--no-verify`. This repository declares
`leakCheck: block`, and its hooks under `scripts/githooks/` differ by side. `pre-commit` only runs the
shipped one, so a commit may pass when the scan cannot run, with a warning or, with no launcher, in
silence. The push is the refusal: `pre-push` runs `cq security leak --pre-push --generic-only` before
the shipped hook, and a scan that cannot run stops the push. Pointing `core.hooksPath` at them is a
per-machine choice.

### The identity allowlist

A pattern can say which content must not leave; it can never enumerate every address that must
not sign a commit. `shared.gitIdentity.allowedEmails` in `.agents/quenching.json` names the few
that may — exact addresses or `fnmatch` globs (`*@users.noreply.github.com`), matched
case-insensitively ([`plugin-configuration.md`](../workflows/plugin-configuration.md) §The
`shared.gitIdentity` block). One module, `quenching/common/identity.py`, judges it:

- **Absent**, nothing is judged and every caller behaves as before.
- **Malformed** — not a list, empty, or holding a blank or non-string entry — the caller fails
  closed with exit 2 (`identity-allowlist-invalid`; `sp-identity-allowlist-invalid` in the store),
  so a typo never turns the check off.
- **Unreadable** — something is where the configuration goes and does not tell what is declared —
  the same callers fail closed with exit 2 (`identity-config-unreadable`; the store keeps its own
  code): a file that is not a JSON object in UTF-8 without a BOM, an empty one included; no read
  permission on it or on its folder; a directory, a FIFO or a dangling link in its place; `shared`
  not an object; `shared.gitIdentity` null; a repeated key that leaves the list unknown. No file, a
  link to the null device and a `.agents` that is a regular file declare nothing. The same holds for
  a legacy `.claude/quenching.json` beside a readable current file, and for a linked worktree's own
  file, never judged by the main checkout's; in both, a `.claude` folder that is itself a dangling
  link passes. A user configuration file that exists and cannot be read refuses only where the
  repository declares no `shared.gitIdentity`. The message is one
  line naming the file, the reason and what to fix. `cq doctor` shows the declared git controls of
  an unreadable repository file as unknown and names it, with no finding. The check reads the working tree, so the commit
  that carries the repaired file is judged by it and passes, with no bypass.
- **Declared**, every email outside it is a finding labelled `email-not-allowed` that, unlike a
  content excerpt, names the email, followed by the remedy: `git config user.email <an allowed
  address>` before the commit, `git commit --amend --reset-author` after it.

The configured identity is read with `git var GIT_AUTHOR_IDENT` / `GIT_COMMITTER_IDENT`, because
git exports `--author` and the `GIT_*_EMAIL` variables to the hook; a push judges `%ae` and `%ce` of
the same commit set the content scan judges. One exemption is built in: a spec's build lease
([`spec-claims.md`](../workflows/spec-claims.md)) is signed with the synthetic
`quenching@localhost`, never the owner's identity, so a push judges that one address as allowed
only on a line whose remote ref is under `refs/quenching/claims/` (`CLAIM_REFS`, `LEASE_EMAIL` in
`identity.py`, the constants `specs/claims.py` signs with). Any other address on that namespace,
and the synthetic one on any other ref, is still `email-not-allowed`; the content scan of the
lease is untouched and no hook is skipped. Three callers apply it:

| Caller | Judges | Refusal |
| --- | --- | --- |
| `cq security leak --staged` / `--pre-push` | the allowlist beside the content patterns | exit 1, the hook refuses |
| `cq git identity --staged` / `--pre-push [--remote]` | the allowlist alone | exit 1, the hook refuses |
| the specs git store (`_guard_identity`) | the identity `commit-tree` will sign with | `sp-identity-not-allowed`, nothing written |

`cq git identity` sits in the `git` package because every deployed target carries it, while this
module is optional. `cq deploy` ships `pre-commit` and `pre-push` under
`.agents/quenching/assets/githooks/`, each judging the identity and then the leaks. Activation stays the per-machine choice
above: deploy writes no git configuration, and warns while a target declares the list and its
`core.hooksPath` does not point at those hooks (`git config core.hooksPath
.agents/quenching/assets/githooks`).

The agent's push crosses the same `pre-push` as a human's. `cq git push` never sets
`core.hooksPath` on the push it runs, so the hook the clone configured judges the agent's commits,
and a hook that refuses is exit 1 with nothing published. Only the reads (`cq git audit`, `state`,
`history`, `refresh`) run with the hooks off, because they publish nothing and must not execute the
audited branch's code.

<!-- rationale -->

The denylist cannot live in the repository: committing it would leak the very terms it protects.
Deriving the path patterns from the environment keeps the same property for user names.

## Integrations never run the repository's launcher

<!-- rules -->

An integration under `integrations/` (today `integrations/opencode-guard`) that calls `cq` does it from hooks
and mods that run in any folder the session opens. They never execute the open repository's own
launcher (`.agents/quenching/bin/cq`) there: a hostile repository can plant that launcher and the
deploy manifest beside it, so checking a hash protects nothing, and Claude Code runs the
repository's own hooks only in a trusted folder while a plugin's hook runs everywhere.

An integration resolves `cq` from machine-owned places only, by fixed argv and no shell:

| Host | Resolution order |
| --- | --- |
| OpenCode (`opencode-guard`) | runs no `cq`; it never points `core.hooksPath` at the open repository's githooks (they run its launcher), so those hooks run only when the clone itself declared `core.hooksPath` |

With no reachable `cq` an integration says so instead of vanishing silently, and never falls back to
the repository's launcher.

<!-- rationale -->

The repository's own hooks and commands keep using its launcher: a human opened that folder and
trusted it. The rule is about code that a plugin runs on its behalf, which has no such trust.

## Boundary with fronts

The axis contract in [`align-surface.md`](align-surface.md) distinguishes a front, which owns a
tree with a drift probe and a decisive verifier, from a pillar, which answers live questions
without such a converged tree. Security is therefore not a front: its evidence is distributed
across delivery, toolchain, repository hygiene and provider access controls.

The pillar may read neighbouring evidence but never becomes its writer:

| Surface | Owner | Security relationship |
| --- | --- | --- |
| Workflow triggers, jobs and stages | `delivery` | Read permissions as evidence; do not repair the workflow. |
| Manifests, locks and advisory tooling | `toolchain` | Report advisory coverage; do not change dependency configuration. |
| Shared configuration keys | Shared arbiter-by-key contract | Read ownership declarations; do not add an arbiter row for this pillar. |
| Ignore and secret-handling hygiene | Target repository owner | Report coverage or its absence; never expose secret values. |
| Provider access policy | Provider and target owner | Report the available ownership declaration; never mutate access. |

## Read-only surface

The pillar exposes a normalized `cq security --json` route and one human-facing status/audit body.
The JSON payload contains data only on stdout, with diagnostics on stderr, and uses the plugin's
typed exits: `0` for a conformant or measured result, `1` for reported observations and `2` for
misuse or refusal. The route never writes values, repair files, configuration or generated
artifacts; `leak` is read-only too, and the refusal it causes belongs to the hook that called it.

The status/audit body presents the route's structured results and names the owner of any action.
It is not a dry-run mode of an align command, and it does not invent a security-specific
convergence plan.

## A remote's URL in a message

A remote's URL may embed a credential (`https://user:token@host`). What `cq` prints, returns in
`--json` or writes to a file passes through `without_credentials` (`quenching/common/remote.py`):
the URL itself, the error text of `git`, `gh` and `az`, and an exception that names a command. Host,
port, owner and repository stay, so the message still says which repository it is about.

- The cleaning happens where the text is born: the runner that returns stderr, or the line that
  names the remote. A new runner does the same. Never a filter over a whole output, which would
  change spec text the portal shows and edits.
- A command, a comparison and the choice of a provider read the real URL. A file that needs the URL
  as a key keeps its SHA-256.
- An SSH user with no password (`git@host`, `ssh://org@host`) is a login, not a credential, and stays.
- A command body reads the URL from `git_read(verb="state")`, never from `git remote get-url`.

## Deliberate absences

Security has no align route because it owns no tree to converge, no doctor because there is no
security-owned canonical surface to verify, and no bands file because there are no front findings
whose disposition this pillar may classify. It also has no conductor row: the conductor runs
converging fronts, while security is a read-only observation pillar.

These absences are part of the contract. Adding one would falsely turn a live question into a
repair obligation and would let the pillar claim decisions that belong to delivery, toolchain or
the target owner.
