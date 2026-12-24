---
type: project
title: Linha de base das quatro promessas
description: O que o histórico permite medir de consistência, assertividade, documentação e piso com modelo mais fraco, em 2026-12-23
resource: scripts/promises_baseline.py
tags: [baseline, measurement, specs]
timestamp: 2026-12-23
audience: both
authority: background
source: spec 2903
maintainer: quenching
---

# Linha de base das quatro promessas (2026-12-23)

Descreve o histórico. Não sustenta causa nem avalia pessoas ou specs, e nenhum agente rodou
para produzi-la.

## Como repetir

```bash
python3 scripts/promises_baseline.py --store 40c952172ad4 --code a4ed91451fde \
  --rounds <checkout primário>/.quenching/autopilot --db <opencode.db>
```

- `--store` é o commit da branch `quenching` e `--code` o da `develop`; com os dois, os números
  de store e git saem iguais em qualquer clone que os tenha.
- `--rounds` e `--db` são arquivos locais da máquina que rodou as rodadas. Sem eles, os sinais
  marcados **local** não podem ser conferidos.
- Quais linhas dos `rounds.md` contam como defeito foi classificado à mão; a lista está no
  script (`HELD`, `REVIEWS`), com arquivo e linha.

## Consistência

| Sinal | Definição | Fonte e período | Valor |
| --- | --- | --- | --- |
| Rastro completo | Specs `done`, mergeadas e aprovadas desde o primeiro `run` que têm os sete registros `approved`, `branch`, `pr`, `merge`, `reviewed`, `swept`, `run` | store, 2026-10-17 a 2026-12-23 | 534 de 862 (62%) |
| Por registro | Mesma população | idem | `approved`, `branch`, `merge` 862; `pr` 850; `reviewed` 848; `run` 825; `swept` 551 |
| Etapas obrigatórias cumpridas | Execuções que cumprem todo `Done when:` | — | `unavailable`: falta registrar cada etapa por execução, conferida fora do modelo. O único dado é pontual: na medição da 2893, 4 de 7 execuções do conclude em Sonnet 5.5 pularam uma etapa |
| Variação entre execuções | Dispersão do resultado da mesma spec construída mais de uma vez | — | `unavailable`: nenhuma spec foi construída duas vezes com a mesma entrada |

Um registro ausente não prova etapa pulada: o registro pode ser mais novo que a spec ou não se
aplicar a ela.

## Assertividade

"Defeito depois do PASS" é um defeito reproduzido em um PR que o `spec-verifier` tinha
aprovado, antes do merge, e que segurou o merge ou devolveu a spec.

| Sinal | Fonte e período | Valor |
| --- | --- | --- |
| Specs com defeito depois do PASS (**local**) | `rounds.md` de 2026-12-22 e 2026-12-23; denominador: specs com PASS nas transcrições desde 2026-12-22 | **50 de 148 specs (34%)**, em 67 linhas de devolução |
| Achados da revisão de correção depois do merge (**local**) | `rounds.md`, 2026-11-24 a 2026-12-23 | 73 achados em 39 revisões |
| Achados depois do merge, por PR | — | `unavailable`: cada revisão cobre uma faixa de commits; falta o achado apontar o PR |
| Specs `defect` | store, todo o histórico | 267, 252 `done` |
| Specs `defect` por PR que causou | — | `unavailable`: a spec não tem campo que aponte a spec ou o PR causador |

Os 34% são um piso: o denominador inclui PRs que ninguém revisou além do verifier. Os
defeitos foram procurados por sondas que o condutor pediu, caso a caso, e não por um
procedimento fixo.

### Por superfície do PR

Superfície do diff do merge, sem testes, espelhos do deploy e `changelog.d/`. `grant`:
`.claude/settings*.json` ou linha alterada de `allowed-tools`, `tools`, `disallowedTools` ou
`permission` em `quenching/` ou `.claude/`. `hook`: `hooks/`, `githooks/` ou
`integrations/`. `executável`: `.py`, `.ts`, `.js`, `.sh`, `.yml`, `.yaml`.

| Superfície | Com defeito depois do PASS | Sem |
| --- | --- | --- |
| Toca grant ou hook (todos também executáveis) | 2 | 4 |
| Só executável | 48 | 85 |
| Nenhuma das três | 0 | 9 |
| Total | 50 | 98 |
| Linhas alteradas: 1º quartil, mediana, 3º quartil | 138, 244, 481 | 26, 82, 216 |

Para a D1 da 2904: "toca grant, hook ou executável" pega os 50 casos, mas também 89 dos 98
sem defeito, ou seja, quase não filtra neste repositório. O tamanho do diff separa mais.
"Sem" quer dizer sem devolução registrada, não sem defeito.

## Documentação

| Sinal | Definição | Fonte e período | Valor |
| --- | --- | --- | --- |
| Mudou `/docs/` | Specs `done` com merge `Merge pull request` cujo diff toca `docs/` | store e git, todo o histórico com esse merge | 617 de 1.375 (45%) |
| Doc novo citado depois | Entre as que criaram um doc (fora `index.md`, `glossary.md`, `AGENTS.md`), as com o caminho citado em spec de id maior | idem | 26 de 34 |
| Specs seguintes que usaram o que foi escrito | — | — | `unavailable`: citar não é usar; falta registrar quais docs a construção leu e aplicou |

## Modelo mais fraco (**local**)

Modelo é o alias gravado na sessão do runner (`sonnet`, `opus`); a transcrição não guarda a
versão. Período: 2026-11-04 a 2026-12-23.

| Sinal | Definição | `sonnet` | `opus` |
| --- | --- | --- | --- |
| Aprovação na primeira | Primeiro veredito do `spec-verifier` por spec, entre specs cujo primeiro runner usou o modelo | 228 de 268 (85%) | 27 de 39 (69%) |
| Tokens por tarefa feita: mediana (quartis) | Todos os tokens das sessões de runner da spec, leitura de cache incluída, sobre as tarefas `[x]` | 1,95 mi (1,38 a 2,61), n=265 | 2,02 mi (1,65 a 2,99), n=42 |
| Custo em dinheiro por tarefa | — | `unavailable` | `unavailable` |

- As duas colunas não se comparam como modelos: `opus` recebe as specs mais difíceis.
- O verifier confere estado e gate, não correção; a linha de 34% acima é o que passa por ele.
- Para o custo faltam o preço por sessão (a coluna de custo das sessões de runner não traz valor) e a versão do modelo.
  O registro `buildCost` está `unavailable` nas 992 specs que o têm.
- `run.verifier` no store é o **último** veredito (837 `pass`, 18 `fail`, 84 `not-run`), não
  o primeiro; por isso a primeira linha sai das transcrições.

## O que o histórico não responde

Quanto do piso de qualidade o fluxo segura quando o modelo cai. Isso pede as mesmas specs
construídas pelos dois modelos, repetidas, com checagens que o agente não vê: um experimento
pago, que só roda em spec própria.
