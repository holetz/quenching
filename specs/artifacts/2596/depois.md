# Depois 2596: a frente de specs e agentes, medida de novo

Data: 19/12/2026. Cabeça: `2b5e10ab0`. Linha de base: `14d2b1d1c`. `cq components bench --layers direcionamento --json`, mesma seleção do `antes.md` (57 arquivos da frente).

| | antes | depois | variação | meta (referência) |
| --- | --- | --- | --- | --- |
| caracteres | 350.608 | 324.462 | −7,5% | −30% |
| proibições | 586 | 229 | −60,9% | −80% |
| frases repetidas | 144 | 141 | −3 (não subiu) | — |
| frases fixadas por teste | 391 | 369 | −22 | — |

A meta é referência, não critério de fechamento (decisão D1 do humano, 19/12/2026, em `## Design` do épico 2605). Meta não atingida: o que sobra são fatos de protocolo e 369 frases fixadas por teste; levá-las para estrutura ou eval é a spec 2618.

## Evals (execute / build-happy-path, Opus 5.5, avaliador claude-sonnet-5-5)

Rodadas parciais da máquina de origem em `evals-parciais.md` (Haiku 3 rodadas: nenhum delta além do ruído ±0,25; Opus: conclude +0,25, create +0,10, develop 0, po 0, router −0,12).

Repetição do delta negativo do `execute` nesta máquina, 3 rodadas `with,baseline` (baseline = `14d2b1d1c`):

| rodada | with | baseline |
| --- | --- | --- |
| r1 | 0,00 (error_max_turns, 4 unknown) | 0,75 |
| r2 | 0,00 (error_max_turns, 4 unknown) | 0,75 |
| r3 | 0,00 (error_max_turns, 4 unknown) | 0,75 |

O delta persiste no braço `with`. Para separar o texto cortado do mecanismo do braço, rodei o braço `baseline` com `--baseline-ref HEAD` (a cabeça cortada, `2b5e10ab0`), 2 rodadas: 0,75 e 1,00, 0 erros, sem estouro. O mesmo texto cortado que estoura 30 turnos no braço `with` passa quando entra pelo braço `baseline`; antes já passara em `f1f240089` e `56d43a8e9`. Conclusão: o estouro vem do mecanismo do braço `with` (árvore de trabalho no host, o runner é lançado como subagente e seus turnos entram na conta do pai), não do texto do corte; o corte do `execute` e do runner não volta. Fica registrado como `tension:` em `## Discoveries`.
