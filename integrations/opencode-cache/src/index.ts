import { Plugin } from "@opencode/plugin"
import { mkdir, readFile, writeFile } from "node:fs/promises"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { Cache, type BandView } from "./rpc.ts"
import { cqRun } from "./cq.ts"
import { DEFAULTS, priceOf, settingsFromConfig, statsText } from "./core/logic.ts"
import type { PriceSource, Settings } from "./core/logic.ts"
import { WORDS, langOf } from "./core/i18n.ts"
import type { Lang, Words } from "./core/i18n.ts"
import type { Rec } from "./core/types.ts"
import { runHandoff } from "./handoff.ts"
import { applyStep, clearReset, expiresIn, explicitCache, normModel, reset, view } from "./track.ts"
import type { ModelRef, Usage } from "./track.ts"
import { AUTO_DEFAULTS, CANCEL_WINDOW_MS, autoSettingsFrom, autoWords, compactsAnyChat, planAutoCompact } from "./autocompact.ts"
import type { AutoCompact } from "./autocompact.ts"
import { KEEP_WARM_PROMPT, KEEP_WARM_TIMES, renewed } from "./keepwarm.ts"
import { SUBAGENT_EVENTS, trackSubagents } from "./subagents.ts"

// `busy`, `auto` and `cancelledAt` live in memory only: a restart forgets a pending compaction. So do
// `rereads`, the keep-warm calls since the last reply, and `unwarmable`, set once one missed the cache.
// `used` is the model the chat last moved to, by a pick or a step; most chats never emit
// `session.model.selected`, which sets `model`. `step` is the one in flight, in memory too. `known` says the
// record's own model was seen: without it the record has no price and is never compacted.
type Session = { rec: Rec | null; hidden: boolean; model?: ModelRef; used?: ModelRef; step?: { id: unknown; model: ModelRef }; known?: boolean; busy?: boolean; auto?: "pending" | "compacting"; cancelledAt?: number; rereads?: number; unwarmable?: boolean }
type Checkout = { settings: Settings; words: Words; lang: Lang; auto: AutoCompact; at: number }

const KEEP = "quenching-cache"
const HAIKU = { id: "claude-haiku-5-5", providerID: "anthropic" }
const CHECKOUT_TTL_MS = 5 * 60_000

/** quenching's own table only: a model outside it has no cost, and the band decides by size. */
const tablePrice: PriceSource = (model, prefix) => priceOf(normModel(model), prefix)

/**
 * Who answers "does this chat's cache have a lifetime?". Never who prices it: a step's id does not
 * tell the speed, the region or the gateway's rate, so cost reads `session.model` alone.
 */
const modelOf = (session: Session): ModelRef | undefined => (pickedRan(session) ? session.model : session.used && { ...session.used, fromStep: true })

const sameModel = (a: ModelRef | undefined, b: ModelRef | undefined) => a?.id === b?.id && a?.providerID === b?.providerID

/** False when nobody picked a model, or when the chat last moved to another one. */
const pickedRan = (session: Session) => session.model !== undefined && (!session.used || sameModel(session.model, session.used))

/**
 * The chat moves to `next`. A record another model left counts no time for it, and its price is not
 * `next`'s either: the cache reads as reset, with no cost, until the next reply. True when it was reset.
 */
function moveTo(session: Session, next: ModelRef): boolean {
  const before = session.used ?? session.model
  session.used = { id: next.id, providerID: next.providerID }
  if (!session.rec || sameModel(before, next)) return false
  session.rec = { ...reset(session.rec, "model"), model: "" }
  return true
}

const modelKeyOf = (model: ModelRef) => `${model.providerID}/${model.id}`

export default Plugin.define({
  id: "quenching-cache",
  async setup(ctx) {
    const sessions = new Map<string, Session>()
    const directories = new Map<string, string>()
    const checkouts = new Map<string, Checkout>()
    const loading = new Map<string, Promise<Checkout>>()
    const timers = new Map<string, ReturnType<typeof setTimeout>>()
    const autoTimers = new Map<string, ReturnType<typeof setTimeout>[]>()
    const subagents = trackSubagents(async (sessionID) => (await ctx.session.get({ sessionID } as never)).parentID ?? null)
    let windows = new Map<string, number>()
    let modelsFresh = false
    let modelsReading: Promise<boolean> | undefined
    const stop = new AbortController()
    let closed = false

    const rpc = await ctx.rpc.register(Cache, {
      state: async (input) => {
        const { sessionID, directory } = input as { sessionID: string; directory: string }
        directories.set(sessionID, directory)
        return await bandOf(sessionID, directory)
      },
      toggle: async (input) => {
        const { sessionID, directory } = input as { sessionID: string; directory: string }
        const session = await sessionOf(sessionID)
        session.hidden = !session.hidden
        remember(sessionID, session)
        announce(sessionID)
        return await bandOf(sessionID, directory)
      },
      stats: async (input) => {
        const { sessionID, directory } = input as { sessionID: string; directory: string }
        const { words } = await checkoutOf(directory)
        const base = ["components", "session", "cache", "--harness", "opencode", "--usd", "--json"]
        const read = async (scope: string[]) => {
          const run = await cqRun(directory, [...base, ...scope])
          return run.code === 0 ? run.stdout : null
        }
        const [chat, project] = await Promise.all([read(["--session", sessionID]), read(["--directory", directory])])
        const text = statsText(chat, project, words)
        return { ok: text !== null, text: text ?? words.statsNone, line: "" }
      },
      handoff: async (input) => {
        const { sessionID, directory, focus } = input as { sessionID: string; directory: string; focus: string }
        const { words } = await checkoutOf(directory)
        const session = await sessionOf(sessionID)
        const core = (name: string) => readFile(fileURLToPath(new URL(`./core/${name}`, import.meta.url)), "utf8")
        const band = await bandOf(sessionID, directory)
        return runHandoff({
          sessionID, directory, focus, words, now: Date.now(),
          context: () => ctx.session.context({ sessionID }) as unknown as Promise<unknown[]>,
          generate: async (prompt) => (await ctx.experimental.generate.text({ prompt, model: HAIKU as never })).text,
          cq: async (args) => {
            const run = await cqRun(directory, args, 120_000)
            return run.code === -1 ? null : run
          },
          writeFile: async (path, text) => { await mkdir(dirname(path), { recursive: true }); await writeFile(path, text, "utf8") },
          openSession: async (line) => {
            const created = await ctx.session.create({ location: { directory } as never })
            await ctx.session.prompt({ sessionID: (created as { id: string }).id as never, text: line })
          },
          template: await core("handoff-template.md"),
          preamble: await core("handoff-brief.md"),
          numbers: { tokens: session.rec?.prefix, window: windowOf(session), model: session.rec?.model, bar: band.text },
        })
      },
      cancelCompact: async (input) => {
        const { sessionID, directory } = input as { sessionID: string; directory: string }
        const session = await sessionOf(sessionID)
        const { lang } = await checkoutOf(directory)
        const pending = session.auto === "pending"
        if (pending) {
          session.cancelledAt = session.rec?.at
          session.auto = undefined
          disarmAuto(sessionID)
          announce(sessionID)
        }
        return { ok: pending, text: pending ? autoWords(lang).cancelled : "", line: "" }
      },
    })

    function remember(sessionID: string, session: Session): void {
      void ctx.storage.set(`${KEEP}.${sessionID}`, { rec: session.rec, hidden: session.hidden, model: session.model ?? null, used: session.used ?? null, withReply: true, known: session.known === true } as never).catch(() => undefined)
    }

    async function sessionOf(sessionID: string): Promise<Session> {
      const known = sessions.get(sessionID)
      if (known) return known
      const stored = (await ctx.storage.get(`${KEEP}.${sessionID}`).catch(() => undefined)) as
        | { rec?: Rec | null; hidden?: boolean; model?: ModelRef | null; used?: ModelRef | null; withReply?: boolean; known?: boolean }
        | undefined
      const raced = sessions.get(sessionID) // an event and the panel may both ask first: one object per chat
      if (raced) return raced
      // a record saved before the size counted the last reply would price too low: no cost until the next one
      const rec = stored?.rec ? (stored.withReply ? stored.rec : { ...stored.rec, model: "" }) : null
      const session: Session = { rec, hidden: stored?.hidden === true, model: stored?.model ?? undefined, used: stored?.used ?? undefined, known: stored?.known === true }
      sessions.set(sessionID, session)
      return session
    }

    /**
     * The checkout's words and `shared.cache` settings, read once in a while, never awaited by a hook.
     * `wait` is for who acts on them: the read that is due, not the last answer.
     */
    async function checkoutOf(directory: string, wait = false): Promise<Checkout> {
      const hit = checkouts.get(directory)
      if (hit && Date.now() - hit.at < CHECKOUT_TTL_MS) return hit
      // One read in flight per directory: a burst of events asks once, and everyone gets the same answer.
      const running = loading.get(directory)
      if (running) return running
      const fallback: Checkout = hit ?? { settings: DEFAULTS, words: WORDS.en, lang: "en", auto: AUTO_DEFAULTS, at: Date.now() }
      const work = (async () => {
        const harness = await readFile(join(directory, "AGENTS.md"), "utf8").catch(() => readFile(join(directory, "CLAUDE.md"), "utf8")).catch(() => undefined)
        const shown = await cqRun(directory, ["config", "show", "--effective", "--json"])
        const lang = langOf(harness)
        const fresh: Checkout = {
          settings: shown.code === 0 ? settingsFromConfig(shown.stdout) : fallback.settings,
          words: WORDS[lang],
          lang,
          auto: shown.code === 0 ? autoSettingsFrom(shown.stdout) : fallback.auto,
          at: Date.now(),
        }
        checkouts.set(directory, fresh)
        return fresh
      })().finally(() => { loading.delete(directory) })
      loading.set(directory, work)
      if (wait) return work
      // The first answer is the defaults, not a wait: the band draws now and redraws when `cq` answers.
      return hit ? hit : Promise.race([work, new Promise<Checkout>((done) => setTimeout(() => done(fallback), 1_500).unref?.())])
    }

    /**
     * Read when shown, never stored in the record: every directory has its own plugin instance, all of
     * them see every event, and each one's model list answers only for its own directory.
     */
    function windowOf(session: Session): number | undefined {
      const model = session.used ?? session.model
      return model ? windows.get(modelKeyOf(model)) : undefined
    }

    async function bandOf(sessionID: string, directory: string): Promise<BandView> {
      const session = await sessionOf(sessionID)
      learnModels(sessionID)
      const { settings, words, lang } = await checkoutOf(directory)
      const v = view(session.rec && { ...session.rec, window: windowOf(session) }, Date.now(), settings, words, tablePrice, !explicitCache(modelOf(session)))
      return {
        light: v.light, text: v.text, short: v.short, tone: v.tone ?? "", hidden: session.hidden, implicit: v.implicit, shouldPopup: v.shouldPopup,
        compactPending: session.auto === "pending", cancelLabel: autoWords(lang).cancel,
      }
    }

    function announce(sessionID: string): void {
      void Promise.resolve(rpc.events.emit("changed", { sessionID })).catch(() => undefined)
    }

    /** One timer per session, at the instant its cache runs out; the toast fires once per reply. */
    function arm(sessionID: string): void {
      if (closed) return
      const old = timers.get(sessionID)
      if (old) clearTimeout(old)
      timers.delete(sessionID)
      disarmAuto(sessionID)
      const session = sessions.get(sessionID)
      if (session?.auto === "pending") session.auto = undefined
      const left = expiresIn(session?.rec ?? null, Date.now())
      if (!session || left === null || !explicitCache(modelOf(session))) return
      const rec = session.rec!
      const timer = setTimeout(() => {
        timers.delete(sessionID)
        announce(sessionID)
        const directory = directories.get(sessionID)
        if (!directory || session.rec?.warned) return
        detach(async () => {
          if (!await stillApplies(sessionID, rec)) return
          const band = await bandOf(sessionID, directory)
          if (!band.shouldPopup || !await stillApplies(sessionID, rec)) return
          session.rec = { ...session.rec!, warned: true }
          remember(sessionID, session)
          await rpc.events.emit("expired", { sessionID, text: band.text })
        })
      }, Math.min(left + 250, 2 ** 31 - 1))
      timer.unref?.()
      timers.set(sessionID, timer)
      armAuto(sessionID, session)
    }

    function disarmAuto(sessionID: string): void {
      for (const timer of autoTimers.get(sessionID) ?? []) clearTimeout(timer)
      autoTimers.delete(sessionID)
    }

    /**
     * The one check of every scheduled action, asked when its timer fires and again right before it
     * acts: the plugin is open, the chat still exists, its band is shown and no reply came since.
     * An action on the cache also says how long it must still live by the wall clock (`alive`, in ms),
     * and then the chat must be idle, not cancelled, and still qualify under today's settings, with a
     * subagent at work unless they compact any chat: one that finished is about to wake it. The settings
     * and the subagents' parents are read first and the host is asked for the chat last: everything after
     * its answer is one synchronous step, so nothing moves between the answer and the action.
     */
    async function stillApplies(sessionID: string, rec: Rec, alive?: number): Promise<boolean> {
      const directory = directories.get(sessionID)
      if (closed || !directory) return false
      // the due read can run `cq`: whatever happens meanwhile is judged below
      if (alive !== undefined) {
        await checkoutOf(directory, true)
        await subagents.learn()
      }
      // A host that cannot tell reads as a chat that is gone: the next reply arms again.
      const exists = await ctx.session.get({ sessionID } as never).then(() => true, () => false)
      const session = sessions.get(sessionID)
      if (closed || !exists || !session?.rec || session.hidden || session.rec.at !== rec.at) return false
      if (alive === undefined) return true
      const { auto } = checkouts.get(directory)! // not the read above: a newer one may have landed
      return !session.busy && session.cancelledAt !== rec.at && expiresIn(session.rec, Date.now())! > alive
        // planned from the reply's own instant: only whether it qualifies, not when
        && planAutoCompact(session.rec, modelOf(session), auto, session.rec.at) !== null
        && (compactsAnyChat(auto) || subagents.activeUnder(sessionID))
    }

    /**
     * The opt-in auto-compaction: a notice some minutes (`leadOf`) before the 1-hour cache runs out, and
     * the compaction a minute later, each only while `stillApplies`. `arm` disarms it first, so it is
     * re-armed with every reply, like the expiry timer.
     */
    function armAuto(sessionID: string, session: Session): void {
      const directory = directories.get(sessionID)
      const checkout = directory ? checkouts.get(directory) : undefined
      const rec = session.rec
      if (!directory || !checkout || !rec || !session.known || session.hidden || session.cancelledAt === rec.at) return
      const plan = planAutoCompact(rec, modelOf(session), checkout.auto, Date.now())
      if (!plan) return
      // The list is also this schedule's token: an action disarmed while its check ran does not act.
      const armed: ReturnType<typeof setTimeout>[] = []
      const current = () => autoTimers.get(sessionID) === armed
      const later = (ms: number, act: () => Promise<unknown>) => {
        const timer = setTimeout(() => detach(act), Math.min(ms, 2 ** 31 - 1))
        timer.unref?.()
        armed.push(timer)
      }
      autoTimers.set(sessionID, armed)
      later(plan.noticeIn, async () => {
        if (await keepWarm(sessionID, session, rec, current)) return
        // the cache has to outlive the window to cancel, or the notice would announce nothing
        if (!await stillApplies(sessionID, rec, CANCEL_WINDOW_MS) || !current()) return
        session.auto = "pending"
        announce(sessionID)
        const { auto, lang } = checkouts.get(directory)!
        const minutes = Math.round(expiresIn(session.rec, Date.now())! / 60_000) || auto.minutes
        void Promise.resolve(rpc.events.emit("compacting", { sessionID, text: autoWords(lang).notice(minutes) })).catch(() => undefined)
        later(plan.compactIn - plan.noticeIn, async () => {
          const go = await stillApplies(sessionID, rec, 0)
          if (!current() || session.auto !== "pending") return
          session.auto = go ? "compacting" : undefined
          if (!go) return announce(sessionID)
          await Promise.resolve(ctx.session.compact({ sessionID } as never)).catch(() => {
            session.auto = undefined
            announce(sessionID)
          })
        })
      })
    }

    /**
     * Reads the chat once more so its cache lives another hour, in a call that leaves nothing in the chat.
     * True when it did, whatever became of the chat meanwhile. False leaves the moment to the compaction,
     * which asks for itself. The call follows the timer's own check with nothing awaited in between.
     */
    async function keepWarm(sessionID: string, session: Session, rec: Rec, current: () => boolean): Promise<boolean> {
      if (!await stillApplies(sessionID, rec, 0) || !current()) return false
      // on what the check left cached: `autoCompactMinutes` alone also passes it, with no subagent
      const { auto } = checkouts.get(directories.get(sessionID)!)!
      if (auto.whileSubagents !== "keep-warm" || !subagents.activeUnder(sessionID)) return false
      if (session.unwarmable || (session.rereads ?? 0) >= KEEP_WARM_TIMES) return false
      session.rereads = (session.rereads ?? 0) + 1
      const sentAt = Date.now()
      const reply = await ctx.session.generate({ sessionID, prompt: KEEP_WARM_PROMPT } as never).catch(() => undefined)
      const next = reply ? renewed(rec, reply.tokens, sentAt) : null
      if (!next) {
        session.unwarmable = true
        return false
      }
      if (!await stillApplies(sessionID, rec) || !current()) return true
      session.rec = next
      remember(sessionID, session)
      arm(sessionID)
      announce(sessionID)
      return true
    }

    /** Off the service's path: the event returns at once and the work goes on in the background. */
    function detach(work: () => Promise<unknown>): void {
      void Promise.resolve().then(work).catch(() => undefined)
    }

    /** The context limits in the host's model list, never its prices. One read in flight; a failed one is asked again later. */
    function readModels(): Promise<boolean> {
      modelsReading ??= (async () => {
        modelsFresh = true // before the read: a `model.updated` that lands during it asks again
        const { data } = await ctx.model.list()
        // the host passes a declared 0 through: that is no known limit, not an empty window
        windows = new Map(data.filter((m) => Number.isFinite(m.limit?.context) && m.limit.context > 0).map((m) => [modelKeyOf(m), m.limit.context]))
        return true
      })().catch(() => (modelsFresh = false)).finally(() => { modelsReading = undefined })
      return modelsReading
    }

    /** Never awaited by the band; only a read that worked redraws it, or a failing host would loop. */
    function learnModels(sessionID: string): void {
      if (modelsFresh && !modelsReading) return
      detach(async () => { if (await readModels()) announce(sessionID) })
    }

    async function onEvent(event: { type: string; data: Record<string, unknown> }): Promise<void> {
      if (event.type === "model.updated") {
        modelsFresh = false
        return
      }
      const sessionID = String(event.data.sessionID ?? "")
      if (!sessionID) return
      const session = await sessionOf(sessionID)
      if (event.type === "session.model.selected") {
        const next = event.data.model as ModelRef
        moveTo(session, next)
        session.model = { id: next.id, providerID: next.providerID }
        learnModels(sessionID)
      } else if (event.type === "session.step.started") {
        const model = event.data.model as ModelRef
        session.step = { id: event.data.assistantMessageID, model }
        const moved = moveTo(session, model)
        learnModels(sessionID)
        if (!moved) return
      } else if (event.type === "session.compaction.ended") {
        const auto = session.auto === "compacting"
        session.auto = undefined
        // An auto-compaction already said so in its own toast: the next prompt does not pop "cache reset".
        if (session.rec) session.rec = { ...reset(session.rec, "compact"), warned: auto }
        if (auto) {
          const directory = directories.get(sessionID)
          const lang = directory ? checkouts.get(directory)?.lang ?? "en" : "en"
          void Promise.resolve(rpc.events.emit("compacted", { sessionID, text: autoWords(lang).done })).catch(() => undefined)
        }
      } else if (event.type === "session.compaction.failed") {
        if (session.auto !== "compacting") return
        session.auto = undefined
        announce(sessionID)
        return
      } else if (event.type === "session.execution.started") {
        session.busy = true
        return
      } else if (event.type === "session.execution.succeeded" || event.type === "session.execution.failed" || event.type === "session.execution.interrupted") {
        session.busy = false
        return
      } else if (event.type === "session.step.ended") {
        // a pick lands at once but only the next call uses it: this reply belongs to the model its step started on
        const ran = session.step && session.step.id === event.data.assistantMessageID ? session.step.model : undefined
        session.step = undefined
        const directory = directories.get(sessionID) ?? ""
        const settings = directory ? (await checkoutOf(directory)).settings : DEFAULTS
        const tokens = event.data.tokens as Usage
        // no price to trust when the start was not seen, or the step ran on another model than the picked one
        const model = ran && pickedRan(session) ? session.model!.id : ""
        session.known = ran !== undefined
        session.rereads = 0
        session.rec = applyStep(session.rec ? clearReset(session.rec) : null, { tokens, native: event.data.native, at: Date.now(), model }, settings)
        // the chat moved on while this reply ran: its cache is the old model's
        if (ran && !sameModel(ran, session.used)) session.rec = { ...reset(session.rec, "model"), model: "" }
      } else return
      remember(sessionID, session)
      arm(sessionID)
      announce(sessionID)
    }

    // The loop never blocks the service: a failed subscription ends quietly and the band stays at its last state.
    detach(async () => {
      const band = [
        "session.step.ended", "session.compaction.ended", "session.compaction.failed", "session.model.selected", "session.step.started", "model.updated",
        "session.execution.started", "session.execution.succeeded", "session.execution.failed", "session.execution.interrupted",
      ] as const
      const ours = new Set<string>(band)
      for await (const event of ctx.event.subscribe({ types: [...new Set([...band, ...SUBAGENT_EVENTS])], signal: stop.signal })) {
        const next = event as unknown as { type: string; data: Record<string, unknown> }
        subagents.follow(next.type, next.data)
        if (ours.has(next.type)) detach(() => onEvent(next))
      }
    })

    // A prompt sent on a chat whose cache is gone is the moment to say so; the window shows the toast.
    await ctx.session.hook("prompt", (event) => {
      const sessionID = event.sessionID as string
      const directory = directories.get(sessionID)
      if (!directory) return
      detach(async () => {
        const band = await bandOf(sessionID, directory)
        const session = sessions.get(sessionID)
        if (!session?.rec || session.hidden || !band.shouldPopup) return
        session.rec = { ...session.rec, warned: true }
        remember(sessionID, session)
        await rpc.events.emit("expired", { sessionID, text: band.text })
      })
    })

    return () => {
      closed = true
      stop.abort()
      for (const timer of timers.values()) clearTimeout(timer)
      timers.clear()
      for (const sessionID of [...autoTimers.keys()]) disarmAuto(sessionID)
    }
  },
})
