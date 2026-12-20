/**
 * Runs `claude-code/testing` test files under plain node, with no `claude`: the CI gate has node but
 * not the host, so without this their pure tests never run before a merge. Each integration's
 * `tests/*.check.mjs` calls `runChecks` with the files it covers:
 *
 *   node --experimental-strip-types integrations/<band>/tests/<band>.check.mjs
 *
 * A resolve hook maps `claude-code/testing` to a shim of `test` and the four matchers the covered
 * files use, and adds `.ts` to their extensionless relative imports; the test files run unchanged.
 * A matcher the shim lacks fails the run (`is not a function`), never passes it.
 */
import { register } from "node:module"
import { isDeepStrictEqual } from "node:util"

const show = (value) => JSON.stringify(value)
const fail = (what, expected, actual) => { throw new Error(`expected ${what}${show(expected)}, got ${show(actual)}`) }

const matcher = (actual) => ({
  toBe(expected) {
    if (!Object.is(actual, expected)) fail("", expected, actual)
  },
  toEqual(expected) {
    if (!isDeepStrictEqual(actual, expected)) fail("", expected, actual)
  },
  toContain(expected) {
    if (!actual?.includes?.(expected)) fail("to contain ", expected, actual)
  },
  toBeLessThan(expected) {
    if (!(actual < expected)) fail("less than ", expected, actual)
  },
})

export async function runChecks(label, files) {
  const tests = []
  globalThis.__quenchingNodeCheck = { tests, expect: matcher }

  const shim = "data:text/javascript," + encodeURIComponent(
    "const h = globalThis.__quenchingNodeCheck;" +
    "export const test = (name, a, b) => { h.tests.push([name, typeof a === 'function' ? a : b]) };" +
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

  for (const file of files) await import(file.href)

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
    console.error(`FALHOU: ${label} registered no test`)
    process.exit(1)
  }
  console.log(`${tests.length - failed}/${tests.length} ${label} tests passed`)
  process.exit(failed ? 1 : 0)
}
