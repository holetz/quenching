/**
 * The Desktop half over a stand-in host: the manifest asks only for `server-rpc`, no subscription
 * draws no pill, the pill and the command call the plugin's RPC, and the window reaches no network,
 * process or file service.
 *
 *   node integrations/opencode-quota/tests/gui.check.mjs
 */
import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"

const ok = (condition, message) => {
  if (!condition) {
    console.error(`FALHOU: ${message}`)
    process.exit(1)
  }
}
const read = (path) => readFileSync(fileURLToPath(new URL(`../${path}`, import.meta.url)), "utf8")

const manifest = read("gui/plugin.toml")
ok(/^capabilities = \["server-rpc"\]$/m.test(manifest), "the manifest asks for server-rpc only")
ok(/^entry = "init\.js"$/m.test(manifest), "the manifest names init.js")
ok(JSON.parse(read("package.json")).exports["./gui-experimental"] === "./gui/plugin.toml", "./gui-experimental points at the manifest")

const view = { text: "5h ▓▓░░ 35%", short: "5h 35%", tone: "success", hidden: false, title: "t", detail: "d", lang: "pt" }
let reply = { ...view, text: "", short: "" }
const calls = []
const toasts = []
const spawned = []
let spec, command, refreshed = 0
const services = {
  Server: {
    RpcAsync: async (rpc, method, input, options) => {
      calls.push({ rpc, method, input, options })
      return { ok: true, json: { output: reply } }
    },
    OnEvent: () => ({ Connect: () => undefined }),
  },
  Sessions: { Routed: () => ({ directory: "/repo" }) },
  Toast: { Show: (toast) => toasts.push(toast) },
}
const ctx = {
  GetService: (name) => (ok(name in services, `the window asked for the ${name} service`), services[name]),
  AddComposerPill: (given) => ((spec = given), { Refresh: () => refreshed++ }),
  AddCommand: (given) => (command = given),
}
const module = { exports: {} }
const require = (name) => (ok(name === "@opencode/plugin", `require(${name})`), { defineWindow: (setup) => setup })
new Function("require", "module", "task", "setInterval", read("gui/init.js"))(require, module, { spawn: (f) => spawned.push(f()) }, () => 0)
module.exports(ctx)
const settle = () => Promise.all(spawned.splice(0))

ok(spec.show({ sessionId: "s", directory: "/repo" }) === null, "nothing before the first reply")
await settle()
ok(calls.length === 1 && calls[0].rpc === "quenching-quota" && calls[0].method === "state" && calls[0].input.directory === "/repo" && calls[0].options.directory === "/repo", "one RPC call, scoped to the folder")
ok(spec.show({ sessionId: "s", directory: "/repo" }) === null && calls.length === 1, "no subscription: no pill, no second call")

reply = view
command.run("")
await settle()
const shown = spec.show({ sessionId: "s", directory: "/repo" })
ok(shown.label === "5h 35%" && shown.tone === "success" && shown.title === view.text && refreshed > 0, "the pill draws the reply")
ok(shown.rows.map((row) => row.label).join() === [view.text, "Detalhe", "Atualizar", "Esconder"].join(), "full band, then the actions")
ok(toasts.length === 1 && toasts[0].description === "d", "the command shows the detail")
reply = { ...view, hidden: true }
command.run("toggle")
await settle()
ok(calls.at(-1).method === "toggle" && spec.show({ sessionId: "s", directory: "/repo" }) === null, "toggle hides the pill")
console.log("ok")
