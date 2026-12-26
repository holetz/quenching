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
writeFileSync(cq, `#!/bin/sh
echo "start $*" >> '${log}'
case "$*" in
  slow) sleep 0.05 ;;
  "config show"*) cat '${config}' ;;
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
/**
 * `settle`, and the settings too: once they are 5 minutes old, one band starts reading them again and the
 * next one waits for that `cq`, a real process the counted turns do not cover.
 */
const quiet = async (h) => { await settle(); await h.band(); await h.band(); await settle() }
/** Reaching any member not listed is the failure: a tool, an instruction or a synthetic message. */
const only = (name, target) => new Proxy(target, { get: (t, key) => (ok(key in t, `the server plugin reached ${name}.${String(key)}`), t[key]) })

const sessionID = "ses_w"
const at = { sessionID, directory }
const listed = (limits) => async () => ({ data: Object.entries(limits).map(([id, context]) => ({ id, providerID: "fake", cost: [{ input: 99, output: 99, cache: { read: 99, write: 99 } }], limit: { context } })) })

async function host({ list = listed({}), kept = new Map(), parents = {}, generate } = {}) {
  const queue = []
  const heard = []
  const opened = []
  const prompts = []
  const hooks = {}
  const rpc = {}
  let wake
  const stop = await plugin.setup(only("ctx", {
    rpc: { register: async (_definition, given) => (Object.assign(rpc, given), { events: { emit: async (name) => { heard.push(name) } } }) },
    storage: only("ctx.storage", { get: async (key) => kept.get(key), set: async (key, value) => { kept.set(key, structuredClone(value)) } }),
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
      context: async () => [{ type: "user", text: "go" }, { type: "assistant", content: [{ type: "text", text: "ok" }] }],
      create: async () => ({ id: "ses_new" }),
      generate: async (input) => { heard.push("generate"); return await generate(input) },
      get: async ({ sessionID: id }) => { if (!(id in parents)) throw new Error("no such session"); return { id, parentID: parents[id] ?? undefined } },
      prompt: async (input) => { opened.push(input) },
    }),
    experimental: only("ctx.experimental", { generate: { text: async (input) => (prompts.push(input), { text: "## Last Request\ngo\n\n## Next Actions\n1. Go.\n" }) } }),
  }))
  const h = {
    rpc, heard, opened, prompts, hooks, kept, stop,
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

/** Plays `events`, then `minutes`: the plugin's long timers are kept and fired in order. */
async function play(events, { values = { "shared.cache.autoCompactMinutes": 5 }, kept, during, parents, generate, minutes = 61 } = {}) {
  configure(values)
  const h = await host({ kept, parents, generate })
  const [now, set, clear] = [Date.now, globalThis.setTimeout, globalThis.clearTimeout]
  const long = new Map()
  let offset = 0
  Date.now = () => now() + offset
  globalThis.setTimeout = (run, ms = 0, ...rest) => {
    if (ms < 60_000) return set(run, ms, ...rest)
    const token = { unref: () => token }
    long.set(token, { at: Date.now() + ms, run })
    return token
  }
  globalThis.clearTimeout = (token) => { if (!long.delete(token)) clear(token) }
  try {
    events(h)
    await settle()
    const { text } = await h.band()
    h.heard.length = 0
    const until = Date.now() + minutes * 60_000
    for (;;) {
      const due = [...long].filter(([, timer]) => timer.at <= until).sort((a, b) => a[1].at - b[1].at)[0]
      if (!due) break
      long.delete(due[0])
      offset += Math.max(0, due[1].at - Date.now())
      due[1].run()
      await quiet(h)
      await during?.(h)
    }
    return { text, heard: h.heard.filter((name) => name !== "changed").join(" "), kept: h.kept }
  } finally {
    h.stop()
    configure({})
    Date.now = now
    globalThis.setTimeout = set
    globalThis.clearTimeout = clear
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
  ["a subagent seen only by its steps", ACTS, (h) => { one(h); h.send("session.step.started", { sessionID: "ses_c", assistantMessageID: "x", model: A }) }, { parents: { ses_c: sessionID, [sessionID]: null } }],
  ["a session the host does not know", "expired", (h) => { one(h); h.send("session.step.started", { sessionID: "ses_c", assistantMessageID: "x", model: A }) }],
  ["autoCompactMinutes on as well, with no subagent", ACTS, one, { values: { ...WATCH, "shared.cache.autoCompactMinutes": 5 } }],
  ["a hidden band", "expired", (h) => { one(h); child(h); void h.rpc.toggle(at) }],
]) {
  const seen = await play(events, { values: WATCH, ...options })
  // a hidden band says nothing of the expiry either
  ok(seen.heard === (name === "a hidden band" ? "" : expected), `${name}: ${says(seen)}`)
}
/** Runs `act` once, at the first notice. */
const atNotice = (act) => { let done = false; return async (h) => { if (done || !(await h.band()).compactPending) return; done = true; await act(h); await quiet(h) } }
const finished = await play((h) => { one(h); child(h) }, { values: WATCH, during: atNotice((h) => h.send("session.execution.succeeded", { sessionID: "ses_c" })) })
ok(finished.heard === "compacting expired", `a subagent that finishes after the notice stops the compaction: ${says(finished)}`)
const nocompact = await play((h) => { one(h); child(h) }, { values: WATCH, during: atNotice((h) => h.rpc.cancelCompact(at)) })
ok(nocompact.heard === "compacting expired", `the notice can be cancelled here too: ${says(nocompact)}`)
const rearmed = await play((h) => { one(h); child(h) }, { values: WATCH, minutes: 120, during: atNotice((h) => { h.start("m2", A); h.end("m2") }) })
ok(rearmed.heard === `compacting ${ACTS}`, `a reply in between re-arms, and it acts once: ${says(rearmed)}`)

// ── keep-warm ────────────────────────────────────────────────────────────────

const WARM = { "shared.cache.whileSubagentsRun": "keep-warm" }
const asks = []
const reads = (read) => async (input) => { asks.push(input); return { text: "OK", tokens: { input: 5, output: 1, reasoning: 0, cache: { read, write: 0 } }, cost: 0 } }
const working = (h) => { one(h); child(h) }
/** A reply wrote 140K: a call that reads them back is a hit. */
const warm = (options, events = working) => play(events, { values: WARM, minutes: 300, generate: reads(140_000), ...options })

const twice = await warm({})
ok(twice.heard === `generate generate ${ACTS}`, `two silent re-reads, then the compaction: ${says(twice)}`)
ok(asks.length === 2 && asks.every((ask) => ask.sessionID === sessionID && Object.keys(ask).sort().join() === "prompt,sessionID"), `the re-read is this chat's, a prompt and nothing else: ${JSON.stringify(asks)}`)
ok((await warm({ minutes: 61 })).heard === "generate", "a renewed cache does not expire at the first hour")
const missed = await warm({ generate: reads(0) })
ok(missed.heard === `generate ${ACTS}`, `a call that missed the cache is not repeated: ${says(missed)}`)
const broken = await warm({ generate: async () => { throw new Error("provider") } })
ok(broken.heard === `generate ${ACTS}`, `nor is one that failed: ${says(broken)}`)
ok((await warm({}, one)).heard === "expired", "with no subagent, keep-warm does nothing")
ok((await warm({}, (h) => { working(h); asked(h) })).heard === "expired", "nor with one waiting for a person")
ok((await warm({}, (h) => { working(h); h.send("session.execution.started") })).heard === "expired", "nor on a busy chat")
const both = await warm({ values: { ...WARM, "shared.cache.autoCompactMinutes": 5 } }, one)
ok(both.heard === ACTS, `with autoCompactMinutes on, a chat with no subagent is compacted as before: ${says(both)}`)
let replied = false
const between = await warm({ generate: reads(140_000), during: async (h) => { if (replied || !h.heard.includes("generate")) return; replied = true; h.start("m2", A); h.end("m2"); await quiet(h) } })
ok(between.heard === `generate generate generate ${ACTS}`, `a reply in between gives both re-reads back: ${says(between)}`)
let crossing
const crossed = await warm({ minutes: 61, generate: async (input) => { crossing.start("m2", A); crossing.end("m2"); await settle(); return reads(0)(input) } }, (h) => { crossing = h; working(h) })
ok(crossed.heard === "generate", `a reply during the re-read wins over its result: ${says(crossed)}`)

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
