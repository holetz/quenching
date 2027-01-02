# Handoff: construir as seis specs restantes do épico 2761

## Handoff Confidence
High: o estado foi lido do store, do git e dos claims em 2026-12-22 às 13:33 (-03). A exceção é a 2756, que está sendo concluída em outra máquina e pode já ter sido mesclada.

## Objective
Entregar o novo modelo de organização das specs (story, feature, épico, tipo e marcos com datas), do CLI às telas do portal. O portal final deve ser fiel, onde possível, à referência visual do dono.

## Last Request
"Prefiro que você monte um handoff para eu seguir por uma sessão do opencode naquela maquina"

Complemento: "A sessao do opencode já tem acesso ao projeto onde vou rodar o prompt"

O pedido que esta sessão executa: "Realize o desenvolvimento de forma autonoma de todas, garantindo que o portal final seja fiel (onde possível) ao artefati desenvolvido."

Status: Partially answered
Context needed: `cq specs next --epic 2761 --autonomous`, `cq specs claim list` e o estado da 2756 em `origin/develop`.

## Current Status
**Working:** o design das seis specs está gravado e enviado. A 2756 tem 8/8 tasks e está em conclude em outra máquina.
**Not started:** nenhuma das seis tem código.

| Item | Spec | O que entrega | Estado | Depende de |
| --- | --- | --- | --- | --- |
| S1 | 2756 | nível da spec | conclude em outra máquina | nada |
| S2 | 2757 | tipo da spec | `designed`, faltam as tasks | nada |
| S3 | 2758 | marcos N:N | `designed`, faltam as tasks | nada |
| S6 | 2753 | portal sem espera de rede | `ready`, 0/6 | nada |
| S7 | 2744 | visual do portal | `designed`, faltam as tasks | 2753 |
| S4 | 2759 | execução por marco | `designed`, faltam as tasks | 2756, 2758 |
| S5 | 2760 | telas de marcos, Gantt e selos | `designed`, faltam as tasks | 2756, 2757, 2758, 2744 |

## Decisions
- O dono delegou a execução autônoma: desenvolver, aprovar como `orchestrator-forced`, construir e concluir sem perguntar. Seguir a recomendação registrada em cada spec e relatar no fim.
- Merge por `merge=policy`: só os PRs de que outra spec do grupo depende, com verifier PASS e CI verde. Os PRs da 2759 e da 2760 ficam abertos para o dono. Release, promote e deploy não foram autorizados.
- `maxWorkers=2`: a máquina tem 15 GB de memória e outros projetos do dono ativos. Dois gates juntos só com mais de 6 GB disponíveis.
- "Fiel" quer dizer mesma estrutura, ordem de blocos, textos de interface e medidas da referência, com os dados do store. O que o portal não tem como dado fica de fora.
- "Executar o que está pronto" mostra o comando para copiar: o portal não inicia processos.

## Completed Work
- Specs 2756 a 2760 criadas e desenhadas; 2744 e 2753 incluídas no épico 2761. Os motivos estão em `## Design` e `## Alternatives Considered` de cada uma.
- Referência visual copiada para `~/Projects/quenching-epico/.quenching/referencia-portal/`: `telas/*.png` (1440 px) e `html/`. A proposta de origem está em `.quenching/proposta-epicos-features-marcos.md` do mesmo clone.

## Open Work
- 2756: branch `plan/2756-nivel-da-spec`, com claim de outra máquina. Falta terminar o gate, o verifier, o PR e o merge em `develop`.

## Validation Evidence
- Gate `affected` no commit `b76db4df1` da 2756, rodado no clone `quenching-epico`: passou em 281 s (6107 passed, 4 skipped).
- Não rodado: gate completo e qualquer comparação do portal com a referência.

## Blockers
- 2759 e 2760 esperam o merge da 2756, que não depende desta sessão. As outras quatro não estão bloqueadas por ela.

## Next Actions
1. Conferir o checkout: `git fetch origin`; `develop` precisa estar em `origin/develop`. Um checkout atrasado tem comandos e agentes antigos: atualizar com `git merge --ff-only origin/develop` e reabrir a sessão.
2. Ler `cq specs claim list` e `cq specs next --epic 2761 --autonomous`. Não construir a 2756 nem mexer na branch dela. 2701, 2755 e 2762 são de outro autopilot: não tocar nas branches, claims ou PRs delas.
3. Rodar `/quenching-specs orchestrate 2753 2758 2757 2744 2759 2760 --autonomous`, base `develop`, com `runAloneUpTo=low merge=policy maxWorkers=2`. Se o orquestrador devolver `continue`, lançar outro com as specs que faltam.
4. Antes da 2759 e da 2760, confirmar que a 2756 está em `origin/develop`. Se só faltar isso, esperar em intervalos longos.
5. Na 2744 e na 2760, passar ao runner o caminho absoluto da referência visual, porque ele trabalha em outro worktree. Abrir a captura de cada tela antes de escrevê-la e, no fim, comparar com ela o portal renderizado a 1440 px (`cq portal serve`).
6. O repositório é público: nada da referência entra nele (marca, nomes, dados ou capturas). Commits e PRs sem linhas de atribuição.
7. Não parar processos nem containers que a sessão não iniciou.
8. No fim, relatar em pt-BR o estado, o SHA, o PR e o verifier de cada spec, e as diferenças que restaram entre o portal e a referência.

## Facts
- Branch: `develop` (`origin/develop` em `1beccda50`)
- Spec: 2761 (épico; indicada na conversa)
- Arquivos editados: `.quenching/proposta-epicos-features-marcos.md` (ignorado pelo git)
- Commits: nenhum nesta sessão
