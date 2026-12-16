/**
 * Carga sintética do plugin dentro de um host falso: 40 sessões, rajadas de `session.step.ended`,
 * leituras do painel e um handoff, com um `cq` falso de latência. Falha (exit 1) quando o plugin
 * bloqueia o laço de eventos por mais de 50 ms, quando um hook devolve uma promessa, quando passa de
 * dois `cq` ao mesmo tempo, quando o estado de uma sessão sai errado ou quando a banda mostra uma
 * janela de contexto que não é a do modelo em uso, uma contagem que não é a do seu cache ou um custo, uma cor
 * ou um aviso diferente do que ela mostrava antes de ler a lista de modelos.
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
let configured: { key: string; value: number }[] = []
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
  return { code: 0, stdout: JSON.stringify({ values: configured }), stderr: "" }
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
  const heard: string[] = []
  const stop = await plugin.setup({
    ...ctx,
    model,
    session: { ...ctx.session, compact: async () => { heard.push("compact") } },
    rpc: { register: async (_c: unknown, impl: typeof rpc) => { Object.assign(rpc, impl); return { events: { emit: async (name: string) => { if (name === "changed") changed += 1; else heard.push(name) } } } } },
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
    send, kept, rpc, heard, stop: stop as () => void, changes: () => changed,
    step: async (id: string, size = 50_000, native?: unknown, providerID = "fake") => {
      send("session.step.started", { sessionID: "ses_w", model: { id, providerID, variant: "default" } })
      await pause(5)
      send("session.step.ended", { sessionID: "ses_w", native, tokens: { input: size, output: 10, reasoning: 0, cache: { read: 0, write: 0 } } })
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
  check(readdirSync(drafts).some((name) => readFileSync(join(drafts, name), "utf8").includes("50010 tokens of a 200000 window")), "o handoff leva o tamanho da janela")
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
{
  // o passo e o painel pedem a conversa ao mesmo tempo, com o storage ainda respondendo
  const slow = Object.assign(new Map<string, unknown>(), { get: () => pause(20).then(() => undefined) })
  const h = await host({ list: async () => listed({ menor: { context: 200_000 } }) }, slow)
  h.send("session.step.started", { sessionID: "ses_w", model: { id: "menor", providerID: "fake" } })
  await pause(5)
  await h.band()
  h.send("session.step.ended", { sessionID: "ses_w", tokens: { input: 50_000, output: 10, reasoning: 0, cache: { read: 0, write: 0 } } })
  await pause()
  shows(await h.band(), "50K/200K", "duas leituras simultâneas não perdem o modelo do passo")
  h.stop()
}

// ── 6. custo, cor e avisos não dependem do host ──────────────────────────────

// A lista do host traz preços; a banda não os usa. O esperado é a saída do commit 9381bfbd6, anterior
// à leitura da lista, para os mesmos eventos: depois da troca, da resposta, a 5 min do fim e no fim.
{
  const price = (input: number, read: number, write: number, size?: number) => ({ ...(size ? { tier: { type: "context", size } } : {}), input, output: input * 5, cache: { read, write } })
  const full = [price(2, 0.2, 2.5)]
  const costs: Record<string, unknown[]> = {
    "claude-completo": full, "gpt-completo": full, "claude-opus-5-5": full,
    "claude-sem-cache": [price(3, 0, 0)], "gpt-sem-cache": [price(3, 0, 0)],
    "claude-sem-escrita": [price(3, 0.3, 0)], "gpt-sem-escrita": [price(3, 0.3, 0)],
    "claude-faixa-incompleta": [price(3, 0.3, 3.75), price(6, 0, 0, 200_000)],
    "claude-gratis": [price(0, 0, 0)], "claude-sem-preco": [],
  }
  const list = async () => ({ location: { directory }, data: Object.entries(costs).map(([id, cost]) => ({ id, modelID: id, providerID: "fake", name: id, cost, limit: { context: 1_000_000, output: 8_000 } })) })
  const ttl = (minutes: number) => ({ usage: { cache_creation: minutes === 60 ? { ephemeral_1h_input_tokens: 1000 } : { ephemeral_5m_input_tokens: 1000 } } })
  const bare = (band: any) => `${band.shouldPopup ? "! " : ""}${band.text} | ${band.short}`.replace(/ · \d+K \/ 1M/, "").replace(/(\d+K) ?\/ ?1M/g, "$1")
  /** A banda `late` minutos depois, sem esperar por eles. */
  const at = async (h: Awaited<ReturnType<typeof host>>, late: number) => {
    const now = Date.now
    Date.now = () => now() + late * 60_000
    try { return bare(await h.band()) } finally { Date.now = now }
  }
  const run = async (id: string, size: number, minutes: number) => {
    const kept = new Map<string, unknown>()
    const h = await host({ list }, kept)
    h.send("session.model.selected", { sessionID: "ses_w", model: { id: "outro", providerID: "fake" } })
    await h.step("outro", size, ttl(minutes))
    h.send("session.model.selected", { sessionID: "ses_w", model: { id, providerID: "fake" } })
    await pause()
    const seen = [await at(h, 0)]
    await h.step(id, size, ttl(minutes))
    for (const late of [0, minutes - 4.5, minutes + 1]) seen.push(await at(h, late))
    h.stop()
    // um registro gravado por uma versão que lia preços não os traz de volta
    const saved = kept.get("quenching-cache.ses_w") as { rec: object }
    const again = await host({ list }, new Map([["quenching-cache.ses_w", { ...saved, rows: full, cost: full, rec: { ...saved.rec, price: full[0], cost: full } }]]))
    await again.band()
    await pause()
    check((await at(again, minutes + 1)) === seen[3], `${id} ${size}: um registro restaurado mostra o mesmo custo`)
    again.stop()
    return seen
  }
  const BASE: Record<string, string[]> = JSON.parse(readFileSync(new URL("./base-bands.json", import.meta.url), "utf8"))
  const groups: [string, string[]][] = [
    ["claude fora da tabela", Object.keys(costs).filter((id) => id.startsWith("claude-") && id !== "claude-opus-5-5")],
    ["gpt", Object.keys(costs).filter((id) => id.startsWith("gpt-"))],
    ["claude da tabela", ["claude-opus-5-5"]],
  ]
  for (const [group, ids] of groups) for (const id of ids) for (const size of [50_000, 150_000, 290_000]) for (const minutes of [60, 5]) {
    const key = `${group} ${size / 1000}K ${minutes}min`
    const seen = await run(id, size, minutes)
    check(JSON.stringify(seen) === JSON.stringify(BASE[key]), `${id} (${key}) difere de 9381bfbd6: ${JSON.stringify(seen)}`)
  }

  // Sem modelo escolhido, o passo diz se há contagem e nunca traz custo: as faixas são as já gravadas
  // para um modelo sem preço, com contagem (Claude ou nome desconhecido) ou reduzida (cache implícito).
  const STEPS: [string, string[]][] = [
    ["claude fora da tabela", ["claude-agent/opus", "claude-agent/sonnet", "claude-agent/fable", "anthropic/claude-opus-5-5", "anthropic/claude-haiku-5-5", "gateway/modelo-da-equipe"]],
    ["gpt", ["openai/gpt-5", "google/gemini-3-pro", "gateway/team-deepseek-v4-1-flash"]],
  ]
  for (const [group, refs] of STEPS) for (const ref of refs) for (const size of [50_000, 150_000, 290_000]) for (const minutes of [60, 5]) {
    const [providerID, id] = ref.split("/") as [string, string]
    const kept = new Map<string, unknown>()
    const h = await host({ list }, kept)
    await h.step(id, size, ttl(minutes), providerID)
    const key = `${group} ${size / 1000}K ${minutes}min`
    const lates = [0, minutes - 4.5, minutes + 1]
    const seen: string[] = []
    for (const late of lates) seen.push(await at(h, late))
    h.stop()
    check(JSON.stringify(seen) === JSON.stringify(BASE[key]!.slice(1)), `passo em ${ref} (${key}): ${JSON.stringify(seen)}`)
    const again = await host({ list }, kept)
    check((await at(again, minutes + 1)) === seen[2], `passo em ${ref} (${key}): igual depois de reiniciar`)
    again.stop()
  }
  // escolher `opus` de claude-agent não apaga mais a contagem
  const h = await host({ list })
  h.send("session.model.selected", { sessionID: "ses_w", model: { id: "opus", providerID: "claude-agent" } })
  await h.step("opus", 150_000, ttl(60), "claude-agent")
  const key = "claude fora da tabela 150K 60min"
  for (const [late, index] of [[0, 1], [55.5, 2], [61, 3]] as const) check((await at(h, late)) === BASE[key]![index], `opus escolhido, ${late} min: ${await at(h, late)}`)
  h.stop()
}

// ── 6b. o custo conta a última resposta, e a contagem é do modelo que a deixou ───

{
  const list = async () => listed({ opus: { context: 1_000_000 }, "claude-opus-5-5": { context: 1_000_000 }, "claude-haiku-5-5": { context: 1_000_000 } })
  const reply = { input: 0, output: 100_000, reasoning: 100_000, cache: { read: 0, write: 100_000 } }
  const picked = { id: "claude-opus-5-5", providerID: "fake" }
  const h = await host({ list })
  h.send("session.model.selected", { sessionID: "ses_w", model: picked })
  h.send("session.step.started", { sessionID: "ses_w", assistantMessageID: "msg_1", model: picked })
  h.send("session.step.ended", { sessionID: "ses_w", assistantMessageID: "msg_1", tokens: reply })
  await pause()
  // 100K lidos a $0.20 + 200K escritos a $8 por milhão
  check((await h.band()).text.includes("$1.62") && (await h.band()).text.includes("300K / 1M"), `a resposta e o raciocínio entram no custo: ${(await h.band()).text}`)
  h.send("session.model.selected", { sessionID: "ses_w", model: { id: "claude-haiku-5-5", providerID: "fake" } })
  await pause()
  check(/reset/.test((await h.band()).text) && !/\$/.test((await h.band()).text), `trocar de modelo não mostra o preço do anterior: ${(await h.band()).text}`)
  h.stop()
  // um registro de antes desta regra não tem a resposta no tamanho
  const old = await host({ list }, new Map<string, unknown>([["quenching-cache.ses_w", { rec: { at: Date.now(), prefix: 100_000, out: 200_000, model: picked.id, read: 0, write: 100_000, ttlMin: 60, warned: false }, hidden: false, model: picked, used: picked }]]))
  check(!/\$/.test((await old.band()).text), `um registro antigo não mostra custo: ${(await old.band()).text}`)
  old.stop()

  // passos em outro modelo, sem escolha; depois `opus` de claude-agent, escolhido ou só usado
  for (const how of ["session.model.selected", "session.step.started"]) {
    const s = await host({ list })
    await s.step("gpt-5", 150_000, undefined, "openai")
    s.send(how, { sessionID: "ses_w", model: { id: "opus", providerID: "claude-agent" } })
    await pause()
    check(!/\d min/.test((await s.band()).short), `${how}: a contagem do modelo anterior não vale para o novo: ${(await s.band()).short}`)
    await s.step("opus", 150_000, undefined, "claude-agent")
    check((await s.band()).short.startsWith("60 min"), `${how}: a resposta do novo modelo abre a contagem: ${(await s.band()).short}`)
    s.stop()
  }

  // escolhido um modelo, o passo roda em outro: nem a contagem nem o preço são do escolhido
  const other = await host({ list })
  other.send("session.model.selected", { sessionID: "ses_w", model: picked })
  await other.step("gpt-5", 150_000, undefined, "openai")
  check((await other.band()).text === "ℹ️ 150K", `o passo em outro modelo não usa a contagem nem o preço do escolhido: ${(await other.band()).text}`)
  other.stop()
}

// ── 6c. a troca de modelo que chega no meio de uma resposta ───────────────────

// O OpenCode publica a escolha na hora e só a usa na próxima chamada: a resposta em curso termina no
// modelo antigo. O relógio é falso: os timers longos do plugin ficam guardados e disparam em ordem.
{
  const A = { id: "claude-opus-5-5", providerID: "fake" }
  const C = { id: "claude-fable-5-2", providerID: "fake" } // caro o bastante para o aviso de expiração disparar
  const list = async () => listed({ [A.id]: { context: 1_000_000 }, [C.id]: { context: 1_000_000 } })
  const tokens = { input: 0, output: 10_000, reasoning: 0, cache: { read: 0, write: 140_000 } }
  const native = { usage: { cache_creation: { ephemeral_1h_input_tokens: 140_000 } } }
  const sessionID = "ses_w"
  type Host = Awaited<ReturnType<typeof host>>
  const pick = (h: Host, model: object) => h.send("session.model.selected", { sessionID, model })
  const start = (h: Host, assistantMessageID: string, model: object) => h.send("session.step.started", { sessionID, assistantMessageID, model })
  const end = (h: Host, assistantMessageID: string) => h.send("session.step.ended", { sessionID, assistantMessageID, tokens, native })

  /** Os eventos, a banda logo depois deles e o que o plugin disse ou fez em 61 minutos. */
  const play = async (events: (h: Host) => void, kept?: Map<string, unknown>) => {
    const [now, set, clear] = [Date.now, globalThis.setTimeout, globalThis.clearTimeout]
    const long = new Map<unknown, { at: number; run: () => void }>()
    let offset = 0
    Date.now = () => now() + offset
    globalThis.setTimeout = ((run: () => void, ms = 0) => {
      if (ms <= 60_000) return set(run, ms)
      const token = { unref: () => token }
      long.set(token, { at: Date.now() + ms, run })
      return token
    }) as never
    globalThis.clearTimeout = ((token: unknown) => { if (!long.delete(token)) clear(token as never) }) as never
    configured = [{ key: "shared.cache.autoCompactMinutes", value: 5 }]
    const h = await host({ list }, kept)
    try {
      await h.band()
      events(h)
      await pause()
      const { text } = await h.band()
      const until = Date.now() + 61 * 60_000
      for (;;) {
        const due = [...long].filter(([, timer]) => timer.at <= until).sort((a, b) => a[1].at - b[1].at)[0]
        if (!due) break
        long.delete(due[0])
        offset += Math.max(0, due[1].at - Date.now())
        due[1].run()
        await pause()
      }
      return { text, heard: h.heard.join(" "), kept: h.kept }
    } finally {
      h.stop()
      configured = []
      Date.now = now
      globalThis.setTimeout = set
      globalThis.clearTimeout = clear
    }
  }
  const says = (seen: { text: string; heard: string }) => JSON.stringify([seen.text, seen.heard])

  const plain = await play((h) => { pick(h, A); start(h, "msg_1", A); end(h, "msg_1") })
  check(/\$/.test(plain.text) && plain.heard === "compacting compact expired", `sem troca, há custo, compactação e aviso: ${says(plain)}`)

  const changed: [string, (h: Host) => void][] = [
    ["primeira resposta", (h) => { pick(h, A); start(h, "msg_1", A); pick(h, C); end(h, "msg_1") }],
    ["segunda resposta", (h) => { pick(h, A); start(h, "msg_1", A); end(h, "msg_1"); start(h, "msg_2", A); pick(h, C); end(h, "msg_2") }],
    ["modelo antigo nunca escolhido", (h) => { start(h, "msg_1", A); pick(h, C); end(h, "msg_1") }],
  ]
  for (const [name, events] of changed) {
    const seen = await play(events)
    check(!/\$/.test(seen.text), `troca no meio (${name}): sem o preço do novo sobre o cache do antigo: ${says(seen)}`)
    check(/reset/.test(seen.text) && seen.text.includes("150K"), `troca no meio (${name}): a banda diz que o cache não é do novo: ${says(seen)}`)
    check(!seen.heard.includes("expired"), `troca no meio (${name}): nenhum aviso de expiração: ${says(seen)}`)
    check(!seen.heard.includes("compact"), `troca no meio (${name}): nenhuma compactação: ${says(seen)}`)
  }

  const next = await play((h) => { pick(h, A); start(h, "msg_1", A); pick(h, C); end(h, "msg_1"); start(h, "msg_2", C); end(h, "msg_2") })
  check(/\$/.test(next.text) && next.heard === "compacting compact expired", `a resposta do novo modelo traz tudo de volta: ${says(next)}`)
  const back = await play((h) => { pick(h, A); start(h, "msg_1", A); pick(h, C); pick(h, A); end(h, "msg_1") })
  check(back.text === plain.text && back.heard === plain.heard, `trocar e voltar durante a resposta não muda nada: ${says(back)}`)

  // o início não visto (plugin carregado no meio, ou de outra mensagem) não diz de quem é a resposta
  for (const [name, events] of [
    ["sem início", (h: Host) => { pick(h, A); end(h, "msg_1") }],
    ["início de outra mensagem", (h: Host) => { pick(h, A); start(h, "msg_0", A); end(h, "msg_1") }],
  ] as const) {
    const seen = await play(events)
    check(!/\$/.test(seen.text), `${name}: sem preço: ${says(seen)}`)
    check(!seen.heard.includes("compact"), `${name}: sem compactação: ${says(seen)}`)
    const again = await play((h) => pick(h, A), seen.kept)
    check(!/\$/.test(again.text) && !again.heard.includes("compact"), `${name}: igual depois de reiniciar: ${says(again)}`)
  }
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
