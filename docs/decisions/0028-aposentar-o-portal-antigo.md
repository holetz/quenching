---
type: decision
title: The old spec portal is retired and `cq specs serve` becomes an alias of `cq portal serve`
description: Why the old `cq specs serve` portal (its routes, page, chat and live sessions) was removed in favour of the project portal ported from bricksmith, what an installed target that still uses it sees, and why design-system/ and DESIGN.md left with it
resource: quenching/assets/bin/quenching/specs/commands/serve.py, quenching/assets/bin/quenching/portal/server.py, quenching/assets/bin/cq, docs/standards/architecture/specs-portal.md, quenching/skills/quenching-specs/references/board.md
tags: [decision, architecture, portal, specs, breaking]
timestamp: 2026-12-21
audience: both
authority: current
source: spec 2695 (epic 2689, wave 3)
maintainer: quenching
---

# 0028 — The old spec portal is retired and `cq specs serve` becomes an alias of `cq portal serve`

## Context

- Epic 2689 replaced the spec portal with the shell and the work views of the bricksmith project
  portal: the panel model and the shell (spec 2691), Tarefas (2692), Início and Portfólio (2693),
  Configuração and Deploy (2694). During the epic the two portals coexisted: `cq portal serve` served
  the new shell and `cq specs serve` kept the old one, so `develop` was never without a board.
- The owner decided on 2026-12-21 to abandon the old `serve` rather than evolve it, and to drop the
  chat (`--chat`, a read-only `claude -p`) and the live sessions (`--sessions`): edits and
  conversations driven by an agent stay outside the portal, in the MCP server and the CLI.

## Decision

- `cq specs serve` is an alias of `cq portal serve`: the same server with the same options
  (`--port`, `--host`, `--read-only`, `--open`, `--json`), over the root `cq specs` resolved. `cq`
  lends `portal.store` to the `specs` pillar as it does to `portal`.
- The old portal leaves whole: `specs/portal.py`, `portal_runtime.py`, `portal_docs.py`, the
  re-exports `portal_settings.py` and `portal_modules.py`, `specs/chat.py`, `session/portal.py` and
  its loan, the page `assets/portal/ui/`, its tests, and the `specs.chat.*` configuration keys.
- What the old portal guaranteed and the new one had dropped moved into the Tarefas panel rather than
  out of the test suite: a task line the grammar does not read (spec 2563) stands in the `blocked`
  column and is listed in the detail, the epic and Decidir, and a capture keeps the problem's
  indentation.
- `design-system/` and the root `DESIGN.md` described the old page; nothing outside it read them
  and the new `portal.css` carries its own tokens, ported from bricksmith. Both are removed.
  `PRODUCT.md` stays, describing the project portal.

## What an installed target sees

- `cq specs serve` opens the project portal. `--sessions`, `--chat` and `--chat-budget-usd` are a
  usage error (exit 3); a grant or a script that passes them must drop them.
- A configuration file that still carries `specs.chat` keeps working: nothing reads the key,
  `cq config show` is unaffected and `cq config check` names it under `unknown`.
- The routes of the old page (`/api/specs`, `/api/activity`, `/api/section`, …) are gone; the
  management contract and the activity feed stay on the CLI and the MCP server.

## Consequences

- The next release carries the `breaking` entry in `CHANGELOG.md`, written at release time like every
  other entry.
- [specs-portal.md](../standards/architecture/specs-portal.md) describes one portal only.
