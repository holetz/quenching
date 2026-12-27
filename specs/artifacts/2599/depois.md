# 2599 — depois (frente components)

Cabeça medida: `4910aa672`. Linha de base: `2f7790bc4` (develop, antes do corte). Mesmo comando e mesmo filtro do `antes.md` (14 arquivos).

## Medida (`cq components bench --layers direcionamento`)

| métrica | antes | depois | delta |
|---|---|---|---|
| caracteres | 120309 | 116025 | -3.6% |
| proibições | 153 | 132 | -13.7% |
| repetidas | 51 | 51 | +0.0% |
| fixadas por teste | 30 | 30 | +0.0% |

**Meta não atingida.** A referência era −30% de caracteres e −80% de proibições; o corte ficou em −3,6% e −13,7%. A meta é referência, não critério de fechamento (D1 do épico 2605, 19/12/2026). O corte preservou toda frase que um teste fixa: o `--affected` apontou 2 testes (a contagem de `knowledge/` em `evaluation.md` de `test_retired_home_names.py`, atualizada de 3 para 1 por cortes de prosa, e a invariante "target suite is never run" de `layer-new`, que voltou) e o gate completo passou em seguida. Mover os testes de frase é a spec 2618; a task 1.2 não os moveu.

## Evals (`components/agent/new`, `components/hook/new`, `components/router`; `with` = cabeça, `baseline` = `2f7790bc4`; avaliador `claude-sonnet-5-5`, `--host`)

| rodada | modelo | suíte | with | baseline | delta |
|---|---|---|---|---|---|
| h1 | Haiku 5.5 | components/agent/new | 0.5455 | 0.6364 | -0.09 |
| h1 | Haiku 5.5 | components/hook/new | 0.2727 | 0.3636 | -0.09 |
| h1 | Haiku 5.5 | components/router | 0.6667 | 0.5000 | +0.17 |
| h2 | Haiku 5.5 | components/agent/new | 0.5455 | 0.5455 | +0.00 |
| h2 | Haiku 5.5 | components/hook/new | 0.4545 | 0.3636 | +0.09 |
| h2 | Haiku 5.5 | components/router | 0.6667 | 0.6667 | +0.00 |
| h3 | Haiku 5.5 | components/agent/new | 0.4545 | 0.5455 | -0.09 |
| h3 | Haiku 5.5 | components/hook/new | 0.5455 | 0.2727 | +0.27 |
| h3 | Haiku 5.5 | components/router | 0.6667 | 0.6667 | +0.00 |
| o1 | Opus 5.5 | components/agent/new | 0.7273 | 0.7273 | +0.00 |
| o1 | Opus 5.5 | components/hook/new | 0.6364 | 0.7273 | -0.09 |
| o1 | Opus 5.5 | components/router | 0.6667 | 0.6667 | +0.00 |

Delta negativo: nenhum além do ruído de ±0,25 (o pior é −0,09, uma asserção em onze), então nenhuma repetição e nenhum corte voltou. Vários `unknown` em ambos os braços (2 a 5 de 11 asserções): os números valem para este conjunto de casos, não mais.
