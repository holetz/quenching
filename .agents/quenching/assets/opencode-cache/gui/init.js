// quenching-cache, the Desktop half: a composer pill with the chat's prompt cache, and
// `/quenching-cache`. Every word and number comes from the plugin's server half over its RPC; this
// window opens no network connection and tells the model nothing.
const plugin = require("@opencode/plugin")

const RPC = "quenching-cache"
// The countdown moves by the minute; the server answers from memory.
const REFRESH_MS = 30_000

/** @type {Record<string, "circle-check" | "warning" | "circle-exclamation">} */
const ICONS = { green: "circle-check", yellow: "warning", orange: "warning", red: "circle-exclamation" }

module.exports = plugin.defineWindow((ctx) => {
  const Server = ctx.GetService("Server")
  const Sessions = ctx.GetService("Sessions")
  const Toast = ctx.GetService("Toast")

  /** @type {Map<string, { directory: string, view: any }>} The chats this window drew; `view` is `null` before the first reply. */
  const chats = new Map()
  /** @type {Contribution | null} */
  let pill = null

  /**
   * One call to the server half; `null` when it did not answer.
   * @param {"state" | "toggle" | "stats" | "handoff" | "cancelCompact"} method
   * @param {string} sessionID
   * @param {string} directory
   * @param {{ focus?: string }} [more]
   */
  const call = async (method, sessionID, directory, more) => {
    try {
      // A handoff waits on a model and on `cq`.
      const response = await Server.RpcAsync(RPC, method, { sessionID, directory, ...more }, { directory, timeout: method === "handoff" ? 300 : 60 })
      const body = response.ok ? response.json : null
      return body?.output ?? body?.data?.output ?? null
    } catch (_error) {
      return null
    }
  }

  /**
   * Asks for the band and keeps it; a failed call leaves what the pill shows.
   * @param {"state" | "toggle"} method
   * @param {string} sessionID
   * @param {string} directory
   */
  const draw = async (method, sessionID, directory) => {
    const view = await call(method, sessionID, directory)
    if (!view) return
    chats.set(sessionID, { directory, view })
    if (pill) pill.Refresh()
  }

  /**
   * @param {"stats" | "handoff"} method
   * @param {string} sessionID
   * @param {string} directory
   * @param {string} [focus]
   */
  const ask = (method, sessionID, directory, focus) =>
    task.spawn(async () => {
      if (method === "handoff") Toast.Show({ title: RPC, description: "handoff…" })
      const reply = await call(method, sessionID, directory, method === "handoff" ? { focus: focus ?? "" } : undefined)
      Toast.Show({ title: method, description: reply ? reply.text : "quenching-cache: no answer", variant: reply?.ok ? "success" : "error", duration: 10 })
    })

  /** @param {string} sessionID @param {string} directory */
  const cancel = (sessionID, directory) =>
    task.spawn(async () => {
      const reply = await call("cancelCompact", sessionID, directory)
      if (reply?.ok) Toast.Show({ title: RPC, description: reply.text, variant: "success" })
    })

  setInterval(() => {
    const open = new Set(Sessions.Open().map((session) => session.id))
    const routed = Sessions.Routed()
    if (routed) open.add(routed.id)
    for (const [id, chat] of chats) if (open.has(id)) task.spawn(() => draw("state", id, chat.directory))
  }, REFRESH_MS)

  Server.OnEvent("rpc.quenching-cache.changed").Connect((event) => {
    const chat = chats.get(event.data.sessionID)
    if (chat) task.spawn(() => draw("state", event.data.sessionID, chat.directory))
  })
  // The end of the cache, and the automatic compaction's notice and result.
  for (const name of ["expired", "compacting", "compacted"]) {
    Server.OnEvent(`rpc.quenching-cache.${name}`).Connect((event) => {
      if (chats.has(event.data.sessionID)) Toast.Show({ title: RPC, description: event.data.text, duration: 10 })
    })
  }

  pill = ctx.AddComposerPill({
    id: "cache",
    order: -10,
    show: ({ sessionId, directory }) => {
      if (!chats.has(sessionId)) {
        chats.set(sessionId, { directory, view: null })
        task.spawn(() => draw("state", sessionId, directory))
      }
      const view = chats.get(sessionId)?.view
      if (!view || view.hidden) return null
      return {
        label: view.short,
        icon: ICONS[view.light] ?? "status",
        tone: view.tone ? /** @type {"success" | "warning" | "danger"} */ (view.tone) : undefined,
        // The host truncates a pill's label, so the full band, recommendation included, is its
        // accessible name and heads the menu as the first row.
        title: view.text,
        rows: [
          { id: "band", label: view.text },
          ...(view.compactPending ? [{ id: "nocompact", label: view.cancelLabel, icon: /** @type {const} */ ("circle-x"), run: () => cancel(sessionId, directory) }] : []),
          { id: "handoff", label: "Handoff", icon: "new-session", run: () => ask("handoff", sessionId, directory) },
          { id: "stats", label: "Stats", icon: "window-analytics", run: () => ask("stats", sessionId, directory) },
          { id: "hide", label: "Hide", icon: "outline-eye-slash", run: () => task.spawn(() => draw("toggle", sessionId, directory)) },
        ],
      }
    },
  })

  // `/quenching-cache` hides or shows the band; `handoff [focus]`, `stats` and `nocompact` do the rest.
  ctx.AddCommand({
    id: "cache",
    title: RPC,
    description: "Esconder ou mostrar a faixa do cache; handoff, stats e nocompact",
    keywords: "cache handoff stats quenching prompt cache",
    slash: { name: "quenching-cache", arguments: true },
    requiresSession: true,
    run: (input) => {
      const session = Sessions.Routed()
      if (!session) return
      const [verb = "", ...rest] = (input ?? "").trim().split(/\s+/)
      if (verb === "handoff") ask("handoff", session.id, session.directory, rest.join(" "))
      else if (verb === "stats") ask("stats", session.id, session.directory)
      else if (verb === "nocompact") cancel(session.id, session.directory)
      else task.spawn(() => draw("toggle", session.id, session.directory))
    },
  })
})
