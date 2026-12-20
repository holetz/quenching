---
type: vision
title: Plugin — direction
description: One plugin interface repeated on every front of a repository, installed and removed cleanly, with core fronts maintained and the rest kept honest.
resource: quenching/**
generated: { by: opencode/deepseek-v4.1-flash-free, at: 2026-12-20T13:30:00Z }
audience: both
authority: background
source: quenching
maintainer: quenching
---

# Vision — Plugin

## Target state

Every repository that adopts quenching receives the same structure on every surface it
touches: the same align command per front, the same knowledge bundle, the same specs store.
A person who learned the plugin in one repository knows how to drive it in the next, and a
person who wants to stop using it can remove every piece it wrote, with nothing left
behind.

The plugin grows by making existing fronts deeper and more reliable, not by adding fronts.
The core fronts (`knowledge`, `specs`, `git`, `components`) carry the weight; the rest stay
usable without promising maintenance they do not have.

## Pillars

- One align per front — probe-first, so a clean front costs a couple of tool calls and a
  dirty one names exactly what is missing.
- Clean install, upgrade and uninstall — `cq deploy`, the bootstrap and `cq doctor` move
  together between versions, and a retired piece is retired everywhere.
- Plain prose in the user's language — each artifact declares its language, and the plugin
  never mixes conversation with artifacts.
- Stdlib `cq` — the tool ships with no build step and no dependency beyond the Python it
  runs on.

## Non-goals

- Being a security boundary: the plugin does not claim an assistant cannot act through a
  shell it was given.
- Owning web craft, the editor or the harness.
- Documenting the target project: the plugin organizes knowledge the repository already has
  and no longer builds or publishes a site for it.
- Delivering features on the non-core fronts; they receive defect fixes and stay as they are.
