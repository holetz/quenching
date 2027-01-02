# Antes 2596: a frente de specs e agentes, linha de base

Data: 18/12/2026. Linha de base: `14d2b1d1c` (origin/develop, com a 2588 mergeada). Medido com `cq components bench --layers direcionamento --json`.

## Frente medida

`quenching/skills/quenching-specs/**` (menos `references/develop.md` e `references/specs-develop/`, que são do corte da 2588), `quenching/references/specs-execute/`, `specs-conclude/`, `specs-align/` e `quenching/agents/` (5 arquivos de spec). 62 arquivos.

| | linha de base | meta (−30% / −80%) |
| --- | --- | --- |
| caracteres | 350.608 | ≤ 245.425 |
| proibições | 586 | ≤ 117 |
| frases repetidas | 144 | — |
| frases fixadas por teste | 391 | — |

Superfície inteira: 1.235.112 caracteres, 1.746 proibições, 166 frases repetidas, 473 fixadas.

## Maiores arquivos da frente

| arquivo | caracteres | proibições |
| --- | --- | --- |
| `quenching/agents/spec-orchestrator.md` | 25.033 | 59 |
| `skills/quenching-specs/references/autopilot.md` | 24.427 | 40 |
| `references/specs-align/plugin-configuration.md` | 20.348 | 11 |
| `references/specs-execute/execution.md` | 19.336 | 33 |
| `agents/spec-runner.md` | 17.979 | 54 |
| `agents/spec-verifier.md` | 17.194 | 32 |
| `skills/…/po/playbooks.md` | 14.180 | 21 |
| `skills/…/triage.md` | 12.070 | 27 |
| `skills/…/specs-conclude/step-7-gate.md` | 11.852 | 20 |
| `references/specs-execute/execution-tooling.md` | 10.529 | 13 |
