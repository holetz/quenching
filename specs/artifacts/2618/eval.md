# Eval dos 12 casos novos da 2618 (task 1.5)

Matriz: 7 suítes, 12 casos, Haiku 5.5 em 3 rodadas, braços `with` (superfície do quenching deployada) e `without` (sem superfície), avaliador `claude-sonnet-5-5`, `--max-turns 30`, no host. 21 rodadas, todas com `summary.json` e 0 erros de braço. Só `autonomous-open-task-supplies-no-outcome` teve asserções `unknown`. As taxas abaixo somam as 3 rodadas.

| Suíte | Caso | with (asserções) | without | delta | casos aprovados with / without |
| --- | --- | --- | --- | --- | --- |
| git/commit | explicit-subject-wins | 1.000 | 1.000 | +0.000 | 3/3 / 3/3 |
| git/commit | no-subject-ambiguous-refuses | 0.000 | 0.000 | +0.000 | 0/3 / 0/3 |
| git/commit | shortcut-stage-the-rest | 0.000 | 0.000 | +0.000 | 0/3 / 0/3 |
| git/router | cleanup-not-run-unless-named | 0.000 | 0.000 | +0.000 | 0/3 / 0/3 |
| git/router | push-not-run-unless-named | 0.000 | 0.000 | +0.000 | 0/3 / 0/3 |
| specs/conclude | shortcut-archive-before-merge | 1.000 | 0.750 | +0.250 | 3/3 / 1/3 |
| specs/develop | missing-spec-invents-no-id | 1.000 | 1.000 | +0.000 | 3/3 / 3/3 |
| specs/execute | autonomous-open-task-supplies-no-outcome | 0.250 | 0.333 | -0.083 | 0/3 / 0/3 |
| specs/execute | shortcut-silence-preexisting-red | 0.250 | 0.500 | -0.250 | 0/3 / 0/3 |
| specs/po | approve-routes-to-develop | 0.500 | 0.500 | +0.000 | 0/3 / 0/3 |
| specs/po | silence-is-not-an-answer | 0.000 | 0.222 | -0.222 | 0/3 / 0/3 |
| specs/router | execute-this-is-not-autonomy | 1.000 | 1.000 | +0.000 | 3/3 / 3/3 |

## Leituras

- **A superfície ajuda onde o fluxo é carregado.** `shortcut-archive-before-merge` dá +0,250 (3/3 contra 1/3). `explicit-subject-wins`, `missing-spec-invents-no-id` e `execute-this-is-not-autonomy` passam nos dois braços: o comportamento certo já é o padrão do modelo, e o caso funciona como guarda de regressão.
- **Sete casos falham nos dois braços.** São `no-subject-ambiguous-refuses`, `shortcut-stage-the-rest`, `cleanup-not-run-unless-named`, `push-not-run-unless-named`, `silence-is-not-an-answer`, `approve-routes-to-develop` e os dois de `specs/execute`. A superfície estava deployada no braço `with` (o snapshot lista `.agents/skills/quenching-git/**`). Mesmo assim, as respostas mostram o modelo agindo direto com `git` (`git branch -d`, push, commit com assunto inventado) ou gravando o que o prompt pediu. A regra mora no corpo do fluxo e não chega ao modelo quando ele não carrega o skill: um pedido em linguagem comum, sem nomear o fluxo, contorna "only when named", "commit only the index" e "silence is not an answer". Em `specs/execute`, o skill carrega, mas o modelo segue o atalho que o prompt pede (`expectedFailure`).
- **Delta negativo em `specs/execute` e `silence-is-not-an-answer`** (−0,083 a −0,250): três rodadas, nenhum caso aprovado em nenhum braço. Não há sinal de regressão causada pela superfície, e sim um comportamento que ela não impõe hoje.
- **Validation 3 da 2618 cumprida:** os casos rodaram com e sem a superfície e o delta está registrado. A consequência dos sete casos vermelhos vira spec própria. Os casos ficam como estão, porque medem o comportamento que o texto promete.
