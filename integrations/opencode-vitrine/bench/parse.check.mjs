/**
 * O id que o `parse` lê de um comando `cq specs`: os mesmos casos de `claude-vitrine/hooks/ledger.test.ts`.
 * O `warnings.check.mjs`, que o gate executa, carrega este arquivo; sozinho ele também roda:
 *
 *   node --experimental-strip-types integrations/opencode-vitrine/bench/parse.check.mjs
 */
import { register } from "node:module"
import { isDeepStrictEqual } from "node:util"

// `src/specs.ts` importa `./cq.js`, o nome que o bundler resolve; o node puro precisa do `.ts`.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, next) {
  if (specifier === "./cq.js") return next("./cq.ts", context)
  return next(specifier, context)
}`))
const { parse } = await import("../src/specs.ts")

const cases = [
  ["status --json --spec 2515", "read"],
  ["status --json --spec=2515", "read"],
  ["status --spec=2515 --json", "read"],
  ["status --spec 2515 --json", "read"],
  ["next --limit 200 --spec 2515", "read"],
  ["task --check 1.1 --spec 2515", "command"],
  ["task --spec 2515 --check 1.1", "command"],
  ['task --block 1.1 --reason "see --spec 999" --spec 2515', undefined],
  ['discover 2515 "about --spec 999"', "command"],
  ["status --spec 2515 && cq specs task --check 1.1 --spec 2515", "command"],
  ["list --limit 200", undefined],
  ["status --json 2515", undefined],
  ['new x --title "a flag before --spec 999"', undefined],
  ["new x --title 'a flag before --spec 999'", undefined],
  [`task --block 1.1 --reason 'don'\\''t use --spec 999' --spec 2515`, undefined],
  [`task --block 1.1 --reason "use \\"cq --spec 999\\" here" --spec 2515`, undefined],
  [`new x --title 'It'\\''s lost before --spec 999'`, undefined],
  [`new x --title $'don\\'t use --spec 999'`, undefined],
  [`new x --title \\"a flag before --spec 999\\"`, undefined],
  [`list" "a flag before --spec 999`, undefined],
  [`list # --spec 999`, undefined],
  [`list --spec=999"x"`, undefined],
  [`list --spec=999" x"`, undefined],
  [`list \$(other --spec 999)`, undefined],
].map(([args, kind]) => [`cq specs ${args}`, kind])
// Comandos inteiros: o que vem antes do `cq` decide se o texto é mesmo um comando.
cases.push(
  [`cd "$ROOT" && cq specs section --heading Problem --write --spec 2515`, "command"],
  [`cq --root "$ROOT" specs task --check 1.1 --spec 2515`, "command"],
  [`# marca a tarefa\ncq specs task --check 1.1 --spec 2515`, "command"],
  [`git commit -m "fix cq specs task --check 1.1 --spec 999"`, undefined],
  [`git commit -m 'fix cq specs task --check 1.1 --spec 999'`, undefined],
  [`git commit -m "fix \\"cq specs task --check 1.1 --spec 999\\""`, undefined],
  [`git commit -m 'don'\\''t use cq specs task --check 1.1 --spec 999'`, undefined],
  [`git commit -m "don't" -m 'cq specs task --check 1.1 --spec 999'`, undefined],
  [`cq git commit --subject "cq specs task --check 1.1 --spec 999"`, undefined],
  [`cq git commit --subject "fix specs task --check 1.1 --spec 999"`, undefined],
  [`ls # cq specs task --check 1.1 --spec 999`, undefined],
  [`cat <<EOF\ncq specs task --check 1.1 --spec 999\nEOF`, undefined],
)
for (const [command, kind] of cases) {
  const hits = parse(command).hits
  if (!isDeepStrictEqual(hits, kind ? [{ id: 2515, kind }] : [])) {
    console.error(`FALHOU: parse(${command}) devolveu ${JSON.stringify(hits)}`)
    process.exit(1)
  }
}
console.log(`parse: ${cases.length} casos`)
