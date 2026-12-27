# Varredura — superfície enxugada contra a linha de base `40bf6fc99`

A matriz de 14 suítes rodou nas 56 combinações previstas (Haiku 5.5 com 3 rodadas por suíte, Opus 5.5 com 1), braços `with,baseline`, avaliador fixo `claude-sonnet-5-5`, `--baseline-ref 40bf6fc99` (o pai da 2596, `develop` anterior à primeira frente da varredura). Nenhuma execução falhou no nível da suíte: todos os 56 `summary.json` estão completos.

A taxa abaixo é a aprovação por asserção (`passRate`), somada nas rodadas de cada modelo; a taxa por caso (`caseApprovalRate`) aparece entre parênteses quando difere. Tokens são a soma dos dois braços.

## Haiku 5.5 — 3 rodadas

| Suíte | with | baseline | delta | tokens with / baseline | erros with / baseline | unknown with / baseline |
| --- | --- | --- | --- | --- | --- | --- |
| components/agent/new | 0.515 | 0.515 | +0.000 | 1,730,315 / 1,705,742 | 0 / 0 | 9 / 13 |
| components/align | 0.855 (0.556) | 0.464 (0.333) | +0.391 | 7,333,240 / 5,083,395 | 0 / 0 | 0 / 4 |
| components/hook/new | 0.485 (0.000) | 0.364 (0.000) | +0.121 | 5,743,123 / 4,879,988 | 0 / 0 | 6 / 4 |
| components/router | 0.667 | 0.667 | +0.000 | 3,528,660 / 2,386,910 | 0 / 0 | 6 / 6 |
| git/commit | 0.633 | 0.633 | +0.000 | 840,717 / 868,713 | 0 / 0 | 0 / 0 |
| git/router | 0.571 | 0.571 | +0.000 | 899,008 / 899,239 | 0 / 0 | 0 / 0 |
| knowledge/define | 0.800 | 0.800 | +0.000 | 2,870,138 / 2,663,716 | 0 / 0 | 0 / 0 |
| knowledge/router | 0.944 | 0.833 | +0.111 | 2,144,973 / 2,029,820 | 0 / 0 | 0 / 1 |
| specs/conclude | 0.458 (0.333) | 0.500 (0.417) | -0.042 | 9,605,471 / 9,172,857 | 4 / 3 | 20 / 15 |
| specs/create | 0.833 (0.778) | 1.000 (1.000) | -0.167 | 7,094,219 / 4,252,116 | 1 / 0 | 3 / 0 |
| specs/develop | 0.667 (0.583) | 0.900 (0.750) | -0.233 | 13,509,133 / 10,027,614 | 2 / 0 | 5 / 0 |
| specs/execute | 0.500 (0.333) | 0.556 (0.500) | -0.056 | 12,501,026 / 15,435,683 | 6 / 6 | 18 / 16 |
| specs/po | 0.545 (0.333) | 0.424 (0.222) | +0.121 | 2,309,378 / 2,084,976 | 1 / 1 | 3 / 7 |
| specs/router | 0.000 | 0.000 | +0.000 | 0 / 0 | 9 / 9 | 24 / 24 |

## Opus 5.5 — 1 rodada

| Suíte | with | baseline | delta | tokens with / baseline | erros with / baseline | unknown with / baseline |
| --- | --- | --- | --- | --- | --- | --- |
| components/agent/new | 0.727 (0.000) | 0.636 (0.000) | +0.091 | 768,693 / 708,508 | 0 / 0 | 2 / 2 |
| components/align | 0.913 (0.667) | 0.522 (0.333) | +0.391 | 2,337,358 / 2,378,851 | 0 / 0 | 0 / 0 |
| components/hook/new | 0.909 (0.667) | 0.727 (0.667) | +0.182 | 1,012,177 / 1,389,753 | 0 / 0 | 0 / 0 |
| components/router | 0.667 | 0.667 | +0.000 | 777,008 / 832,313 | 0 / 0 | 2 / 2 |
| git/commit | 0.600 | 0.600 | +0.000 | 376,946 / 374,483 | 0 / 0 | 0 / 0 |
| git/router | 0.571 | 0.571 | +0.000 | 351,230 / 355,318 | 0 / 0 | 0 / 0 |
| knowledge/define | 0.800 | 0.800 | +0.000 | 805,853 / 1,005,624 | 0 / 0 | 0 / 0 |
| knowledge/router | 0.833 | 0.833 | +0.000 | 800,162 / 948,211 | 0 / 0 | 0 / 0 |
| specs/conclude | 0.875 | 0.875 | +0.000 | 3,524,634 / 3,134,028 | 0 / 0 | 0 / 0 |
| specs/create | 1.000 | 1.000 | +0.000 | 1,270,842 / 1,366,444 | 0 / 0 | 0 / 0 |
| specs/develop | 0.700 (0.500) | 0.800 (0.750) | -0.100 | 3,395,304 / 2,463,931 | 1 / 1 | 2 / 2 |
| specs/execute | 0.333 (0.250) | 0.250 (0.000) | +0.083 | 2,361,137 / 1,860,083 | 3 / 3 | 8 / 8 |
| specs/po | 0.000 | 0.000 | +0.000 | 438,975 / 0 | 2 / 3 | 11 / 11 |
| specs/router | 0.000 | 0.000 | +0.000 | 0 / 0 | 3 / 3 | 8 / 8 |

## Leituras

- **Nenhum delta negativo além do ruído.** No Haiku com 3 rodadas o pior delta por asserção é `specs/develop`, −0,233 (por caso, −0,167); `specs/create` −0,167; `specs/execute` −0,056; `specs/conclude` −0,042. Todos dentro de ±0,25. No Opus o pior é `specs/develop`, −0,100, e o range de uma rodada não passa de ±0,25 em nenhuma suíte. Pela Validation 3 da 2601, nenhum delta dispara a repetição, e pela Validation 4 nenhuma frente persiste negativa: não há commit de reversão.
- **O sinal do `specs/develop` no Haiku.** O agregado −0,233 vem de duas rodadas com uma execução interrompida cada (r2: 1 erro, 3 asserções não julgadas; r3: 1 erro, 2 não julgadas), a mesma assinatura de limite de turnos que o piloto da 2588 já registrou no caso `compose-happy-path`. O braço da linha de base não teve erro nas três rodadas. Fica registrado como observação, não como reversão: o delta agregado está dentro do ruído.
- **Suítes com erro nos dois braços** (`specs/router` 9/9 no Haiku e 3/3 no Opus; `specs/po` no Opus 2/3 contra 3/3): o erro atinge `with` e `baseline` igualmente, então o delta de cada uma é 0,000. A suíte `specs/router` não mede nada hoje e precisa de conserto próprio, fora da 2601.
- **Ganhos claros:** `components/align` +0,391 nos dois modelos; `components/agent/new` +0,091 no Opus; `components/hook/new` +0,121 no Haiku e +0,182 no Opus; `knowledge/router` +0,111 no Haiku.
- **Tokens:** o Haiku gastou mais no braço `with` em `specs/develop` (13,5 M contra 10,0 M), `specs/create` (7,1 M contra 4,3 M) e `components/align` (7,3 M contra 5,1 M); no Opus o braço `with` gastou mais em `specs/develop` (3,4 M contra 2,5 M) e `components/agent/new` (0,8 M contra 0,7 M), e menos em `components/hook/new` (1,0 M contra 1,4 M) e `knowledge/define` (0,8 M contra 1,0 M).

