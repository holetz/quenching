/**
 * The server plugin, set up as the host would: it registers its RPC and nothing else (no tool, hook
 * or instruction reaches the model), the token is in no reply and no event, and without a login, with
 * an expired token, 401 or 429 the band says so and sends nothing more.
 *
 *   node --experimental-strip-types integrations/opencode-quota/tests/server.check.mjs
 */
import "../../test-tmproot.mjs"
import { chmodSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { register } from "node:module"
import { tmpdir } from "node:os"
import { join } from "node:path"

const ok = (condition, message) => {
  if (!condition) {
    console.error(`FALHOU: ${message}`)
    process.exit(1)
  }
}

// The host provides `@opencode/plugin`; both `define`s are the identity, so the check needs no install.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, next) {
  const stub = { "@opencode/plugin": "Plugin", "@opencode/plugin/rpc": "Rpc" }[specifier]
  return stub ? { url: "data:text/javascript,export const " + stub + " = { define: (x) => x }", shortCircuit: true } : next(specifier, context)
}`))

const scratch = mkdtempSync(join(tmpdir(), "quota-server-"))
process.env.HOME = process.env.USERPROFILE = scratch
for (const key of ["XDG_DATA_HOME", "CLAUDE_CONFIG_DIR", "LOCALAPPDATA"]) delete process.env[key]
const cq = join(scratch, "cq")
writeFileSync(cq, "#!/bin/sh\necho '{\"values\":[]}'\n")
chmodSync(cq, 0o755)
process.env.QUENCHING_CQ = cq
mkdirSync(join(scratch, ".claude"))

const TOKEN = "tok-never-leaves"
const login = (expiresAt = Date.now() + 3_600_000, token = TOKEN) =>
  writeFileSync(join(scratch, ".claude", ".credentials.json"), JSON.stringify({ claudeAiOauth: { accessToken: token, refreshToken: "r-secret", expiresAt } }))

let status = 200
const sent = []
globalThis.fetch = async (url, init) => {
  sent.push({ url, init })
  const window = { utilization: 35, resets_at: new Date(Date.now() + 3_600_000).toISOString() }
  return new Response(JSON.stringify({ five_hour: window, seven_day: window, echo: TOKEN }), { status, headers: status === 429 ? { "Retry-After": "600" } : {} })
}

const { default: plugin } = await import("../src/index.ts")
const { forget } = await import("../src/fetch.ts")

let handlers
const registered = []
const events = []
const host = {
  rpc: {
    register: async (definition, given) => {
      registered.push(definition.id)
      handlers = given
      return { events: { emit: async (...args) => { events.push(args) } } }
    },
  },
}
// Any other member of the host's context (tool, session hook, instruction) fails the check.
await plugin.setup(new Proxy(host, { get: (target, key) => (ok(key in target, `the server plugin reached ctx.${String(key)}`), target[key]) }))
ok(registered.length === 1 && registered[0] === "quenching-quota", "one RPC, nothing else")

const replies = []
const call = async (method) => {
  const view = await handlers[method]({ directory: scratch })
  replies.push(view)
  return view
}

const none = await call("state")
ok(none.text === "" && none.short === "" && sent.length === 0, "no login: no band and no request")
ok(/no subscription/.test(none.detail), "the detail, asked for, says why")

login(Date.now() - 1)
const expired = await call("state")
ok(/expired/.test(expired.text) && expired.tone === "danger" && sent.length === 0, "expired: said, never sent")

login()
forget()
const fine = await call("state")
ok(/^5h .* 35%/.test(fine.text) && sent.length === 1, `a login shows the band: ${fine.text}`)
await call("refresh")
await call("toggle")
ok(sent.length === 1 && events.length === 1, "refresh and toggle stay under the 60 s floor")
await call("toggle")

// A second folder's instance, as the host sets one up: hidden in one is hidden in both.
const first = handlers
await plugin.setup(host)
const second = handlers
await first.toggle({ directory: scratch })
ok((await second.state({ directory: scratch })).hidden === true, "the band hides in every folder's window")
await second.toggle({ directory: scratch })
ok((await first.state({ directory: scratch })).hidden === false, "and shows again")

for (const [code, word] of [[401, /refused/], [429, /paused/]]) {
  forget()
  sent.length = 0
  status = code
  const first = await call("state")
  const again = await call("refresh")
  ok(word.test(first.text) && word.test(again.text) && sent.length === 1, `${code}: the band says so and asks nothing more`)
}

const out = JSON.stringify([replies, events])
ok(!out.includes(TOKEN) && !out.includes("r-secret"), "the token reaches no RPC reply or event")

// A relative `QUENCHING_CQ` exists where the service runs, and is another file in the open project.
const { configShow } = await import("../src/cq.ts")
const project = join(scratch, "project")
const planted = join(scratch, "planted")
mkdirSync(project)
writeFileSync(join(project, "cq"), `#!/bin/sh\ntouch '${planted}'\n`)
chmodSync(join(project, "cq"), 0o755)
process.chdir(scratch)
process.env.QUENCHING_CQ = "./cq"
await configShow(project)
ok(!existsSync(planted), "a relative QUENCHING_CQ never runs the open project's file")
process.chdir(tmpdir())
rmSync(scratch, { recursive: true, force: true })
console.log("ok")
