---
type: project
title: Linha de base das quatro promessas
description: O que o histórico permite medir de consistência, assertividade, documentação e piso com modelo mais fraco, em 2026-12-23
resource: docs/**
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

O script é de uso único e é um artefato da spec 2903, não um arquivo do repositório. Rode de
um checkout deste repositório:

```bash
cq specs artifact read 2903 --name promises_baseline.py --out <arquivo>.py
python3 <arquivo>.py --store 40c952172ad4 --code a4ed91451fde --until 2026-12-24T01:20:00Z \
  --rounds <checkout primário>/.quenching/autopilot --db <opencode.db>
```

O que se reproduz:

- **Na máquina que mediu**, com os três cortes acima, saem os mesmos números enquanto o git
  local guardar o commit do store e os dois arquivos locais existirem. `--until` ignora o que o
  banco recebeu depois.
- **Em outro clone** não saem necessariamente. O histórico da branch `quenching` é reescrito a
  cada push, então `40c952172ad4` não existe lá; com `--store origin/quenching`, o que vem do
  store muda conforme as specs mudam, inclusive as contagens que ligam spec a PR (docs,
  superfície e tamanho). Só `--code` é um commit estável.
- `--rounds` e `--db` só existem na máquina que rodou as rodadas. Sem eles, os sinais marcados
  **local** não podem ser conferidos.

Quais linhas dos `rounds.md` contam como defeito foi classificado à mão; a lista está no script
(`HELD`, `REVIEWS`), com arquivo e linha. A lista vai até a 2901; a 2899 e a 2903, devolvidas
depois do corte, ficam de fora.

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
| Specs com defeito depois do PASS (**local**) | `rounds.md` de 2026-12-22 e 2026-12-23; denominador: specs com PASS nas transcrições de 2026-12-22 até o corte | **60 de 148 specs (41%)**, em 82 linhas de devolução |
| Achados da revisão de correção depois do merge (**local**) | `rounds.md`, 2026-11-24 a 2026-12-23 | 73 achados em 39 revisões |
| Achados depois do merge, por PR | — | `unavailable`: cada revisão cobre uma faixa de commits; falta o achado apontar o PR |
| Specs `defect` | store, todo o histórico | 267, 252 `done` |
| Specs `defect` por PR que causou | — | `unavailable`: a spec não tem campo que aponte a spec ou o PR causador |

Os 41% são um piso: o denominador inclui PRs que ninguém revisou além do verifier. Os
defeitos foram procurados por sondas que o condutor pediu, caso a caso, e não por um
procedimento fixo.

### Por superfície do PR

Superfície do diff do merge, sem testes, espelhos do deploy e `changelog.d/`. `grant`:
`.claude/settings*.json` ou linha alterada de `allowed-tools`, `tools`, `disallowedTools` ou
`permission` em `quenching/` ou `.claude/`. `hook`: `hooks/`, `githooks/` ou
`integrations/`. `executável`: `.py`, `.ts`, `.js`, `.sh`, `.yml`, `.yaml`.

| Superfície | Com defeito depois do PASS | Sem |
| --- | --- | --- |
| Toca grant ou hook (todos também executáveis) | 3 | 3 |
| Só executável | 56 | 77 |
| Nenhuma das três | 1 | 8 |
| Total | 60 | 88 |
| Linhas alteradas: 1º quartil, mediana, 3º quartil | 136, 236, 458 | 23, 80, 163 |

"Sem" quer dizer sem devolução registrada, não sem defeito.

### Para a D1 da 2904: corte por linhas alteradas

Das 148 specs com PASS, quantas cada corte escolheria para revisão e quantas das 60 com defeito
ele pegaria. Linhas do merge final, já com as correções, sem testes, espelhos e `changelog.d/`.

| Corte (linhas ≥) | Specs escolhidas | Com defeito pegas |
| --- | --- | --- |
| 50 | 110 (74%) | 55 de 60 (92%) |
| 100 | 87 (59%) | 50 de 60 (83%) |
| 150 | 66 (45%) | 42 de 60 (70%) |
| 200 | 54 (36%) | 35 de 60 (58%) |
| 300 | 40 (27%) | 26 de 60 (43%) |

"Toca grant, hook ou executável" pega 59 das 60, mas escolhe também 80 das 88 sem defeito:
quase não filtra neste repositório. O tamanho separa mais. O tamanho medido inclui o que a
correção do próprio defeito acrescentou, então a separação real antes da revisão é um pouco
menor.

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
| Tokens por tarefa feita: mediana (quartis) | Todos os tokens das sessões de runner da spec, leitura de cache incluída, sobre as tarefas `[x]` | 1,95 mi (1,38 a 2,57), n=265 | 2,02 mi (1,65 a 2,99), n=42 |
| Custo em dinheiro por tarefa | — | `unavailable` | `unavailable` |

- As duas colunas não se comparam como modelos: a escolha do modelo não foi aleatória.
- Aprovação do verifier não é ausência de defeito: ver os 41% em Assertividade.
- Para o custo faltam o preço por sessão (a coluna de custo das sessões de runner não traz valor) e a versão do modelo.
  O registro `buildCost` está `unavailable` nas 992 specs que o têm.
- `run.verifier` no store é o **último** veredito (837 `pass`, 18 `fail`, 84 `not-run`), não
  o primeiro; por isso a primeira linha sai das transcrições.

## O que o histórico não responde

Quanto do piso de qualidade o fluxo segura quando o modelo cai. Isso pede as mesmas specs
construídas pelos dois modelos, repetidas, com checagens que o agente não vê: um experimento
pago, que só roda em spec própria.
