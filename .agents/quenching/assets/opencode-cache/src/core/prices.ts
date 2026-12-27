// USD per million tokens: [input, cache read], keyed by exact family-version. The numbers are those of
// `quenching/assets/bin/quenching/session/pricing.json`; `tests/track.check.mjs` fails when they differ.
export const PRICES_DATE = '2026-12-23'
export const PRICES: Record<string, [input: number, read: number]> = {
  'fable-5-2': [8, 0.2],
  'mythos-5-2': [8, 0.2],
  'fable-5-1': [10, 0.25],
  'mythos-5-1': [10, 0.25],
  'fable-5': [10, 1],
  'mythos-5': [10, 1],
  'opus-5-6': [4, 0.2],
  'opus-5-5': [4, 0.2],
  'opus-5': [5, 0.5],
  'opus-4-8': [5, 0.5],
  'opus-4-7': [5, 0.5],
  'opus-4-6': [5, 0.5],
  'opus-4-5': [5, 0.5],
  'opus-4-1': [15, 1.5],
  'opus-4': [15, 1.5],
  'sonnet-5-6': [2, 0.1],
  'sonnet-5-5': [2, 0.1],
  'sonnet-5': [2, 0.2],
  'sonnet-4-6': [3, 0.3],
  'sonnet-4-5': [3, 0.3],
  'sonnet-4': [3, 0.3],
  'haiku-5-5': [0.1, 0.01],
  'haiku-4-5': [1, 0.1],
}
export const MULTIPLIERS = { write5m: 1.25, write1h: 2, output: 5, fast: 2 }
export const LONG_PROMPT: Record<string, { above: number; multiplier: number }> = { 'haiku-5-5': { above: 100000, multiplier: 5 } }
