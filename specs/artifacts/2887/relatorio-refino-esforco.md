# Refino da estimativa de esforço com um projeto produtivo

Dados até 2026-12-23. P0 é o próprio quenching (specs já medidas). P1 é um projeto produtivo de dados.

## 1. Conclusão

- **Tempo do agente:** manter o método. Nenhum candidato atingiu os 10 pontos exigidos.
- **Prazo:** depois de iniciada, a spec sai rápido (85% em até 1 dia). O que alonga é o problema voltar: 27% geram outra spec; na complexidade alta, 55%.
- **Proposta inicial, conservadora:** reservar 7, 14 ou 21 dias para o problema, conforme a complexidade.
- **Atenção humana:** partir de um padrão por complexidade, nunca de zero. São estimativas do agente, ainda sem confirmação de uma pessoa.
- **Falta registrar** de qual spec cada volta nasceu, e por quê.

## 2. Tempo do agente

| Projeto | Método | Casos avaliados | Dentro de 2x | p85 cobre |
|---|---|---|---|---|
| P0 (265 medidas, p50 14,4 e p85 49,2 min) | atual | 101 | 49% | 89% |
| P0 | regressão pelo nº de tasks | 101 | 50% | 72% |
| P1 (293 medidas, p50 32,7 e p85 112,1 min) | atual | 141 | 50% | 75% |
| P1 | regressão pelo nº de tasks | 141 | 55% | 82% |

- **Histórico de P0 usado em P1:** erra para baixo. O real foi 1,76 vez o p50 previsto e o p85 cobriu 67% (104 casos). Com histórico próprio, 1,30 vez e 80%.
- **Quantas specs próprias bastam:** com 10, o p85 já cobre 86%. O acerto dentro de 2x oscila de 38% a 52% entre 10 e 100 specs, sem tendência clara.
- **O que explica o tempo antes de começar (293 casos):** o número de tasks, 21% da variação. A complexidade explica 6% e nada acrescenta às tasks; tema, 4%; tipo, 1%.
- **Ferramenta e teste (312 specs):** 76% do tempo ativo é ferramenta rodando; cerca de 16% é teste, gate ou deploy.

## 3. Prazo da spec e prazo do problema (P1)

**Spec.** Em 529 specs com execução, contando as abertas, 85% saíram em até 1 dia do início e 90% em até 2. Contando da captura, 26% seguem abertas após 7 dias e 25% após 30. Das 255 abertas, 215 não têm sinal de execução.

**Problema.** É a spec inicial mais as que corrigem, mudam a regra ou continuam o trabalho, cada uma criada até 14 dias após a entrega anterior. O relógio começa na execução.

| Complexidade | Problemas | Geram outra spec | Se geram, p85 em dias | Prazo inicial proposto |
|---|---|---|---|---|
| Baixa | 97 | 14% | 11 | 7 dias |
| Média | 295 | 27% | 7 | 14 dias |
| Alta e muito alta | 42 | 55% | 14 | 21 dias |

- **Teste na metade mais recente (217 problemas):** o prazo proposto cobriu 98% de todos e 14 dos 19 que duraram 5 dias ou mais. O p85 comum cobriu 85% e nenhum dos longos.
- **Ressalva:** a metade antiga dava 3, 7 e 18 dias. Arredondei para semanas inteiras, com folga, depois de ver o resultado; a cobertura precisa ser conferida em dados novos.
- **Custo da folga:** a maioria dos problemas termina no mesmo dia. O número é um teto para combinar prazo, não a duração esperada.
- **Defeito e regra são causas diferentes.** Num tema regulatório com regra em definição (22 problemas), metade gera outra spec, mais por mudança de regra que por defeito. Em CI e deploy, 24% das 59 entregas são correção.

## 4. Atenção humana

**O que o log mostra.** Os 1.608 intervalos somam de 40 h (ler e digitar) a 145 h (teto de 30 min por intervalo); com cortes de 5 e 15 min, 64 h e 109 h. O resultado muda demais com o corte: o log não basta para medir.

**Onde as regras atuais falham.** Em 256 specs sem decisão aberta, 70% tiveram resposta da pessoa a uma decisão. Em 92% das 425 specs com intervalo houve resposta a um resultado, enquanto a regra atual só prevê `review` por arquivos de contrato ou segurança. Essa classe inclui pedidos novos, então 92% é um teto.

**Padrão inicial proposto, em minutos.**

| Complexidade | decide | review | Specs cujo teto no log cabe (decide / review) |
|---|---|---|---|
| Baixa | 15 | 15 | 93% / 93% (69) |
| Média | 15 | 30 | 88% / 94% (308) |
| Alta | 30 | 30 | 92% / 94% (36) |
| Muito alta | 30 | 60 | 91% / 91% (11) |

`act` não tem base: só 13 intervalos no log. O valor proposto é julgamento.

**Texto proposto para a regra:**

> Start from the default of the spec's complexity (`decide`/`review`: low 15/15, medium 15/30, high 30/30, xhigh 30/60) and never go below it. Raise `decide` one band when a business rule is still being defined or another area must answer. Raise `review` one band when the spec has 8 or more tasks, or changes a number reported outside the team. `act` is 0 with no action outside the system, 15 for one, 30 when it depends on another person or on production, 60 when it has a deadline on the same day. The value is a ceiling for one spec: never add the specs of a queue to get a workload.

**Aplicação a 12 specs recentes.** Mediana de 75 min por spec; na soma, decide 315, review 450 e act 225. É estimativa do agente: ninguém confirmou. As 12 foram escolhidas por variedade e pendem para as trabalhosas.

**Por que não somar:** o padrão aplicado às 684 entregas daria 493 h, contra o teto de 145 h do log.

## 5. Mudanças recomendadas, em ordem de ganho

1. **Registrar a origem da volta:** `followsUp: {spec, reason: fix | rule-change | continuation}`, na captura. Toca `specs/schema.py` e o passo de captura.
2. **Mostrar dois prazos em `effort`:** o da spec e o do problema, com chance de voltar e número de casos. Começar por 7, 14 e 21 dias e trocar pelo histórico do projeto. Toca `specs/effort.py`.
3. **Trocar a regra de atenção humana** pelo texto da seção 4. Toca `step-4-compose.md` e `management-model.md`.
4. **Contar as specs abertas no prazo** e separar espera de execução. Toca `specs/forecast.py`.
5. **Perguntar à pessoa no conclude** quantos minutos gastou, em uma linha opcional. Toca `step-4-outcome.md`.

## 6. O que os dados não permitem concluir

- **Se a atenção estimada está certa:** nenhuma pessoa a confirmou. O item 5 resolve.
- **Se os prazos valem em outros projetos:** a recorrência foi medida só em P1.
- **O prazo por épico:** só 8 têm duas ou mais entregas.
- **A recorrência não citada:** em 80 pares ligados só por arquivos, 11% também eram volta. A taxa real é maior. O item 1 resolve.
- **A duração completa:** 42 dos 120 problemas com continuação ainda têm spec aberta.
- **A classificação dos vínculos** foi feita por modelo sobre trechos curtos: 814 pares, com 92% de concordância em 140 repetidos (kappa 0,80).
- **Reuniões e conversas fora do chat** não aparecem em nenhum registro.
