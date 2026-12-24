---
type: project
title: Custo e efeito de cada agente auxiliar
description: Sessões, tokens, USD estimado e o que cada agente mudou no resultado das specs, de 2026-11-24 a 2026-12-23, com uma proposta por agente
resource: docs/**
tags: [measurement, cost, specs]
timestamp: 2026-12-23
audience: both
authority: background
source: spec 2907
maintainer: quenching
---

# Custo e efeito de cada agente auxiliar (2026-12-23)

Retrospectivo, sobre as sessões já gravadas. Não sustenta causa: nenhuma spec foi construída com e
sem um agente. As recomendações são **propostas, não aplicadas**.

## Como repetir

Só na máquina que rodou as rodadas (banco do OpenCode, transcrições do Claude Code e
`.quenching/autopilot`). O script é de uso único, artefato da spec 2907, e reaproveita o da
[linha de base](promises-baseline.md):

```bash
cq specs artifact read 2907 --name agent_yield.py --out <dir>/agent_yield.py
cq specs artifact read 2903 --name promises_baseline.py --out <dir>/promises_baseline.py
python3 <dir>/agent_yield.py --until 2026-12-24T01:20:00Z
```

## Custo

Tokens somam entrada, saída, raciocínio e cache (lido e escrito), do banco do OpenCode. O USD é
preço de lista (`session/pricing.json` de 2026-12-23), calculado das transcrições, que guardam o
modelo exato; "cobertura" é a fração dos tokens que elas alcançam, e abaixo de 100% o USD é um
piso. Não é o que foi cobrado.

| Agente | Sessões | Tokens (mi) | Specs | Tokens por spec, mediana | USD total | USD por spec, mediana | Cobertura do USD |
| --- | --- | --- | --- | --- | --- | --- | --- |
| condutor | 18 | 686 | 358 | 1,89 mi | ≥ 145 | 0,34 | 53% |
| `spec-orchestrator` | 25 | 85 | 34 | 1,39 mi | 48 | 0,83 | 100% |
| `spec-runner` | 363 | 2.383 | 320 | 4,34 mi | 667 | 1,35 | 98% |
| `spec-verifier` | 326 | 368 | 314 | 0,26 mi | 159 | 0,21 | 94% |
| `spec-scout` | 38 | 26 | 34 | 0,18 mi | 22 | 0,12 | 100% |
| `spec-reviewer` | 33 | 73 | 320 | 0,23 mi (média) | ≥ 41 | 0,13 (média) | 64% |

- O custo de uma sessão com várias specs é dividido por igual entre elas. O do revisor não tem spec:
  é o total sobre as 320 specs com runner. O do condutor é o da sessão principal inteira, dividido
  pelas specs dos agentes que ela lançou, e inclui conversa que não é de spec nenhuma.
- **O que faltou:** 10 das 320 specs com runner não têm sessão de verifier (256, 277, 528, 2601, 2613,
  2639, 2892, 2899, 2902 e 2903); 20 das 38 sessões de
  scout são mapeamentos sem spec e ficam fora da coluna por spec; 1 sessão do condutor não tem
  transcrição. Sessões de agentes genéricos (`general`, `explore`) não entram.

## Efeito

| Agente | O que mudou |
| --- | --- |
| `spec-verifier` | 399 PASS e 74 FAIL, em 54 specs. Detalhe abaixo |
| condutor | Segurou depois do PASS 82 vezes, em 60 specs, e cada uma voltou ao runner para corrigir (`rounds.md`) |
| `spec-reviewer` | 73 achados em 39 revisões (8 sem achado); pelas linhas do `rounds.md`, quase todos viraram spec ou correção |
| `spec-scout` | Em 13 relatórios de triagem, 52 specs não saíram como um simples `relevant`: obsoletas, superadas, esperando decisão ou com tasks a corrigir |
| `spec-orchestrator` | Nenhum achado próprio: lança, relança após FAIL e mergeia. Última sessão em 2026-12-22; o condutor passou a lançar runner e verifier direto |
| `spec-runner` | Constrói. É o próprio resultado, e não entra na comparação |

### Os dez checks fixos contra as sondas do condutor

| Origem do FAIL | FAILs | O que acharam |
| --- | --- | --- |
| Um check numerado | 52 | 9 grants: 25 · 10 régua: 14 · 4 escopo: 12 · 8 conclusão: 5 · 2 commits: 4 · 7 histórico: 3 · 5 higiene: 1 (um FAIL pode somar dois) |
| Sonda extra, com os dez em ordem | 17 (9 specs) | Defeito de comportamento reproduzido: vazamento de segredo, perda de trabalho, espera sem limite, spec segurada que é solta |
| Fora dos checks, por processo | 5 | Entrada faltando no prompt, base atrasada, nota |

- Os números por check incluem seis marcas da 2650 (2, 4, 5, 7, 9 e 10) de um audit que não conseguiu
  ler uma branch já apagada: não são falhas observadas.
- Depois de um FAIL, o runner voltou com commits novos em 16 dos 52 de check numerado e em 14 dos 22
  restantes. É um piso: correção feita pelo condutor não aparece.
- **Os defeitos de comportamento saíram das sondas, não dos dez checks.** Os checks auditam o estado
  (tasks, commits, escopo, grants, régua); nenhum lê o código atrás de defeito. Além dos 17 FAILs,
  as 82 devoluções depois do PASS são de PRs que os dez aprovaram.
- Grants e régua, 39 das marcas, são pedidos de autorização ao dono: trabalho útil, mas sai do
  `git_read(verb="audit")`, que é determinístico.
- Três FAILs do check 8 foram retratados ou dados como marcados por engano pelo próprio verifier.
- O custo dos dez checks e o das sondas não se separam: rodam na mesma sessão.

A separação check numerado contra o resto é lida dos relatórios; a lista dos FAILs por sonda e por
processo e a contagem do scout foram classificadas à mão e estão no script.

## Propostas, uma por agente

| Agente | Proposta | Por quê |
| --- | --- | --- |
| `spec-verifier` | **Manter** o agente. Estudar levar os checks de estado para um verbo do `cq` e reservar o agente para julgamento e sondas, com sonda obrigatória pelo corte de 100 linhas da linha de base | Barato por spec (USD 0,21) e é onde os defeitos aparecem, mas pela parte que hoje depende do condutor lembrar de pedir |
| condutor | **Manter** as sondas; escrever como procedimento as que se repetem (segredo na saída, perda de trabalho, comparação com a `develop`) | 60 specs devolvidas; hoje a sonda é pedida caso a caso |
| `spec-reviewer` | **Manter** antes de release | 73 achados por ao menos USD 41 no total |
| `spec-scout` | **Manter**, só em triagem de fila com várias specs ou spec envelhecida | O menor custo da tabela e muda o que entra na rodada |
| `spec-orchestrator` | **Rodar só em alguns casos**. Quais (opinião, sem número que sustente): épico grande em que o contexto do condutor é o limite | Custo por spec acima do verifier sem achado próprio; o fluxo já anda sem ele |
| `spec-runner` | **Manter**. Opinião, sem número que sustente: o custo dele se ataca na leitura e no modelo | É quem constrói, e é o maior gasto |

O que isto não mostra: o efeito preventivo de um agente (o que o runner deixa de errar por saber que
será verificado) e o que aconteceria sem ele.
