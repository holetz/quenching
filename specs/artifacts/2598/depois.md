# 2598 — depois: a frente knowledge enxugada, medida e provada

Comando: `cq components bench --layers direcionamento --json`, mesmo filtro do `antes.md`. Commit medido: `43043679a9f68a9c027f884b39352fa99bbb543e` (19/12/2026).

## Superfície

| | antes (08bc9d3f0) | depois | variação |
|---|---|---|---|
| caracteres | 265.482 | 259.128 | −2,4% |
| proibições | 410 | 230 | −43,9% |
| frases repetidas | 79 | 80 | +1 |
| fixadas por teste | 26 | 26 | 0 |

Meta de −30% de caracteres e −80% de proibições: **não atingida** (referência, não critério de fechamento, D1 do épico 2605). O corte foi nas seções Doctrine e Invariants dos arquivos densos (`status`, `import`, `import-memory`, `learn`, `define`, `add`, `glossary-backfill`, `documentation-*`, `knowledge-align/align`); as tabelas de achados, os procedimentos e o texto que o modelo executa ficaram.

### Tabela por arquivo (depois)

| arquivo | caracteres | proibições | repetidas | fixadas por teste |
|---|---|---|---|---|
| quenching/references/knowledge-add/homes.md | 8841 | 5 | 1 | 0 |
| quenching/references/knowledge-align/align.md | 23774 | 15 | 3 | 5 |
| quenching/references/knowledge-align/conformance.md | 14366 | 12 | 0 | 0 |
| quenching/references/knowledge-align/cycle.md | 7492 | 5 | 2 | 0 |
| quenching/references/knowledge-align/migration.md | 19432 | 24 | 1 | 0 |
| quenching/references/knowledge-align/okf-spec.md | 11065 | 8 | 1 | 0 |
| quenching/references/knowledge-align/taxonomy.md | 10162 | 4 | 1 | 0 |
| quenching/references/knowledge-import/sources.md | 7943 | 11 | 0 | 0 |
| quenching/skills/quenching-knowledge/SKILL.md | 6305 | 5 | 23 | 5 |
| quenching/skills/quenching-knowledge/references/add.md | 6691 | 6 | 3 | 0 |
| quenching/skills/quenching-knowledge/references/define.md | 2982 | 3 | 5 | 0 |
| quenching/skills/quenching-knowledge/references/documentation-build.md | 27451 | 25 | 2 | 7 |
| quenching/skills/quenching-knowledge/references/documentation-plan.md | 7417 | 7 | 1 | 0 |
| quenching/skills/quenching-knowledge/references/documentation-produce.md | 7647 | 5 | 1 | 1 |
| quenching/skills/quenching-knowledge/references/documentation-review.md | 4479 | 1 | 2 | 1 |
| quenching/skills/quenching-knowledge/references/documentation-write.md | 6286 | 5 | 1 | 0 |
| quenching/skills/quenching-knowledge/references/glossary-backfill.md | 5574 | 7 | 7 | 0 |
| quenching/skills/quenching-knowledge/references/import-memory.md | 13180 | 12 | 11 | 0 |
| quenching/skills/quenching-knowledge/references/import.md | 8099 | 8 | 2 | 0 |
| quenching/skills/quenching-knowledge/references/knowledge-documentation/agent-readability.md | 2444 | 4 | 0 | 0 |
| quenching/skills/quenching-knowledge/references/knowledge-documentation/architecture.md | 9866 | 9 | 0 | 0 |
| quenching/skills/quenching-knowledge/references/knowledge-documentation/craft.md | 5526 | 5 | 0 | 0 |
| quenching/skills/quenching-knowledge/references/knowledge-documentation/quality.md | 6782 | 4 | 0 | 1 |
| quenching/skills/quenching-knowledge/references/knowledge-documentation/validation.md | 8107 | 15 | 1 | 3 |
| quenching/skills/quenching-knowledge/references/knowledge-documentation/visual.md | 5746 | 2 | 0 | 1 |
| quenching/skills/quenching-knowledge/references/knowledge-documentation/zensical-capabilities.md | 2037 | 1 | 0 | 0 |
| quenching/skills/quenching-knowledge/references/knowledge-import-memory/memory-routing.md | 5213 | 5 | 3 | 0 |
| quenching/skills/quenching-knowledge/references/learn.md | 5289 | 2 | 5 | 0 |
| quenching/skills/quenching-knowledge/references/status.md | 8932 | 15 | 4 | 2 |
| **total (29 arquivos)** | **259128** | **230** | **80** | **26** |

## Evals

Suítes `knowledge/define` e `knowledge/router`, braços `with` (commit acima) e `baseline` (`08bc9d3f0`), harness `claude` no host (`--host`, `bypassPermissions`, `--max-turns 30`), avaliador `claude-sonnet-5-5`. Haiku 5.5 em 3 rodadas por braço, Opus 5.5 em 1.

| Modelo | Suíte | with | baseline | delta | erros (with / base) | tokens (with / base) |
|---|---|---|---|---|---|---|
| haiku | knowledge/define | 25/30 = 0.833 | 25/30 = 0.833 | +0.000 | 0/0 | 2.3 / 2.7 M |
| haiku | knowledge/router | 16/18 = 0.889 | 18/18 = 1.000 | -0.111 | 0/0 | 1.9 / 1.7 M |
| opus | knowledge/define | 8/10 = 0.800 | 8/10 = 0.800 | +0.000 | 0/0 | 1.1 / 1.0 M |
| opus | knowledge/router | 4/6 = 0.667 | 6/6 = 1.000 | -0.333 | 0/0 | 0.8 / 1.1 M |

**Delta negativo repetido.** Opus em `knowledge/router` ficou em −0,333 na rodada 1 (4/6 contra 6/6). Pela regra, repetido: rodada 2 com 6/6 contra 5/6 e rodada 3 com 4/6 contra 5/6. Somando as três, with 14/18 = 0,778 contra baseline 16/18 = 0,889, delta −0,111, dentro do ruído de ±0,25. Nenhum corte voltou. Haiku `knowledge/router` −0,111 em 3 rodadas, também dentro do ruído; `knowledge/define` 0,000 nos dois modelos.
