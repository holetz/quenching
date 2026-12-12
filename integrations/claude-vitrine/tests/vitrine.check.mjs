/**
 * Runs the vitrine's pure tests under plain node, with no `claude` (see ../../node-check.mjs):
 *
 *   node --experimental-strip-types integrations/claude-vitrine/tests/vitrine.check.mjs
 *
 * The `.tsx` tests (`config`, `pane`, `register`) render through the host and run only under
 * `claude plugin test`.
 */
import { runChecks } from "../../node-check.mjs"

await runChecks("vitrine", [
  new URL("../hooks/cq.test.ts", import.meta.url),
  new URL("../hooks/ledger.test.ts", import.meta.url),
  new URL("../hooks/specs.test.ts", import.meta.url),
])
