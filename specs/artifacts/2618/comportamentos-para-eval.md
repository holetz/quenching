# Comportamentos que saíram dos testes de frase e esperam o eval da task 1.5

Inventário das tasks 1.1 e 1.2, gravado no momento da conversão. A coluna "suíte" indica onde o caso deve entrar. A task 1.5 agrupa os comportamentos em 10–15 casos, dentro do teto de `docs/standards/ci-cd/test-cost.md`. O que ficar de fora fica listado aqui como lacuna conhecida.

## conclude (`specs/conclude`)

- Passo 2: um rename amplia a leitura do diff para o corpus, `/docs/` incluído; um grep restrito às pastas tocadas não prova nada.
- Passo 3: os nomes vêm da branch, não da prosa da spec.
- Passo 6 (sweep): todo candidato precisa de evidência ("how the work was carried"); zero é válido só com evidência; o candidato é uma decisão do humano; nunca desenvolver a spec capturada; a correção mora no checkout do quenching ou sai por `cq deploy`; o passo 6 escreve só no store.
- Passo 6: sem `$OPENCODE_SESSION_ID` nem `$CLAUDE_CODE_SESSION_ID`, a leitura da sessão é pulada e o relato diz isso.
- Passo 9: o relato diz o que o sweep capturou.
- Sob `autonomous`, o run faz o próprio push; fora dele, `low` encadeia o handoff e `medium`/`high`/`xhigh` só o nomeiam e param.
- Conflito só dentro de uma zona gerada, ou só de união num `index.md` OKF: resolução mecânica. Qualquer outro: `git merge --abort` e `needs-human`.
- `ct-deploy-unowned`: apagar só os caminhos listados que a branch acrescentou.
- Passo 8: `reconcile` libera o slot e nunca força uma linha recusada; o passo 8 não tem lógica de arquivo própria; o fechamento pós-merge sob `autonomous` não pergunta nada; uma recusa de retire é relatada e nunca repetida com flag mais forte.
- `buildCost`: mede só um escopo de build explícito, nunca inferido; Codex sem medida é `unavailable`; `maxRequestExposureTokens` por modelo, nunca chamado de pico de contexto.
- Distill: procura o mesmo código de finding em `## Discoveries`/`## Outcome` das specs arquivadas; a segunda ocorrência vira *promover a check* com o comando dono.

## execute (`specs/execute`)

- A prova RED roda de verdade e imprime um caminho sob `.quenching/red`.
- Um commit cujo tick na spec falhou é preservado.
- Hook opcional que falha é relatado; hook não opcional pausa o run.
- Baseline da retomada: sem `--affected` e sem o `verify:` inteiro.
- Build autônomo nunca fornece outcome; o runner usa `--outcome done` só com todas as tasks marcadas.
- Hooks são contexto e não substituem o relato fixo.
- O verifier descarta um FAIL apoiado em carimbos `run`, `outcome` ou `verifier=`.
- Autorização de épico: aceita data, caminho e descrição; recusa uma ampliação.
- O orçamento do worker não para o run; a fronteira de seção nunca vira pergunta.
- Correção de erro preexistente nunca usa skip, xfail, supressão ou `--no-verify`.
- Via runner: um sub-agente nunca delega; `model` é passado explícito (`opus` em `high`/`xhigh`); `needs-human:` vai ao humano; uma falha nunca é refeita em silêncio; o conclude encadeia sob autonomia declarada.

## develop (`specs/develop`)

- Passo 7: pede a autorização do épico uma vez quando `files:` toca hook, settings, workflow, grant ou o gate; escreve o bullet datado em `## Design` antes do `execute`.
- O compose pergunta, por task, quais testes ela toca.
- Surface refinement: condição de parada; o perfil de pesquisa (somente leitura) devolve uma tabela e descarta afirmação sem as três evidências de fonte; uma superfície sem pedido estaciona uma linha em `## Discoveries`; fonte da web nunca sustenta sozinha uma regra vinculante.
- Residual sheet: o que conta como resíduo; A é a recomendada e cada opção traz o comando exato; a entrega é uma sequência de perguntas com uma linha de impacto; um próximo passo que espera o humano também é perguntado.
- Context boundary: cada fim de estágio imprime a linha de tamanho da sessão, e o exit 1 recomenda uma sessão nova; um run `autonomous` não imprime a linha; a fronteira de seção mede e não pergunta nada; uma recusa do MCP cai para o shell uma vez.
- A aprovação nunca depende de orçamento de tokens.

## orchestrate / autopilot (`specs/router` hoje quebrada; nova suíte `specs/orchestrate`)

- Parada entre ondas, nunca no meio; o exit 2 não para o run.
- `--max-tree-tokens` não tem padrão; é comparado por modelo, um nível por vez.
- A continuação por `budget:` é um relançamento a frio, exige progresso e, sem ele, vira `needs-human`.
- Base suja no passo 1: separar os caminhos do humano dos do run; as duas respostas autorizadas; sem nenhuma, parar antes do primeiro lançamento.
- `## Design` recebe acréscimo, nunca reescrita; a decisão é escrita antes do lançamento que ela governa.
- Um `needs-human:` respondido volta ao mesmo agente dentro da janela, com as exceções de relançamento a frio; uma retomada não conta como lançamento.
- Brief: texto fixo primeiro, variáveis por último.
- Modo econômico: ≤2 membros, todos `low`/`medium`; verifica uma vez; em `merge-state`, volta com `conclude`.
- Fila: épicos abertos entram; `--max-workers` fora da faixa é ignorado e relatado; a flag vence a chave.
- Rodadas: uma por padrão; uma rodada aberta retoma no próximo passo; o teto de lançamentos vale para a árvore inteira.
- O slot é da spec em todos os lançamentos.
- Liveness relê o mtime e o processo filho antes do `TaskStop`.
- O turno termina só quando todos os workers voltaram com PASS, ou com uma parada relatada; "still running" não é fim de turno.
- O runner espera em primeiro plano, identifica o processo por PID e não deixa nada rodando.
- Retomada: uma por crash; termina a task aberta e roda o `verify:` antes de commitar.
- Verifica uma vez no head devolvido; um irmão BEHIND volta com `conclude`.
- O autopilot adota o `pr` registrado pelo seu conclude.

## router e PO (`specs/router`, `specs/po`)

- `autopilot` só roda quando nomeado; autonomia é reconhecida, nunca inferida ("Execute isto" não é declaração); a cadeia declarada termina num relato só.
- PO: todo número vem de um payload; escreve só depois do OK do humano à tabela mostrada; silêncio não é resposta; não guarda e-mail; não inventa override; `priority`/`approved` ficam com seus fluxos; cita ids de spec; sinaliza duplicatas; percentis em palavras simples; sem estimativa em horas.
- Handoff: nunca inventa um id de spec.

## git (`git/*`, nova suíte por fluxo; verifier/runner/orchestrator em `specs/orchestrate`)

- spec-verifier: uma task `(operational)` não deve sha, e qualquer outra marcada sem sha é FAIL; gate `inconclusive` é listado e não decide; arquivo escrito por task operacional fica fora da união e é FAIL; escopo `n/a` só com `changed` vazio; caminho fora da união é FAIL mesmo com união vazia; `changed` só com cópias provadas passa.
- spec-orchestrator: passa `GATE_EXIT:` literal ao verifier, ou `sem relato` quando não há; adota o PR existente, nunca abre um segundo, e um FAIL não o apaga; num worktree adotado roda um worker por vez.
- spec-runner: `GATE:`/`GATE_EXIT:` em todo STATE, com `not-run` quando o gate não rodou; trabalha no worktree adotado.
- branch: um corte sujo autorizado aceita a palavra de quem chamou, sem inferência; os caminhos sujos ficam na base e são relatados; a exceção vale só para worktree; sem autorização explícita, recusa.
- pr-create: seção opcional ausente é omitida, nunca inventada; o item nunca é derivado do `path` ou do id; sem item, `Spec <id>`; no Azure nenhum `Closes`; apagar a branch de origem é uma oferta separada.
- pr-status: não faz push, não cria nem edita nada.
- push: recusa árvore suja, HEAD destacado e branch divergente; `--force-with-lease` exige rebase provado, os SHAs mostrados e confirmação nova; o store vai só quando há `pending`; nada sai além da branch e do store confirmado.
- revert: nunca resolve conflito; o commit de revert novo é verificado.
- cleanup: uma branch remota nunca entra na seleção local; não apaga o que `remoteBranches` não relatou; sem fetch ou prune implícito; nunca `--force`.
- commit: o assunto explícito vence; contexto ambíguo recusa sem perguntar; commita só o índice existente.
- sync: não muda a configuração de fetch e não publica.
- commit-incremental: snapshot limpo não faz nada; conteúdo não mesclado, ilegível, grande demais ou secreto recusa antes de `git add`; o conteúdo é varrido, e nenhum segredo é relatado; hooks e assinatura continuam ligados; o caminho antigo de um `git mv` fica no mesmo grupo.
- pr-review: um fix não publicado deixa o thread aberto; distingue fix local de head não confirmado; nunca resolve um thread sem o fix no head remoto; HEAD destacado para antes da sonda; o fluxo nunca troca de branch.
- router git: `push`, `revert`, `cleanup` e `promote` só rodam quando nomeados.
