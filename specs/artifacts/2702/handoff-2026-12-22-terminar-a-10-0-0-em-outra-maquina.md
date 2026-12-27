# Handoff — terminar a 10.0.0 em outra máquina

## Handoff Confidence
High: branches, PRs, reservas e store foram conferidos no `origin` logo antes de escrever este texto. O único ponto em aberto de projeto é a rota restante da 2755 (item 3 de Next Actions).

## Objective
Seguir o `/quenching-specs autopilot --until-dry` (sem teto de lançamentos, até 5 workers) e publicar a **10.0.0** do quenching com o épico 2702 inteiro.

## Last Request
"Pare os trabalhos onde for seguro e eficiente, e monte um handoff para seguirmos os trabalhos em outra maquina"
Status: Answered

Pedidos do humano ainda em vigor:
- "/quenching-specs autopilot --until-dry sem teto e com até 5 workers"
- "Faça um release, quando possível, de uma versão do quenching que traga o épico 2702 inteiro, incluindo a #2701, a #2739 e a #2699"
- "Seguir com 10.0.0"

## Current Status
**Funciona:** `develop` em 1beccda50, com CI verde nos PRs merged hoje: 2699, 2710, 2713, 2718, 2722, 2734, 2737, 2739, 2740 e 2741.

**Pela metade, tudo no `origin`:**

| Spec | Branch e sha | Estado |
| --- | --- | --- |
| 2701 | `plan/2701-release-por-estagios`, 42cd28777, PR #1217 | 13/13; gate completo exit 0 nesse sha; o registro `run` ainda diz `verifier: fail`, do 1º veredito |
| 2755 | `plan/2755-rollback-e-trailer-herdado`, b2f1261d6, sem PR | 5/5; último gate verde (completo) em c7f8c3d8e, antes de trazer a develop com a 2739; uma rota de perda ainda aberta |
| 2762 | `plan/2762-window-check-nao-julgavel`, e88f80f86, sem PR | 1/1; nenhum gate completo terminou; os testes de janela e de merge passaram antes do commit |

As três estavam em dia com a `develop` ao parar. Reservas liberadas, stash vazio.

**Quebrado:** nada em `develop`. Os defeitos conhecidos estão em 2764 e 2765, e em 2755 e 2762 até o merge delas.

## Decisions
- **Versão 10.0.0 e plano inteiro do `/release` já confirmados pelo humano.** Não perguntar de novo. O motivo do major: saem `cq portal add|list|info|recent|remove|bench` e `serve --sessions|--chat`. Qualquer vermelho para antes do bump.
- **O release espera 2701, 2755 e 2762**, mais a revisão das três. Motivo de incluir as duas últimas: perda de conteúdo em silêncio e janela que responde livre sem julgar são defeitos do que o release anuncia.
- **2ª verificação da 2701:** um novo FAIL vai ao humano, sem outro re-spawn. O grant `Bash`/`Write` do roteador git está resolvido por transcrição no Design da 2702.
- **2764 e 2765 não seguram o release** (o reviewer as julgou não bloqueadoras); entram no changelog como limites conhecidos, com os dois limites da 2762.
- **2708 só depois da 10.0.0**, para não mudar a convenção de branch no meio dela. O humano já decidiu que este repositório a adota.
- **Épico 2746 (2747 a 2752, aprovadas) só depois da 10.0.0:** mexe no catálogo do MCP.
- **Não ligar `promotion: selective` em nenhum alvo** antes do merge da 2755.
- Todas, com a evidência, estão no `## Design` dos épicos 2702 e 2738.

## Completed Work
- PRs merged nesta sessão: #1210, #1212, #1213, #1214, #1215, #1216, #1218, #1219 e #1200. O #1211 já estava merged.
- Épicos 2735 e 2724 fechados. 2725 e 2736 descartadas como absorvidas.
- Revisão pré-release, parte 1 (#1200, #1213, #1215, #1216, #1218, #1219): segurança sem achado; dois defeitos não bloqueadores, 2764 e 2765.
- Registro das rodadas: artefato `rounds-2026-12-21.md` da spec 2702.

## Open Work
- 2701, 2755 e 2762, como na tabela acima. Os worktrees e os logs de gate delas ficaram na máquina antiga e não são necessários.
- **De outras sessões do humano, não tocar:** 2753, 2756 e 2758 tinham reserva viva. A branch da 2756 não estava no `origin`.
- Só na máquina antiga: `site/` e `site-source/` (do humano) e nove branches antigas com commits locais.

## Validation Evidence
- 2701: `QUENCHING_FULL_GATE=1 bash scripts/verify_repo.sh` em 42cd28777, exit 0, 6119 passaram. Não rodaram os testes do opencode-guard (sem `node_modules`) nem os de carga da superfície.
- 2755 e 2762: gate final encerrado no meio da suíte, sem resultado.
- O CI do #1217 estava pendente ao escrever.
- **Não rodou desde o pedido de release:** o gate com `QUENCHING_FUNCTIONAL=1` e o `components bench` que o `/release` exige.
- Teste instável, causa não achada: `test_a_recorded_prefix_that_runs_here_does_not_warn` (test_deploy.py) falhou uma vez sob carga alta. Se falhar no gate do release, investigar antes do bump.

## Blockers
Nenhum que dependa do humano agora. Volta a ele: 2º FAIL da 2701; correção da rota da 2755 que passe de um ajuste pequeno; qualquer vermelho no release.

## Next Actions
1. **Preparar a máquina.** Clonar o repositório e seguir `docs/how-to/set-up-a-machine-for-the-test-suite.md`. Depois: `uv sync --all-groups`; `git config core.hooksPath scripts/githooks`; `gh auth status`; e-mail do git entre os aceitos em `shared.gitIdentity` de `.agents/quenching.json`; `npm ci` em `integrations/opencode-guard`, para o gate rodar os testes dele; `claude` no PATH, que o gate do release exige. O `/release` precisa de um worktree com a `main` em checkout. A denylist pessoal do leak gate mora na configuração de usuário do quenching: copiar em privado. Fechar com `.agents/quenching/bin/cq git preflight --probe-claims --json`.
2. **2701:** esperar o CI do #1217, rodar o `quenching-spec-verifier` (opus) em 42cd28777, com as cinco perguntas do 1º veredito e foco nas correções do `release status` e do `cq git inventory`. PASS → merge e `reconcile`.
3. **2755:** antes do gate, resolver a rota aberta (`## Discoveries`, 1ª linha): a 20 leva parte da 10 com `cherry-pick -x` e o commit da 20 chega à primária por merge; a 10 some das listas sem o conteúdo. Recomendação já gravada na 2738: task nova na própria 2755, recusando em caso de dúvida. Depois gate, conclude, verifier (opus) e merge.
4. **2762:** trazer a `develop`, rodar o gate, tirar do `## Outcome` a frase "O gate final ainda não rodou", abrir o PR, verifier e merge. Pode correr em paralelo com a 3; com vários gates ao mesmo tempo, usar `QUENCHING_TEST_SLOT_TIMEOUT=1800`, porque sem slot livre o gate sai 1 sem rodar teste.
5. **Documentar a 2762** em `docs/standards/git/branching.md` §The release window (formas aceitas de `--base`, o que retém por não ser julgável), já com a 2701 merged.
6. **Revisão pré-release, parte 2:** `quenching-spec-reviewer` (opus) sobre 2701, 2755 e 2762 em conjunto. Achado bloqueador segura o release.
7. **Fechar os épicos** 2702 e, quando a 2708 permitir, 2738.
8. **`/release` 10.0.0.** Regerar a entrada com `cq git release draft 10.0.0 --since 9.0.0 --to origin/develop`. Ela abre com **Removido** (os comandos do portal antigo), descreve a promoção seletiva como ela sai (recusa spec com revert; as linhas da 2729 e da 2732 estão superadas) e cita os limites conhecidos de 2764, 2765 e 2762.
9. **Depois do release, seguir o autopilot:** 2708; épico 2746; e as soltas 2742, 2743, 2745, 2754, 2763, 2764, 2765 e 2766. A 2744 precisa do humano (paleta e revisão das capturas). Terminar com o gate completo e o relatório final do autopilot.

## Facts
- branch: `develop` (1beccda50), igual ao `origin`
- spec: nenhuma dona da branch; o handoff fica na 2702
- arquivos editados e commits do condutor: nenhum; todo o código veio dos workers
- não rastreados no checkout antigo: `site/`, `site-source/`
