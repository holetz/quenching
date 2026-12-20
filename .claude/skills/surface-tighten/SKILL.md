---
name: surface-tighten
description: >-
  Apply the one directive criterion to ONE file of instruction text: a command body, a
  reference, an agent, a rule or AGENTS.md. Triggers: "enxugar esse comando", "revisar
  essa skill em busca de redundância", "cortar o conteúdo morto do corpo", "remover as
  justificativas desnecessárias", "tighten this command body", "cut the dead weight from
  this skill", "enxugar a prosa das references", "revisar esse reference", "marcar
  rules/rationale", "desinflar o custo de leitura das references", "tighten the
  references", "review the reference prose". Not for: minting a command or fixing its
  structure → /quenching-components command-new; the whole surface's descriptions in one
  sweep → /quenching-align components; a /docs/ standard → /quenching-align knowledge.
argument-hint: "[path | --all] [--review] [--skip <path>]"
allowed-tools: Read, Grep, Glob, Edit, Write, Bash(python3:*), Bash(grep:*), Bash(git grep:*),
  Bash(git status:*), Bash(wc:*), Bash(bash quenching/assets/checks/functional-checks.sh:*),
  Task
---
<!-- generated from .agents/skills/surface-tighten/SKILL.md by cq components bridge; edit the source -->

# /surface-tighten — every directive gets its destination, and the delta is measured

**Input**: `$ARGUMENTS` — one or more paths under `quenching/skills/`, `quenching/references/`,
`quenching/agents/`, `.agents/skills/` or `.agents/rules/`, or `AGENTS.md`. `--all` takes the whole
surface. `--review` ends at the plan. `--skip <path>` drops a file from a batch, repeatable. With no
argument, ask which file.

The criterion lives in
[doctrine.md](/quenching/references/components-command-new/doctrine.md) §The destination of a
directive, §Writing for the model and §The three slots. What a test may pin lives in
[prose-verify-pins-wording.md](/docs/standards/quality/prose-verify-pins-wording.md) §What a surface
test may pin. Read those sections first; this file holds only the procedure.

`cq` is `python3 quenching/assets/bin/cq`. Branch on its exit code (0 ok · 1 findings · 2 refusal).

## Workflow

### 1. Measure the file and map who depends on it
```bash
git status --porcelain <path>
python3 quenching/assets/bin/cq components bench --layers direcionamento --json
python3 quenching/assets/bin/cq components lint --json
grep -rn "<file name>" quenching docs .agents/rules AGENTS.md
```
Take the numbers from the working tree, so work already in progress is not counted as this pass's.
From the citations, list each `§` address somebody uses: those headings are the file's interface and
keep their text and level. From the tests, list the sentences they pin and what each one guards.
**Done when:** the file's characters, prohibitions, repeated and pinned sentences, the lint finding
count, the cited `§` addresses and the pinned sentences are written down.

### 2. Give every directive a destination
Read the file whole and apply the table. For **remove** by repetition, name the line that keeps the
rule. For **remove** by mechanism, name the hook, lint or refusal and the clients it covers. For
**keep**, name the irreversible, costly or external action. For a reason that is a measurement, a date
or an incident, name the standard or ADR that receives it, or the place where it is already recorded.

A cut that leaves some input without an answer changes what the flow does: keep the line. A rule that
nothing else carries leaves only when an eval of the flow exercises it. Two lines that contradict each
other become a numbered finding with both sides quoted.
**Done when:** every directive has one destination with its evidence, and every contradiction is a
numbered finding, or the pass states there is none.

### 3. Present one plan and ask once
Show the step 1 numbers, each removal quoted with its evidence, each conversion before and after, each
reason with its destination, the tests that change and why, the numbered contradictions, and the
predicted size. List separately any quoted trigger that looks like sediment, with the
`/quenching-components command-eval` that decides it. `--review` delivers this plan and stops.
**Done when:** the plan is answered, with nothing written before the answer.

### 4. Apply what was approved
Record the reasons in `docs/` first, then edit the file and its tests in the same change. Keep the
file's language, its wrap width, every `Done when:`, every quoted trigger and the `Not for:` boundary.
When the file carries a generated marker, edit the source it names. Then refresh the copies:
```bash
python3 quenching/assets/bin/cq deploy --target . --write
python3 quenching/assets/bin/cq components bridge --target . --write
```
**Done when:** the diff holds the approved moves and the regenerated copies, and nothing else.

### 5. Verify and report
```bash
python3 quenching/assets/bin/cq components bench --layers direcionamento --json
python3 quenching/assets/bin/cq components lint --json
python3 quenching/assets/bin/cq components doctor --json
python3 quenching/assets/bin/cq components read <path> --sections "§A" --sections "§B"
python3 -m scripts.toolchain.test --affected
```
Pass to `--sections` the addresses listed in step 1. For a command body, run
`bash quenching/assets/checks/functional-checks.sh` too: it opens a fresh session, the only proof that
the surface loads. Its exit 2 is inconclusive.

Report the measured before and after, each destination's count, the answer to each contradiction, and
each check with its result, including the ones not run.
**Done when:** every cited `§` resolves, the finding count did not rise, the affected tests pass, and
the report carries the measured numbers.

## Batch (`--all` or several paths)

Run step 1 once for the batch and hand each file's numbers and map to one sub-agent per file. Each
returns its step 2 as a plan; one answer covers the batch, then one sub-agent per approved file
applies it. Run step 5 once over the result.
**Done when:** every file has a line saying applied or skipped, with its measured delta or the reason.
