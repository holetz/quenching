// The band's state machine, with no OpenCode import so it runs under plain Node in the checks:
// a step's usage becomes a `Rec`, a compaction or a model switch resets it, and `view` turns it
// into the text and tone the pill draws. Every decision is the shared core's (`./core`).
import type { Rec } from './core/types.ts'
import type { Words } from './core/i18n.ts'
import { clock, costs, decide, money, priceOf, tokens, ttlFromUsage } from './core/logic.ts'
import type { PriceSource, Settings, Light } from './core/logic.ts'

/** `fromStep`: the model a step ran on, in a chat where nobody picked one. */
export type ModelRef = { id: string; providerID: string; fromStep?: true }
export type Usage = { input: number; output: number; reasoning?: number; cache: { read: number; write: number } }
export type Tone = 'success' | 'warning' | 'danger'
export type View = { light: Light | 'none'; text: string; short: string; tone?: Tone; shouldPopup: boolean; implicit: boolean }

/** 'anthropic/claude-opus-4.5' → 'anthropic/claude-opus-4-5': the table's spelling. */
export const normModel = (id: string) => id.toLowerCase().replace(/(\d)\.(\d)/g, '$1-$2')

const CLAUDE = /claude|\b(opus|sonnet|haiku|fable|mythos)\b/i
const IMPLICIT = /gpt|codex|gemini|deepseek|\bo[1-9]\b/i

/**
 * Whether the provider marks cache breakpoints (and so has a lifetime to count). Claude routes do;
 * OpenAI, Gemini and gateways that cache on their own do not. A picked model not named as Claude is
 * treated as implicit: a countdown that is not true is worse than none. One that only a step named
 * keeps the countdown unless its family is known to be implicit: a gateway may rename a Claude.
 */
export function explicitCache(model: ModelRef | undefined): boolean {
  if (!model || model.providerID === 'claude-agent' || CLAUDE.test(model.id)) return true
  return model.fromStep === true && !IMPLICIT.test(model.id)
}

// `native` carries the provider's own usage; Anthropic splits the write into 5m and 1h.
export function ephemeralOf(native: unknown): { ephemeral_5m_input_tokens?: number; ephemeral_1h_input_tokens?: number } {
  const out: { ephemeral_5m_input_tokens?: number; ephemeral_1h_input_tokens?: number } = {}
  const walk = (v: unknown, depth: number) => {
    if (!v || typeof v !== 'object' || depth > 4) return
    for (const [k, x] of Object.entries(v as Record<string, unknown>)) {
      if ((k === 'ephemeral_5m_input_tokens' || k === 'ephemeral_1h_input_tokens') && typeof x === 'number') out[k] = (out[k] ?? 0) + x
      else walk(x, depth + 1)
    }
  }
  walk(native, 0)
  return out
}

/** The lifetime the provider recorded on this write wins; `shared.cache.ttlMinutes` only applies when `native` carries no split. */
function ttlOf(s: Settings, native: unknown, prev: Rec | null): number {
  const u = ephemeralOf(native)
  const written = (u.ephemeral_1h_input_tokens ?? 0) > 0 || (u.ephemeral_5m_input_tokens ?? 0) > 0
  return ttlFromUsage(written ? 'auto' : s.ttlMinutes, u, prev?.ttlMin)
}

/**
 * The record a finished step leaves: the next request re-sends everything this one saw, plus its own
 * reply. OpenCode counts the reasoning apart from `output`; both go back.
 */
export function applyStep(prev: Rec | null, step: { tokens: Usage; native?: unknown; at: number; model: string; window?: number }, s: Settings): Rec {
  const out = step.tokens.output + (step.tokens.reasoning ?? 0)
  const prefix = step.tokens.input + step.tokens.cache.read + step.tokens.cache.write + out
  return {
    at: step.at,
    prefix,
    out,
    model: step.model,
    read: step.tokens.cache.read,
    write: step.tokens.cache.write,
    ttlMin: ttlOf(s, step.native, prev),
    warned: false,
    window: step.window ?? prev?.window,
  }
}

/** The cache is gone before its time: a compaction rewrites the prefix, a model switch is a new cache. */
export const reset = (rec: Rec, by: 'model' | 'compact'): Rec => ({ ...rec, resetBy: by, warned: false })

/** A reply opened the new cache: whatever had reset it is over. */
export const clearReset = (rec: Rec): Rec => {
  const { resetBy: _gone, ...rest } = rec
  return rest
}

const toneOf = (l: Light): Tone => (l === 'green' ? 'success' : l === 'red' ? 'danger' : 'warning')

/** Size and next-message cost only: nothing to count down on a provider that caches on its own. */
function reduced(rec: Rec, w: Words, price: PriceSource, s: Settings): string {
  const c = costs(rec, price)
  const ctx = rec.window ? `${tokens(rec.prefix)} / ${tokens(rec.window)}` : tokens(rec.prefix)
  const next = c && s.costStyle === 'dollars' ? ` · ${w.next(money(c.warm))}` : ''
  return `ℹ️ ${ctx}${next}`
}

/** `cache expired` → `expired`, `cache zerado (chat compactado)` → `zerado`: the core's own words, cut. */
const bare = (phrase: string) => phrase.replace(/^cache\s+/i, '').replace(/\s*\(.*\)$/, '')

/**
 * The Desktop pill's label: `42 min · $0.12 · 208K/1M`. The host truncates a pill's label at a fixed
 * width a plugin cannot change, so the light's emoji (the icon's tone carries it) and the
 * recommendation give way; the full band stays in the pill's `title`.
 */
export function pillText(rec: Rec | null, now: number, s: Settings, w: Words, price: PriceSource = priceOf, implicit = false): string {
  if (!rec) return 'cache —'
  const c = costs(rec, price)
  const dollars = s.costStyle === 'dollars' && c !== null
  const r = c && c.warm > 0 ? Math.round(c.cold / c.warm) : null
  const times = r && r >= 2 ? `${r}×` : ''
  const ctx = rec.window ? `${tokens(rec.prefix)}/${tokens(rec.window)}` : tokens(rec.prefix)
  const join = (...parts: string[]) => parts.filter(Boolean).join(' · ')
  if (implicit) return join(ctx, dollars ? money(c.warm) : '')
  const left = rec.at + rec.ttlMin * 60_000 - now
  if (left <= 0 || rec.resetBy) return join(bare(rec.resetBy ? w.reset[rec.resetBy] : w.expired), dollars ? money(c.cold) : times, ctx)
  if (rec.ttlMin >= 60 && left <= s.warnMinutes * 60_000) return join(clock(left), dollars ? `${money(c.warm)}→${money(c.cold)}` : times, ctx)
  return join(`${Math.ceil(left / 60_000)} min`, dollars ? money(c.warm) : '', ctx)
}

export function view(rec: Rec | null, now: number, s: Settings, w: Words, price: PriceSource = priceOf, implicit = false): View {
  const short = pillText(rec, now, s, w, price, implicit)
  if (!rec) return { light: 'none', text: w.waiting, short, shouldPopup: false, implicit }
  // no light: a green or red here would claim a lifetime the provider never promised
  if (implicit) return { light: 'none', text: reduced(rec, w, price, s), short, shouldPopup: false, implicit }
  const v = decide(rec, now, s, w, price)
  return { light: v.light, text: v.text, short, tone: toneOf(v.light), shouldPopup: v.shouldPopup, implicit }
}

/** Milliseconds until the cache runs out; null when there is nothing to time. */
export const expiresIn = (rec: Rec | null, now: number): number | null =>
  rec ? Math.max(0, rec.at + rec.ttlMin * 60_000 - now) : null
