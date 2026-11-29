---
type: decision
title: Custo de repassar resultado de worker por texto, contra repasse por referência
description: Medição, sobre 28 transcrições de orchestrator, de quanto relatório de worker entra no contexto do orchestrator e quanto dele é redigitado nos prompts seguintes; a recomendação de não construir o repasse por referência
resource: quenching/agents/spec-orchestrator.md
tags: [decision, cost, measured, specs, orchestrator]
timestamp: 2026-11-29
audience: both
authority: current
source: spec 586
maintainer: quenching
---

# Custo de repassar resultado de worker por texto, contra repasse por referência

No oh-my-opencode-slim, o orchestrator entrega ao sintetizador só os ids de sessão dos workers e o
harness anexa as respostas armazenadas, então nenhum texto é redigitado (relatório da spec 2147,
achado 3, tirado de resumos e não do código do slim). O `spec-orchestrator` do quenching recebe o
relatório fixo de cada worker e escreve o prompt do próximo: o re-spawn depois de um FAIL leva a
evidência do verifier, e o prompt do verifier leva o `GATE_EXIT:` do runner como alegação. Esta
decisão mede quanto desse texto é copiado e quanto um repasse por referência economizaria.

## Medição

Fonte: as transcrições de sub-agente do Claude Code (`~/.claude/projects/*/*/subagents/`) cujo
`agentType` termina em `orchestrator` e que começaram antes de 2026-11-29T00:00Z: 28 transcrições,
de 2026-10-26 a 2026-11-20, neste repositório e em repositórios-alvo. Unidade: caracteres; tokens
estimados a 4 caracteres por token. Um caractere de prompt conta como **copiado** quando cai numa
janela de 50 caracteres (espaços normalizados) que já apareceu num relatório de worker anterior do
mesmo orchestrator.

Reprodução (o script é o artefato `medir-repasse` da spec 586):

```bash
cq specs artifact read --spec 586 --name medir-repasse --out medir-repasse.py
python3 -I medir-repasse.py --until 2026-11-29T00:00:00Z
```

| Chave impressa (`totals`) | Valor |
| --- | --- |
| `spawns` (prompts de delegação) | 262 |
| `prompt_chars` | 370780 |
| `copied_chars` | 6465 |
| `prompts_with_copy` | 36 |
| `reports` | 262 |
| `report_chars` (relatório do worker, sem o preâmbulo do harness) | 319809 |
| `wrapper_chars` (preâmbulo do harness) | 14319 |
| `all_result_chars` (todo resultado de ferramenta do orchestrator) | 733200 |

Por tipo de worker (linhas `agent` do mesmo comando):

| Worker | Prompts | `copied_chars` | Relatórios | `report_chars` | Maior relatório |
| --- | --- | --- | --- | --- | --- |
| spec-runner | 176 | 2483 | 176 | 219587 | 4613 |
| spec-verifier | 70 | 3982 | 70 | 84812 | 2815 |
| git-steward | 16 | 0 | 16 | 15410 | 971 |

## Leitura

- **A cópia é 1,7% dos prompts** (6465 de 370780 caracteres): cerca de 231 caracteres, ou 58
  tokens, por orchestrator. Somada nas 28 rodadas, dá cerca de 1,6k tokens.
- **Parte da cópia já é referência.** A leitura dos trechos copiados (2026-11-29, mesma janela de
  50 caracteres) mostra o que foi copiado: o caminho do worktree (`WORKTREE:`), a url do PR, os nomes de teste da alegação de
  gate, a linha `CODEX:` e, nos re-spawns, a evidência curta do verifier. Caminho e url são ids;
  trocar por outro id não economiza nada. O que um repasse por referência evitaria fica abaixo de
  6465 caracteres.
- **O relatório entra uma vez e é o maior custo**: 319809 caracteres, 43,6% de todo resultado de
  ferramenta do orchestrator, cerca de 1221 por relatório. Um repasse por referência não o remove:
  o orchestrator precisa de `STATE`, `SHAS`, `PR` e `GATE` para decidir o próximo passo, e o teto
  da spec 1741 já limita o relatório.
- **O Agent do Claude Code recebe só texto.** As chamadas medidas levam `description`,
  `subagent_type`, `model` e `prompt`; não há campo para anexar a resposta guardada de outro agente,
  então o mecanismo do slim não existe neste harness sem uma camada própria (artefato escrito pelo
  worker e lido pelo próximo).

## Recomendação

Não construir o repasse por referência. O ganho máximo é menos de 6465 caracteres em 28 rodadas
(menos de 1,6k tokens), e a camada custaria um artefato por worker, uma leitura a mais por prompt e
regras novas no orchestrator, contra a orientação de não inflar o projeto com camadas de pouco
retorno. Se a economia de contexto do orchestrator voltar a ser frente, o alvo medido é o
relatório (`report_chars`), não a cópia.

## Limites

- As transcrições ficam nesta máquina; a reprodução exige o mesmo `~/.claude/projects`, e o corte
  `--until` mantém os números fixos.
- Orchestrators rodados no OpenCode não entram: o script lê só o formato do Claude Code.
- A janela de 50 caracteres pode deixar de contar uma cópia reformatada e contar uma coincidência
  longa de vocabulário; a leitura dos trechos copiados mostra que o total é dominado por ids.
- O mecanismo do slim vem de resumos, não do código dele; esta decisão não depende dele, porque
  mede o lado do quenching.
