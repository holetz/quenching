/** @jsxImportSource @opentui/solid */
import { Plugin } from "@opencode/plugin/tui"
import { createSignal, onCleanup } from "solid-js"
import { Cache, type BandView, type Reply } from "./rpc.ts"

const REFRESH_MS = 30_000

// The same band as the Desktop pill, in the composer's top slot, plus `/quenching-cache`: without the
// command, the text the band itself suggests would go to the model.
export default Plugin.define({
  id: "quenching-cache",
  setup(ctx) {
    const rpc = ctx.client.rpc(Cache)
    const theme = ctx.theme as unknown as Record<string, unknown>
    const colour = (tone: string): unknown => (tone === "danger" ? theme.error : tone === "warning" ? theme.warning : tone === "success" ? theme.success : theme.textMuted)
    const directoryOf = (sessionID: string) =>
      ctx.location?.directory ?? (ctx.data.session.get(sessionID) as { location?: { directory?: string } } | undefined)?.location?.directory ?? ""
    // Every terminal hears every chat's events; only the chats this one drew are its to announce.
    const drawn = new Set<string>()

    const say = (reply: Reply) => ctx.ui.toast.show({ title: "quenching-cache", message: reply.text, variant: reply.ok ? "info" : "error" })

    ctx.keymap.layer(() => ({
      // The default `base` mode is not the one the palette and slash completion read from.
      mode: "global",
      commands: [{
        id: "quenching-cache",
        title: "quenching-cache",
        description: "Esconder ou mostrar a faixa do cache; handoff, stats e nocompact",
        palette: true,
        slash: { name: "quenching-cache", arguments: true },
        run: (input?: string) => {
          const route = ctx.ui.router.current()
          if (route.type !== "session") return
          const sessionID = route.sessionID
          const directory = directoryOf(sessionID)
          const [verb = "", ...rest] = (input ?? "").trim().split(/\s+/)
          const failed = (cause: unknown) => say({ ok: false, text: String(cause), line: "" })
          if (verb === "handoff") {
            ctx.ui.toast.show({ title: "quenching-cache", message: "handoff…" })
            void rpc.handoff({ sessionID, directory, focus: rest.join(" ") }).then((r) => say(r as Reply)).catch(failed)
          } else if (verb === "stats") void rpc.stats({ sessionID, directory }).then((r) => say(r as Reply)).catch(failed)
          else if (verb === "nocompact") void rpc.cancelCompact({ sessionID, directory }).then((r) => { if ((r as Reply).ok) say(r as Reply) }).catch(failed)
          else void rpc.toggle({ sessionID, directory }).catch(failed)
        },
      }],
    }))

    const offs = (["expired", "compacting", "compacted"] as const).map((name) => rpc.events.on(name, (event) => {
      const { sessionID, text } = event.data as { sessionID: string; text: string }
      if (drawn.has(sessionID)) ctx.ui.toast.show({ title: "quenching-cache", message: text, variant: "info", sessionID })
    }))

    const removeSlot = ctx.ui.slot({
      append: "session.composer.top",
      render: (input) => {
        const sessionID = input.sessionID
        const directory = directoryOf(sessionID)
        drawn.add(sessionID)
        const [band, setBand] = createSignal<BandView>()
        const refresh = () => {
          if (!directory) return
          void rpc.state({ sessionID, directory }).then((next) => setBand(next as BandView)).catch(() => undefined)
        }
        refresh()
        const tick = setInterval(refresh, REFRESH_MS)
        const off = rpc.events.on("changed", (event) => {
          if ((event.data as { sessionID?: string }).sessionID === sessionID) refresh()
        })
        onCleanup(() => {
          clearInterval(tick)
          off()
        })
        return <>{band() && !band()!.hidden ? <text fg={colour(band()!.tone) as never}>{band()!.text}</text> : null}</>
      },
    })
    return () => {
      for (const off of offs) off()
      removeSlot()
    }
  },
})
