/**
 * Runs the cache's pure tests under plain node, with no `claude` (see ../../node-check.mjs):
 *
 *   node --experimental-strip-types integrations/claude-cache/tests/cache.check.mjs
 *
 * `bar.test.tsx` renders through the host and runs only under `claude plugin test`.
 */
import { runChecks } from "../../node-check.mjs"

await runChecks("cache", [
  new URL("./logic.test.ts", import.meta.url),
  new URL("./handoff.test.ts", import.meta.url),
])
