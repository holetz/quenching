// The transient re-read that keeps a waiting chat's cache alive, with no OpenCode import so it runs under
// plain Node in the checks.
import type { Rec } from './core/types.ts'
import type { Usage } from './track.ts'

/** Re-reads between two replies; past them a compaction is cheaper than going on. */
export const KEEP_WARM_TIMES = 2

/** Sent through `session.generate`, which adds nothing to the chat. */
export const KEEP_WARM_PROMPT = 'Reply with OK and nothing else.'

/** A call that read back less of the cache than this did not renew it: it wrote another one. */
export const KEPT_SHARE = 0.9

/** The record after a re-read sent at `sentAt`; null when the call did not read the chat's own cache. */
export function renewed(rec: Rec, tokens: Usage, sentAt: number): Rec | null {
  const cached = rec.read + rec.write
  return cached > 0 && tokens.cache.read >= cached * KEPT_SHARE ? { ...rec, at: sentAt } : null
}
