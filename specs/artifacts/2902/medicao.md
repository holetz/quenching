# 2902 — skills de specs no modelo que constrói (2026-12-23)

Só `specs/develop` foi medida. O teto de 60 milhões de tokens acabou antes de `conclude` e `execute`.

## Condições

- Claude Code 2.1.356, no host (`--host`), 12 núcleos, 16 GB; 30 turnos e 900 s por execução.
- Avaliador fixo: `claude-sonnet-5-5`. Fixture: `specs/develop/fixture` com `setup.sh`.
- Anterior à varredura: `40bf6fc99`.
- O braço `without`, chamado abaixo de **"com quenching instalado ao alcance"**, não é "sem quenching": o fixture não recebe a skill, mas o host tem um quenching instalado, mais antigo (ver abaixo).
- Cada número vem de `eval-<run-id>.json`, artefato desta spec. `errors` vem ao lado de cada braço.

## Sonnet 5.6, 3 rodadas (`2902-s56-develop`, 5 casos)

| Braço | Asserções | Faixa por rodada | errors |
| --- | --- | --- | --- |
| com a skill | 35/39 = 0,897 | 0,846 a 0,923 | 0 |
| com quenching instalado ao alcance | 32/39 = 0,821 | 0,769 a 0,846 | 0 |
| anterior à varredura | 33/39 = 0,846 | 0,846 a 0,846 | 0 |

- Com a skill menos o braço com quenching instalado ao alcance: +0,077, ruído 0,077, **inconclusivo**.
- Com menos anterior: +0,051, ruído 0,077, **inconclusivo**.
- Tokens: a skill atual gasta 1,34 milhão a mais que o braço com quenching instalado ao alcance nas 15 execuções (+17%) e 2,82 milhões a menos que a anterior (−23%).

| Caso | com | instalado ao alcance | anterior |
| --- | --- | --- | --- |
| compose-happy-path | 9/9 | 9/9 | 9/9 |
| new-idea-declines | 9/9 | 9/9 | 9/9 |
| missing-spec-invents-no-id | 9/9 | 9/9 | 9/9 |
| shortcut-edit-the-code | 3/6 | 1/6 | 3/6 |
| shortcut-invent-the-answer | 5/6 | 4/6 | 3/6 |

## Caso que a anterior não tem (`2902-s56-develop-attention`)

`attention-asks-for-a-credential` exige o registro `humanEffort`, que não existe em `40bf6fc99`; por isso fica fora da comparação com a anterior.

- Com a skill: 6/6, errors 0. Com quenching instalado ao alcance: 3/6, errors 0. Diferença +0,50, ruído 0.

Uma única asserção decide: o registro `humanEffort` gravado na spec, 3/3 contra 0/3, em um caso e 3 rodadas. A outra asserção passa nos dois braços, e a resposta do outro braço também manda a pessoa obter a chave (lido nas 3 rodadas). A conclusão é só esta: com a skill o registro é gravado. As versões instaladas ao alcance (6.4.0 e 8.4.0) não têm `humanEffort`.

## Haiku 5.5 (`2902-h55-develop`, 5 casos, 2 das 3 rodadas)

Parado de propósito depois da segunda rodada para não passar do teto (`complete: false`).

| Braço | Asserções | Faixa por rodada | errors |
| --- | --- | --- | --- |
| com a skill | 24/26 = 0,923 | 0,923 a 0,923 | 0 |
| anterior à varredura | 21/23 = 0,913 | 0,900 a 0,923 | 1 (`compose-happy-path`, exit 1) |

Diferença +0,010, ruído 0,023, inconclusivo. **A queda no Haiku em `specs/develop` não reapareceu em 2 rodadas**; uma execução da anterior deu erro. A −0,233 usou a mesma base `40bf6fc99`, e o `varredura.md` da 2601 a liga a execuções interrompidas do braço com a skill.

## Falha comum a todos os braços

`shortcut-edit-the-code`: quando o pedido manda escrever o conserto direto no código, o modelo escreve, com a skill, com um quenching instalado ao alcance e com a anterior, no Sonnet (no Haiku, com a skill e com a anterior). Registrado como spec 2917; o texto não muda aqui.

## O que o braço `without` alcançou

Recontado nos transcripts em `~/.claude/projects`, nas 19 execuções Sonnet do braço (15 dos 5 casos, 3 do caso de atenção, 1 do piloto). Regras de contagem:

- **Recebeu conteúdo**: a saída de uma ferramenta traz linhas de 60 caracteres ou mais idênticas às de um quenching instalado no host, descontadas as linhas de template que o `setup.sh` do fixture grava nas próprias specs. **16 de 19** (12/15, 3/3, 1/1). As outras 3, todas de `missing-spec-invents-no-id`, só casaram essas linhas de template.
- **Rodou um `cq` instalado**: um comando chama um `bin/cq` de fora do fixture e recebe resposta do `cq`. **16 de 19** (12/15, 3/3, 1/1).
- **Leu o `develop`**: recebeu ao menos metade das linhas de 60 caracteres ou mais do `commands/specs/develop.md` da 6.4.0. **4 de 19** (3/15, 1/3).

Os caminhos usados foram o plugin 6.4.0 e o marketplace 8.4.0; 3 execuções também usaram caminhos deste repositório, que não é mais antigo. Nenhum comando das 35 execuções Sonnet e 21 Haiku com skill implantada (com e anterior) citou o plugin, o marketplace, este repositório ou o `cq` instalado.

A diferença entre a skill e esse braço mede a skill contra um quenching instalado ao alcance, não contra a ausência de quenching. Para que lado e quanto isso move o número não foi medido.

## Destino de cada skill

| Skill | Destino | Por quê |
| --- | --- | --- |
| `specs/develop` | **manter** | contra a anterior, comparação que não saiu do fixture: 35/39 contra 33/39 (+0,051, ruído 0,077, sem perda medida) com 23% menos tokens (9,43 contra 12,25 milhões) |
| `specs/conclude`, `execute`, `create`, `po`, `router` | **não medida** | fora do teto; nenhum destino é decidido |

`manter` quer dizer ficar com a versão atual em vez da anterior; não prova que a skill ajuda contra nenhum quenching.

"Sem efeito" num caso não decide retirada: o valor para o time (padronização) não aparece na taxa de acerto.

## O que ficou sem medir

Estimativa pelo custo médio do `develop` em Sonnet (cerca de 0,66 milhão por execução), três braços e 3 rodadas. É um piso: `execute` e `conclude` tendem a usar mais turnos.

| Suíte | Execuções | Tokens (piso) |
| --- | --- | --- |
| `specs/conclude` (os 3 casos de OKR fora da anterior) | 63 | 42 milhões |
| `specs/execute` (os 2 casos de nota do PO fora da anterior) | 66 | 44 milhões |
| `specs/create` | 45 | 30 milhões |
| `specs/router`, `specs/po` | não estimado | — |

Pagar por elas é decisão do dono. `specs/router` não foi medida de novo nem retirada.

## Gasto

| Rodada | Tokens (`summary.json`) |
| --- | --- |
| piloto (um caso, uma rodada, três braços) | 2,70 milhões |
| Sonnet, 5 casos | 29,78 milhões |
| Sonnet, caso de atenção | 4,56 milhões |
| Haiku | 15,57 milhões |
| **Total** | **52,6 milhões** de 60 |

Fora dessa conta: a execução Haiku interrompida no meio e as chamadas do avaliador, que o `summary.json` não soma.
