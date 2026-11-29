export type HudStatus = {
  id: number
  stage: string
  checked: number
  total: number
  worktree: string
}

/** `cq` could not be launched from the PATH: the strip says so instead of vanishing. */
export type HudMissingCq = { id: number; cqMissing: true }

export type HudLine = HudStatus | HudMissingCq

declare module 'claude-code' {
  interface PluginState {
    'quenching-hud': { line: HudLine | null }
  }
}
