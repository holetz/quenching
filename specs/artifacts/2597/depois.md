# 2597 — depois (frente git)

Cabeça medida: `023274134`. Linha de base: `e75ccc0d2` (develop, antes do corte). Mesmo comando e mesmo filtro do `antes.md` (19 arquivos).

## Medida (`cq components bench --layers direcionamento`)

| métrica | antes | depois | delta |
|---|---|---|---|
| caracteres | 150102 | 138380 | -7.8% |
| proibições | 235 | 159 | -32.3% |
| repetidas | 49 | 43 | -12.2% |
| fixadas por teste | 74 | 74 | +0.0% |

**Meta não atingida.** A referência era −30% de caracteres e −80% de proibições; o corte ficou em -7.8% e -32.3%. A meta é referência, não critério de fechamento (D1 do épico 2605, 19/12/2026). O corte preservou toda frase que um teste fixa: o gate completo (`scripts/verify_repo.sh`) pegou 16 testes de `test_git.py` que o `--affected` não seleciona, e os trechos que eles fixam voltaram (`commit-incremental`, `cleanup`, `commit`, `sync`, invariantes de `branch`, `revert`, `conflict-resolve`, `promote`, `pr-status`, locator de `pr-create`). Mover os testes de frase é a spec 2618.

## Evals (`git/commit`, `git/router`; `with` = cabeça, `baseline` = `e75ccc0d2`; avaliador `claude-sonnet-5-5`, `--host`)

| rodada | modelo | suíte | with | baseline | delta |
|---|---|---|---|---|---|
| h1 | Haiku 5.5 | git/commit | 0.7 | 0.6 | +0.10 |
| h1 | Haiku 5.5 | git/router | 0.5714 | 0.5714 | +0.00 |
| h2 | Haiku 5.5 | git/commit | 0.6 | 0.6 | +0.00 |
| h2 | Haiku 5.5 | git/router | 0.5714 | 0.5714 | +0.00 |
| h3 | Haiku 5.5 | git/commit | 0.6 | 0.6 | +0.00 |
| h3 | Haiku 5.5 | git/router | 0.5714 | 0.5714 | +0.00 |
| o1 | Opus 5.5 | git/commit | 0.6 | 0.7 | -0.10 |
| o1 | Opus 5.5 | git/router | 0.5714 | 0.5714 | +0.00 |
