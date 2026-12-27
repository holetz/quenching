# Evals parciais da 2596 (1.4 interrompida)

Máquina de origem, 18/12/2026. Cabeça medida: `f1f240089` (origin/plan/2596-enxugar-diretivas-demais-fluxos). Linha de base: `14d2b1d1c`. Braços `with,baseline`, avaliador `claude-sonnet-5-5`, `--host --permission-mode bypassPermissions`. Taxa = passRate médio das rodadas; delta = with − baseline.

## Haiku 5.5, 3 rodadas por braço

| suíte | with | baseline | delta | erros/unknown with (3 rod.) |
| --- | --- | --- | --- | --- |
| specs/conclude | 0,88 | 0,75 | +0,12 | 0/0 |
| specs/create | 1,00 | 1,00 | 0,00 | 0/0 |
| specs/develop | 0,83 | 0,73 | +0,10 | 0/0 |
| specs/execute | 0,67 | 0,75 | −0,08 | 3/8 |
| specs/po | 0,55 | 0,55 | 0,00 | 0/2 |
| specs/router | 0,83 | 0,71 | +0,12 | 0/0 |

Nenhum delta negativo além do ruído (±0,25).

## Opus 5.5

| suíte | with | baseline | delta | rodadas |
| --- | --- | --- | --- | --- |
| specs/conclude | 0,81 | 0,56 | +0,25 | 1 |
| specs/create | 1,00 | 0,90 | +0,10 | 1 |
| specs/develop | 1,00 | 1,00 | 0,00 | 1 |
| specs/execute | 0,50 | 0,83 | −0,33 | 2 (0,50/0,50 contra 0,83/0,83) |
| specs/po | 0,91 | 0,91 | 0,00 | 1 |
| specs/router | 0,50 | 0,62 | −0,12 | 2 (0,50/0,50 contra 0,75/0,50) |

A repetição do Opus em `execute` e `router` terminou (uma tentativa anterior usou o modelo `claude-opus` por engano e foi descartada). `execute` persiste em −0,33; `router` caiu para −0,12 na média.

## O que explica o −0,33 do `execute`

O caso `build-happy-path` do braço `with` termina em `error_max_turns` (31 de 30 turnos): Opus 2/2, Haiku 1/3. O braço `baseline` nunca estourou nessas rodadas. As asserções ficam `unknown` ou erro por isso. Bisect: o braço `baseline` rodado na cabeça `f1f240089` (1 rodada) e no commit `56d43a8e9` (2 rodadas) terminou sem estourar, então o estouro pode ser variância de turnos e não efeito do corte; sem causa provada. Os outros 3 casos do `execute` passam nos dois braços.

## Para retomar

`scripts/run_evals.py --suite quenching/assets/evals/specs/execute --case build-happy-path --harness claude --model claude-opus-5-5 --arms with,baseline --baseline-ref 14d2b1d1c --grader-harness claude --grader-model claude-sonnet-5-5 --host --extra-arg=--permission-mode --extra-arg=bypassPermissions --run-id <id> --out <dir>`, repetido algumas vezes; a pergunta é se o `with` estoura 30 turnos acima do `baseline`. Os `summary.json` ficaram na máquina de origem em `.quenching/specs/2596/evals/` e não viajam: os números acima são a cópia que viaja.
