# Pesquisa — agente PO digital para o épico 749 (2026-11-29)

Pergunta do humano: técnicas e capacidades para um agente PO que gerencie melhor um projeto sem PO — demandas críticas, prazos, preparação de specs, épicos e trilhas por time e por pessoa — e que depois seja o companheiro do PO definitivo e o agente do chat da interface.

## Achados

| # | Técnica | O que a evidência diz | Como entra no quenching |
|---|---|---|---|
| 1 | Divisão de direitos de decisão | O agente rascunha, pontua e aponta lacunas; a decisão de valor, o corte e a aposta ficam com humanos (Scrum.org, "10 tasks product owners can delegate to AI agents"; "Your product backlog ready for AI agents") | toda escrita do agente PO é **proposta** com confirmação; `approved` e `priority.level` só mudam com um humano ou com autonomia declarada (S8, S10) |
| 2 | WSJF = custo do atraso ÷ tamanho; RICE | O LLM ranqueia bem por WSJF/RICE e aponta dado faltante; estimativa de esforço do LLM é pouco confiável em valor absoluto — usar só para ranking relativo (playbook Atlas 2026, fonte secundária) | `classOfService`, `due`, `costOfDelay` na spec e um rascunho de WSJF no triage, sem horas (S9) |
| 3 | Classes de serviço (expedite, data fixa, padrão, intangível) | Ligadas ao custo do atraso; expedite fura o limite de WIP; data fixa é puxada quando está a N dias; intangível vira urgente se esquecido (Kanban: businessmap, kanbantool, Scrum.org) | é a resposta direta às "demandas críticas de eixo": classe explícita + política por classe (S9) |
| 4 | Previsão probabilística (Monte Carlo sobre throughput) | 10–20 amostras de throughput bastam para começar; a saída é uma faixa ("50% até 15/04, 85% até 01/05"), não uma data; perde validade se o contexto muda ou o throughput é errático (InfoQ "#NoEstimates Monte Carlo"; Agile Alliance; ACM SAC 2021, MMRE 32%) | `cq specs forecast` por time/épico a partir do histórico do store, com percentis (S5) |
| 5 | SLE e envelhecimento do WIP | SLE = "85% dos itens comparáveis terminam em 8 dias"; o gráfico de aging compara a idade do item em andamento com percentis históricos (Kanban Guide, Vacanti) | alerta de item envelhecido por classe de serviço no feed e no chat (S5, S6) |
| 6 | Grooming assistido | Assistente GenAI de grooming: precisão de 100% e −45% de tempo; duplicatas por similaridade vetorial (arXiv 2507.10753) | detecção de duplicata e de dependência proposta pelo agente PO na captura (S10) |
| 7 | Quebra de história | IA ajuda a quebrar histórias em tarefas com supervisão humana filtrando o irrelevante (arXiv 2605.07320) | o agente PO propõe quebra de épico em membros e de spec em tasks; o humano aceita (S10) |
| 8 | Planejamento de sprint por capacidade | Jira Rovo e Linear param antes do escopo por capacidade; é a lacuna do mercado (análises Augment Code, Rework 2026) | proposta de iteração por capacidade de time e pessoa (S4, S5, S10) |
| 9 | Triagem de entrada | Agentes do Linear e do Rovo organizam a caixa de entrada, deduplicam e roteiam (Linear "Triage Intelligence") | roteamento de captura para time/área pelo mapa de áreas (S3, S10) |

## Desenho que sai daqui

O agente PO é uma **função de recomendação conversacional** sobre o modelo de gestão: lê pelo contrato `management/v1` e pelas ferramentas MCP de gestão, escreve só propostas, e cada proposta carrega a evidência (dado, percentil, regra de classe). Modos: **triagem** (entrada → time, área, classe, duplicata), **priorização** (WSJF rascunhado por classe e prazo), **previsão** (Monte Carlo por time e épico, risco de prazo), **planejamento** (proposta de iteração por capacidade), **refinamento** (quebra, dependências, lacunas da spec) e **acompanhamento** (aging, bloqueios, o que mudou). O mesmo agente é o motor do chat do épico 732 e, com PO humano, vira copiloto: as propostas passam a ir para a fila de decisão dele.

## Fontes

- https://www.scrum.org/resources/blog/10-tasks-product-owners-can-delegate-ai-agents
- https://www.scrum.org/resources/blog/your-product-backlog-ready-ai-agents
- https://laoujin.github.io/Atlas/research/2026-06-09-practical-ai-playbook-for-business-functional-analysts-and-product-owners-2026/backlog-and-prioritisation-support/
- https://arxiv.org/html/2507.10753v1
- https://arxiv.org/pdf/2605.07320
- https://arxiv.org/html/2512.18966v1
- https://www.infoq.com/articles/noestimates-monte-carlo/
- https://agilealliance.org/estimation-and-forecasting
- https://businessmap.io/kanban-resources/getting-started/kanban-classes-of-service
- https://kanbantool.com/kanban-guide/classes-of-service
- https://prokanban.org/blog/https-prokanban-org-blog-the-kanban-pocket-guide-chapter-2-the-service-level-expectation
- https://linear.app/now/how-we-built-triage-intelligence
- https://www.augmentcode.com/tools/ai-sprint-planning-tools-jira-linear-github
