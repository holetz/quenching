# Notice

`quenching-cache` derives from **cache-maxxing** by 5m0k3, published under the MIT License:
<https://github.com/5m0k3/cache-maxxing>. The bar, its light rules, the cost and saving arithmetic, the
lifetime learned from each reply and the Haiku handoff that never resends an expired chat are upstream's
work. The upstream copyright and permission notice is kept in [LICENSE](LICENSE).

This is a fork, not a mirror; it is not re-synced from upstream.

## What quenching changed

| Change | Why |
| --- | --- |
| The host is OpenCode (`@opencode/plugin`): usage comes from `session.step.ended`, state lives in `ctx.storage`, the surfaces are a Desktop composer pill and a TUI slot | the Claude Code API the original used does not exist there |
| `src/core/` belongs to this package | the Claude Code plugin it was generated from is gone (spec 2609) |
| The Desktop part is a `gui/plugin.toml` folder, no bundle, with the one capability `server-rpc` | OpenCode Desktop no longer loads `.cjs` bundles |
| The pill's label is compact (`42 min · $0.12 · 208K/1M`), the full line heading its menu | the host truncates a pill's label at a fixed width a plugin cannot change |
| `/quenching-cache` is a TUI command too | the band suggests it, and an unknown slash command may go to the model as text |
| A provider with implicit caching gets a reduced band: size and next-message cost | there is no breakpoint whose lifetime could be counted |
| The lifetime is read per write from `native` (`ephemeral_5m` / `ephemeral_1h`) and falls back to `shared.cache.ttlMinutes` | the OpenCode route decides it, not this plugin |
| Automatic compaction before a 1-hour cache runs out, off by default | OpenCode has a compaction a plugin can call |
| The Haiku call goes through `ctx.experimental.generate.text`, the facts and the file through `cq specs handoff` | no model client of its own |
| After a handoff a new chat is opened and sent the line that reads it | OpenCode has no `/clear` plus a filled prompt box |
| Settings come from `shared.cache` through `cq config show --effective`; the band speaks the `Language:` of `AGENTS.md` | values the repository controls, and quenching's conversation-language contract |
