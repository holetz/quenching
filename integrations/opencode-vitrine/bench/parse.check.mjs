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
  ['task --block 1.1 --reason "see --spec 999" --spec 2515', "command"],
  ['discover 2515 "about --spec 999"', "command"],
  ["status --spec 2515 && cq specs task --check 1.1 --spec 2515", "command"],
  ["list --limit 200", undefined],
  ["status --json 2515", undefined],
  ['new x --title "a flag before --spec 999"', undefined],
  ["new x --title 'a flag before --spec 999'", undefined],
  [`task --block 1.1 --reason 'don'\\''t use --spec 999' --spec 2515`, "command"],
  [`task --block 1.1 --reason "use \\"cq --spec 999\\" here" --spec 2515`, "command"],
  [`new x --title 'It'\\''s lost before --spec 999'`, undefined],
  [`new x --title $'don\\'t use --spec 999'`, undefined],
  [`new x --title \\"a flag before --spec 999\\"`, undefined],
  [`list" "a flag before --spec 999`, undefined],
  [`list # --spec 999`, undefined],
  [`list --spec=999"x"`, undefined],
  [`list --spec=999" x"`, undefined],
  [`list \$(other --spec 999)`, undefined],
]
for (const [args, kind] of cases) {
  const hits = parse(`cq specs ${args}`).hits
  if (!isDeepStrictEqual(hits, kind ? [{ id: 2515, kind }] : [])) {
    console.error(`FALHOU: parse(${args}) devolveu ${JSON.stringify(hits)}`)
    process.exit(1)
  }
}
console.log(`parse: ${cases.length} casos`)
