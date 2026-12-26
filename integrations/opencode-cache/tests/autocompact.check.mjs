/**
 * The opt-in auto-compaction, with no OpenCode: keys → plan.
 *
 *   node --experimental-strip-types integrations/opencode-cache/tests/autocompact.check.mjs
 */
import { AUTO_DEFAULTS, CANCEL_WINDOW_MS, autoSettingsFrom, autoWords, compactsAnyChat, planAutoCompact } from "../src/autocompact.ts"
import { renewed } from "../src/keepwarm.ts"
import { reset } from "../src/track.ts"

let failed = 0
const ok = (condition, message) => {
  if (!condition) {
    console.error(`FALHOU: ${message}`)
    failed += 1
  }
}
const MIN = 60_000
const claude = { id: "claude-opus-5-5", providerID: "anthropic" }
const rec = (over = {}) => ({ at: 0, prefix: 200_000, out: 500, model: claude.id, read: 190_000, write: 10_000, ttlMin: 60, warned: false, ...over })
const on = { minutes: 5, minTokens: 100_000 }
const shown = (values) => JSON.stringify({ values: Object.entries(values).map(([key, value]) => ({ key, value })) })

// the keys
ok(AUTO_DEFAULTS.minutes === 0 && AUTO_DEFAULTS.minTokens === 100_000, "off by default, 100K minimum")
ok(autoSettingsFrom("not json").minutes === 0, "an unreadable config keeps the defaults")
const read = autoSettingsFrom(shown({ "shared.cache.autoCompactMinutes": 5, "shared.cache.autoCompactMinTokens": 50_000 }))
ok(read.minutes === 5 && read.minTokens === 50_000, "both keys are read")
ok(autoSettingsFrom(shown({ "shared.cache.autoCompactMinutes": -1 })).minutes === 0, "a negative lead falls back to off")

ok(AUTO_DEFAULTS.whileSubagents === "off" && autoSettingsFrom(shown({ "shared.cache.whileSubagentsRun": "always" })).whileSubagents === "off", "subagents change nothing by default, nor with an unknown value")
ok(autoSettingsFrom(shown({ "shared.cache.whileSubagentsRun": "compact" })).whileSubagents === "compact", "the subagents' key is read")

ok(autoSettingsFrom(shown({ "shared.cache.whileSubagentsRun": "keep-warm" })).whileSubagents === "keep-warm", "keep-warm is read")

// the plan
ok(planAutoCompact(rec(), claude, AUTO_DEFAULTS, 0) === null, "off by default: nothing planned")
const plan = planAutoCompact(rec(), claude, on, 0)
ok(plan?.noticeIn === 55 * MIN && plan?.compactIn === 55 * MIN + CANCEL_WINDOW_MS, "1h cache, 5 min lead: notice at 55 min, compaction a minute later")
ok(planAutoCompact(rec(), claude, on, 10 * MIN)?.noticeIn === 45 * MIN, "the plan counts from now")
ok(planAutoCompact(rec(), claude, on, 56 * MIN) === null, "past the notice: nothing planned")
ok(planAutoCompact(rec({ ttlMin: 5 }), claude, { minutes: 2, minTokens: 0 }, 0) === null, "the 5-minute cache is never compacted")
ok(planAutoCompact(rec(), claude, { minutes: 60, minTokens: 0 }, 0) === null, "a lead as long as the cache plans nothing")
ok(planAutoCompact(rec(), claude, { minutes: 1, minTokens: 0 }, 0) === null, "a lead shorter than the cancel window plans nothing")
ok(planAutoCompact(rec({ prefix: 99_999 }), claude, on, 0) === null, "a prefix under the minimum is not worth the history")
ok(planAutoCompact(rec(), { id: "gpt-5", providerID: "openai" }, on, 0) === null, "an implicit cache has no lifetime to beat")
ok(planAutoCompact(rec(), { id: "opus", providerID: "claude-agent" }, on, 0)?.noticeIn === 55 * MIN, "a Claude named only by its family is compacted")
ok(planAutoCompact(rec(), { id: "gpt-5", providerID: "openai", fromStep: true }, on, 0) === null, "an implicit cache known only by the step is not compacted")
ok(planAutoCompact(reset(rec(), "compact"), claude, on, 0) === null, "a cache already reset is not compacted again")
ok(planAutoCompact(null, claude, on, 0) === null, "no reply yet: nothing planned")

const watching = { minutes: 0, minTokens: 100_000, whileSubagents: "compact" }
ok(planAutoCompact(rec(), claude, watching, 0)?.noticeIn === 55 * MIN, "with no lead of its own, the subagents' option leads by 5 minutes")
ok(planAutoCompact(rec(), claude, { ...watching, minutes: 10 }, 0)?.noticeIn === 50 * MIN, "autoCompactMinutes is the lead when it is set")
ok(!compactsAnyChat(watching) && compactsAnyChat({ ...watching, minutes: 10 }), "only autoCompactMinutes compacts a chat with no subagent")
ok(planAutoCompact(rec({ ttlMin: 5 }), claude, watching, 0) === null, "nor is the 5-minute cache compacted for a subagent")

ok(planAutoCompact(rec(), claude, { ...watching, whileSubagents: "keep-warm" }, 0)?.noticeIn === 55 * MIN, "keep-warm leads by 5 minutes too")

// the re-read: 200K were cached
const tokens = (read) => ({ input: 10, output: 1, cache: { read, write: 0 } })
ok(renewed(rec(), tokens(180_000), 7)?.at === 7 && renewed(rec(), tokens(180_000), 7)?.prefix === 200_000, "90% read back renews the countdown and nothing else")
ok(renewed(rec(), tokens(179_999), 7) === null, "less than that is another cache")
ok(renewed(rec({ read: 0, write: 0 }), tokens(0), 7) === null, "a chat with nothing cached has nothing to renew")

// the words
ok(autoWords("pt").notice(5).includes("5 min") && autoWords("en").cancel === "Cancel compaction", "both languages speak")

if (failed) {
  console.error(`${failed} check(s) failed`)
  process.exit(1)
}
console.log("auto-compaction checks passed")
