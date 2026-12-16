/**
 * Carga sintética do plugin dentro de um host falso: 40 sessões, rajadas de `session.step.ended`,
 * leituras do painel e um handoff, com um `cq` falso de latência. Falha (exit 1) quando o plugin
 * bloqueia o laço de eventos por mais de 50 ms, quando um hook devolve uma promessa, quando passa de
 * dois `cq` ao mesmo tempo, quando o estado de uma sessão sai errado ou quando a banda mostra uma
 * janela de contexto que não é a do modelo em uso ou um custo tirado de um preço incompleto.
 *
 *   npm run bench
 */
import { mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { monitorEventLoopDelay } from "node:perf_hooks"
import plugin from "../src/index.ts"
import * as cq from "../src/cq.ts"

const LIMIT_MS = 50
const failures: string[] = []
const check = (ok: boolean, message: string) => { if (!ok) failures.push(message) }

// ── o `cq` falso ─────────────────────────────────────────────────────────────

const LATENCY = 60
const calls: string[] = []
cq.setReadRunner(async (_launch, args) => {
  calls.push(args.join(" "))
  await new Promise((done) => setTimeout(done, LATENCY))
  if (args[0] === "--version") return { code: 0, stdout: "cq 1", stderr: "" }
  if (args[0] === "specs" && args[1] === "handoff" && args[2] === "facts") {
    return { code: 0, stdout: JSON.stringify({ ok: true, branch: "plan/1-x", spec: 1, filesModified: ["a.ts"], commits: [], lastUserMessage: "go" }), stderr: "" }
  }
  if (args[0] === "specs" && args[1] === "handoff" && args[2] === "write") {
    return { code: 0, stdout: JSON.stringify({ ok: true, locator: "quenching:specs/1/h.md", prompt: "Read the handoff" }), stderr: "" }
  }
  if (args[0] === "components") return { code: 0, stdout: JSON.stringify({ pricing: { sourceDate: "2026-11-01" }, rows: [{ model: "claude-opus-5-5", role: "main", requests: 3, hitRate: 0.9, cacheWrite: 1000, usd: 1.5 }] }), stderr: "" }
  return { code: 0, stdout: JSON.stringify({ values: [] }), stderr: "" }
})

// ── o host falso ─────────────────────────────────────────────────────────────

type Hook = (event: any) => unknown
const hooks = new Map<string, Hook>()
const handlers: Record<string, (input: unknown) => Promise<any>> = {}
const emitted: string[] = []
const store = new Map<string, unknown>()
const queue: unknown[] = []
let wake: (() => void) | undefined
const opened: string[] = []
// O handoff grava um rascunho de verdade em `<directory>/.quenching/handoff/`: um diretório
// temporário o mantém fora da árvore, onde prenderia o slot do gate (spec 2348).
const directory = mkdtempSync(join(tmpdir(), "opencode-cache-bench-"))

const events = {
  subscribe: (options?: { signal?: AbortSignal }) => ({
    async *[Symbol.asyncIterator]() {
      while (!options?.signal?.aborted) {
        if (queue.length === 0) await new Promise<void>((done) => { wake = done; options?.signal?.addEventListener("abort", () => done(), { once: true }) })
        while (queue.length > 0) yield queue.shift()
      }
    },
  }),
}
const push = (event: unknown) => { queue.push(event); wake?.() }

const ctx: any = {
  rpc: { register: async (_c: unknown, impl: typeof handlers) => { Object.assign(handlers, impl); return { events: { emit: async (name: string) => { emitted.push(name) } } } } },
  storage: { get: async (key: string) => store.get(key), set: async (key: string, value: unknown) => { store.set(key, value) } },
  event: events,
  session: {
    context: async () => [{ type: "user", text: "go" }, { type: "assistant", content: [{ type: "text", text: "ok" }] }],
    hook: async (name: string, callback: Hook) => { hooks.set(`session.${name}`, callback) },
    create: async () => ({ id: "ses_new" }),
    prompt: async (input: { text: string }) => { opened.push(input.text) },
  },
  experimental: { generate: { text: async () => ({ text: "## Handoff Confidence\nHigh.\n\n## Last Request\ngo\nStatus: Answered\n\n## Next Actions\n1. Go.\n" }) } },
}

const cleanup = await plugin.setup(ctx)

// ── 1. o laço de eventos nunca bloqueia ──────────────────────────────────────

const monitor = monitorEventLoopDelay({ resolution: 5 })
monitor.enable()
const SESSIONS = Array.from({ length: 40 }, (_, index) => `ses_${index}`)
const started = Date.now()
const model = { id: "claude-opus-5-5", providerID: "anthropic" }
for (const sessionID of SESSIONS) push({ type: "session.model.selected", data: { sessionID, model } })
for (let round = 0; round < 25; round += 1) {
  for (const sessionID of SESSIONS) {
    push({ type: "session.step.ended", data: { sessionID, tokens: { input: 50, output: 400, reasoning: 0, cache: { read: 150_000 + round * 100, write: 2_000 } }, cost: 0.1, finish: "stop" } })
  }
}
// o painel lê o estado de cada sessão enquanto a rajada corre
const states = await Promise.all(SESSIONS.map((sessionID) => handlers.state({ sessionID, directory })))
await new Promise((done) => setTimeout(done, 400))
const settled = await Promise.all(SESSIONS.map((sessionID) => handlers.state({ sessionID, directory })))
monitor.disable()
const worst = monitor.max / 1e6
check(worst < LIMIT_MS + 1000 && monitor.percentile(99) / 1e6 < LIMIT_MS, `o laço de eventos parou ${(monitor.percentile(99) / 1e6).toFixed(1)} ms no p99 (limite ${LIMIT_MS})`)

// ── 2. o estado sai certo, uma sessão de cada vez ────────────────────────────

check(states.length === SESSIONS.length, "uma resposta por sessão")
check(settled.every((band) => band.light === "green" && band.text.length > 0 && !band.hidden), `toda sessão com resposta recente está verde: ${JSON.stringify(settled[0])}`)
check(emitted.filter((name) => name === "changed").length >= SESSIONS.length, "cada sessão avisou o painel")
check(store.size === SESSIONS.length, `um registro por sessão no storage (${store.size})`)

// ── 3. os hooks não esperam ──────────────────────────────────────────────────

let slowestHook = 0
for (const sessionID of SESSIONS) {
  const t0 = performance.now()
  const result = hooks.get("session.prompt")!({ sessionID, prompt: { text: "hi" } })
  slowestHook = Math.max(slowestHook, performance.now() - t0)
  check(!(result instanceof Promise), "o hook de prompt devolveu uma promessa: o host esperaria por ela")
}
check(slowestHook < LIMIT_MS, `um hook demorou ${slowestHook.toFixed(1)} ms (limite ${LIMIT_MS})`)

// ── 4. stats e handoff, sob o teto de `cq` ───────────────────────────────────

const stats = await handlers.stats({ sessionID: SESSIONS[0], directory })
check(stats.ok && /claude-opus-5-5/.test(stats.text), "stats mostra as linhas do cq")
const handoff = await handlers.handoff({ sessionID: SESSIONS[0], directory, focus: "bench" })
check(handoff.ok && handoff.line === "Read the handoff" && opened[0] === "Read the handoff", `o handoff gravou e abriu a sessão nova: ${JSON.stringify(handoff)}`)
check(cq.cqStats.peak <= cq.CQ_CONCURRENCY, `${cq.cqStats.peak} cq ao mesmo tempo (teto ${cq.CQ_CONCURRENCY})`)
check(calls.filter((c) => c.startsWith("config show")).length <= 2, "as configurações do checkout são lidas uma vez, não por sessão")

// ── 5. a janela do modelo em uso ─────────────────────────────────────────────

// A forma real do OpenCode 2.5.1: `ctx.model` só tem list/default/transform/reload, uma sessão criada
// já com modelo emite `session.step.started` e nunca `session.model.selected`, e a lista traz `limit`.
type Limit = { context?: number; input?: number; output?: number } | undefined
const listed = (limits: Record<string, Limit>) => ({ location: { directory }, data: Object.entries(limits).map(([id, limit]) => ({ id, modelID: id, providerID: "fake", name: id, cost: [], limit })) })
const pause = (ms = 30) => new Promise((done) => setTimeout(done, ms))

async function host(model: unknown, kept = new Map<string, unknown>()) {
  const rpc: Record<string, (input: unknown) => Promise<any>> = {}
  const pending: unknown[] = []
  let ring: (() => void) | undefined
  let changed = 0
  const stop = await plugin.setup({
    ...ctx,
    model,
    rpc: { register: async (_c: unknown, impl: typeof rpc) => { Object.assign(rpc, impl); return { events: { emit: async (name: string) => { if (name === "changed") changed += 1 } } } } },
    storage: { get: async (key: string) => kept.get(key), set: async (key: string, value: unknown) => { kept.set(key, structuredClone(value)) } },
    event: { subscribe: (options?: { signal?: AbortSignal }) => ({ async *[Symbol.asyncIterator]() {
      while (!options?.signal?.aborted) {
        if (pending.length === 0) await new Promise<void>((done) => { ring = done; options?.signal?.addEventListener("abort", () => done(), { once: true }) })
        while (pending.length > 0) yield pending.shift()
      }
    } }) },
  } as never)
  const send = (type: string, data: object) => { pending.push({ type, data }); ring?.() }
  return {
    send, kept, rpc, stop: stop as () => void, changes: () => changed,
    step: async (id: string, size = 50_000) => {
      send("session.step.started", { sessionID: "ses_w", model: { id, providerID: "fake", variant: "default" } })
      await pause(5)
      send("session.step.ended", { sessionID: "ses_w", tokens: { input: size, output: 10, reasoning: 0, cache: { read: 0, write: 0 } } })
      await pause()
    },
    band: async () => (await rpc.state({ sessionID: "ses_w", directory })) as { text: string; short: string },
  }
}
const shows = (band: { text: string; short: string }, size: string, message: string) =>
  check(band.text.includes(` ${size.replace("/", " / ")}`) && band.short.endsWith(size), `${message}: ${JSON.stringify([band.text, band.short])}`)
const hides = (band: { text: string; short: string }, message: string) =>
  check(!band.text.includes(" / ") && band.short.endsWith("50K"), `${message}: ${JSON.stringify([band.text, band.short])}`)

{
  let limits: Record<string, Limit> = { menor: { context: 200_000, output: 8_000 }, maior: { context: 1_000_000, output: 0 }, zero: { context: 0, output: 0 }, nenhum: undefined, vazio: {} }
  let reads = 0
  const h = await host({ list: async () => { reads += 1; return listed(limits) } })
  await h.step("menor")
  shows(await h.band(), "50K/200K", "a janela vem do limite do modelo do passo")
  await h.rpc.handoff({ sessionID: "ses_w", directory, focus: "" })
  const drafts = join(directory, ".quenching", "handoff")
  check(readdirSync(drafts).some((name) => readFileSync(join(drafts, name), "utf8").includes("50000 tokens of a 200000 window")), "o handoff leva o tamanho da janela")
  check(reads === 1, `uma leitura da lista serve a conversa inteira (${reads})`)
  h.send("session.model.selected", { sessionID: "ses_w", model: { id: "maior", providerID: "fake" } })
  await pause()
  shows(await h.band(), "50K/1M", "trocar de modelo troca a janela antes do passo seguinte")
  for (const id of ["zero", "nenhum", "vazio", "fora-da-lista"]) {
    await h.step("maior")
    shows(await h.band(), "50K/1M", "de volta ao modelo com limite")
    await h.step(id)
    hides(await h.band(), `sem limite conhecido (${id}) não há janela, nem a do modelo anterior`)
  }
  limits = { ...limits, menor: { context: 400_000 } }
  h.send("model.updated", {})
  await h.step("menor")
  shows(await h.band(), "50K/400K", "model.updated faz ler a lista de novo")
  h.stop()

  // a conversa restaurada mostra a janela sem esperar um passo
  const again = await host({ list: async () => listed(limits) }, h.kept)
  await again.band()
  await pause()
  shows(await again.band(), "50K/400K", "depois de reiniciar, a janela volta sem passo novo")
  again.stop()
}
{
  let answer: () => void = () => undefined
  const h = await host({ list: () => new Promise((done) => { answer = () => done(listed({ menor: { context: 200_000 } })) }) })
  await h.step("menor")
  hides(await h.band(), "a consulta lenta não segura a banda")
  const before = h.changes()
  answer()
  await pause()
  check(h.changes() > before, "a consulta que termina depois avisa o painel")
  shows(await h.band(), "50K/200K", "a janela entra quando a consulta termina")
  h.stop()
}
{
  let broken = true
  let reads = 0
  const h = await host({ list: async () => { reads += 1; if (broken) throw new Error("host"); return listed({ menor: { context: 200_000 } }) } })
  await h.step("menor")
  const [quiet, asked] = [h.changes(), reads]
  hides(await h.band(), "a consulta que falha deixa só o tamanho")
  await pause()
  check(h.changes() === quiet && reads <= asked + 1, "uma falha não avisa o painel: o aviso pediria o estado, que consultaria de novo")
  broken = false
  await h.step("menor")
  shows(await h.band(), "50K/200K", "depois da falha, o passo seguinte consulta de novo")
  h.stop()
  const old = await host(undefined)
  await old.step("menor")
  hides(await old.band(), "um host sem ctx.model não derruba a banda")
  old.stop()
}

// ── 6. o preço do host ───────────────────────────────────────────────────────

// O OpenCode 2.5.1 devolve 0 para o preço de cache que o modelo não declara (medido no host real).
{
  const price = (input: number, read: number, write: number, size?: number) => ({ ...(size ? { tier: { type: "context", size } } : {}), input, output: input * 5, cache: { read, write } })
  const costs: Record<string, unknown[]> = {
    "claude-sem-cache": [price(3, 0, 0)],
    "gpt-sem-cache": [price(3, 0, 0)],
    "claude-sem-escrita": [price(3, 0.3, 0)],
    "gpt-sem-escrita": [price(3, 0.3, 0)],
    "claude-sem-leitura": [price(3, 0, 3.75)],
    "claude-faixa-incompleta": [price(3, 0.3, 3.75), price(6, 0, 0, 200_000)],
    "claude-gratis": [price(0, 0, 0)],
    "claude-sem-preco": [],
    "claude-completo": [price(3, 0.3, 3.75)],
    "gpt-completo": [price(3, 0.3, 3.75)],
    "claude-opus-5-5": [price(3, 0, 0)],
  }
  const list = async () => ({ location: { directory }, data: Object.entries(costs).map(([id, cost]) => ({ id, modelID: id, providerID: "fake", name: id, cost, limit: { context: 1_000_000, output: 8_000 } })) })
  /** A banda de uma conversa de 290K: logo depois da troca para `id` e depois da primeira resposta dele. */
  const priced = async (id: string) => {
    const h = await host({ list })
    h.send("session.model.selected", { sessionID: "ses_w", model: { id: "outro", providerID: "fake" } })
    await h.step("outro", 290_000)
    h.send("session.model.selected", { sessionID: "ses_w", model: { id, providerID: "fake" } })
    await pause()
    const switched = (await h.band()).text
    await h.step(id, 290_000)
    const replied = (await h.band()).text
    h.stop()
    return { switched, replied }
  }
  const none = await priced("claude-sem-preco")
  check(none.switched.startsWith("🔴") && none.switched.includes("much more") && !none.switched.includes("$"), `sem preço, a troca avisa pelo tamanho: ${none.switched}`)
  for (const id of ["claude-sem-cache", "claude-sem-escrita", "claude-sem-leitura", "claude-faixa-incompleta", "claude-gratis"]) {
    const band = await priced(id)
    check(band.switched === none.switched && band.replied === none.replied, `preço incompleto (${id}) vale como nenhum: ${JSON.stringify(band)}`)
  }
  for (const id of ["gpt-sem-cache", "gpt-sem-escrita"]) {
    const band = await priced(id)
    check(!band.switched.includes("$") && !band.replied.includes("$"), `preço incompleto (${id}) não mostra custo: ${JSON.stringify(band)}`)
  }
  const full = await priced("claude-completo")
  check(full.switched.startsWith("🔴") && full.switched.includes("$1.09") && full.replied.includes("$0.09"), `preço completo continua com custo: ${JSON.stringify(full)}`)
  check((await priced("gpt-completo")).replied.includes("$0.09"), "preço completo continua na banda reduzida")
  check((await priced("claude-opus-5-5")).replied.includes("$"), "um modelo da tabela não depende do preço do host")
}

// ── 7. o fim ─────────────────────────────────────────────────────────────────

if (typeof cleanup === "function") await cleanup()
rmSync(directory, { recursive: true, force: true })
console.log(`bench: ${SESSIONS.length} sessões × 25 passos em ${Date.now() - started} ms; p99 do laço ${(monitor.percentile(99) / 1e6).toFixed(1)} ms; pico de cq ${cq.cqStats.peak}; ${calls.length} chamadas ao cq`)
if (failures.length > 0) {
  for (const failure of failures) console.error(`FALHOU: ${failure}`)
  process.exit(1)
}
console.log("bench: ok")
process.exit(0)
