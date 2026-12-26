// Whether a chat still has a subagent working, read from the host's events, with no OpenCode import so
// it runs under plain Node in the checks. In memory only: after a restart it learns again as they run.

/** Everything `follow` reads. A step's start counts as running: the plugin may load halfway through one. */
export const SUBAGENT_EVENTS = [
  "session.created", "session.deleted", "session.step.started",
  "session.execution.started", "session.execution.succeeded", "session.execution.failed", "session.execution.interrupted",
  "permission.asked", "permission.replied", "form.created", "form.replied", "form.cancelled",
] as const

/** The parent the host has on record; null for a chat of its own. */
export type ParentOf = (sessionID: string) => Promise<string | null>

export function trackSubagents(parentOf: ParentOf) {
  const parents = new Map<string, string | null>()
  const running = new Set<string>()
  // the open questions of each session: a permission, or a form (the question tool)
  const waiting = new Map<string, Set<string>>()

  function ask(sessionID: string, id: string): void {
    waiting.set(sessionID, (waiting.get(sessionID) ?? new Set()).add(id))
  }

  function answer(sessionID: string, id: string): void {
    const open = waiting.get(sessionID)
    if (open?.delete(id) && open.size === 0) waiting.delete(sessionID)
  }

  function follow(type: string, data: Record<string, unknown>): void {
    const sessionID = String(data.sessionID ?? "")
    if (type === "session.created") parents.set(sessionID, (data.parentID as string | undefined) ?? null)
    else if (type === "session.step.started" || type === "session.execution.started") running.add(sessionID)
    else if (type === "permission.asked") ask(sessionID, String(data.id))
    else if (type === "permission.replied") answer(sessionID, String(data.requestID))
    else if (type === "form.created") {
      const form = data.form as { id: string; sessionID: string }
      ask(form.sessionID, form.id)
    } else if (type === "form.replied" || type === "form.cancelled") answer(sessionID, String(data.id))
    else if (type === "session.deleted" || type.startsWith("session.execution.")) {
      running.delete(sessionID)
      waiting.delete(sessionID)
      if (type === "session.deleted") parents.delete(sessionID)
    }
  }

  /** The session's ancestors, nearest first; one the host cannot answer for ends the chain, and is asked again next time. */
  async function ancestors(sessionID: string): Promise<string[]> {
    const chain: string[] = []
    for (let at = sessionID; ;) {
      let parent = parents.get(at)
      if (parent === undefined) {
        parent = await parentOf(at).catch(() => undefined)
        if (parent !== undefined) parents.set(at, parent)
      }
      if (!parent) return chain
      chain.push(parent)
      at = parent
    }
  }

  /**
   * True while a descendant of the chat is working. One that waits for a person is not, and neither are
   * the subagents above it: they run only because they are blocked on it.
   */
  async function activeUnder(chatID: string): Promise<boolean> {
    const blocked = new Set<string>()
    for (const sessionID of [...waiting.keys()]) for (const held of [sessionID, ...await ancestors(sessionID)]) blocked.add(held)
    for (const sessionID of [...running]) {
      if (!blocked.has(sessionID) && (await ancestors(sessionID)).includes(chatID)) return true
    }
    return false
  }

  return { follow, activeUnder }
}
