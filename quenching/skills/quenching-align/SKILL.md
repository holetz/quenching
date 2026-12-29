---
description: >-
  Align the repo or one front: align [front], status [front]. "alinhar o repositório", "configurar o quenching aqui", "align the repo", "align status". Not for: minting a command → /quenching-components command-new.
argument-hint: "[status] [front]"
allowed-tools: Bash, Read, Grep, Glob, Write, Edit, Task, Skill, AskUserQuestion
---

# /quenching-align — the one door of every front

**Input**: `$ARGUMENTS` — optional `status`, then optional front. `align` is the default flow; a
front is an argument, never a skill.

| Input | Flow |
| --- | --- |
| *(empty)* or `<front>` | **align** — converge the applicable fronts, or the named one |
| `status` or `status <front>` | **status** — read-only report of the fronts, or the named one, plus the security audit |

The fronts are §Execution order's, plus `security`, status only. Any other first word is a scope (a
path inside a front) of `align`.

`cq` calls and `quenching` tools resolve per
[tool-resolution.md](.agents/quenching/references/align/tool-resolution.md) §Resolving the tool.

## Execution order

The one declaration of the order: a front runs after its `Depends on`.

| Front | Reference | Depends on |
| --- | --- | --- |
| `knowledge` — `/docs/` | `.agents/quenching/references/knowledge-align/align.md` | applicability |
| `design` — `/.design/` | `.agents/quenching/references/design-align/align.md` | `knowledge` |
| `components` — `.agents/`, Claude bridge | `.agents/quenching/references/components-align/align.md` | `design` |
| `ops` — operations | `.agents/quenching/references/ops-align/align.md` | `components` |
| `proof` — verification | `.agents/quenching/references/proof-align/align.md` | `ops` |
| `toolchain` — toolchain | `.agents/quenching/references/toolchain-align/align.md` | `proof` |
| `delivery` — delivery | `.agents/quenching/references/delivery-align/align.md` | `toolchain` |
| `opensource` — community and governance files | `.agents/quenching/references/opensource-align/align.md` | `delivery` |
| `flows` — the git, release and specs flows | `.agents/quenching/references/flows-align/align.md` | `opensource` |

Before the first front, read `cq modules --json` once (`tool-resolution.md` §Routing into another
module). `enabled: false` makes a front `not-installed: <module>`: skipped, named in the report, its
dependants on the nearest earlier one that ran.

`specs` and `git` have no row: `flows` reads their live answers.

Before probing, read `specs_read(verb="config")`. Without `shared.profiles.installed` every front
is eligible; a declared list limits the run to its fronts, and `flows` is in when it names `flows`,
`specs` or `git`. Report the rest as skipped by profile.

## Workflow

### Upgrade actions

Before anything else, scoped or not (a `status` run settles nothing and skips this step):
`.agents/quenching/bin/cq deploy --actions --json` <!-- cli: no MCP tool for deploy -->
lists what the deployed version still asks (exit 0 nothing, 1 pending; 2: report its `remedy`, go
on). Take what to do from this output alone, never from the pending file.

- A pending `command` or `agent` action enters the Authorization plan, with its `command` line or its
  `do` steps. After the OK, and before the first front, run that line as printed, under its own grant,
  or follow those steps. A refusal leaves the action pending: report it, adding no flag.
- A `person` action, an `unknown` one and an id the deploy does not ship go to the report and stop
  nothing. An `unknown` one is named with its check and exit.
- Then `.agents/quenching/bin/cq deploy --settle-actions --json` <!-- cli: no MCP tool for deploy -->
  drops what is done; report what stays. On `written: false`, the main checkout, the ids in `settled`
  are still recorded and leave the manifest at the next `cq deploy --write`: say so in the report.

### Applicability

Probe every declared front before inventory and plan from the answers; until the OK, read only the
references named below. A front, or a path in one, in `$ARGUMENTS` probes it alone; the others are
skipped by scope.

- **`knowledge`** — `knowledge_read(verb="validate")`; record counts, project memory, harness files.
- **`design`** — `design_read(verb="status")` when installed; else `design align --check --json`, only
  when the scope or a root `PRODUCT.md`/`DESIGN.md` signals adoption.
- **`components`** — `components_read(verb="doctor")`, `components_write(verb="migrate")`,
  `components_write(verb="bridge", check=true)` and `components_read(verb="status")`. On exit 1, the
  whole `migrate` plan and the `bridge` changes enter the Authorization plan. Keep each
  `sk-unused` of `usage.unused`: info, and never breaks conformant. An empty automation surface with
  no `CLAUDE.md` conflict in `migrate` is not applicable.
- **`ops`** — `ops.opsRoot` in `.agents/quenching.json` (legacy: `.claude/quenching.json`); absent,
  only `scripts/`, `tools/`, `bin/` and `script/`, for an executable entry point.
- **`proof`** — `proof.proofRoot` in the same file; absent, only `tests/` and `test/`, for a test module.
- **`toolchain`** — `toolchain_read(verb="doctor")`.
- **`delivery`** — `delivery_read(verb="doctor")`.
- **`opensource`** — `opensource_read(verb="doctor")`.
- **`flows`** — with a git remote, `flows-align/align.md` §The probe §The checks. Its findings enter
  the plan with their §The remedies, own-yes ones apart.

- **configuration** (not a front) — `config_read(verb="check")`. Exit 2 `cq-config-absent` puts
  "seed `.agents/quenching.json` with `config_write(verb="init", write=true)`" in the plan, under the
  Authorization OK, before the first front; any other exit 2, its `remedy`. Exit 1: report `missing`; `unknown`, `near` and
  `malformed` are `flows`'s, reported here when it is out. Never rewrite a human-edited file. Exit 0 conforms.
- **leaked secrets** (not a front, only with `security` installed) —
  `.agents/quenching/references/security-align/leak-offer.md`, never under the batch OK.
- **findings to return** (not a front, only on a run of every front and with `quenching-specs`
  installed) — `.agents/quenching/references/align/findings-return.md` §The probe. A `digest` is work:
  the conformant stop below does not end the run.
- **one-time offers**, each only when its front is probed, unless `shared.align.declined` holds the
  code: `knowledge`'s `docs-work-area`, no `shared.workArea` (`knowledge-align/align.md` §5b);
  `proof`'s `proof-machine-guard`, no `config machine` on the `AGENTS.md` test command (`proof-align/gate-contract.md` §The machine guard). Ask each there
  before a conformant stop; unattended: one report line each, nothing asked or recorded.

**Not applicable**: no declared root or conventional signal. **Skipped**: out by scope or an earlier
hard failure. **Conformant**: present, no findings.

If all applicable fronts are conformant, the configuration probe is exit 0 and no upgrade action is
listed, report *"all applicable fronts conformant — nothing to
align"* and stop before any plan, naming each `sk-unused` skill as left for the human and ending with
§The findings line. An undeclared front is adoption work, not drift.

### A run with work, and a status run

Unless the run stops above, and on every `status` run, first read
`.agents/quenching/references/align/conduct.md` whole.

### The findings line

Every report, the early stop included, ends with the findings line:
`components_read(verb="read", path=".agents/quenching/references/specs-develop/questions.md", sections=["§The findings line"])`,
then `specs_read(verb="findings", count=true)`. It asks nothing and stops nothing.

## Invariants

- Residue goes to the command that owns it.
- Never delete or retire a skill on `sk-unused`: the human decides.
- The `.claude/` surface and any visual world are installed only on a front's own plan.
