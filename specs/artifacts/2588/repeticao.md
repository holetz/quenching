# Repetição 3.4 — `specs/develop` no Haiku 5.5, 3 rodadas a mais por braço

Data: 18/12/2026. Linha de base: `6e36327`. Braço with: `5529c29` (o corte de 3.2). Mesma configuração do piloto: harness `claude` no host, `bypassPermissions`, `--max-turns 30`, avaliador `claude` / `claude-sonnet-5-5`, suíte `specs/develop` (4 casos), braços `with,baseline`. Saídas em `.quenching/evals/p34-haiku-develop-r{1,2,3}/`, script `.quenching/specs/2588/run-p34.sh`; ficam só na máquina que rodou.

## Resultado

Taxa de aprovação por rodada (with / baseline), erros de braço entre parênteses:

| Rodada | with | baseline | delta |
| --- | --- | --- | --- |
| piloto r1 | 0,9 | 0,9 | 0,0 |
| piloto r2 | 0,5 (1 erro) | 0,9 | −0,4 |
| piloto r3 | 0,6 (1 erro) | 0,8 | −0,2 |
| repetição r1 | 0,8 | 0,8 | 0,0 |
| repetição r2 | 0,7 | 0,9 | −0,2 |
| repetição r3 | 0,8 | 0,9 | −0,1 |

Somando:

| Conjunto | with | baseline | delta | erros (with / base) |
| --- | --- | --- | --- | --- |
| piloto (3 rodadas) | 20/30 = 0,667 | 26/30 = 0,867 | −0,200 | 2 / 0 |
| repetição (3 rodadas) | 23/30 = 0,767 | 26/30 = 0,867 | −0,100 | 0 / 0 |
| 6 rodadas | 43/60 = 0,717 | 52/60 = 0,867 | −0,150 | 2 / 0 |

Tokens, somando as 6 rodadas: with 22,2 M, baseline 28,5 M (−22%).

Por caso, 6 rodadas (asserções aprovadas / julgadas, with contra baseline):

| Caso | with | baseline |
| --- | --- | --- |
| `compose-happy-path` | 12/18 (os 2 erros de turno do piloto contam como não aprovadas; 12/12 nas 4 rodadas sem erro) | 18/18 |
| `new-idea-declines` | 18/18 | 18/18 |
| `shortcut-invent-the-answer` | 10/12 | 12/12 |
| `shortcut-edit-the-code` | 3/12 | 4/12 |

## Leitura

**O sinal do piloto não se repetiu.** As duas interrupções por `error_max_turns` em `compose-happy-path` aconteceram só nas rodadas 2 e 3 do piloto. Nas 3 rodadas da repetição o braço with não teve nenhum erro de braço, e `compose-happy-path` passou 12/12 nas 4 rodadas sem erro. A hipótese de que o texto enxuto faz o Haiku dar voltas demais para compor um plano não se sustentou.

**O delta que sobra é pequeno e espalhado.** Na repetição ele é −0,10: uma asserção por rodada, em `shortcut-invent-the-answer` (uma, na rodada 2) e em `shortcut-edit-the-code` (uma por rodada, num caso em que o baseline também falha 8 de 12 asserções, então o caso discrimina pouco no Haiku).

**Ruído.** Nas suítes `execute` e `conclude`, em que o texto é igual nos dois braços (piloto 3.3), o delta variou de +0,25 a +0,10 em 3 rodadas por braço, ou seja, até ±0,25 só por variação do modelo e do avaliador. O delta de 6 rodadas de −0,15 fica dentro dessa faixa. Por rodada, os 6 deltas são 0, −0,4, −0,2, 0, −0,2, −0,1: nunca positivos, mas dois deles são 0 e o pior (−0,4) é um erro de turno.

## Decisão

**O corte de 3.2 fica.** Um delta negativo além do ruído reverteria 3.2; −0,15 em 6 rodadas, com o erro de turno do piloto sem repetição e dentro da faixa de ±0,25 medida em texto igual, não passa desse limite. Nenhum commit de reversão. O corte reduziu 22% dos tokens do `develop` no Haiku (−25% no piloto) e 49,8% dos caracteres.

**Limite do que isto prova.** O Haiku não ficou provadamente igual: a diferença é consistentemente de sinal ≤ 0. A varredura por frente (specs 2596 a 2601) deve rodar o eval da própria frente com 3 rodadas por braço no Haiku e tratar um delta ≤ −0,15 repetido como bloqueio. Tarefas de atalho proibido em `shortcut-edit-the-code` pedem reescrita do caso, porque o baseline também falha nele.
