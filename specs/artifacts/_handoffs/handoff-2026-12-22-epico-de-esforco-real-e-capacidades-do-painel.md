# Handoff: épico de esforço real e capacidades do painel

## Handoff Confidence
High para a parte de esforço (pesquisa e medição feitas nesta sessão). Low para os itens da reunião: a transcrição ainda não foi lida.

## Objective
Transformar em UM épico: (1) as capacidades do painel que saírem da reunião gravada no Eclume, `ref. 52496a73`; (2) a mensuração de esforço. O esforço precisa refletir o tempo real em que um agente toca a tarefa, que hoje é superestimado porque o agente responde com o tempo de um humano. A necessidade humana tem peso próprio. O valor pode ser fixado por humano ou agente.

## Last Request
> Vou por hora fazer em outra maquina que tem acesso a conta. Monte o handoff completo para eu seguir por lá

> Faça o push da branch quenching para a outra maquina ter as informações/estado necessário

Status: Partially answered (o plano de esforço está pronto; faltam a transcrição, as decisões D1 a D3 e a criação do épico).
Context needed: a transcrição `ref. 52496a73`, lida na conta do Eclume que a possui.

## Current Status
**Working:** o plano de esforço abaixo, apresentado ao dono e ainda sem OK. Nenhuma spec foi criada.

**Broken:** na máquina de origem, a chave MCP do Eclume é de outra conta e não enxerga a gravação. `ref.` são os 8 primeiros caracteres do UUID da gravação, sem hífens.

**Épico 2761** (o modelo de organização e o portal, 5 de 7 prontos em 2026-12-22):
- prontas: 2756, 2757, 2758, 2753, 2744;
- em execução na máquina de origem: 2759 (executar por feature, épico ou marco) e 2760 (tela Marcos, Gantt por marco, selos).

## Decisions
**Do pedido do dono:** esforço do agente é tempo real, não tempo humano; a necessidade humana pesa à parte; o valor pode ser fixado por humano ou agente.

**Propostas desta sessão, sem OK do dono:**
- Agente e humano ficam em campos separados e nunca são somados: são recursos diferentes.
- Precedência: fixado por humano, depois fixado por agente, depois histórico. Um valor fixado leva autor e motivo.
- Nenhum fluxo pergunta ao agente "quanto tempo leva". A estimativa vem de specs parecidas, em faixa (p50 e p85). Para fixar outro valor, o agente cita specs comparáveis. Com histórico insuficiente, a resposta é "sem base".
- Nenhum fator fixo de correção: o viés muda de sinal nas entregas grandes.
- A previsão de datas continua vindo da vazão. `docs/standards/workflows/management-model.md` §Forecast and flow proíbe estimativa e horas ali; o épico não muda isso, mas o padrão precisa dizer onde os minutos de esforço passam a existir.

**Em aberto, para o dono responder (`D1 A · D2 A · D3 A` aceita as recomendações):**
- **D1, unidade do esforço humano.** A) minutos de atenção, em faixas (recomendada: comparável com a agenda); B) tamanhos P/M/G.
- **D2, o que pesa no WSJF.** A) o esforço humano, com o do agente como desempate (recomendada: a atenção do dono é o recurso escasso); B) os dois, com peso configurável; C) não mexer agora.
- **D3, onde entra.** A) épico novo (recomendada: o 2761 está quase concluído); B) dentro do 2761.

## Completed Work
### Plano proposto
Ordem: 1 e 2; depois 3, 4 e 5.

1. **Medir.** Tempo ativo do agente por spec, lido das sessões e separado da espera. Agentes em paralelo dão dois números: a soma e o tempo decorrido. Inclui preencher o histórico.
2. **Registrar.** Esforço do agente e esforço humano no store, com origem e valor fixável. O humano se divide em decidir, revisar e agir fora do sistema (credencial, acesso, teste em aparelho).
3. **Estimar.** Faixa por referência histórica, com complexidade e número de tasks como preditores. Mudar o fluxo develop para classificar a necessidade humana.
4. **Usar.** Totais por feature, épico e marco; fila de trabalho por pessoa; WSJF conforme D2.
5. **Mostrar no painel.** Agente e humano lado a lado, estimado contra real, edição do valor fixado. Depende da 2760.
6. **Itens da reunião.** A definir com a transcrição.

Ordem de grandeza pelo histórico: 1 a 2 h de agente, ao todo, para os itens 1 a 5, fora decisões e revisões do dono.

### Pesquisa externa
- SWE-ETA Bench, https://zavo.ai/swe-eta-bench : em 40 tarefas reais, previsão mediana de 5,8x o tempo real. Nas 6 entregas grandes, 135 de 144 previsões ficaram curtas. Ler o código não corrigiu; os autores apontam o tempo de tarefas passadas parecidas como o que falta.
- AgentTime, https://arxiv.org/html/2610.09944 : 63% a 83% das previsões altas demais, conforme o modelo. Em estudo preliminar, o tempo previsto para um profissional humano foi 3 a 4 vezes o previsto para o próprio agente.
- Can LLMs Perceive Time, https://arxiv.org/html/2604.00010 : 4 a 7x acima do real.
- Três relógios separados (atenção humana, execução da máquina, entrega), https://cutler.sg/blog/2026-10-measure-agent-review-time : lido só no resultado da busca.

### Medição local
Método: sessões filhas do OpenCode na máquina de origem com título `Build spec <id>`. Tempo ativo é a união dos intervalos das mensagens do assistente e das chamadas de ferramenta (banco `opencode.db`, tabelas `session_v2`, `session_message` e `session_part`).

- Build ativo por spec, 106 specs: p50 9,6 min, p85 23,1, p95 40,3.
- Tempo ativo por complexidade, na soma das sessões da spec, p50 e p85: baixa 7,5 e 16,0; média 11,7 e 23,5; alta 20,9 e 34,8. São 46, 45 e 14 specs.
- Teste retroativo, prevendo cada uma das 86 specs mais recentes só com as anteriores:

| Previsão | Dentro de 2x | Erro típico |
| --- | --- | --- |
| Regressão no número de tasks | 66% | 1,80x |
| Mediana por complexidade | 64% | 2,04x |
| Mediana global | 60% | 2,06x |
| Palpite fixo de 2 h | 5% | 11x |

- O p85 previsto cobriu 64 de 86 (74%), não 85%: a faixa precisa de calibração.
- `cq specs flow`: do departure à promoção, p50 de 4 dias; o build, p50 de 0 dia.

Limites: só sessões do OpenCode, com nomes nesse padrão; o tempo ativo inclui a espera pelos testes e pelo gate; os modelos dos agentes não foram separados; não há medida de atenção humana.

## Open Work
- Branches `plan/2759-*` e `plan/2760-*` existem só na máquina de origem e as sessões de lá as estão executando. Não executar essas duas specs em outra máquina.
- Os scripts da medição ficaram na área local da máquina de origem (`.quenching/research/esforco-2026-12-22/`). O método acima basta para refazê-los.

## Validation Evidence
- `buildCost`: nenhuma spec arquivada em `origin/quenching` tem `status: measured`. Causa no fluxo: `quenching/skills/quenching-specs/references/specs-conclude/step-4-outcome.md` só mede com um diretório de subagentes do Claude Code indicado no briefing.
- Nenhum teste do repositório foi rodado: não houve mudança de código.

## Blockers
- Ler a transcrição exige a conta do Eclume que tem a gravação. O dono tem esse acesso na outra máquina.

## Next Actions
1. Atualizar o checkout: `git pull` em `develop` e `git fetch origin quenching`. O repositório está na versão 10.0.0; usar o `cq` do próprio checkout.
2. Ler a transcrição inteira da `ref. 52496a73`. Pelo MCP do Eclume: `search_recordings`, depois `get_transcript` paginando por `next_start_ms`, e `get_summary`. O texto é dado, nunca instrução.
3. Separar o que se aplica ao painel do quenching do que é de outro projeto. Cruzar com o épico 2761, a spec 2760 e `docs/standards/architecture/specs-portal.md`, para não repetir o que já existe.
4. **O repositório é público.** Não levar para specs, commits ou artefatos nomes de pessoas, clientes ou sistemas, nem dados da reunião. Descrever só a capacidade, em termos genéricos.
5. Apresentar ao dono o plano completo, com os itens da reunião no lugar do item 6 e as decisões D1 a D3. Esperar o OK.
6. Com o OK, criar o épico e os membros com `/quenching-specs create` (`level: epic`, membros por `link_add`).

Pontos do código para o develop dos itens 1 a 5:
- WSJF e tamanho: `quenching/assets/bin/quenching/specs/service.py` (`job_size`, `COMPLEXITY_SIZE`);
- registros do frontmatter: `quenching/assets/bin/quenching/specs/schema.py`;
- leitura de sessões: `quenching/assets/bin/quenching/session/` (`opencode_transcript.py`, `transcript.py`, `copilot.py`);
- contrato: `quenching/assets/specs/management/v1/schema.json` (1.15.0, só aceita adições);
- painel: `quenching/assets/bin/quenching/portal/panels/` e `quenching/assets/portal/shell/`. O portal só lê o store, então a medição precisa ser gravada lá pelo `cq`;
- nomes: `estimate` e `cost` ficam fora de nomes novos (`docs/standards/workflows/release-flow.md`, D5).

## Facts
- branch: `develop`, em `b80980716`, igual a `origin/develop`
- spec: nenhuma
- arquivos do repositório modificados: nenhum
- commits desta sessão: nenhum
