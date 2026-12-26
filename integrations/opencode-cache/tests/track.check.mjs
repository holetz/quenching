/**
 * The band's state machine, with no OpenCode: usage → record → verdict.
 *
 *   node --experimental-strip-types integrations/opencode-cache/tests/track.check.mjs
 */
import { readFileSync } from "node:fs"
import { DEFAULTS, hostPrice, priceOf } from "../src/core/logic.ts"
import { LONG_PROMPT, MULTIPLIERS, PRICES, PRICES_DATE } from "../src/core/prices.ts"
import { WORDS } from "../src/core/i18n.ts"
import { applyStep, clearReset, ephemeralOf, expiresIn, explicitCache, normModel, pillText, reset, view } from "../src/track.ts"

let failed = 0
const ok = (condition, message) => {
  if (!condition) {
    console.error(`FALHOU: ${message}`)
    failed += 1
  }
}
const W = WORDS.en
const MIN = 60_000
const usage = (input, read, write, output = 500) => ({ input, output, cache: { read, write } })
const model = "claude-opus-5-5"

// the prefix the next request re-sends is everything this one saw
const first = applyStep(null, { tokens: usage(100, 200_000, 8_000), at: 0, model, window: 1_000_000 }, DEFAULTS)
ok(first.prefix === 208_600, "prefix = input + cache read + cache write + last output")
ok(applyStep(null, { tokens: { ...usage(100, 200_000, 8_000), reasoning: 1_500 }, at: 0, model }, DEFAULTS).prefix === 210_100, "the reasoning, counted apart from output, is in the prefix")
ok(first.out === 500 && first.read === 200_000 && first.write === 8_000, "out, read and write are carried")
ok(first.ttlMin === 60, "no native split and ttl auto: the 1h default")

// the TTL is learned per write from `native`
ok(ephemeralOf({ usage: { cache_creation: { ephemeral_5m_input_tokens: 7, ephemeral_1h_input_tokens: 0 } } }).ephemeral_5m_input_tokens === 7, "native is read at any depth")
const five = applyStep(first, { tokens: usage(100, 1, 8_000), native: { usage: { cache_creation: { ephemeral_5m_input_tokens: 8_000, ephemeral_1h_input_tokens: 0 } } }, at: 0, model }, DEFAULTS)
ok(five.ttlMin === 5, "a 5m write sets the 5-minute lifetime")
const keep = applyStep(five, { tokens: usage(100, 9_000, 0), at: 0, model }, DEFAULTS)
ok(keep.ttlMin === 5, "a reply that wrote nothing keeps the previous lifetime")
ok(applyStep(null, { tokens: usage(1, 1, 1), at: 0, model }, { ...DEFAULTS, ttlMinutes: "5" }).ttlMin === 5, "shared.cache.ttlMinutes applies when native has no split")
const oneH = { usage: { cache_creation: { ephemeral_5m_input_tokens: 0, ephemeral_1h_input_tokens: 8_000 } } }
ok(applyStep(null, { tokens: usage(1, 1, 1), native: oneH, at: 0, model }, { ...DEFAULTS, ttlMinutes: "5" }).ttlMin === 60, "a native 1h write beats ttlMinutes 5")
ok(applyStep(null, { tokens: usage(1, 1, 1), native: { usage: { cache_creation: { ephemeral_5m_input_tokens: 9, ephemeral_1h_input_tokens: 0 } } }, at: 0, model }, { ...DEFAULTS, ttlMinutes: "60" }).ttlMin === 5, "a native 5m write beats ttlMinutes 60")

// the verdict, by time
ok(view(null, 0, DEFAULTS, W).light === "none", "no record yet: the waiting line")
ok(view(first, 10 * MIN, DEFAULTS, W).light === "green", "warm: green")
ok(view(first, 50 * MIN, DEFAULTS, W).light === "yellow", "under warnMinutes on the 1h cache: yellow")
const gone = view(first, 61 * MIN, DEFAULTS, W)
ok(gone.light === "red" && gone.tone === "danger" && gone.shouldPopup, "expired and big: red, danger, one pop-up")
ok(expiresIn(first, 59 * MIN) === 1 * MIN && expiresIn(null, 0) === null, "expiresIn counts down to the lifetime")

// a compaction or a model switch ends the cache early, until the next reply
const compacted = reset(first, "compact")
ok(view(compacted, 1 * MIN, DEFAULTS, W).light !== "green", "a compaction is not warm")
ok(clearReset(compacted).resetBy === undefined, "the next reply clears the reset")

// implicit cache: reduced band, no countdown, no light that can expire
ok(explicitCache({ id: "claude-opus-5-5", providerID: "anthropic" }) && !explicitCache({ id: "gpt-5", providerID: "openai" }), "only Claude routes have breakpoints")
for (const id of ["opus", "sonnet", "haiku", "fable", "claude-sonnet-4-6"]) ok(explicitCache({ id, providerID: "claude-agent" }), `claude-agent/${id} is Claude`)
ok(explicitCache({ id: "opus-5-5", providerID: "gateway" }) && !explicitCache({ id: "octopus", providerID: "gateway" }), "the family names Claude, as a whole word")
const step = (id) => explicitCache({ id, providerID: "gateway", fromStep: true })
for (const id of ["gpt-5", "openai/o3", "gpt-5-codex", "google/gemini-3-pro", "team-deepseek-v4-1-flash"]) ok(!step(id), `a step on ${id}: implicit`)
ok(step("opus") && step("team-model"), "a step on Claude, or on a name nobody knows, keeps the countdown")
ok(!explicitCache({ id: "team-model", providerID: "gateway" }), "a picked model with an unknown name stays implicit")
const reduced = view(first, 500 * MIN, DEFAULTS, W, priceOf, true)
ok(reduced.implicit && reduced.light === "none" && reduced.tone === undefined && !reduced.shouldPopup && !/min|left|expired/i.test(reduced.text), "implicit: size and cost, never expired")
ok(reduced.text.startsWith("ℹ️"), "implicit: the reduced mark")
ok(/209K \/ 1M/.test(reduced.text) && /\$/.test(reduced.text), "implicit: size and next-message cost")
const times = view(first, 500 * MIN, { ...DEFAULTS, costStyle: "times" }, W, priceOf, true)
ok(!/\$/.test(times.text) && /209K/.test(times.text), "implicit with costStyle times: size only, no dollars")
const pt = view(first, 500 * MIN, DEFAULTS, WORDS.pt, priceOf, true)
ok(pt.text.startsWith("ℹ️") && !/expir|restantes/i.test(pt.text), "implicit in pt-BR: still no countdown")
ok(view(null, 0, DEFAULTS, W, priceOf, true).light === "none", "implicit with no reply yet: the waiting line")

// a model the table does not know is priced by the host
const odd = { ...first, model: "gpt-x" }
ok(view(odd, 1 * MIN, DEFAULTS, W).text.includes("$") === false, "no price: no dollars")
ok(view(odd, 1 * MIN, DEFAULTS, W, hostPrice([{ input: 3, cacheRead: 0.3, cacheWrite: 3.75 }])).text.includes("$"), "host price: dollars")
ok(normModel("anthropic/claude-opus-4.5") === "anthropic/claude-opus-4-5", "dots between digits become hyphens")

// the Desktop pill: the host truncates its label at a fixed width, so it fits without emoji or advice
const P = WORDS.pt
ok(pillText(first, 10 * MIN, DEFAULTS, P) === "50 min · $0.05 · 209K/1M", `pill green: ${pillText(first, 10 * MIN, DEFAULTS, P)}`)
ok(pillText(first, 50 * MIN, DEFAULTS, P) === "10:00 · $0.05→$1.67 · 209K/1M", "pill yellow: warm→cold")
ok(pillText(first, 61 * MIN, DEFAULTS, P) === "expirado · $1.67 · 209K/1M" && pillText(first, 61 * MIN, DEFAULTS, W) === "expired · $1.67 · 209K/1M", "pill expired, pt and en")
ok(pillText(reset(first, "compact"), MIN, DEFAULTS, P) === "zerado · $1.67 · 209K/1M" && pillText(reset(first, "model"), MIN, DEFAULTS, W) === "reset · $1.67 · 209K/1M", "pill reset")
ok(pillText(first, 50 * MIN, { ...DEFAULTS, costStyle: "times" }, P) === "10:00 · 37× · 209K/1M", "pill with costStyle times")
ok(pillText(first, 500 * MIN, DEFAULTS, P, priceOf, true) === "209K/1M · $0.05", "pill implicit: size and cost")
ok(pillText(null, 0, DEFAULTS, P) === "cache —", "pill before the first reply")
ok(pillText({ ...first, model: "gpt-x" }, 10 * MIN, DEFAULTS, W) === "50 min · 209K/1M", "pill with no price: no dollars")
ok(view(first, 50 * MIN, DEFAULTS, P).short === pillText(first, 50 * MIN, DEFAULTS, P), "the view carries the pill label")
const big = applyStep(null, { tokens: usage(100, 950_000, 40_000), at: 0, model, window: 1_000_000 }, DEFAULTS)
for (const label of [pillText(big, (60 - 61 / 60) * MIN, DEFAULTS, P), pillText(reset(big, "compact"), MIN, DEFAULTS, P), pillText(big, 61 * MIN, DEFAULTS, P)]) {
  ok(label.length <= 35 && !/[🟢🟡🟠🔴✅🔄⏳ℹ️]/u.test(label), `pill fits in 35 with no emoji: ${label} (${label.length})`)
}

// the price table is the package's own copy: it must say what quenching's says
const table = JSON.parse(readFileSync(new URL("../../../quenching/assets/bin/quenching/session/pricing.json", import.meta.url), "utf8"))
const own = { date: PRICES_DATE, models: PRICES, long: LONG_PROMPT, times: MULTIPLIERS }
const theirs = {
  date: table.sourceDate,
  models: Object.fromEntries(Object.entries(table.models).map(([key, price]) => [key, [price.input, price.cacheRead]])),
  long: table.longPrompt,
  times: { write5m: table.cacheWrite["5m"], write1h: table.cacheWrite["1h"], output: table.output, fast: table.fast },
}
ok(JSON.stringify(own) === JSON.stringify(theirs), "src/core/prices.ts differs from session/pricing.json")

if (failed > 0) process.exit(1)
console.log("track: ok")
