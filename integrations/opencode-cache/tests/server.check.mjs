/**
 * The server plugin over a stand-in host and a stand-in `cq`: nothing reaches the model, the band keeps
 * the right model's window, cost and countdown, and the opt-in compaction fires only when it should.
 *
 *   node --experimental-strip-types integrations/opencode-cache/tests/server.check.mjs
 */
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { register } from "node:module"
import { tmpdir } from "node:os"
import { join } from "node:path"

let failed = 0
const ok = (condition, message) => {
  if (!condition) {
    console.error(`FALHOU: ${message}`)
    failed += 1
  }
}

// The host provides `@opencode/plugin`; both `define`s are the identity, so the check needs no install.
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, next) {
  const stub = { "@opencode/plugin": "Plugin", "@opencode/plugin/rpc": "Rpc" }[specifier]
  return stub ? { url: "data:text/javascript,export const " + stub + " = { define: (x) => x }", shortCircuit: true } : next(specifier, context)
}`))

const scratch = mkdtempSync(join(tmpdir(), "cache-server-"))
const directory = join(scratch, "project")
mkdirSync(directory)
// A checkout that was read speaks Portuguese; the fallback speaks English. `ready` tells them apart.
writeFileSync(join(directory, "AGENTS.md"), "Language: pt-BR\n")
const log = join(scratch, "cq.log")
const config = join(scratch, "config.json")
const cq = join(scratch, "cq")
// The person deletes the chat while the settings are being read: with `deleting` there, the read itself does it.
const deleting = join(scratch, "delete-on-read")
const deleted = join(scratch, "deleted")
writeFileSync(cq, `#!/bin/sh
echo "start $*" >> '${log}'
case "$*" in
  slow) sleep 0.05 ;;
  "config show"*) [ -e '${deleting}' ] && : > '${deleted}'; cat '${config}' ;;
  "specs handoff facts"*) echo '{"ok":true,"branch":"plan/1-x","spec":1,"filesModified":["a.ts"],"commits":[],"lastUserMessage":"go"}' ;;
  "specs handoff write"*) echo '{"ok":true,"locator":"quenching:specs/1/h.md","prompt":"Read the handoff"}' ;;
  "components session cache"*) echo '{"pricing":{"sourceDate":"2026-11-01"},"rows":[{"model":"claude-opus-5-5","role":"main","requests":3,"hitRate":0.9,"cacheWrite":1000,"usd":1.5}]}' ;;
esac
echo "end" >> '${log}'
`)
chmodSync(cq, 0o755)
process.env.QUENCHING_CQ = cq
const configure = (values) => writeFileSync(config, JSON.stringify({ values: Object.entries(values).map(([key, value]) => ({ key, value })) }))
configure({})
const calls = () => readFileSync(log, "utf8").split("\n")

const { default: plugin } = await import("../src/index.ts")
const { cqRun } = await import("../src/cq.ts")

/** Counted turns of the event loop: everything the stand-in host answers resolves inside them. */
const settle = async () => { for (let turn = 0; turn < 20; turn += 1) await new Promise((done) => setImmediate(done)) }
/** Reaching any member not listed is the failure: a tool, an instruction or a synthetic message. */
const only = (name, target) => new Proxy(target, { get: (t, key) => (ok(key in t, `the server plugin reached ${name}.${String(key)}`), t[key]) })

const sessionID = "ses_w"
const at = { sessionID, directory }
const listed = (limits) => async () => ({ data: Object.entries(limits).map(([id, context]) => ({ id, providerID: "fake", cost: [{ input: 99, output: 99, cache: { read: 99, write: 99 } }], limit: { context } })) })

async function host({ list = listed({}), kept = new Map(), parents = {}, generate } = {}) {
  const gone = new Set() // chats the person deleted
  const hold = {} // what the next call to the host waits on
  const queue = []
  const heard = []
  const opened = []
  const prompts = []
  const hooks = {}
  const rpc = {}
  let wake
  const stop = await plugin.setup(only("ctx", {
    rpc: { register: async (_definition, given) => (Object.assign(rpc, given), { events: { emit: async (name) => { heard.push(name) } } }) },
    storage: only("ctx.storage", { get: async (key) => (await hold.storage, kept.get(key)), set: async (key, value) => { kept.set(key, structuredClone(value)) } }),
    model: only("ctx.model", { list }),
    event: only("ctx.event", { subscribe: ({ signal }) => ({ async *[Symbol.asyncIterator]() {
      while (!signal.aborted) {
        if (queue.length === 0) await new Promise((done) => { wake = done; signal.addEventListener("abort", done, { once: true }) })
        while (queue.length > 0) yield queue.shift()
      }
    } }) }),
    session: only("ctx.session", {
      hook: async (name, callback) => { hooks[name] = callback },
      compact: async () => { heard.push("compact") },
      generate: async (input) => {
        heard.push("generate")
        flying += 1
        try { return await generate(input) } finally { flying -= 1 }
      },
      get: async ({ sessionID }) => {
        await hold.get?.(sessionID)
        if (gone.has(sessionID) || existsSync(deleted)) throw new Error("Session not found")
        return { id: sessionID, parentID: parents[sessionID] }
      },
      context: async () => [{ type: "user", text: "go" }, { type: "assistant", content: [{ type: "text", text: "ok" }] }],
      create: async () => ({ id: "ses_new" }),
      prompt: async (input) => { opened.push(input) },
    }),
    experimental: only("ctx.experimental", { generate: { text: async (input) => (prompts.push(input), { text: "## Last Request\ngo\n\n## Next Actions\n1. Go.\n" }) } }),
  }))
  const h = {
    rpc, heard, opened, prompts, hooks, kept, stop, gone, hold,
    send: (type, data = {}) => { queue.push({ type, data: { sessionID, ...data } }); wake?.() },
    band: () => rpc.state(at),
    pick: (model) => h.send("session.model.selected", { model }),
    start: (assistantMessageID, model) => h.send("session.step.started", { assistantMessageID, model }),
    end: (assistantMessageID, tokens = REPLY) => h.send("session.step.ended", { assistantMessageID, tokens, native: ONE_HOUR }),
    reply: async (model, tokens) => { h.start("msg", model); h.end("msg", tokens); await settle() },
  }
  // Another chat's empty band: it speaks Portuguese once the folder's settings were read.
  while (!(await rpc.state({ sessionID: "ses_ready", directory })).text.includes("começa")) await new Promise((done) => setTimeout(done, 5))
  await h.band() // the window that shows the chat: its folder is what the timers go by
  await settle()
  return h
}

const ONE_HOUR = { usage: { cache_creation: { ephemeral_1h_input_tokens: 140_000 } } }
const REPLY = { input: 0, output: 10_000, reasoning: 0, cache: { read: 0, write: 140_000 } }
const SMALL = { input: 50_000, output: 10, reasoning: 0, cache: { read: 0, write: 0 } }
const A = { id: "claude-opus-5-5", providerID: "fake" }
const C = { id: "claude-fable-5-2", providerID: "fake" }

// ── nothing for the model ────────────────────────────────────────────────────

{
  const h = await host()
  ok(Object.keys(h.hooks).join() === "prompt", `one hook, the prompt's: ${Object.keys(h.hooks)}`)
  h.pick(A)
  await h.reply(A)
  const event = Object.freeze({ sessionID, prompt: Object.freeze({ text: "hi" }) })
  ok(h.hooks.prompt(event) === undefined, "the prompt hook returns nothing and is never awaited")
  await settle()
  ok(h.opened.length === 0 && h.prompts.length === 0, "following a chat sends no prompt")

  const stats = await h.rpc.stats(at)
  ok(stats.ok && /claude-opus-5-5/.test(stats.text), "stats shows cq's rows")
  const handoff = await h.rpc.handoff({ ...at, focus: "a b; c" })
  ok(handoff.ok && h.prompts.length === 1 && h.opened.length === 1 && h.opened[0].text === "Read the handoff" && h.opened[0].sessionID === "ses_new", `the handoff the person asked for opens a new chat, never this one: ${JSON.stringify(handoff)}`)
  ok(calls().some((line) => line.startsWith("start specs handoff write --from .quenching/handoff/draft-") && line.includes("--focus a b; c")), "the handoff goes through `cq specs handoff`")
  ok(readdirSync(join(directory, ".quenching/handoff")).length === 1, "one draft on disk")
  h.stop()
}

// ── the model in use: window, cost and countdown ─────────────────────────────

{
  const limits = { small: 200_000, big: 1_000_000, zero: 0 }
  let reads = 0
  const h = await host({ list: async () => (reads += 1, listed(limits)()) })
  const shows = async (end, message) => { const { short } = await h.band(); ok(short.endsWith(end), `${message}: ${short}`) }
  await h.reply({ id: "small", providerID: "fake" }, SMALL)
  await shows("50K/200K", "the window is the step's model's")
  ok(reads === 1, `one read of the model list serves the chat (${reads})`)
  h.pick({ id: "big", providerID: "fake" })
  await settle()
  await shows("50K/1M", "a pick changes the window before the next step")
  await h.reply({ id: "zero", providerID: "fake" }, SMALL)
  await shows("50K", "a declared 0 is no known limit")
  limits.small = 400_000
  h.send("model.updated")
  await h.reply({ id: "small", providerID: "fake" }, SMALL)
  await shows("50K/400K", "model.updated reads the list again")
  h.stop()
  const again = await host({ list: listed(limits), kept: h.kept })
  await again.band()
  await settle()
  ok((await again.band()).short.endsWith("50K/400K"), "after a restart the window is back with no new step")
  again.stop()
}
{
  let broken = true
  const h = await host({ list: async () => { if (broken) throw new Error("host"); return listed({ small: 200_000 })() } })
  await h.reply({ id: "small", providerID: "fake" }, SMALL)
  const quiet = h.heard.length
  ok((await h.band()).short.endsWith("50K"), "a failed list leaves the size only")
  await settle()
  ok(h.heard.length === quiet, "a failed list does not redraw, which would ask again for ever")
  broken = false
  await h.reply({ id: "small", providerID: "fake" }, SMALL)
  ok((await h.band()).short.endsWith("50K/200K"), "and the next step asks again")
  h.stop()
}
{
  const h = await host()
  h.pick(A)
  await h.reply(A, { input: 0, output: 100_000, reasoning: 100_000, cache: { read: 0, write: 100_000 } })
  // 100K read at $0.20 and 200K written at $8 per million
  ok((await h.band()).text.includes("$1.62"), `the reply and its reasoning are in the cost, at quenching's price: ${(await h.band()).text}`)
  h.pick({ id: "claude-haiku-5-5", providerID: "fake" })
  await settle()
  ok(/zerado/.test((await h.band()).text) && !(await h.band()).text.includes("$"), "a new model shows no cost of the old one")
  h.pick(A)
  await h.reply({ id: "gpt-5", providerID: "openai" }, SMALL)
  ok((await h.band()).text === "ℹ️ 50K", `a step on another model uses neither the picked one's countdown nor its price: ${(await h.band()).text}`)
  h.stop()
}

// ── the expiry and the compaction, under a fake clock ────────────────────────

/** The settings' read is a real file and a real process: nothing is decided while either is under way. */
const busy = () => process.getActiveResourcesInfo().some((kind) => /Req|ProcessWrap/.test(kind))
let flying = 0 // re-reads the host has not answered yet
const quiet = async () => {
  while (busy() || flying > 0) await settle()
  await settle()
  if (busy() || flying > 0) await quiet()
}

/**
 * The timers' clock and the wall clock, apart: a long timer is kept and fired in order when the
 * timers' clock reaches it, and `sleep` moves the wall alone, as a suspended machine does.
 */
function clocks() {
  const real = [Date.now, globalThis.setTimeout, globalThis.clearTimeout]
  const [now, set, clear] = real
  const long = new Map()
  let ticked = 0
  let slept = 0
  Date.now = () => now() + ticked + slept
  globalThis.setTimeout = (run, ms = 0, ...rest) => {
    if (ms < 60_000) return set(run, ms, ...rest)
    const token = { unref: () => token }
    long.set(token, { at: ticked + ms, run })
    return token
  }
  globalThis.clearTimeout = (token) => { if (!long.delete(token)) clear(token) }
  return {
    armed: () => long.size,
    sleep: (minutes) => { slept += minutes * 60_000 },
    async run(minutes, after) {
      const until = ticked + minutes * 60_000
      for (;;) {
        const due = [...long].filter(([, timer]) => timer.at <= until).sort((a, b) => a[1].at - b[1].at)[0]
        if (!due) break
        long.delete(due[0])
        ticked = Math.max(ticked, due[1].at)
        due[1].run()
        await quiet()
        await after?.()
      }
    },
    restore: () => { [Date.now, globalThis.setTimeout, globalThis.clearTimeout] = real },
  }
}

/** Plays `events`, then `minutes` of timers; `before` and `during` change the world in between. */
async function play(events, { values = { "shared.cache.autoCompactMinutes": 5 }, kept, parents, generate, before, during, minutes = 61 } = {}) {
  configure(values)
  const h = await host({ kept, parents, generate })
  const clock = clocks()
  try {
    events(h)
    await settle()
    const { text } = await h.band()
    h.heard.length = 0
    await before?.(h, clock)
    await clock.run(minutes, () => during?.(h, clock))
    return { text, heard: h.heard.filter((name) => name !== "changed").join(" "), kept: h.kept }
  } finally {
    h.stop()
    configure({})
    clock.restore()
  }
}
const says = (seen) => JSON.stringify([seen.text, seen.heard])
const one = (h) => { h.pick(A); h.start("m1", A); h.end("m1") }

const plain = await play(one)
ok(plain.text.includes("$") && plain.heard === "compacting compact expired", `a lead of 5 announces, compacts, then the cache ends: ${says(plain)}`)
ok((await play(one, { values: {} })).heard === "expired", "with no key set, nothing compacts")
ok((await play(one, { values: { "shared.cache.autoCompactMinutes": 5, "shared.cache.autoCompactMinTokens": 200_000 } })).heard === "expired", "a chat under the minimum is not compacted")
ok((await play((h) => { one(h); h.send("session.execution.started") })).heard === "expired", "a busy chat is not compacted")
const cancelled = await play(one, { during: async (h) => { if ((await h.band()).compactPending) ok((await h.rpc.cancelCompact(at)).ok, "the notice can be cancelled") } })
ok(cancelled.heard === "compacting expired", `a cancelled compaction does not run: ${says(cancelled)}`)

// A scheduled action asks again when its timer fires: each "no" is silent.
const pending = async (h) => (await h.band()).compactPending
for (const [name, expected, options] of [
  ["the machine slept past the cache", "expired", { before: (_h, clock) => clock.sleep(10) }],
  ["it slept to under a minute of the end: no notice of a compaction", "expired", { before: (_h, clock) => clock.sleep(4.5) }],
  ["it slept past the cache after the notice", "compacting expired", { during: async (h, clock) => { if (await pending(h)) clock.sleep(10) } }],
  ["the option was turned off", "expired", { before: () => configure({}) }],
  ["the minimum was raised over the chat", "expired", { before: () => configure({ "shared.cache.autoCompactMinutes": 5, "shared.cache.autoCompactMinTokens": 200_000 }) }],
  ["the chat was deleted", "", { before: (h) => h.gone.add(sessionID) }],
  ["the chat was deleted after the notice", "compacting", { during: async (h) => { if (await pending(h)) h.gone.add(sessionID) } }],
  ["cancelled while the last check was under way", "compacting expired", { during: async (h) => { if (await pending(h)) h.hold.get = async () => { h.hold.get = undefined; await h.rpc.cancelCompact(at) } } }],
]) {
  const seen = await play(one, options)
  ok(seen.heard === expected, `${name}: ${says(seen)}`)
}

// Deleted during the settings re-read, so after anything asked before it.
const deleteOnRead = () => writeFileSync(deleting, "")
for (const [name, expected, options] of [
  ["at the notice", "", { before: deleteOnRead }],
  // a lead of 15 leaves time for the settings to go stale between the notice and the compaction
  ["at the compaction", "compacting", { values: { "shared.cache.autoCompactMinutes": 15 }, during: async (h, clock) => { if (await pending(h)) { clock.sleep(6); deleteOnRead() } } }],
]) {
  const seen = await play(one, options)
  ok(existsSync(deleted), `deleted during the re-read ${name}: the settings were not read again`)
  ok(seen.heard === expected, `deleted during the re-read ${name}: ${says(seen)}`)
  rmSync(deleting, { force: true })
  rmSync(deleted, { force: true })
}

// Work in flight when the plugin closes arms nothing.
{
  configure({ "shared.cache.autoCompactMinutes": 5 })
  const h = await host()
  const clock = clocks()
  try {
    let release
    h.hold.storage = new Promise((done) => { release = done })
    const late = { sessionID: "ses_late" }
    const asked = h.rpc.state({ ...late, directory })
    h.send("session.step.started", { ...late, assistantMessageID: "m1", model: A })
    h.send("session.step.ended", { ...late, assistantMessageID: "m1", tokens: REPLY, native: ONE_HOUR })
    await settle()
    h.stop()
    release()
    await asked
    await quiet()
    ok(h.kept.get("quenching-cache.ses_late")?.rec, "the reply in flight was still recorded")
    ok(clock.armed() === 0, `timers armed after the plugin closed: ${clock.armed()}`)
  } finally {
    clock.restore()
    configure({})
  }
}

// ── while subagents run ──────────────────────────────────────────────────────

const WATCH = { "shared.cache.whileSubagentsRun": "compact" }
const child = (h, id = "ses_c", parentID = sessionID) => { h.send("session.created", { sessionID: id, parentID }); h.send("session.execution.started", { sessionID: id }) }
const asked = (h, id = "ses_c") => h.send("permission.asked", { sessionID: id, id: "per_1" })
const ACTS = "compacting compact expired"
for (const [name, expected, events, options] of [
  ["an idle chat with a subagent at work", ACTS, (h) => { one(h); child(h) }],
  ["the option off", "expired", (h) => { one(h); child(h) }, { values: {} }],
  ["no subagent", "expired", one],
  ["a subagent that finished", "expired", (h) => { one(h); child(h); h.send("session.execution.succeeded", { sessionID: "ses_c" }) }],
  ["a deleted subagent", "expired", (h) => { one(h); child(h); h.send("session.deleted", { sessionID: "ses_c" }) }],
  ["another chat's subagent", "expired", (h) => { one(h); child(h, "ses_c", "ses_other") }],
  ["a busy chat", "expired", (h) => { one(h); child(h); h.send("session.execution.started") }],
  ["a chat under the minimum", "expired", (h) => { one(h); child(h) }, { values: { ...WATCH, "shared.cache.autoCompactMinTokens": 200_000 } }],
  ["a 5-minute cache", "expired", (h) => { h.pick(A); h.start("m1", A); h.send("session.step.ended", { assistantMessageID: "m1", tokens: REPLY, native: { cache_creation: { ephemeral_5m_input_tokens: 9 } } }); child(h) }],
  ["a subagent waiting for a permission", "expired", (h) => { one(h); child(h); asked(h) }],
  ["a permission answered", ACTS, (h) => { one(h); child(h); asked(h); h.send("permission.replied", { sessionID: "ses_c", requestID: "per_1" }) }],
  ["a subagent waiting for an answer", "expired", (h) => { one(h); child(h); h.send("form.created", { sessionID: undefined, form: { id: "frm_1", sessionID: "ses_c" } }) }],
  ["an answer given", ACTS, (h) => { one(h); child(h); h.send("form.created", { sessionID: undefined, form: { id: "frm_1", sessionID: "ses_c" } }); h.send("form.replied", { sessionID: "ses_c", id: "frm_1" }) }],
  ["one subagent waiting and another at work", ACTS, (h) => { one(h); child(h); asked(h); child(h, "ses_d") }],
  ["a subagent's own subagent at work", ACTS, (h) => { one(h); h.send("session.created", { sessionID: "ses_c", parentID: sessionID }); child(h, "ses_d", "ses_c") }],
  ["a subagent blocked on its own, which waits", "expired", (h) => { one(h); child(h); child(h, "ses_d", "ses_c"); asked(h, "ses_d") }],
  ["a subagent seen only by its steps", ACTS, (h) => { one(h); h.send("session.step.started", { sessionID: "ses_c", assistantMessageID: "x", model: A }) }, { parents: { ses_c: sessionID } }],
  ["a session the host does not know", "expired", (h) => { h.gone.add("ses_c"); one(h); h.send("session.step.started", { sessionID: "ses_c", assistantMessageID: "x", model: A }) }],
  ["autoCompactMinutes on as well, with no subagent", ACTS, one, { values: { ...WATCH, "shared.cache.autoCompactMinutes": 5 } }],
  ["a hidden band", "expired", (h) => { one(h); child(h); void h.rpc.toggle(at) }],
]) {
  const seen = await play(events, { values: WATCH, ...options })
  // a hidden band says nothing of the expiry either
  ok(seen.heard === (name === "a hidden band" ? "" : expected), `${name}: ${says(seen)}`)
}
/** Runs `act` once, at the first notice. */
const atNotice = (act) => { let done = false; return async (h) => { if (done || !(await h.band()).compactPending) return; done = true; await act(h); await quiet() } }
const finished = await play((h) => { one(h); child(h) }, { values: WATCH, during: atNotice((h) => h.send("session.execution.succeeded", { sessionID: "ses_c" })) })
ok(finished.heard === "compacting expired", `a subagent that finishes after the notice stops the compaction: ${says(finished)}`)
const nocompact = await play((h) => { one(h); child(h) }, { values: WATCH, during: atNotice((h) => h.rpc.cancelCompact(at)) })
ok(nocompact.heard === "compacting expired", `the notice can be cancelled here too: ${says(nocompact)}`)
const rearmed = await play((h) => { one(h); child(h) }, { values: WATCH, minutes: 120, during: atNotice((h) => { h.start("m2", A); h.end("m2") }) })
ok(rearmed.heard === `compacting ${ACTS}`, `a reply in between re-arms, and it acts once: ${says(rearmed)}`)

// Whether a subagent is needed, and whether one is at work, is judged by the check itself, on what it knows last.
const unknown = (h) => { one(h); h.send("session.step.started", { sessionID: "ses_c", assistantMessageID: "x", model: A }) }
/** Runs `act` while the host is asked who the subagent's parent is. */
const atLookup = (act) => (h) => { h.hold.get = async (id) => { if (id !== "ses_c") return; h.hold.get = undefined; act(h); await settle() } }
for (const [name, expected, events, options] of [
  ["autoCompactMinutes turned off and a subagent now needed", "expired", one, { values: { "shared.cache.autoCompactMinutes": 5 }, before: () => configure(WATCH) }],
  ["autoCompactMinutes turned on, so none is needed any more", ACTS, one, { before: () => configure({ "shared.cache.autoCompactMinutes": 5 }) }],
  ["whileSubagentsRun turned off", "expired", (h) => { one(h); child(h) }, { before: () => configure({}) }],
  ["the chat deleted while the subagent's parent is looked up", "", unknown, { before: atLookup((h) => h.gone.add(sessionID)) }],
  ["the chat busy by then", "expired", unknown, { before: atLookup((h) => h.send("session.execution.started")) }],
  ["the subagent finished by then", "expired", unknown, { before: atLookup((h) => h.send("session.execution.succeeded", { sessionID: "ses_c" })) }],
  ["the plugin closed by then", "", unknown, { before: atLookup((h) => h.stop()) }],
]) {
  const seen = await play(events, { values: WATCH, parents: { ses_c: sessionID }, ...options })
  ok(seen.heard === expected, `${name}: ${says(seen)}`)
}

// ── keep-warm ────────────────────────────────────────────────────────────────

const WARM = { "shared.cache.whileSubagentsRun": "keep-warm" }
const asks = []
const reads = (read) => async (input) => { asks.push(input); return { text: "OK", tokens: { input: 5, output: 1, reasoning: 0, cache: { read, write: 0 } }, cost: 0 } }
const HIT = reads(140_000) // a reply wrote 140K
const MISS = reads(0)
const working = (h) => { one(h); child(h) }
const warm = (options, events = working) => play(events, { values: WARM, generate: HIT, ...options })

const twice = await warm({ minutes: 300 })
ok(twice.heard === `generate generate ${ACTS}`, `two silent re-reads, then the compaction: ${says(twice)}`)
ok(asks.length === 2 && asks.every((ask) => ask.sessionID === sessionID && Object.keys(ask).sort().join() === "prompt,sessionID"), `the re-read is this chat's, a prompt and nothing else: ${JSON.stringify(asks)}`)
let replied = false
const between = await warm({ minutes: 300, during: async (h) => { if (replied || !h.heard.includes("generate")) return; replied = true; h.start("m2", A); h.end("m2"); await quiet() } })
ok(between.heard === `generate generate generate ${ACTS}`, `a reply in between gives both re-reads back: ${says(between)}`)

/** Answers with `reply` once `act` changed the world: something happens while the re-read is in flight. */
const inFlight = (reply, act) => {
  let world
  return {
    before: (h, clock) => { world = [h, clock] },
    generate: async (input) => { await act(...world); await settle(); return await reply(input) },
  }
}
const finish = (h) => h.send("session.execution.succeeded", { sessionID: "ses_c" })
for (const [name, expected, options, events] of [
  ["a renewed cache does not expire at the first hour", "generate", {}],
  ["a call that missed the cache is not repeated", `generate ${ACTS}`, { generate: MISS, minutes: 300 }],
  ["nor is one that failed", `generate ${ACTS}`, { generate: async () => { throw new Error("provider") }, minutes: 300 }],
  ["no subagent", "expired", {}, one],
  ["a subagent waiting for a person", "expired", {}, (h) => { working(h); asked(h) }],
  ["a busy chat", "expired", {}, (h) => { working(h); h.send("session.execution.started") }],
  ["autoCompactMinutes on as well, with no subagent", ACTS, { values: { ...WARM, "shared.cache.autoCompactMinutes": 5 } }, one],
  // the four defects of the compaction, on the re-read
  ["the machine slept past the cache", "expired", { before: (_h, clock) => clock.sleep(10) }],
  ["it slept to under a minute of the end: still time to re-read", "generate", { before: (_h, clock) => clock.sleep(4.5) }],
  ["the option was turned off", "expired", { before: () => configure({}) }],
  ["the option was turned to compact", ACTS, { before: () => configure(WATCH) }],
  ["the option was turned to keep-warm", "generate", { values: WATCH, before: () => configure(WARM) }],
  ["the chat was deleted", "", { before: (h) => h.gone.add(sessionID) }],
  ["the band was hidden", "", { before: (h) => h.rpc.toggle(at) }],
  // the world moves while the call is in flight
  ["a miss, with the machine asleep past the cache meanwhile", "generate expired", inFlight(MISS, (_h, clock) => clock.sleep(10))],
  ["a miss, with the subagent finished meanwhile", "generate expired", inFlight(MISS, finish)],
  ["a miss, with the option turned off meanwhile", "generate expired", { values: { ...WARM, "shared.cache.autoCompactMinutes": 15 }, ...inFlight(MISS, (_h, clock) => { clock.sleep(6); configure({}) }) }],
  ["a miss, with the chat deleted meanwhile", "generate", inFlight(MISS, (h) => h.gone.add(sessionID))],
  ["a miss, with a reply meanwhile", "generate", inFlight(MISS, (h) => { h.start("m2", A); h.end("m2") })],
]) {
  const seen = await warm(options, events)
  ok(seen.heard === expected, `keep-warm, ${name}: ${says(seen)}`)
}
{
  const seen = await warm({ before: deleteOnRead })
  ok(existsSync(deleted) && seen.heard === "", `keep-warm, the chat deleted during the settings re-read: ${says(seen)}`)
  rmSync(deleting, { force: true })
  rmSync(deleted, { force: true })
}
// A renewal the chat did not live to see is not written down, nor is anything scheduled for it.
for (const [name, act] of [["the plugin closed", (h) => h.stop()], ["the chat deleted", (h) => h.gone.add(sessionID)]]) {
  for (const [answer, reply] of [["hit", HIT], ["miss", MISS]]) {
    let armed
    let stored
    const flight = inFlight(reply, (h) => { stored = JSON.stringify(h.kept.get("quenching-cache.ses_w")); return act(h) })
    const seen = await warm({ ...flight, minutes: 56, during: (_h, clock) => { armed = clock.armed() } })
    // a deleted chat keeps the timer of its expiry, which asks for itself
    ok(seen.heard === "generate" && armed === (name === "the plugin closed" ? 0 : 1), `keep-warm, ${name} during a re-read that ${answer}: ${armed} timer(s), ${says(seen)}`)
    ok(JSON.stringify(seen.kept.get("quenching-cache.ses_w")) === stored, `keep-warm, ${name} during a re-read that ${answer}: the record changed`)
  }
}

// OpenCode publishes a pick at once and uses it on the next call: the reply under way is the old model's.
for (const [name, events] of [
  ["first reply", (h) => { h.pick(A); h.start("m1", A); h.pick(C); h.end("m1") }],
  ["second reply", (h) => { one(h); h.start("m2", A); h.pick(C); h.end("m2") }],
  ["old model never picked", (h) => { h.start("m1", A); h.pick(C); h.end("m1") }],
]) {
  const seen = await play(events)
  ok(/zerado/.test(seen.text) && !seen.text.includes("$") && seen.heard === "", `a pick during the ${name}: reset, no price, no warning, no compaction: ${says(seen)}`)
}
const next = await play((h) => { h.pick(A); h.start("m1", A); h.pick(C); h.end("m1"); h.start("m2", C); h.end("m2") })
ok(next.text.includes("$") && next.heard === "compacting compact expired", `the new model's own reply brings it all back: ${says(next)}`)
for (const [name, events] of [
  ["no start", (h) => { h.pick(A); h.end("m1") }],
  ["another message's start", (h) => { h.pick(A); h.start("m0", A); h.end("m1") }],
]) {
  const seen = await play(events)
  ok(!seen.text.includes("$") && !seen.heard.includes("compact"), `${name}: whose reply it is stays unknown: ${says(seen)}`)
  const again = await play((h) => h.pick(A), { kept: seen.kept })
  ok(!again.text.includes("$") && !again.heard.includes("compact"), `${name}: the same after a restart: ${says(again)}`)
}

// ── the one process ──────────────────────────────────────────────────────────

writeFileSync(log, "")
await Promise.all(Array.from({ length: 6 }, () => cqRun(directory, ["slow"])))
let running = 0
let peak = 0
for (const line of calls()) {
  if (line.startsWith("start")) peak = Math.max(peak, (running += 1))
  else if (line === "end") running -= 1
}
ok(peak <= 2 && calls().filter((line) => line === "end").length === 6, `six calls, at most two at a time (${peak})`)

// A relative `QUENCHING_CQ` exists where the service runs, and is another file in the open project.
const planted = join(scratch, "planted")
writeFileSync(join(directory, "cq"), `#!/bin/sh\ntouch '${planted}'\n`)
chmodSync(join(directory, "cq"), 0o755)
process.chdir(scratch)
process.env.QUENCHING_CQ = "./cq"
await cqRun(directory, ["config", "show", "--effective", "--json"])
ok(!existsSync(planted), "a relative QUENCHING_CQ never runs the open project's file")

process.chdir(tmpdir())
rmSync(scratch, { recursive: true, force: true })
if (failed) process.exit(1)
console.log("server: ok")
