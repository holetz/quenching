/**
 * Runs hooks/hud.test.ts under plain node, with no `claude`: the CI gate has node but not the host,
 * so without this the HUD's tests never run before a merge.
 *
 *   node --experimental-strip-types integrations/claude-hud/tests/hud.check.mjs
 *
 * A resolve hook maps `claude-code/testing` to a shim of the two matchers the file uses and adds
 * `.ts` to its extensionless relative imports; the test file itself runs unchanged.
 */
import { register } from "node:module"
import { isDeepStrictEqual } from "node:util"

const tests = []
const matcher = (actual) => ({
  toBe(expected) {
    if (!Object.is(actual, expected)) throw new Error(`expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`)
  },
  toEqual(expected) {
    if (!isDeepStrictEqual(actual, expected)) throw new Error(`expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`)
  },
})
globalThis.__quenchingHudCheck = { tests, expect: matcher }

const shim = "data:text/javascript," + encodeURIComponent(
  "const h = globalThis.__quenchingHudCheck;" +
  "export const test = (name, fn) => { h.tests.push([name, fn]) };" +
  "export const expect = (actual) => h.expect(actual);"
)
const loader = `
export async function resolve(specifier, context, next) {
  if (specifier === "claude-code/testing") return { url: ${JSON.stringify(shim)}, shortCircuit: true }
  if (specifier.startsWith(".") && !/\\.[cm]?[jt]sx?$/.test(specifier)) {
    try { return await next(specifier + ".ts", context) } catch {}
  }
  return next(specifier, context)
}`
register("data:text/javascript," + encodeURIComponent(loader))

await import(new URL("../hooks/hud.test.ts", import.meta.url).href)

let failed = 0
for (const [name, fn] of tests) {
  try {
    await fn()
  } catch (error) {
    console.error(`FALHOU: ${name}: ${error.message}`)
    failed += 1
  }
}
if (tests.length === 0) {
  console.error("FALHOU: hud.test.ts registered no test")
  process.exit(1)
}
console.log(`${tests.length - failed}/${tests.length} hud tests passed`)
process.exit(failed ? 1 : 0)
