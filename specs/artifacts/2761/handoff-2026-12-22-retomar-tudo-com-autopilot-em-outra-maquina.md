# Handoff: terminar a 2759 e a 2760 e retomar o autopilot em outra máquina

## Handoff Confidence
High: branches, worktrees, claims e PRs foram conferidos no git e no store em 2026-12-22 às 18:16 (-03). O que cada task fez e a comparação das telas vêm do relatório dos runners e não foram repetidos.

## Objective
Entregar o novo modelo de organização das specs (story, feature, épico, tipo e marcos com datas), do CLI às telas do portal, com o portal fiel, onde possível, à referência visual do dono. Na mesma sessão nova, retomar as specs do autopilot que rodava em paralelo.

## Last Request
"Pare essa aqui também da mesma forma. Vamos seguir tudo em uma nova sessao com autopilot em outra maquina"

Status: Partially answered
Context needed: o handoff do autopilot paralelo: `.agents/quenching/bin/cq specs artifact read --spec 2781 --name handoff-2026-12-22-retomar-a-rodada-16-do-autopilot-em-outra-maquin.md`

## Current Status
**Working:** 2753 (PR #1221), 2756 (#1220), 2758 (#1223), 2744 (#1225) e 2757 (#1226) estão em `develop` e arquivadas. A 10.0.0, publicada às 16:22, leva as quatro primeiras; a 2757 entrou depois dela.
**Not finished:** 2759 e 2760. Nenhuma passou pelo verifier.

| Spec | Branch em `origin` | PR | Tasks | Gate neste SHA |
| --- | --- | --- | --- | --- |
| 2759 | `plan/2759-executar-por-feature-epico-ou-marco` em `af3e607e` | nenhum | 4.1 e 4.3 abertas; 4.2 pronta; 1.1, 2.1 e 3.1 aposentadas | nenhum teste rodou |
| 2760 | `plan/2760-portal-marcos-gantt-selos` em `904808ae` | #1232, aberto | 10/10 | CI `Gate light` verde; gate completo não terminou |

## Decisions
- **Uma sessão só para tudo.** O handoff da 2781 diz para não tocar na 2759, na 2760 e no épico 2761, porque eram de outra sessão. Essa restrição caiu: esta sessão nova conduz as duas filas. Os outros limites daquele handoff continuam valendo, inclusive o merge retido da 2768.
- A invocação do autopilot autoriza merges, menos os da 2759 e da 2760. As specs da outra fila que dependem delas (2771 da 2759; 2774 e 2777 da 2760) esperam o merge do dono.
- O dono delegou a execução autônoma do épico 2761: aprovar como `orchestrator-forced`, construir e concluir sem perguntar, seguindo a recomendação registrada em cada spec.
- Os PRs da 2759 e da 2760 ficam abertos para o dono. Release, promote e deploy não foram autorizados para este épico.
- O squash do #1225 foi escolha do dono só para aquele PR, porque a cor de destaque da referência estava em dois commits. Os demais merges são merge commit. Não apagar o branch `plan/2744-portal-referencia-visual`: os subjects das tasks só resolvem nele.
- O repositório é público: nada da referência entra nele (marca, nomes, dados, capturas ou a cor de destaque), nem em commit intermediário. Valor de teste é inventado. Os tons neutros e de situação são tokens do design da 2744 e podem ficar.
- "Fiel" quer dizer mesma estrutura, ordem de blocos, textos de interface e medidas, com os dados do store. O que o portal não tem como dado fica de fora. "Executar o que está pronto" copia o comando: o portal não inicia processos.
- 2759: épico e marco só pegam specs aprovadas ou em execução, salvo com `--autonomous`. Uma feature ou épico com tasks próprias abertas não é executada pelo conjunto nem aparece em `leftOut`, e as stories que dependem dela ficam `waiting`.
- 2760: "Nova feature" nasce com a primeira story. Um marco sem histórico de previsão, sem story bloqueada e com data futura fica sem selo de situação.

## Completed Work
- Os motivos e as decisões de cada spec estão no próprio registro dela: `## Design`, `## Discoveries` e `## Outcome`.
- Specs capturadas no caminho: 2767, 2769, 2770 e 2771.

## Open Work
- **2759:** o código, os testes e as cópias do deploy da 4.1 estão no commit INCOMPLETE `8660836`, e o texto da 4.3 no commit INCOMPLETE `af3e607`. O teste `DependencyOutsideTheEpic`, da correção em `runset._prs`, nunca rodou.
- **2760, defeito conhecido:** a linha do Portfólio conta stories, mas as ondas que ela abre contam membros.
- **2760, há dado mas não foi construído:** ação "Arquivar"; "Commits" no cartão de números da spec; critérios de aceite como caixas de marcar; tabelas e jobs afetados (o store só tem os caminhos do Impact).
- **2760, sem dado no store, fica de fora:** horizonte, trimestre, PO, Frente, custos, comunicado da onda, notas de entrega, sessões e assistente, congelamento de deploy, limites de coluna, writes não enviadas, cores de time, dono da task e rodapé de workspace. Arrastar barra no Gantt está fora do escopo.
- **2760, comparada com a referência a 1440 px (antes de `904808ae`; nele, só em miniatura):**
  - Com captura e comparadas: Marcos; Gantt por marco, meses, épico e carga; Portfólio por prioridade e por marco; Board por etapa e por marco; Épico; Spec.
  - Com captura e não comparada em separado: `marcos_v02.png`.
  - Sem captura na referência: Gantt e Portfólio por time, Board por feature e por time, diálogos.
  - Não vistos: tema escuro, estado sem marcos, tabela do Gantt aberta, coluna Concluída, faixa de decisão da spec.
  - Diferenças restantes: o Gantt por marco e meses mostra 2 cartões em vez de 3 e uma tabela recolhida a mais; o Portfólio por prioridade mostra 1 indicador em vez de 4 e as colunas de abrir e "Próximo passo" a mais; o Board tem filtros de tag e texto e botões ↑↓ a mais, a coluna "Sem marco" e features como cartões; o Épico tem o link da spec e a caixa de CLI a mais; a Spec tem a aba Desenho a mais, não tem a aba Sessões e o cartão de números difere.

## Validation Evidence
- 2759: a última rodada de testes teve 280 aprovados, antes da correção em `runset._prs`. Gate, Ruff e verifier nunca rodaram.
- 2760: último gate completo verde em `a8214a1`, antes dos ajustes. Em `904808ae`, só o CI. O runner não achou conteúdo da referência nos 14 commits; o verifier ainda não confirmou.
- 2760: os diálogos foram abertos no navegador, mas nunca enviados. As telas não têm teste automático. As leituras levam de 0,6 a 1,3 s com 14 specs e não foram medidas num store grande.

## Blockers
- **Referência visual:** só existe na máquina antiga, em `~/Projects/quenching-epico/.quenching/referencia-portal/` (3,6 MB, ignorada pelo git), a menos que o dono a tenha copiado. Sem ela a 2760 não termina a comparação de telas; o resto dela e a 2759 não dependem disso.

## Next Actions
1. Conferir o checkout: `git fetch origin` e `develop` em `origin/develop`. Se ele estava atrasado, atualizar com `git merge --ff-only origin/develop`; depois disso o MCP `quenching` precisa reconectar para rodar o código novo.
2. Ler o handoff da 2781 (comando em `## Last Request`), preparar a máquina pela ação 1 dele e conferir `cq specs claim list`: às 18:17 não havia claim ativo. Incluir a 2759 e a 2760 na fila dele, no início, junto com a 2749 e a 2754: elas já estão quase prontas e liberam outras.
3. 2759, na raiz do worktree dela: rodar `uv run python -m pytest -q quenching/tests/test_specs_runset.py quenching/tests/test_specs_epics.py` e fechar a 4.1; rodar `uv run python -m pytest -q quenching/tests/test_specs_runset.py` e fechar a 4.3.
4. 2759: mesclar `origin/develop` (o conflito previsto é só o `CHANGELOG.md`, manter os dois lados), rodar `python3 quenching/assets/bin/cq deploy --target . --write`, commitar e concluir com `/quenching-specs conclude 2759 --outcome done autonomous`. Depois, verifier, e PR aberto para o dono.
5. 2760: corrigir a contagem do Portfólio; construir o que tem dado e faltou, ou registrar por que não; revisar o diff das tasks 4.x (o carimbo `reviewed` existe, mas essa revisão não foi feita).
6. 2760: exercitar no navegador os diálogos, o arrastar, a mudança em massa e o tema escuro; "Nova story", "Nova feature" e a mudança de time em massa podem falhar no meio e gravar só parte. Comparar com a referência a 1440 px, pelo caminho absoluto dela.
7. 2760: sincronizar com `develop`, rodar o gate completo, passar pelo verifier com busca por conteúdo da referência em cada commit, e atualizar o corpo do PR #1232, que ainda diz 6/6 tasks.
8. Com a 2759 mesclada pelo dono, "Executar o que está pronto" pode passar de `orchestrate <ids>` para `milestone:<id>`. As duas specs conflitam entre si só no `CHANGELOG.md`.
9. No relatório final, confirmar com o dono a mudança de comportamento da 2759: numa feature, os membros prontos passam a sair na ordem dos itens, não por prioridade.

## Facts
- Branch: `develop`
- Spec: 2761 (épico; indicada na conversa, os fatos não acharam spec atrelada)
- Arquivos editados por esta sessão: nenhum versionado
- Commits: nenhum desta sessão; o squash do PR #1225 é `309ee57a6`
