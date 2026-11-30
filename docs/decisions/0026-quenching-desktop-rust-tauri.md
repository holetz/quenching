---
type: decision
title: Rust and Node are confined to integrations/quenching-desktop
description: Why the quenching tray app is a Tauri 2 shell in Rust, why that stack and any Node it needs stay inside integrations/quenching-desktop/, and why the cq core and the repository gate stay standard-library Python
resource: integrations/quenching-desktop/README.md, scripts/verify_repo.sh
tags: [decision, architecture, desktop, tauri, rust, integrations]
timestamp: 2026-11-29
audience: both
authority: current
source: spec 738 (epic 732, decisions D1 and D16)
maintainer: quenching
---

# 0026 — Rust and Node are confined to integrations/quenching-desktop

Epic 732 asked for an optional tray app for Linux and Windows to replace the board. Decision D1
chose **Tauri 2**: a Rust shell over the system webview, the same stack the Eclume desktop app
already runs in production with a tray, a single instance and a per-user login start. It is the
first Rust in this repository, and it is the first time the repository carries a stack the `cq`
core does not run on. This decision records where that stack may live.

## Context

- `cq` and every check of `scripts/verify_repo.sh` run on the Python standard library. A target
  installs quenching with `cq deploy` and never builds anything ([ADR 0017](0017-install-only-by-deploy.md)).
- The tray shell needs Rust, `tauri` and its plugins, and on Linux the WebKitGTK, GTK and
  AppIndicator development packages to compile. A future front end build would need Node.
- The alternatives measured in the epic were a pure-Python tray (`pystray`, a dependency outside
  the standard library, with a fragile tray on GNOME and Wayland) and Electron (about 150 MB with a
  Node runtime on the user's machine). Both were rejected under D1.

## Decision

- **Rust, Cargo and any Node toolchain live only under `integrations/quenching-desktop/`.** The
  crate is `integrations/quenching-desktop/src-tauri/`, with its `Cargo.lock` versioned and its
  `target/` ignored. No file outside that directory imports, builds or requires them.
- **The shell has no product logic.** It supervises `cq portal serve` as a child process and
  shows the portal in its window. Every read and every write still goes through `cq`, so the app
  adds no second implementation of the spec store, the portal routes or the deploy.
- **The `cq` core and the repository gate stay standard-library Python.** `scripts/verify_repo.sh`
  does not build the crate. Compiling it needs system WebKitGTK packages, and adding it would change
  the gate surface, which epic decision D16 did not authorize. The app's own build runs in the
  `cargo` commands its README names, and in CI through the app's release workflow (epic member M4,
  spec 740).
- **Nothing is installed into a target repository.** The app is an optional per-user install,
  like the other `integrations/` plugins, and is never part of the `cq deploy` payload.

## Consequences

- A contributor who never touches the app needs no Rust: the gate, the deploy and every `cq` verb
  run as before.
- The Rust code has no CI coverage until the app's workflow lands with M4; until then the proof is
  the `cargo test`, `clippy` and `fmt` commands that spec 738's tasks ran.
- Dependency updates for the crate are a cost this directory carries alone. The lock started from
  the Eclume desktop lock (Tauri 2.12.1), so both apps move on known-good versions.
- Reopening this decision takes a need for Rust or Node outside the app. That would mean a `cq` verb
  that cannot be written on the standard library, measured, not assumed.
