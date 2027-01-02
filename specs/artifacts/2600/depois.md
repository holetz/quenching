# 2600 — depois da frente align

Comando: `cq components bench --layers direcionamento --json`, mesmo filtro do `antes.md`. Commit: `0f904e8fa1cd541a2770807c22a79c692563c7a4` (branch `plan/2600-enxugar-diretivas-align`).

| arquivo | caracteres | proibições | repetidas | fixadas por teste |
|---|---|---|---|---|
| quenching/references/align/convergence.md | 12903 → 11733 | 14 → 13 | 2 → 1 | 2 → 2 |
| quenching/references/align/evidence-doctrine.md | 6857 → 5131 | 8 → 6 | 2 → 1 | 2 → 2 |
| quenching/references/align/sweep-doctrine.md | 11517 → 10355 | 20 → 19 | 2 → 1 | 2 → 2 |
| quenching/references/align/tool-resolution.md | 11001 → 10424 | 22 → 11 | 1 → 1 | 0 → 0 |
| quenching/references/delivery-align/align.md | 4556 → 4200 | 7 → 3 | 4 → 3 | 0 → 0 |
| quenching/references/delivery-align/bands.md | 4490 → 3608 | 5 → 1 | 3 → 3 | 0 → 0 |
| quenching/references/delivery-align/status.md | 3646 → 3258 | 7 → 2 | 12 → 12 | 0 → 0 |
| quenching/references/design-align/align.md | 6371 → 6064 | 10 → 2 | 3 → 3 | 0 → 0 |
| quenching/references/design-align/bands.md | 4017 → 3491 | 1 → 0 | 1 → 1 | 0 → 0 |
| quenching/references/design-align/status.md | 2044 → 1981 | 4 → 0 | 4 → 4 | 0 → 0 |
| quenching/references/front-align/mold.md | 4061 → 3605 | 7 → 2 | 1 → 0 | 1 → 1 |
| quenching/references/opensource-align/align.md | 7366 → 6819 | 12 → 0 | 11 → 10 | 0 → 0 |
| quenching/references/opensource-align/bands.md | 6445 → 6146 | 5 → 2 | 0 → 0 | 0 → 0 |
| quenching/references/opensource-align/opensource-controls/catalog.md | 8590 → 7981 | 9 → 4 | 0 → 0 | 0 → 0 |
| quenching/references/opensource-align/opensource-readiness/report.md | 8511 → 8277 | 19 → 6 | 0 → 0 | 0 → 0 |
| quenching/references/opensource-align/readiness.md | 3858 → 3567 | 12 → 0 | 2 → 2 | 0 → 0 |
| quenching/references/opensource-align/readme-story.md | 3182 → 3182 | 3 → 3 | 0 → 0 | 0 → 0 |
| quenching/references/opensource-align/status.md | 3788 → 3434 | 11 → 4 | 11 → 11 | 0 → 0 |
| quenching/references/ops-align/align.md | 6398 → 5590 | 11 → 3 | 11 → 9 | 10 → 10 |
| quenching/references/ops-align/bands.md | 4668 → 3889 | 4 → 0 | 5 → 4 | 1 → 1 |
| quenching/references/ops-align/entrypoint-contract.md | 5207 → 4519 | 3 → 1 | 1 → 0 | 0 → 0 |
| quenching/references/ops-align/lifecycle.md | 3649 → 2988 | 3 → 1 | 1 → 0 | 0 → 0 |
| quenching/references/ops-align/status.md | 3916 → 3407 | 6 → 1 | 7 → 8 | 1 → 1 |
| quenching/references/ops-align/target-structure.md | 3500 → 2582 | 4 → 2 | 1 → 0 | 0 → 0 |
| quenching/references/proof-align/align.md | 8361 → 7437 | 11 → 0 | 13 → 11 | 6 → 6 |
| quenching/references/proof-align/bands.md | 6845 → 5821 | 5 → 1 | 4 → 3 | 0 → 0 |
| quenching/references/proof-align/gate-contract.md | 8517 → 7299 | 6 → 0 | 1 → 0 | 0 → 0 |
| quenching/references/proof-align/layer-contract.md | 6056 → 5132 | 1 → 0 | 1 → 0 | 1 → 1 |
| quenching/references/proof-align/status.md | 5267 → 4618 | 7 → 2 | 9 → 10 | 1 → 0 |
| quenching/references/proof-align/target-structure.md | 3803 → 3008 | 1 → 1 | 1 → 0 | 0 → 0 |
| quenching/references/security-align/status.md | 3908 → 3360 | 7 → 4 | 6 → 6 | 0 → 0 |
| quenching/references/toolchain-align/align.md | 6030 → 5410 | 10 → 0 | 9 → 9 | 1 → 1 |
| quenching/references/toolchain-align/bands.md | 4012 → 3196 | 3 → 0 | 3 → 3 | 0 → 0 |
| quenching/references/toolchain-align/status.md | 3894 → 3454 | 6 → 2 | 13 → 13 | 0 → 0 |
| quenching/skills/quenching-align/SKILL.md | 14358 → 13935 | 17 → 9 | 0 → 0 | 3 → 3 |
| **total (35 arquivos)** | **211592 → 188901** | **281 → 105** | **145 → 129** | **31 → 30** |

Delta: caracteres -10.7% (meta −30%), proibições -62.6% (meta −80%). **Meta não atingida**: é referência, não critério de fechamento (D1 do épico 2605, 19/12/2026).

## Prova da frente

A frente não tem suíte de eval (`quenching/assets/evals` não cobre `align`), então não há matriz de eval nem delta de taxa a comparar. A prova é estrutural: `cq components lint` (0 erros, 7 avisos) e `python3 -m scripts.toolchain.test --affected` (5094 passaram, 3 ignorados) em cada task. O gate completo roda no conclude.
