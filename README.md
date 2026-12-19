# quenching

Specs, knowledge and a git workflow for teams that build with AI coding agents, installed into your repository as one command surface you can verify.

## Why

Teams that build with AI agents lose track fast. Decisions live in chat history, specs drift from
the code, and every assistant works from a different picture of the repository.

quenching gives the repository one canonical shape that agents and people both read: knowledge in
`/docs/`, work in specs, history in git. Conformance is checked by commands you can run, not by
trust.

## What it does

| You want to | quenching gives you | Command |
| --- | --- | --- |
| Keep project knowledge current and checkable | a `/docs/` bundle that validates | `/quenching-align knowledge` |
| Turn an idea into reviewed, built work | specs that run from capture to merge | `/quenching-specs create` |
| Isolate and ship work safely | worktrees, commits and PRs by one flow | `/quenching-git branch` |
| Keep the command surface itself sound | rules and checks for commands and agents | `/quenching-components rules` |
| See every spec and what waits for you | a local, keyboard-first board over the specs store | `cq specs serve` |

It is not a security boundary: a command declared read-only does not contain an assistant that has
a shell.

## How it works

You deploy once; after that every task follows the same path. `/docs/` is read while a spec is
refined and built, and what the work taught is distilled back when it concludes.

```mermaid
flowchart LR
    D["cq deploy<br/>once per repository"] --> C["specs create<br/>capture the problem"]
    C --> V["specs develop<br/>refine the spec"]
    V --> E["specs execute<br/>build task by task"]
    E --> K["specs conclude<br/>review, merge, archive"]
    DOCS[("/docs/ knowledge")] -. read .-> V
    DOCS -. read .-> E
    K -. distil .-> DOCS
```

## Quick start

Needs Python 3.11 or newer in the target repository. From the target:

```bash
uvx --from "git+https://github.com/holetz/quenching@<tag>#subdirectory=quenching" \
  cq deploy --target . --modules core --write
```

Then, in Claude Code, OpenCode or VS Code with GitHub Copilot:

```text
/quenching-align knowledge
/quenching-specs create Add rate limiting to the public API
```

The first installs the `/docs/` bundle; the second captures your first spec and offers to develop it.

`<tag>` is a release tag such as `7.0.0`; the [Install](#install) section has the details.

## Where to go next

- The command-by-command manual, the fronts and the cost model: [plugin README](quenching/README.md).
- Start from a tutorial: [docs/tutorials/getting-started.md](docs/tutorials/getting-started.md).
- VS Code with GitHub Copilot: [docs/how-to/work-in-vs-code.md](docs/how-to/work-in-vs-code.md).
- Release history: [`CHANGELOG`](CHANGELOG.md).
- Contributing and reporting a vulnerability: [CONTRIBUTING](CONTRIBUTING.md), [SECURITY](SECURITY.md).

## Reference

How it reaches a repository: only through `cq deploy`, which installs the surface into that
repository for Claude Code, OpenCode and VS Code with GitHub Copilot
([ADR 0017](docs/decisions/0017-install-only-by-deploy.md)). VS Code with GitHub Copilot reads the
same generic layer and the generated Claude bridge; the client guide is
[docs/how-to/work-in-vs-code.md](docs/how-to/work-in-vs-code.md). The single editable source lives in
[`quenching/`](quenching/) ([source-layout](docs/standards/architecture/source-layout.md); the
deploy contract is [deploy-mode](docs/standards/architecture/deploy-mode.md)). One satellite that
installs into no repository sits beside it: the OpenCode guard
[`integrations/opencode-guard/`](integrations/opencode-guard/).

**Core fronts** — maintained actively, with reliability, adoption and cost as priorities:
`knowledge`, `specs`, `git` and `components`. **Non-core fronts** — `design`, `ops`, `proof`,
`toolchain`, `delivery` and `security`: they stay in the surface under the same names, are
human-only (`disable-model-invocation: true`) and receive reduced maintenance, meaning defect fixes
but no new features. Type the command name to use one.

### Fronts

The command surface acts on seven local fronts of a target repository: the `/docs/` OKF bundle
(`knowledge`), the `/.design/` DTCG design source (`design`), the `.claude/` automation surface
(`components`), the declared operations root (`ops`), the declared verification root (`proof`),
the declared toolchain surface (`toolchain`), and the declared delivery surface (`delivery`),
alongside provider-owned `specs` and the read-only `security` and `git` pillars. Root `/align`
spans the seven local aligned fronts on one confirmation. Every aligned front has exactly one
**align**: probe-first, so a conformant front costs a couple of tool calls and stops.

There is no background write hook in the current artifact. Conformance is evaluated explicitly by
the commands and validators; the disposable experiment records that boundary instead of implying
that a declared read-only command provides shell or Python containment.

The design source is DTCG 2025.10 at `/.design/tokens.json`; `cq design build` emits portable
`PRODUCT.md`/`DESIGN.md`, the Impeccable sidecar, and HTML/Typst adapters. Impeccable is an
optional consumer, and `cq design import` is the explicit route for folding its proposals back.

### Local development

This checkout declares its toolchain in `pyproject.toml` and pins resolution in `uv.lock`:
the published `cq` requires Python 3.11 or newer.

```bash
uv sync --all-groups
bash scripts/verify_repo.sh
python3 quenching/assets/bin/cq knowledge site-source docs site-source --write
uv run zensical build --clean --strict
python3 quenching/assets/checks/documentation-site-check.py site --local --remote-policy error
uv run pytest quenching/tests -q
```

The root `zensical.toml` is only the configuration of this repository's development site;
artifacts in `site/` and `.cache/` stay out of Git. The site payload deploy carries into a target
project remains in `quenching/assets/zensical/`.

The `CI` workflow (`.github/workflows/ci.yml`) runs on pushes to `main` and on pull requests. It installs the locked
toolchain, runs the repository gate (coverage floor included) on Python 3.13 and the whole suite on 3.11, lints with ruff and reports the functional checks (exit 2 is inconclusive).

### Install

Try it first in a disposable repository. This repository publishes from the
single **`main`** branch ([`docs/standards/git/branching.md`](docs/standards/git/branching.md)); a
deliberate release creates the tag, so install from a tag rather than an in-progress checkout.

From a clone of this repository, deploy the surface into the target:

```bash
python3 quenching/assets/bin/cq deploy --target <repo> --write
```

Or, with no clone, through `uvx` (the target needs Python 3.11+ and does not need Node):

```bash
uvx --from "git+https://github.com/holetz/quenching@<tag>#subdirectory=quenching" \
  cq deploy --target . --modules core --write
```

`<tag>` is a release tag such as `7.0.0` (list them with
`git ls-remote --tags https://github.com/holetz/quenching`); a literal `<tag>` fails with
`Git operation failed`. To upgrade an installed target, drop `--modules`: the recorded manifest
keeps its modules, while `--modules core` narrows a wider install and deletes the rest.

`--modules` takes `core` (the default: specs, git, knowledge and components), `all` or a comma
list; `--harness` takes `claude`, `codex`, `opencode` or `none` (default: all three); `--runtime vendor` (default,
offline) vendors the runtime while `--runtime uvx` writes a pinned shim; `--check` reports drift.
Deploy writes `AGENTS.md` (only when absent), `.agents/skills/` (the source of every skill),
`.agents/quenching/` and, with `claude`, the generated `.claude/skills/` projection. It does not create `CLAUDE.md` and does not run alignment; the
target's own `/quenching-align knowledge` installs `/docs/` and converges the fronts.

In the target, every command is `/quenching-<vertical> <flow>` (`/quenching-specs create`,
`/quenching-align knowledge`, …), and the target carries its own `.agents/quenching/bin/cq`. To
upgrade, run `cq deploy --target <repo> --write` again from a newer checkout or release tag: the
target's recorded manifest keeps the selected modules, harnesses and runtime. The full contract is
[deploy-mode.md](docs/standards/architecture/deploy-mode.md); the command manual, uninstall and
upgrade notes are in the [plugin README](quenching/README.md#install).

> **Succession note.** A target that still has the retired `quenching` or `quenching-<module>`
> plugins installed should uninstall them before deploying: they compete with the deployed copy for
> the same command names.

### Cost model

Skill metadata fits Claude Code's 1,536-char per-skill listing cap (trigger phrases in the
second sentence, truncation-safe); skill bodies load only on invocation and shared procedure
lives once in its owning reference file; heavy sweeps fan out to cheaper sub-agents (haiku /
sonnet at low effort) while every classification and destructive gate stays on the session
model; and the enforcement hook's `Stop` sweep is dirty-gated — a turn that touches no
`docs/**` file costs one stat. Full policy:
[plugin README → Model policy](quenching/README.md#model-policy).

### License

[MIT](LICENSE) © Israel Holetz.
