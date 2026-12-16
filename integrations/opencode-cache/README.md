# quenching-cache for OpenCode

The prompt-cache band of [`quenching-cache`](../claude-cache/README.md), for OpenCode: how long the
cache stays warm, what the next message costs, and what to do about it, in the language the
repository declares. Derived from [cache-maxxing](https://github.com/5m0k3/cache-maxxing) by 5m0k3
(MIT); what changed is in [NOTICE.md](NOTICE.md) and both copyrights are in [LICENSE](LICENSE).

```
🟢 48 min restantes · próxima mensagem ≈ $0.01 · 50K / 1M · ✅ Pode seguir
🔴 cache expirado · próxima mensagem ≈ $2.32 (40× mais) · 290K / 1M · 🔄 Faça um handoff e economize 232K tokens | $2.21
```

## Surfaces

| Surface | What it shows |
| --- | --- |
| OpenCode Desktop | a `ComposerPill` above the composer: light, a compact label (`42 min · $0.12 · 208K/1M`, because the host truncates a pill's label at a fixed width), the full line heading its menu, and menu rows for **handoff**, **stats** and **hide** (plus **cancel compaction** while an auto-compaction is pending); sending on a 🔴 chat warns once |
| OpenCode TUI | the same band in the composer's top slot |

Provider with **implicit** caching (OpenAI, Gemini, gateways with no breakpoints): a reduced band,
size and next-message cost only, with no countdown and no expiry light. Claude is recognised by
`claude` in the model id, by its family (`opus`, `sonnet`, `haiku`, `fable`, `mythos`) or by the
`claude-agent` provider.

Most chats never pick a model, so the band asks the one the last step ran on. There, GPT, Codex, the
o-series, Gemini and DeepSeek get the reduced band; a name the band does not know keeps the countdown,
because a gateway may rename a Claude.

The size after the slash (`208K / 1M`) is the context limit OpenCode reports for the model of the last
step, or for one you just picked. With no limit known (a model declared with `0`, one the list does
not carry, a list that failed) the band shows only the chat's size. A custom model declared without
`limit` shows 200K, because that is the limit OpenCode itself applies to it.

Only the limit is read from OpenCode, never its prices: cost comes from quenching's price table, for a
model you picked in the chat. A model outside the table, or one known only from the step, shows no
cost: its id does not tell the speed, the region or the gateway's rate, and the number could be too low.

The size and the cost count the last reply, reasoning included, because the next message sends it back.
After a model switch the band reads "cache reset" and shows no cost until the new model replies, even
when the old one was still answering: that reply is the old model's. A reply whose start the plugin did
not see (it loaded halfway) has no known model, so it shows no cost and is never auto-compacted.

## Auto-compaction (opt-in)

Off by default. With `shared.cache.autoCompactMinutes` above 0 (a machine key: set it in the local
layer, `cq config set shared.cache.autoCompactMinutes 5 --layer local`), the plugin compacts a chat
that many minutes before its 1-hour cache runs out, so the summary is written while the history
still reads at the cache price and the next message rewrites a small prefix instead of the whole one.
It only fires when every condition holds:

- the reply wrote the 1-hour cache (never the 5-minute one) and the lead is at least 2 minutes and
  shorter than the hour;
- the chat holds at least `shared.cache.autoCompactMinTokens` tokens (default 100000);
- the model caches explicitly (Claude), the band is not hidden and the chat is idle;
- nothing replied since the timer was armed: every reply re-arms it.

A toast announces it a minute ahead; **Cancel compaction** in the pill's menu, or
`/quenching-cache nocompact`, skips it until the next reply. After it runs, the band reads
"cache reset (chat compacted)" and the toast says it was automatic; the "cache reset" warning does
not pop on the next prompt. The compaction is lossy and spends one summary request even if you
never come back, which is why it stays opt-in. The timers live in the OpenCode service: with it
closed, nothing compacts.

## What it reaches

`cq` by fixed argv and no shell, at most two at a time (found as the vitrine does, never the project's own
`.agents/quenching/bin/cq`: `QUENCHING_CQ`, the plugin checkout's, then `PATH`): `config show --effective`,
`specs handoff facts|write` and `components session cache --harness opencode --usd`. The only network
is the one Haiku call a handoff makes, through `ctx.experimental.generate.text`. It stores, per chat,
the time of the last reply, the chat's size and model, never its text.

## The shared core

`src/core/` is generated from `../claude-cache/hooks/` by `scripts/cache_plugin_sync.py --write`;
never edit it by hand. The gate runs `--check`.

## Develop

```
npm ci
npm run build   # tsc + vite build → dist/gui-experimental.cjs (commit it)
npm test        # the tracker and handoff checks, no OpenCode needed
npm run bench   # load against a fake host
```

The bundled GUI is built by `vite` and committed as `dist/`, like the vitrine's.
