---
type: decision
title: The quenching-desktop tray app and `cq app open` are removed
description: Why the Tauri tray app, its release workflow, the `cq app` pillar and the bootstrap `--desktop` offer were removed, what a machine that still has the app sees, and the part of ADR 0026 this supersedes
resource: quenching/assets/bin/quenching/deploy/bootstrap.py, quenching/skills/quenching-specs/references/board.md, docs/standards/architecture/specs-portal.md, docs/standards/ci-cd/versioning-release.md
tags: [decision, architecture, desktop, deploy, cleanup]
timestamp: 2026-12-18
audience: both
authority: current
source: spec 2608 (epic 2607)
maintainer: quenching
---

# 0027 — The quenching-desktop tray app and `cq app open` are removed

This supersedes [ADR 0026](0026-quenching-desktop-rust-tauri.md), which stays as written: a decision is
append-only. It confined Rust and Node to `integrations/quenching-desktop`; with that directory gone
the confinement has nothing left to confine.

The tray app only supervised `cq portal serve` in a window, with its own autostart, recent projects
and updater. It needed a release workflow, a Rust crate, an ADR and tests, and added nothing to the
deploy.

## Context

- What reaches a machine comes from `cq deploy` and the bootstrap. A native binary, an autostart
  entry and an updater are a second distribution channel the project has to keep alive.
- The portal already runs on demand, in the browser, through `cq portal serve`.

## Decision

- `integrations/quenching-desktop/`, `.github/workflows/desktop-release.yml` and its release test are
  deleted. The release tag publishes no app.
- The `cq app` pillar is gone: `cq app open` fails as an unknown pillar, and neither the MCP catalog
  nor its coverage list it.
- The bootstrap has no `--desktop`, downloads no installer and prints no hint about it.
- `/quenching-specs board` opens `cq portal serve` in the browser.
- `portal.json` and `cq portal info` stay: `cq portal serve` still writes and removes the file, and
  `cq portal info` is a live reader.

## What a machine that still has the app sees

The installed app keeps working, because `cq portal serve` did not change, and it keeps starting at
login; it only stops receiving updates. Nothing removes it automatically. To remove it by hand:

- Linux: delete the AppImage in `~/.local/bin` and the entry in `~/.config/autostart`.
- Windows: uninstall it from Settings > Apps.

## Consequences

- The maintainer deletes the GitHub variable `QUENCHING_DESKTOP_PUBLISH` and the secrets
  `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`, now unused.
- The plugins under `integrations/` are untouched here; the dead `cq app open` call in the OpenCode
  vitrine already falls back and leaves with the vitrine.
