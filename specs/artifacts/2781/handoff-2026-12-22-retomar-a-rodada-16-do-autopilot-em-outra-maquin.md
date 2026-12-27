# Handoff — retomar a rodada 16 do autopilot em outra máquina

## Handoff Confidence
High: branches, shas, PRs, claims, worktrees e store foram conferidos contra o `origin` logo antes de escrever, depois de os cinco workers pararem. Único ponto sem diagnóstico: um teste que falhou no gate interrompido da 2708.

## Objective
Seguir o `/quenching-specs autopilot --until-dry` (sem teto de lançamentos, até 5 workers) até a fila secar. A 10.0.0, primeiro objetivo da sessão, já está publicada.

## Last Request
"Pare o autopilot onde for seguro/eficiente. Vamos seguir esses trabalhos em outra maquina"
Status: Answered

Repassado pela sessão ses_d61645efcffdRUBbJ561P8QTD3. Pedido anterior que segue em vigor: "/quenching-specs autopilot --until-dry sem teto e com até 5 workers".

## Current Status
**Funciona:** release 10.0.0 publicado (tag em 711fa1e67, CI verde, back-merge #1229). `develop` em e92d52947, com a 2747 (#1230) e a 2742 (#1231, que levou 2745 e 2767).

**Parado no meio, tudo no `origin`, claims liberados:**

| Spec | Branch e sha enviado | PR | Tasks | Verifier | Gate de fechamento |
| --- | --- | --- | --- | --- | --- |
| 2749 | `plan/2749-mcp-assinaturas-e-sinonimos`, 7591560d8 | nenhum | 5/5 | não rodou | afetado, exit 0 (6238); 5 commits atrás da develop, sem conflito |
| 2772 | `plan/2772-release-status-encerrado-cedo`, 959f8a135 | nenhum | 5/5 | não rodou | não concluído, encerrado no início |
| 2708 | `plan/2708-prefixos-semanticos-de-branch`, 3c13f0480 | #1234 | 7/7 | FAIL em a291dd2 (só o check 9) | não concluído; um teste já tinha falhado |
| 2768 (leva a 2770) | `plan/2768-acquire-retomada-e-bootstrap`, 42907b683 | #1233, RETIDA | 3/4 | checks PASS em c919f33, merge retido | não rodou neste head |
| 2754 | `plan/2754-changelog-nao-roda-a-suite-inteira`, e92d52947 | nenhum | 0/1 | não rodou | não rodou; sem código ainda |

**Quebrado:**
- 2768: os testes novos do symlink falham de propósito nesse head; a correção não foi escrita. A CI do #1233 vai ficar vermelha.
- 2708: um `F` no gate interrompido, sem nome no log. Pode ser da própria spec.
- `cq specs list` pode cair com `KeyError: 'level'` (2782) quando worktrees de versões diferentes dividem o cache; a leitura pelo MCP funciona.

## Decisions
- **2768 não é mergeada até a gravação deixar de seguir symlink.** `_write_bootstrap` (deploy/cli.py:991-993) segue um link commitado pela branch e sobrescreve um arquivo fora do worktree. A execução de comando da branch, achada antes, já foi corrigida em e9c6054.
- **2708, check 9: autorizado** no Design da 2738, só para `commit-msg.py` e os casos dele, porque o hook só ganhou recusas. O humano decidiu que este repositório adota a convenção semântica; os alvos seguem com `plan`. Um 2º FAIL do verifier vai ao humano.
- **2754 antes das outras da fila**, e depois a 2785: juntas barateiam todo fechamento. Hoje uma linha no CHANGELOG faz o gate afetado rodar a suíte inteira, e dois PRs em paralelo sempre conflitam nele.
- **Nenhum épico é fechado pelo autopilot** até o humano responder a 2780. O 2702 foi fechado antes disso.
- **Não ligar `promotion: selective` em nenhum alvo** antes da 2772 e da 2776.
- Pares num worker só, ordem por arquivo e política de autonomia: `## Design` do épico 2781. Do 2746 e do 2738, no Design de cada um.

## Completed Work
- Release 10.0.0: https://github.com/holetz/quenching/releases/tag/10.0.0. Épico 2702 fechado, 8/8.
- Specs novas das revisões e da rodada: 2772 a 2780, 2782 a 2785.
- Registro completo das rodadas 15 e 16: artefato `rounds-2026-12-22.md` das specs 2781 e 2702.

## Open Work
- As cinco specs da tabela.
- Fila do 2781: 2773 (+2775), 2764, 2769, 2779, 2743, 2778, 2782, 2783, 2785; onda 2: 2776 depois da 2764, 2771 depois da 2749 e da 2759, 2763 depois da 2771, 2774 e 2777 depois da 2760, 2784.
- Fila do 2746: 2748, 2751 e 2752 depois da 2749; 2750 por último.
- **De outra sessão do humano, não tocar:** 2759, 2760 (#1232) e o épico 2761. 2628 segue num slot antigo desta máquina.
- Só nesta máquina: os worktrees (slots 4, 5, 6, 7, 10 e `quenching-main`), e cinco branches antigas de specs já arquivadas e lançadas na 9.0.0 com commits que não estão no `origin` (2603, 2625, 2626, 2627, 2629). Não foram examinadas nem são necessárias para retomar.

## Validation Evidence
- `main` em bef880090 mais a entrada do changelog: `QUENCHING_FULL_GATE=1 QUENCHING_FUNCTIONAL=1 bash scripts/verify_repo.sh`, exit 0 (6208).
- 2749: gate afetado exit 0 em 7591560d8.
- Não rodou: gate de fechamento nos heads enviados de 2708, 2754, 2768 e 2772; o gate completo do passo 7 do autopilot; a revisão de correção dos merges desta rodada (#1230 e #1231).

## Blockers
Nenhum para as ações abaixo. Perguntas abertas ao humano, sem parar a fila (épico 2676):
- 2780: o autopilot fecha épico declarado ou só lista? Recomendado: só listar.
- 2765: isentar da janela o PR de back-merge provado? Recomendado: sim, só com a prova.
- 2766: respostas do `cq` acima de 10 mil caracteres curtas por padrão? Recomendado: sim, dizendo o que foi cortado.
- 2675: como cada projeto declara o que a limpeza pode apagar.

## Next Actions
1. **Preparar a máquina:** clonar; `uv sync --all-groups`; `git config core.hooksPath scripts/githooks`; `gh auth status`; e-mail do git entre os de `shared.gitIdentity`; `npm ci` em `integrations/opencode-guard`; `.agents/quenching/bin/cq git preflight --probe-claims --json`. Não há denylist a copiar: foi aposentada em 2026-10-27.
2. **2749** (sonnet): abrir o PR (`conclude` já rodou o gate), verifier, merge com CI verde. Libera 2748, 2751, 2752 e, com a 2759, a 2771.
3. **2754** (sonnet): escrever no Design da 2781 o bullet datado que autoriza a regra do CHANGELOG em `scripts/toolchain/affected.py`, dizendo o que ela deixa de rodar; depois `approved`, a task 1.1, a prova com o arquivo ausente e os tempos antes e depois. Só `test_study_material.py` abre o CHANGELOG real; o leak gate e o `citation-check.sh` rodam em todo escopo.
4. **2772** (opus): gate afetado, PR, verifier com os cinco casos e foco no caso 5 (data de produção falsa), merge.
5. **2708** (opus): achar o teste que falhou, gate verde, push no #1234, 2ª verificação focada em e65573a, merge.
6. **2768** (sonnet): escrever a recusa do symlink (arquivo temporário e `os.replace`), listar em `bootstrapRegenerated` só o que foi gravado, reproduzir ou descartar as outras gravações do acquire (`_clear_bootstrap`, `_move_handoffs`, `_link`), gate, verifier, merge; então arquivar a 2770 como absorvida.
7. **Seguir a fila** na ordem de Open Work, 2785 primeiro. Com vários gates ao mesmo tempo, só um roda por vez: usar `QUENCHING_TEST_SLOT_TIMEOUT=1800` e não lançar workers além do que a fila de gates absorve.
8. **Fechar a rodada:** revisão de correção dos merges, gate completo e o relatório final do autopilot. O 2738 fica com todos os membros terminados quando a 2708 entrar: listar, não fechar, até a resposta da 2780.

## Facts
- branch: `develop`; local em b80980716, `origin` em e92d52947; checkout limpo, stash vazio
- spec: nenhuma dona da branch; o handoff fica na 2781
- arquivos editados pelo condutor: só rascunhos efêmeros em `.quenching/`
- commits do condutor: 711fa1e67 (bump da 10.0.0) e fdfbf91cb (back-merge); o resto veio dos workers
