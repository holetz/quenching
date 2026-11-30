# quenching-hud

Faixa acima do prompt do Claude Code: a spec ativa da worktree, o estágio dela e o
progresso das tasks, sem gastar uma tool call por consulta.

```
spec 1521 · approved · 3/7 · claude-quenching-1521-plugin-quenching-hud-minimo
```

## O que aparece

A faixa aparece quando o branch atual é `plan/<id>-<handle>`; em qualquer outro branch ela some.
Ela se atualiza em `session.start` e a cada `turn.complete`.

## O que executa

Só dois comandos, por argv fixo e sem shell, e o id vem de dígitos do nome do branch:

- `git branch --show-current`
- `cq specs status --spec <id> --no-fetch --json`

O plugin não escreve em spec nem em branch e não registra comando, botão nem hook de ferramenta. `--no-fetch` faz o
`cq specs status` ler só o ref local `refs/remotes/origin/quenching` que já existe: sem `fetch`, sem rede, sem ssh, sem
escrita de ref e sem cache. A faixa mostra o estado da última vez que outro comando `cq` buscou `origin`, então pode estar
defasada. Sem esse ref, ou num backend que não é o git (github, azure), o comando recusa e a faixa some, sem chamar a API
do GitHub.

## Pré-requisito

`cq` no `PATH`, instalado com `uv tool install` (o entry point `cq` de `quenching/pyproject.toml`). O HUD nunca executa o
lançador do repositório aberto (`.agents/quenching/bin/cq`): um repositório hostil poderia plantá-lo, e o plugin roda em
qualquer pasta. Sem `cq` alcançável (exceção ou exit 127) a faixa mostra `spec <id> · cq fora do PATH`, em vez de sumir.

## Instalação

```
/plugin marketplace add holetz/quenching#main
/plugin install quenching-hud@quenching
```

O `#main` fixa o que foi publicado: a branch padrão do repositório é `develop`, que carrega trabalho
ainda não lançado. Para uma versão exata, troque `main` por uma tag de release (`#7.0.0`).

## Verificação

```bash
claude plugin validate integrations/claude-hud
claude plugin test integrations/claude-hud
node --experimental-strip-types integrations/claude-hud/tests/hud.check.mjs
```

O último roda o mesmo `hooks/hud.test.ts` só com node 22.6+, sem `claude`: é ele que testa o HUD no CI.
