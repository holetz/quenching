// The opt-in auto-compaction, with no OpenCode import so it runs under plain Node in the checks:
// which keys turn it on, whether a chat qualifies, and when the notice and the compaction fire.
import type { Rec } from './core/types.ts'
import type { Lang } from './core/i18n.ts'
import { explicitCache } from './track.ts'
import type { ModelRef } from './track.ts'

export type WhileSubagents = 'off' | 'compact' | 'keep-warm'
export type AutoCompact = { minutes: number; minTokens: number; whileSubagents: WhileSubagents }

/** `shared.cache.autoCompactMinutes` 0 is off; the same numbers as `quenching/session/cachebar.py`. */
export const AUTO_DEFAULTS: AutoCompact = { minutes: 0, minTokens: 100_000, whileSubagents: 'off' }

/** The window between the notice and the compaction, in which the person may cancel. */
export const CANCEL_WINDOW_MS = 60_000

/** The lead when only `whileSubagentsRun` is on: `autoCompactMinutes` 0 would leave it none. */
export const SUBAGENT_LEAD_MIN = 5

/** The three keys from `cq config show --effective --json`: a bad or absent leaf keeps its default. */
export function autoSettingsFrom(json: string): AutoCompact {
  let values: { key?: unknown; value?: unknown }[] = []
  try {
    const parsed = JSON.parse(json) as { values?: unknown }
    if (Array.isArray(parsed.values)) values = parsed.values as typeof values
  } catch {
    return AUTO_DEFAULTS
  }
  const at = (key: string) => values.find((v) => v.key === key)?.value
  const int = (v: unknown, d: number) => (typeof v === 'number' && Number.isInteger(v) && v >= 0 ? v : d)
  const watch = at('shared.cache.whileSubagentsRun')
  return {
    minutes: int(at('shared.cache.autoCompactMinutes'), AUTO_DEFAULTS.minutes),
    minTokens: int(at('shared.cache.autoCompactMinTokens'), AUTO_DEFAULTS.minTokens),
    whileSubagents: watch === 'compact' || watch === 'keep-warm' ? watch : 'off',
  }
}

/** Every idle chat is compacted, with or without a subagent. A lead under the notice window is off. */
export const compactsAnyChat = (auto: AutoCompact): boolean => auto.minutes >= 2

/** How many minutes before the end to act; null when both keys are off. */
export function leadOf(auto: AutoCompact): number | null {
  if (compactsAnyChat(auto)) return auto.minutes
  return auto.whileSubagents === 'compact' || auto.whileSubagents === 'keep-warm' ? SUBAGENT_LEAD_MIN : null
}

/**
 * When to warn and when to compact, in ms from `now`; null when this chat does not qualify: the
 * both keys off or a lead under the notice window, a cache that is not the 1-hour one (or shorter than the
 * lead), a prefix under the minimum, a provider with no explicit cache, or a cache already reset.
 */
export function planAutoCompact(rec: Rec | null, model: ModelRef | undefined, auto: AutoCompact, now: number): { noticeIn: number; compactIn: number } | null {
  const lead = leadOf(auto)
  if (!rec || rec.resetBy || lead === null) return null
  if (rec.ttlMin < 60 || lead >= rec.ttlMin) return null
  if (rec.prefix < auto.minTokens || !explicitCache(model)) return null
  const noticeIn = rec.at + (rec.ttlMin - lead) * 60_000 - now
  if (noticeIn < 0) return null
  return { noticeIn, compactIn: noticeIn + CANCEL_WINDOW_MS }
}

const PHRASES = {
  en: {
    notice: (m: number) => `Compacting this chat in 1 min to keep its cache warm (it expires in ${m} min). Cancel from the cache pill or with /quenching-cache nocompact.`,
    done: 'Chat compacted automatically to keep the cache warm.',
    cancelled: 'Auto-compaction cancelled until the next reply.',
    cancel: 'Cancel compaction',
  },
  pt: {
    notice: (m: number) => `Compactando este chat em 1 min para preservar o cache (ele expira em ${m} min). Cancele pelo pill do cache ou com /quenching-cache nocompact.`,
    done: 'Chat compactado automaticamente para preservar o cache.',
    cancelled: 'Compactação automática cancelada até a próxima resposta.',
    cancel: 'Cancelar compactação',
  },
} as const

export const autoWords = (lang: Lang) => PHRASES[lang]
