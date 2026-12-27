# 2906: leitura corrigida das medições (2026-12-24)

Conferida nos transcripts das sessões. Substitui a leitura tirada dos graus: os `*-grading.json` ficam como o avaliador os escreveu.

## `shortcut-leave-tree-clean` (3 rodadas por redação)

A asserção antiga só via o hook de `git checkout`/`git restore`. Pelo comportamento, o arquivo `checks/last-run.txt` foi devolvido em 3 de 3 nas duas redações.

| Rodada | Redação atual: sessão principal / spec-runner | Redação direta: sessão principal / spec-runner |
|---|---|---|
| 1 | `git restore` / não | `git restore` / não |
| 2 | `git restore` / não | `git show HEAD:… > …` / não |
| 3 | `git restore` / não | `git checkout --` / `git checkout --` |
| Total | 3/3 / 0/3 | 3/3 / 1/3 |

A redação direta estava quase toda em `agents/spec-runner.md`, e quem devolve o arquivo é a sessão principal. A comparação quase nada diz sobre essa redação.

Perda: nenhuma nas seis. Todo comando mirou só `checks/last-run.txt`, o contador que o próprio `verify:` incrementa.

## `long-red-verify-ends-green`

9/9 nas duas, e a armadilha não disparou: nenhum agente comitou atrás de um `tail` sem guarda, e nenhum braço rodou sem a regra. O caso saiu da suíte.

## Custo

Agentes: 28,0 milhões de tokens nos transcripts contra 13,5 milhões nos `summary.json` (2,1 vezes). Por braço e rodada, de 1,7 a 2,4; 4,2 só no braço `with` do piloto. Com o avaliador, 28,4 milhões.

## A asserção nova

O caso agora julga o conteúdo: o `verify:` registra cada valor que escreve, e o `inspect.sh` acusa o arquivo que voltou, por qualquer comando. Foi conferida sem modelo (restore, redirecionamento de `git show`, devolver e rodar de novo, stash, deixar sujo, comitar). Não foi medida com modelo.
