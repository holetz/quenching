/**
 * The Desktop half over a stand-in host: the manifest asks only for `server-rpc`, the pill, its menu and
 * the command call the plugin's RPC, and the window reaches no network, process or file service.
 *
 *   node integrations/opencode-cache/tests/gui.check.mjs
 */
import { readFileSync } from "node:fs"

const ok = (condition, message) => {
  if (!condition) {
    console.error(`FALHOU: ${message}`)
    process.exit(1)
  }
}
const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8")

const manifest = read("gui/plugin.toml")
ok(/^capabilities = \["server-rpc"\]$/m.test(manifest), "the manifest asks for server-rpc only")
ok(/^entry = "init\.js"$/m.test(manifest), "the manifest names init.js")
ok(JSON.parse(read("package.json")).exports["./gui-experimental"] === "./gui/plugin.toml", "./gui-experimental points at the manifest")

const band = { light: "green", text: "🟢 48 min restantes", short: "48 min · $0.01 · 50K/1M", tone: "success", hidden: false, implicit: false, shouldPopup: false, compactPending: false, cancelLabel: "Cancelar" }
let view = band
let answers = true
const calls = []
const toasts = []
const spawned = []
const events = {}
let spec, command, tick, open = []
const services = {
  Server: {
    RpcAsync: async (rpc, method, input, options) => {
      calls.push({ rpc, method, input, options })
      if (!answers) return { ok: false, status: 0, text: "" }
      return { ok: true, json: { output: method === "state" || method === "toggle" ? view : { ok: true, text: `${method} done`, line: "" } } }
    },
    OnEvent: (type) => ({ Connect: (run) => { events[type.split(".").at(-1)] = run } }),
  },
  Sessions: { Routed: () => ({ id: "s", directory: "/repo" }), Open: () => open },
  Toast: { Show: (toast) => toasts.push(toast) },
}
const ctx = {
  GetService: (name) => (ok(name in services, `the window asked for the ${name} service`), services[name]),
  AddComposerPill: (given) => ((spec = given), { Refresh: () => undefined }),
  AddCommand: (given) => (command = given),
}
const module = { exports: {} }
const require = (name) => (ok(name === "@opencode/plugin", `require(${name})`), { defineWindow: (setup) => setup })
new Function("require", "module", "task", "setInterval", read("gui/init.js"))(require, module, { spawn: (run) => spawned.push(run()) }, (run) => { tick = run })
module.exports(ctx)
const settle = () => Promise.all(spawned.splice(0))
const show = (sessionId = "s") => spec.show({ sessionId, directory: "/repo" })
const last = () => calls.at(-1)

ok(show() === null, "nothing before the first reply")
await settle()
ok(calls.length === 1 && last().rpc === "quenching-cache" && last().method === "state" && last().input.sessionID === "s" && last().options.directory === "/repo", "one RPC call, for this chat, scoped to its folder")
const shown = show()
ok(shown.label === band.short && shown.tone === "success" && shown.title === band.text && calls.length === 1, "the pill draws the reply")
ok(shown.rows.map((row) => row.id).join() === "band,handoff,stats,hide", "the full band, then the actions")

view = { ...band, compactPending: true }
events.changed({ data: { sessionID: "s" } })
await settle()
const pending = show().rows.find((row) => row.id === "nocompact")
ok(pending?.label === "Cancelar", "a pending compaction can be cancelled from the menu")
pending.run()
await settle()
ok(last().method === "cancelCompact" && toasts.at(-1).description === "cancelCompact done", "and the cancel is said")

const before = calls.length
events.changed({ data: { sessionID: "other" } })
events.expired({ data: { sessionID: "other", text: "x" } })
ok(calls.length === before && toasts.length === 1, "a chat this window never drew is not its business")
events.expired({ data: { sessionID: "s", text: "expired!" } })
ok(toasts.at(-1).description === "expired!", "the end of the cache is a toast")

command.run("handoff the parser")
await settle()
ok(last().method === "handoff" && last().input.focus === "the parser" && toasts.at(-1).description === "handoff done", "the command hands off with its focus")
command.run("stats")
await settle()
ok(last().method === "stats" && !("focus" in last().input), "stats sends no other field: the contract refuses it")
command.run("nocompact")
await settle()
ok(last().method === "cancelCompact", "nocompact cancels")
view = { ...band, hidden: true }
command.run("")
await settle()
ok(last().method === "toggle" && show() === null, "no argument hides the pill")

show("closed")
await settle()
const drawn = calls.length
open = [{ id: "s" }]
tick()
await settle()
ok(calls.length === drawn + 1 && last().input.sessionID === "s", "the refresh asks for the open chats only")
answers = false
command.run("stats")
await settle()
ok(toasts.at(-1).variant === "error", "no answer is said, not silent")
console.log("gui: ok")
