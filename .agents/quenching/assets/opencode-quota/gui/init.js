// quenching-quota, the Desktop half: a composer pill with the Claude 5-hour and weekly windows, and
// `/quenching-quota`. Every word and number comes from the plugin's server half over its RPC; this
// window never sees the token, opens no network connection and tells the model nothing.
const plugin = require("@opencode/plugin")

const RPC = "quenching-quota"
// The window asks at most once a minute; the server reuses a reply for `shared.quota.intervalSeconds`.
const REFRESH_MS = 60_000

const LABELS = {
  pt: { detail: "Detalhe", refresh: "Atualizar", hide: "Esconder" },
  en: { detail: "Detail", refresh: "Refresh", hide: "Hide" },
}

/** @type {Record<string, "circle-check" | "warning" | "circle-exclamation">} */
const ICONS = { success: "circle-check", warning: "warning", danger: "circle-exclamation" }

module.exports = plugin.defineWindow((ctx) => {
  const Server = ctx.GetService("Server")
  const Sessions = ctx.GetService("Sessions")
  const Toast = ctx.GetService("Toast")

  /** @type {Map<string, any>} The last view of each watched directory; `null` before the first reply. */
  const views = new Map()
  /** @type {Contribution | null} */
  let pill = null

  /**
   * Calls the server half and keeps the view; a failed call leaves what the pill shows.
   * @param {"state" | "refresh" | "toggle"} method
   * @param {string} directory
   */
  const call = async (method, directory) => {
    try {
      const response = await Server.RpcAsync(RPC, method, { directory }, { directory })
      const body = response.ok ? response.json : null
      const view = body?.output ?? body?.data?.output
      if (!view) return null
      views.set(directory, view)
      if (pill) pill.Refresh()
      return view
    } catch (_error) {
      return null
    }
  }

  const fetchAll = () => {
    for (const directory of views.keys()) task.spawn(() => call("state", directory))
  }

  const detail = (/** @type {string} */ directory) =>
    task.spawn(async () => {
      const view = await call("state", directory)
      if (view) Toast.Show({ title: view.title, description: view.detail, variant: view.tone === "danger" ? "error" : "default", duration: 10 })
    })

  setInterval(fetchAll, REFRESH_MS)
  // After a toggle every window redraws, so the band hides or shows everywhere at once.
  Server.OnEvent("rpc.quenching-quota.changed").Connect(fetchAll)

  pill = ctx.AddComposerPill({
    id: "quota",
    order: -5,
    show: ({ directory }) => {
      if (!views.has(directory)) {
        views.set(directory, null)
        task.spawn(() => call("state", directory))
      }
      const view = views.get(directory)
      // No subscription login sends an empty text: no pill at all.
      if (!view || view.hidden || !view.text) return null
      const label = LABELS[view.lang === "pt" ? "pt" : "en"]
      return {
        label: view.short,
        icon: ICONS[view.tone] ?? "status",
        tone: ICONS[view.tone] ? /** @type {"success" | "warning" | "danger"} */ (view.tone) : undefined,
        // The host truncates a pill's label, so the full band, bars included, is its accessible name
        // and heads the menu as the first row.
        title: view.text,
        rows: [
          { id: "band", label: view.text },
          { id: "detail", label: label.detail, icon: "window-analytics", run: () => detail(directory) },
          { id: "refresh", label: label.refresh, icon: "refresh", run: () => task.spawn(() => call("refresh", directory)) },
          { id: "hide", label: label.hide, icon: "outline-eye-slash", run: () => task.spawn(() => call("toggle", directory)) },
        ],
      }
    },
  })

  // `/quenching-quota` shows the detail; `/quenching-quota toggle` hides or shows the band.
  ctx.AddCommand({
    id: "quota",
    title: "quenching-quota",
    description: "Cota da assinatura Claude: janela de 5 horas e semanal",
    keywords: "quota cota claude limite 5h semanal weekly usage quenching",
    slash: { name: "quenching-quota", arguments: true },
    requiresSession: true,
    run: (input) => {
      const session = Sessions.Routed()
      if (!session) return
      if ((input ?? "").trim() === "toggle") task.spawn(() => call("toggle", session.directory))
      else detail(session.directory)
    },
  })
})
