---
type: decision
title: Custo da leitura exploratória do spec-runner, contra um mapa por diretório
description: Medição, sobre 194 transcrições de spec-runner, de quanto contexto vai para leitura exploratória, comparada com o tamanho real dos codemap.md do oh-my-opencode-slim; a recomendação de não construir o mapa por diretório
resource: quenching/agents/spec-runner.md
tags: [decision, cost, measured, specs, spec-runner]
timestamp: 2026-12-23
audience: both
authority: current
source: spec 587
maintainer: quenching
---

# Custo da leitura exploratória do spec-runner, contra um mapa por diretório

O oh-my-opencode-slim mantém um `codemap.md` por diretório (responsabilidade, design, fluxo,
integração) e manda o agente ler `codemap.md` da raiz antes de qualquer tarefa, e o mapa da pasta
antes de trabalhar nela. O quenching orienta o `spec-runner` pelos `files:` e `pattern:` de cada
task, pelo mapa de dependências do `## Design`, por `/docs/index.md` e pelo glossário, sem mapa por
área de código. Esta decisão mede quanto o runner lê para se orientar e se um mapa por diretório
pagaria a própria leitura.

## Fonte primária do slim

Reconferida em 2026-11-29 no repositório `alvinunreal/oh-my-opencode-slim`, `master` em
`45e2de3`: `src/skills/codemap/SKILL.md` se descreve como "Expensive operation", gera os mapas com
sub-agentes por pasta e registra em `AGENTS.md` a ordem de leitura (raiz, depois a pasta). O
tamanho dos mapas publicados, medido com `curl -sfL <raw> | wc -c`:

| Mapa | Caracteres |
| --- | --- |
| `codemap.md` (raiz) | 17870 |
| `src/codemap.md` | 15153 |
| `src/config/codemap.md` | 15513 |
| `src/tools/codemap.md` | 11838 |
| `src/agents/codemap.md` | 10679 |
| `src/cli/codemap.md` | 6924 |
| `src/hooks/codemap.md` | 6342 |

A mediana é 11838 caracteres por mapa. A ordem de leitura recomendada (raiz, `src/` e um
subsistema) custa no mínimo 39365 caracteres antes da primeira linha de código.

## Medição

Fonte: as transcrições de sub-agente do Claude Code (`~/.claude/projects/*/*/subagents/`) cujo
`agentType` termina em `spec-runner` e que começaram antes de 2026-11-29T00:00Z: 194 transcrições,
de 2026-10-26 a 2026-11-20, 30 neste repositório e 164 em repositórios-alvo. Unidade: caracteres
de resultado de ferramenta; tokens estimados a 4 caracteres por token.

- **search**: Grep, Glob, ou Bash que começa por grep/rg/find/ls/tree/fd; **structure** é a parte
  que só lista a árvore.
- **explore**: leitura (Read, ou Bash cat/sed/head/tail/nl/awk/wc) de arquivo do repositório fora
  da superfície instalada que a mesma transcrição nunca edita.
- **teto** (`ceiling_chars`) = `explore_chars` + `search_chars`: o máximo que um mapa evitaria se
  substituísse toda leitura exploratória.

Reprodução (o script é o artefato `medir-exploracao` da spec 587):

```bash
cq specs artifact read --spec 587 --name medir-exploracao --out medir-exploracao.py
python3 -I medir-exploracao.py --until 2026-11-29T00:00:00Z
```

| Chave impressa (`totals`) | Valor |
| --- | --- |
| `all_result_chars` (todo resultado de ferramenta do runner) | 18076785 |
| `code_reads` / `code_chars` | 899 / 5073356 |
| `explore_reads` / `explore_chars` | 383 / 2302763 |
| `search_calls` / `search_chars` | 822 / 1746103 |
| `structure_calls` / `structure_chars` | 137 / 354067 |
| `procedure_reads` / `procedure_chars` | 403 / 2186322 |
| `ceiling_chars` | 4048866 |
| `ceiling_share` | 0.224 |

Por transcrição (`per_run`): mediana de `all_result_chars` 74425; teto mediano 7816, máximo
167989; mediana de 2 diretórios distintos lidos (máximo 24); ponto de equilíbrio mediano
(`breakeven_codemap_chars_median`, teto ÷ diretórios) 5717 caracteres por mapa.

Por repositório (linhas `project`): neste repositório o teto é 545574 de 2510368 caracteres
(21,7%); nos alvos, 3503292 de 15566417 (22,5%).

## Leitura

- **O teto é 22,4% do contexto do runner** (4048866 de 18076785 caracteres, cerca de 1,0M tokens
  em 194 rodadas), mas é teto: inclui a busca por símbolo (`grep` de um nome antes de editar), a
  leitura do teste e do arquivo de `pattern:`, que um mapa de responsabilidade e fluxo não
  substitui. A parte que só lista a árvore, a que um mapa troca diretamente, é 354067 caracteres
  (2,0%).
- **Na rodada mediana o teto não paga um mapa.** O runner mediano lê 2 diretórios e teria no
  máximo 7816 caracteres a evitar, 5717 por diretório. O menor mapa publicado do slim tem 6342
  caracteres, a mediana 11838, e a ordem de leitura recomendada 39365: ler o mapa custaria mais do
  que a exploração inteira que ele poderia evitar, mesmo supondo que evitasse toda.
- **O mapa só compensa na cauda**, nas poucas rodadas com teto de dezenas de milhares de caracteres
  em muitos diretórios; e lá o custo de manter os mapas atualizados (o slim regenera por sub-agente
  cada pasta que mudou) entra também.
- **O quenching já entrega a orientação por task.** O develop declara `files:`, `pattern:` e o mapa
  de dependências, e o papel do runner manda ler só o que a task nomeia; um mapa por diretório seria
  uma segunda fonte, mais genérica, para a mesma pergunta.

## Recomendação

Não construir o mapa por diretório. Na rodada mediana o ganho máximo (7816 caracteres, cerca de 2k
tokens) fica abaixo do custo de ler um único mapa do tamanho dos do slim, e a camada traria geração,
manutenção e regra nova de leitura, contra a orientação de não inflar o projeto com camadas de pouco
retorno. Se a leitura exploratória voltar a ser frente, o alvo medido são as rodadas da cauda e a
precisão dos `files:` e `pattern:` que o develop escreve, não um mapa para todo diretório.

## Remedição de 2026-12-23

A medição acima não se reproduz mais: as transcrições dela saíram da máquina. A spec 2766 refez a
conta com um script que também reconhece o OpenCode, e guardou o script e os totais como artefatos,
para que a perda das transcrições não apague a prova.

```bash
cq specs artifact read --spec 2766 --name medir-exploracao-v2 --out medir-exploracao-v2.py
python3 -I medir-exploracao-v2.py --since 2026-11-29 --until 2026-12-23T00:00:00Z
cq specs artifact read --spec 2766 --name totais-exploracao   # os totais publicados
```

São 296 transcrições de runner, de 2026-12-11 a 2026-12-22, 223 delas do OpenCode: 93 neste
repositório e 203 em repositórios-alvo.

| Chave | Valor |
| --- | --- |
| `all_result_chars` | 64491868 |
| `explore_chars` / `search_chars` | 7932819 / 4560700 |
| `structure_chars` | 1387145 |
| `procedure_chars` | 17332409 |
| `ceiling_chars` / `ceiling_share` | 12493519 / 0.194 |

Na rodada mediana o teto é 16539 caracteres, em 2 diretórios (9379 por diretório), e a parte que só
lista a árvore é 2,2% do total. A recomendação se mantém, com margem menor que a da primeira medida:
um mapa mediano do slim (11838) passa do que há a evitar por diretório, e a ordem de leitura
recomendada (39365) custa mais que o dobro do teto mediano inteiro.

### Grafo de código (SpannerCG, CodeGraph e similares)

Avaliado na spec 2766 e não adotado. A busca por símbolo é 3% do volume de resultados de
ferramenta, até 14% no critério largo. Num
[teste independente](https://max.nardit.com/articles/spannercg-code-graph-claude-code-token-test)
do SpannerCG com o Claude Code, os tokens caíram em 1 de 6 tarefas. O índice reflete o último
commit indexado, não a worktree em edição, que é onde o runner trabalha.

## Limites

- As transcrições ficam nesta máquina; a reprodução exige o mesmo `~/.claude/projects`, e o corte
  `--until` mantém os números fixos.
- Runners rodados no OpenCode não entram na primeira medição; entram na remedição de 2026-12-23.
- A detecção de escrita por Bash (`sed -i`, `>`, `tee`, heredoc Python) é heurística: uma edição não
  detectada conta a leitura como exploratória, o que só eleva o teto.
- Os tamanhos do slim são os de `master` em `45e2de3`; um mapa mais curto baixaria o custo, mas
  abaixo de 5717 caracteres por pasta deixaria de descrever responsabilidade, design, fluxo e
  integração no formato que o próprio slim pede.
