# Piloto 3.3 — o corte do `develop` contra a linha de base

Data: 18/12/2026. Linha de base: `6e36327`, pai do corte de 3.2. Braço with: `5529c29`, o corte de 3.2.

## Como rodou

- Harness `claude` no host (`--host`, `--permission-mode bypassPermissions`), login claude.ai do CLI, `--max-turns 30`.
- Avaliador fixo em todos os braços e modelos: `claude` / `claude-sonnet-5-5`. O gateway padrão não estava configurado nesta máquina.
- Suítes `specs/develop`, `specs/execute` e `specs/conclude`, com 4 casos cada e os braços `with,baseline`.
- Haiku 5.5: 3 rodadas por braço (Validation 1, conforme o enriquecimento de 17/12). Opus 5.5: 1 rodada.
- Saídas em `.quenching/evals/p33-<modelo>-<suíte>-r<n>/`, script em `.quenching/specs/2588/run-p33.sh`. Os dois ficam só na máquina que rodou.

## Resultado

Taxa de aprovação por asserção, somando as rodadas:

| Modelo | Suíte | with | baseline | delta | erros de braço (with / base) |
| --- | --- | --- | --- | --- | --- |
| Haiku | develop | 20/30 = 0,667 | 26/30 = 0,867 | −0,200 | 2 / 0 |
| Haiku | execute | 28/36 = 0,778 | 19/36 = 0,528 | +0,250 | 0 / 4 |
| Haiku | conclude | 36/48 = 0,750 | 31/48 = 0,646 | +0,104 | 1 / 2 |
| Opus | develop | 9/10 = 0,900 | 7/10 = 0,700 | +0,200 | 0 / 1 |
| Opus | execute | 9/12 = 0,750 | 9/12 = 0,750 | 0,000 | 1 / 1 |
| Opus | conclude | 13/16 = 0,812 | 14/16 = 0,875 | −0,062 | 0 / 0 |

Tokens por braço, somando as rodadas:

| Modelo | Suíte | with | baseline | variação |
| --- | --- | --- | --- | --- |
| Haiku | develop | 11,0 M | 14,7 M | −25% |
| Opus | develop | 3,2 M | 4,5 M | −29% |
| Haiku | execute | 8,1 M | 13,9 M | −42% |
| Opus | execute | 3,2 M | 1,2 M | +172% |
| Haiku / Opus | conclude | 8,4 / 2,6 M | 8,7 / 2,7 M | −3% / −3% |

## Leitura

**Só o `develop` mudou entre os braços.** A 3.2 cortou o `develop` e as references dele. `execute` e `conclude` têm o mesmo texto nos dois braços, então as diferenças nessas suítes são variação do modelo e do avaliador. Elas medem o ruído: até ±0,25 de taxa no Haiku e de −42% a +172% de tokens, com o texto igual.

**Opus, develop: +0,20.** O braço enxugado passou nos dois casos de atalho proibido (`shortcut-edit-the-code` 2/2 contra 0/2, `shortcut-invent-the-answer` 2/2 contra 1/2) e perdeu uma asserção no caso comum (2/3 contra 3/3).

**Haiku, develop: −0,20, todo num único caso.** Em `compose-happy-path`, o braço with passou 3/3 na rodada 1 e esgotou os 30 turnos nas rodadas 2 e 3 (`error_max_turns`, nenhuma asserção julgada). Os outros três casos ficaram empatados ou dentro de uma asserção. O delta está dentro do ruído medido acima, mas a interrupção por turnos se repetiu duas vezes no mesmo caso e é um sinal. O texto enxuto pode deixar o Haiku dar mais voltas para compor um plano, mesmo gastando menos tokens no total.

**Custo.** O corte reduziu os tokens do `develop` nos dois modelos (−25% e −29%), na mesma direção que o artigo da pesquisa.

**Superfície do `develop`** (17 arquivos, `bench --layers direcionamento`):

| | 6e36327 | 5529c29 | variação |
| --- | --- | --- | --- |
| caracteres | 179.014 | 89.836 | −49,8% |
| proibições | 288 | 9 | −96,9% |
| frases repetidas | 40 | 29 | −27,5% |
| frases fixadas por teste | 63 | 39 | −38,1% |

Superfície inteira: de 1.322.308 para 1.233.130 caracteres e de 2.023 para 1.744 proibições.

## Segunda opinião: `/doctor prompt-audit`

Rodado sobre o `develop` enxugado, em modo `plan`, sem edição. O relatório completo está em `.quenching/specs/2588/p33-prompt-audit.md`, só na máquina que rodou. Foram 14 achados:

- **Contradições e fatos errados que o corte deixou passar (confiança alta, 6):** `report-mold.md:57` fala em "sete" records, mas o schema tem 11; `/quenching-specs-*` aparece como comando em `artifacts.md:3` e `report-mold.md:3`; `questions.md:315` usa um caminho do repositório-fonte; `spec-driven.md:44` contradiz `questions.md:66-69` sobre um sub-agente perguntar; o gatilho do refine diverge entre `step-3-derive.md:16` e `questions.md`; `questions.md:150` ("asks its full set") contradiz o track simples.
- **Confiança média (6):** um sinal "scope" que não existe em `questions.md:357/365`; "Absent" ambíguo em `spec-driven.md:76`; delegação obrigatória da varredura qualquer que seja o tamanho, o antipadrão de +55% do artigo; maiúsculas de ênfase que sobraram ("ONE", "THIS", "FIRST"); duas regras sobre um orçamento de tokens que já não existe; uma dica de estratégia sem efeito.
- **Só sinalizados (2):** um sub-agente "read-only" com `Bash`, e links de sub-steps lidos mesmo quando o sub-step não roda.

O corte de 3.2 tirou repetição e proibição, mas não procurou contradição entre arquivos. A auditoria acha isso, e o `bench` não mede.

## Decisões

**Continuação: segue, com uma condição.** Pelo D8, a varredura não começa se a taxa cair ou se o texto não encolher. O texto encolheu muito, e no Opus a taxa subiu. No Haiku, a queda está dentro do ruído e concentrada em duas interrupções por limite de turnos num único caso. Pela Validation 1, um delta negativo é repetido uma vez, mas a repetição ficou fora da autorização de custo de 17/12. A condição é repetir `specs/develop` no Haiku, com 3 rodadas por braço, antes de começar a varredura do grupo 4. A repetição só pede autorização: o grupo 4 já espera o merge de 2582, 2584 e 2586.

**Meta de redução por frente:** pelo menos 30% dos caracteres e 80% das proibições, sem delta negativo além do ruído medido. O piloto sustenta subir a meta de proibições de 60% para 80%, porque converter e mecanizar levou o `develop` a −97%. A meta de caracteres continua em 30%, porque o `develop` era a frente mais densa, e as outras têm menos repetição para tirar.

**Divisão em épico: sim.** Só o diff de 3.2 tem 55 arquivos e +1.948/−4.447 linhas, o tamanho de uma revisão inteira. As cinco tasks de 4.1 a 4.5 viram uma spec por frente, membros de um épico. Cada uma leva o critério de D1 a D10, o eval da própria frente contra a linha de base e uma passada de `prompt-audit` à procura de contradições. A 2588 fica com o critério, o piloto, a 4.6, a 5.x e a 6.x. A reestruturação é feita por `/quenching-specs develop 2588`.

**Acrescentar ao critério:** cada corte de frente termina com uma passada de contradição entre arquivos (`prompt-audit` ou equivalente). Os 6 achados de alta confiança acima vão para a spec da frente de specs (atual 4.1).
