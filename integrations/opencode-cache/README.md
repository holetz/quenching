# quenching-cache

The chat's **prompt cache** in OpenCode, outside the model: how long it stays warm, what the next
message costs and what to do about it. No tool, no instruction and no context spent.

```text
🟢 48 min restantes · próxima mensagem ≈ $0.01 · 50K / 1M · ✅ Pode seguir
🔴 cache expirado · próxima mensagem ≈ $2.32 (40× mais) · 290K / 1M · 🔄 Use /quenching-cache handoff e economize 232K tokens | $2.21
```

- **Desktop**: a composer pill (`gui/plugin.toml`). The host truncates a pill's label at a fixed width,
  so the pill carries the compact form `42 min · $0.12 · 208K/1M` (the icon's tone is the light) and
  the full line is the first row of its menu, before **Handoff**, **Stats** and **Hide**. The window
  declares one capability, `server-rpc`, to call the plugin's own server half.
- **TUI**: the same line in the composer's top slot (`session.composer.top`).
- **`/quenching-cache`** hides or shows the band; `handoff [focus]`, `stats` and `nocompact` do the rest.
  A toast says once when a big chat's cache ran out.

A slash command OpenCode does not know is not refused: typed while the plugin is not loaded,
`/quenching-cache` may go to the model as plain text.

The band speaks the language the repository's `AGENTS.md` (else `CLAUDE.md`) declares on its
`Language:` line; a tag starting with `pt` is Portuguese, anything else English.

## What the numbers mean

- **Time.** The lifetime is the one the reply's cache write used (5 minutes or 1 hour); with none
  reported, `shared.cache.ttlMinutes`. A model switch or a compaction reads "cache reset" until the
  next reply.
- **Cost.** quenching's own price table, for a model picked in the chat. A model outside the table, or
  one known only from the step that ran, shows no cost: its id does not tell the speed, the region or
  the gateway's rate. The size and the cost count the last reply, reasoning included, because the next
  message sends it back.
- **Size.** `208K / 1M` is the context limit OpenCode reports for the model; with none known, only the
  chat's size.
- **Implicit caching** (OpenAI, Gemini, DeepSeek and gateways with no breakpoints): size and cost only,
  with no countdown. Claude is recognised by `claude` or its family in the model id, or by the
  `claude-agent` provider; a name only a step mentioned keeps the countdown, because a gateway may
  rename a Claude.
- A reply whose start the plugin did not see (it loaded halfway) has no known model: no cost, and it is
  never compacted.

## Settings

`shared.cache`, read through `cq config show --effective --json` (every 5 min per directory; the
defaults below without `cq`):

| Key | Default | What it does |
| --- | --- | --- |
| `shared.cache.rebuildLimitUsd` | `0.5` | above this rebuild cost an expired chat turns red |
| `shared.cache.warnMinutes` | `15` | how early the 1-hour cache turns yellow |
| `shared.cache.ttlMinutes` | `auto` | the lifetime when the reply reports none (a machine key) |
| `shared.cache.costStyle` | `dollars` | `times` shows how many times more instead |
| `shared.cache.autoCompactMinutes` | `0` | the lead of the automatic compaction; `0` is off |
| `shared.cache.autoCompactMinTokens` | `100000` | a smaller chat is never compacted |
| `shared.cache.whileSubagentsRun` | `off` | `compact` or `keep-warm`: act only while a subagent of the chat is at work |

For every key but `ttlMinutes` the project's value wins and the machine's fills what it leaves out. A
long chat is `shared.contextBudgets.main`.

## Automatic compaction (opt-in)

With `shared.cache.autoCompactMinutes` at 2 or more, the plugin compacts a chat about that many minutes
before its 1-hour cache runs out, so the summary is written while the history still reads at the cache
price. It fires only when the reply wrote the 1-hour cache, the chat holds at least
`autoCompactMinTokens`, the model caches explicitly, the band is not hidden, the chat is idle and
nothing replied since. A toast announces it a minute ahead; **Cancel compaction** in the pill's menu, or
`/quenching-cache nocompact`, skips it until the next reply.

Both the notice and the compaction ask again when their time comes, and are dropped without a word when
the cache has already expired by the wall clock (the machine slept), the option is off or the chat no
longer qualifies under the settings read then, no subagent is at work where one is needed (below), the
chat was deleted, or the plugin closed. The notice is also dropped when under a minute of cache is left.

The compaction is lossy and spends one summary request even if you never come back. The timers live in
the OpenCode service: with it closed, nothing compacts.

### Only while subagents run

A chat whose subagents are still working will almost certainly go on. `shared.cache.whileSubagentsRun`
at `compact` compacts that chat alone, under the same conditions, notice and cancel, even with
`autoCompactMinutes` at 0; the lead is then 5 minutes. A subagent at any depth counts while it runs, but
not one that waits for a permission or an answer, nor the subagents blocked on it. The plugin looks at
the notice and again a minute later: a subagent that finished in between stops the compaction, because
its result is about to wake the chat. A chat that waits for a subagent in the foreground is busy, and a
busy chat is left alone.

At `keep-warm`, the plugin first re-reads the chat instead: one `session.generate` call with a
one-line prompt, which adds nothing to the chat and shows no notice. When at least 90% of what the last
reply left in cache was read back, the countdown starts again; after two such calls with no reply in
between, the chat is compacted as above. A call that read less, or failed, is not repeated in that chat
until the service restarts, and the compaction follows. Each re-read costs about a tenth of the chat's
size in input tokens. It is dropped in the same cases as the compaction, and hiding the band stops it.

## What it reaches

- **One process, `cq`**, by fixed verbs and no shell, at most two at a time: `config show --effective`,
  `components session cache` for the stats, and `specs handoff facts|write`. The `cq` that answers is
  `QUENCHING_CQ` (an absolute path; a relative one is refused), then this checkout's
  `quenching/assets/bin/cq`, then `cq` on `PATH` — never the open project's
  `.agents/quenching/bin/cq`, which a hostile repository could plant.
- **No network of its own.** `keep-warm`, off by default, calls the chat's own model. A handoff, which only a person starts, makes one Haiku call through
  OpenCode's `experimental.generate.text` (the `anthropic` provider; without it the handoff carries the
  facts only and says so), then opens a new chat whose first message is the line that reads it.
- **On disk**, the handoff's draft under the project's `.quenching/handoff/`. In OpenCode's storage, per
  chat, the time and size of the last reply, its model and whether the band is hidden — never its text.

## Install

Run `npm ci` in the package directory, then add it to the `plugins` array of the OpenCode
configuration:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugins": ["/absolute/path/to/integrations/opencode-cache"]
}
```

Restart the session after adding or removing the entry; removing it is the uninstall. `cq deploy`
never installs it.

## Build and checks

Nothing is bundled: `src/index.ts` (server) and `src/tui.tsx` load as source, and the Desktop part is
`gui/plugin.toml` with `gui/init.js`, plain CommonJS the host loads.

```bash
npm ci
npm run build   # typecheck, the Desktop half against the host's contract declarations
npm test        # no OpenCode needed; the repository gate runs the same checks
```

`src/core/prices.ts` repeats `quenching/assets/bin/quenching/session/pricing.json`, and a check fails
when they differ: a new price goes in both.

Derived from [5m0k3/cache-maxxing](https://github.com/5m0k3/cache-maxxing) (MIT); what changed and why
is in [NOTICE.md](NOTICE.md).
