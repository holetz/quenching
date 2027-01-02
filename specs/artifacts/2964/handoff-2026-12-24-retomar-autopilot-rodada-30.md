# Handoff — autopilot de 2026-12-24, interrompido a pedido do dono

## Handoff Confidence
High: o estado abaixo foi lido do git, dos PRs e do store depois de parar os agentes. O que não foi verificado está dito.

## Objective
Rodar o autopilot das specs do quenching até a fila secar, sem teto de lançamentos e com até 10 agentes em voo (no máximo 8 construindo, conforme a memória), mergeando na `develop` cada spec com PASS do verifier e `Gate light` verde. Secar = uma rodada inteira em que fila, mapa e revisão não geram spec nova.

## Last Request
"Parar os trabalhos e deixar para continuarmos em uma nnova sessao"

Status: Answered

Pedido original da execução: "autopilot até secar sem teto 10 workers". A delegação de merge valia para aquela execução. A nova sessão retoma o autopilot quando o dono o pedir pelo nome; este arquivo é registro, não autorização.

## Current Status
**Working:** 38 specs mergeadas na `develop` (última: 2996, PR #1457, `6f43e28c5`). CI da `develop` verde em `0b6066694`; `6f43e28c5` e `451cf0e0d` ainda rodavam na última leitura. Todas as worktrees limpas, sem stash, tudo enviado. Os agentes foram parados e as reservas da 2991 e da 2995 liberadas.

**Broken (segurança, na `develop`):** um repositório hostil com `.claude/skills` ligado a `../.git` e uma skill chamada `hooks` faz `cq deploy --write` gravar um hook que o git executa. Reproduzido pelo runner da 2990 e de novo pelo verifier dela, na base e na head da 2990 (`DEPLOY D1 … hook True ran True`). O `cq components bridge --write` tem o mesmo defeito na `develop`; a 2990 o corrige, e a 2993 corrige o deploy. Até lá, não rodar esses dois comandos em repositório desconhecido.

## Decisions
- Épico da execução: 2964 (as decisões delegadas estão no `## Design`). O 2965 guarda decisões do dono e fica aberto.
- Segundo FAIL do verifier numa spec vai ao dono, com recomendação; não há terceira volta sem o sim dele.
- Alargar permissão, hook, workflow, `allowed-tools` ou ferramenta de agente, ou escolher entre desenhos do protocolo autônomo, é decisão do dono (2965). Restringir pode.
- 2990: recusa qualquer destino dentro das pastas do git, por identidade (`_in_git_dir`), não adota pasta através de link e não grava sem ter o que copiar.
- 2995: uma só fonte para os arquivos de comunidade; nenhum controle acusa ausente um arquivo que faz o `apply` recusar.
- 2997: reusar a regra de posse de `unique()` (`session/commands/cache.py`, 2982), sem escrever outra; resultado identificado por `tool_use_id`; posições e peso de releitura por transcript; compactação (`isCompactSummary` no Claude, linha `type='compaction'` no OpenCode) fecha as chamadas abertas; `reread` não depende de `--since` (invariante da 2996); sem cópia e sem compactação a saída é idêntica byte a byte.
- 2993: o deploy recusa qualquer destino, chave de manifesto (`.quenching-deploy.json`, `.generated-files.json`) ou link que resolva para dentro das pastas do git, worktree ligada incluída, reusando a regra da 2990; e não apaga quando cópia e fonte são o mesmo arquivo. Os outros links internos mantêm a decisão da 2972.

## Completed Work
Registro passo a passo, só nesta máquina: `.quenching/autopilot/2026-12-24/rounds.md` (anterior: `2026-12-23/rounds.md`). Contadores: 108 lançamentos, 28 retomadas. Épicos 2896, 2910 e 2916 encerrados.

## Open Work
| Spec | Estado | PR e head | Falta |
| --- | --- | --- | --- |
| 2990 | 3/3 tarefas; corrigida depois do 1º FAIL (registro ainda `fail`) | #1454, `b9d26407e`, CI verde, slot 1 | 2ª verificação, interrompida sem veredito; um FAIL aqui vai ao dono |
| 2995 | 3/3 tarefas; corrigida depois do 1º FAIL (registro ainda `fail`) | #1458, `a74fae2dd`, CI rodando, slot 6 | CI verde e 2ª verificação; um FAIL aqui vai ao dono |
| 2991 | 3/3 tarefas, Outcome preenchido; o runner parou antes de devolver o relatório | #1460, `63fb40359`, CI rodando, slot 3 | CI verde, leitura do diff e 1ª verificação |
| 2997 | `captured`; branch `fix/2997-inflow-conta-copia-uma-vez` cortada no slot 2, sem commit e sem push | — | construir (sonnet) |
| 2993 | `captured`, espera a 2990 | — | construir (opus, segurança), logo após o merge da 2990 |

A revisão de correção e segurança dos 14 merges de `1320c533e..0b6066694` foi interrompida sem achado devolvido: refazer, incluindo a 2996 e o que entrar depois. A 2994 é de outra sessão, com reserva viva: não mexer.

## Validation Evidence
- 2971 com a 2992: junção sem conflito, `test_access` e `test_bootstrap_script` com 83 testes OK antes do merge.
- 2990, parcial do verifier interrompido: `cq deploy` com os mesmos códigos de saída na base e na head, a partir de instalação antiga e do zero (claude, opencode). Não é veredito.
- O gate completo não rodou localmente; o gate foi o CI de cada PR.

## Blockers
Nenhum. Os agentes antigos não podem ser retomados de outra sessão: uma correção nova precisa de um runner novo, na worktree que já existe.

## Next Actions
1. Ler o CI dos PRs #1454, #1458 e #1460 e da `develop`; conferir memória (cerca de 3 GB livres antes de lançar mais) e `/tmp`.
2. Lançar os verifiers: 2990 (opus; casos D1, `.claude/skills` ligado a `../.git`, e D2, manifesto reescrito fora do repositório), 2995 (`LICENCE`, `license.md`, `.github/SUPPORT.md`: `status`, controle e `apply` têm de concordar) e 2991.
3. Em PASS com CI verde: registrar `run`, mergear, `reconcile`, anotar em `rounds.md`.
4. Lançar a 2997 já, e a 2993 assim que a 2990 entrar.
5. Refazer a revisão (passo 6 do fluxo autopilot); cada achado reproduzido vira spec do 2964.
6. Mapear nova rodada até uma vir vazia, fechar o 2964, passar o gate final e entregar o relatório final com os itens abaixo.

## Itens do dono para o relatório final
- 2963: um verbo que descarte escritas não enviadas do store. 2966: ligar o guard a `git clean` e ao PowerShell.
- Guard: `env -i gh pr merge` (opção antes do programa) passa. `cq specs release` não tem a recusa da 2977. O `--label` de uma reserva não passa pela denylist (não testado).
- `cq doctor --access` mostra como presente um acesso que uma recusa posterior retira. Config sem permissão de leitura aparece como ausente, e o `cq deploy` termina em PermissionError sem gravar.
- `cq design align` quebra com arquivo não UTF-8 em `docs/vision` ou pasta chamada `MEDIUM.md`; `design-front.md` é impreciso sobre o `align` sobrescrever arquivos marcados.
- `cq proof status` quebra com piso 10^400 e cala com piso não numérico. `.git/info/exclude` não UTF-8 quebra. `tc-slots-packaged` não lê `force-include` do hatch nem negação do `.gitignore`.
- Lint: agente ilegível é pulado em silêncio; `allowed-tools` com `-` sem indentação, `[...]` em várias linhas ou separado só por espaço escapa (descoberta da 2991); o lint de comandos antigos não lê AGENTS.md nem docs; repositórios com agentes próprios podem ver erros novos (2989).
- `cq session digest`: caminho acima do limite perde o nome do arquivo; `args` de Skill que seja objeto quebra o comando (já era assim).
- `--drop` também descarta notas não enviadas da spec. Link na fonte `.agents/skills` para fora tem o conteúdo copiado para `.claude/skills`. As notas finais depois de um rc começam no rc sem `--since`. `changelog.d/2977.md` omite a exceção de cerca e comentário.
- `quenching/assets/hooks/adopt-worktree.py` ainda manda adotar qualquer worktree ligada; o corpo do spec-runner ainda cita `cq git worktree adopt` sem argumento. O brand pack em `.agents/quenching/assets/design` não é atualizado pelo deploy deste repositório.
- `test_run_evals.py` ficou mais de 8 min em `cq specs new missing-config`, sem diagnóstico.
- `shared.worktreeSlots.max=16` na camada local foi aumento temporário: reverter no fim.
- Quem usa a 12.0.0 com spec não enviada pode colidir ids; a economia das descrições MCP só chega a sessões abertas depois de atualizar a instalação.
- Conectores custam cerca de 6 mil tokens por subagente.
- Sobras, só apagar com a palavra do dono: `/var/tmp/quenching-sobras-tmp-opencode` (335 MB, movida por esta execução, com LEIA-ME.txt); `/tmp/opencode/{trilhas16,trava,hf7}`; `/dev/shm/quenching-tests-3251427-r8mz7x6a`; `/var/tmp/v846.9IPx` e `-base` (221 MB cada, de origem desconhecida).
- PRs do dependabot #852, #855, #1123 e #1124 ficaram fora da execução.
- Custo de tokens por modelo: `components_read(session_cost)` com o transcript `20d6d475-41fd-4383-96ea-12a024ca2b13`, usando o código com a 2982.

## Facts
- Branch: `develop` (checkout local em `543427001`, atrás de `origin/develop`). Spec da branch: nenhuma; o handoff pertence ao épico 2964.
- Commits desta sessão no checkout principal: nenhum. Arquivos editados: só rascunhos e `rounds.md`.
