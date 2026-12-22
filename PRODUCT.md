# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

A product owner supervising many coding agents at once, working for hours with the portal beside a terminal. Their job is to see what waits for them, decide it, keep priority, target date and owner current, and get back to the work.

## Product Purpose

The project portal is a local, keyboard-first cockpit over the specs store of the `quenching` plugin (`cq portal serve`, alias `cq specs serve`). It exists so one human can keep many agents moving: seeing each spec's stage, approving, unblocking and capturing without reading the store by hand. Success is that what needs a person is obvious at a glance and everything else stays quiet.

## Positioning

A cockpit that reads one store and invents nothing: every number comes from the server, and the stage of a spec is derived, never dragged.

## Operating Context

Runs locally on loopback, opened beside a terminal and used for long sessions. The contract is `docs/standards/architecture/specs-portal.md`; the visual system is the shell's `portal.css`, aligned to the owner's design reference of December 2026, which stays out of this repository because it carries an organization's brand and data.

## Capabilities and Constraints

- The interface speaks pt-BR; the repository's documentation is English.
- No CDN, no external font and no build step in the shipped portal; Preact and htm are vendored and pinned by sha256.
- `style-src 'self'`: no inline `style` attribute ships, and every node is built by Preact and htm, never from an HTML string.
- No view invents a number the server did not send, and no new write route exists without a human decision.

## Brand Commitments

- Name: Quenching. A project shows its own logo, name and accent through `shared.portal.brand`; none ships here.
- Voice: plain and factual, sentence case, no exclamation marks and no emoji. Controls name their action with a verb, and errors name the problem and the remedy.

## Evidence on Hand

Every screen shows the store it serves; there is no sample data, and there are no testimonials, customers or benchmarks to cite.

## Product Principles

- The human's attention is the scarce resource: only what waits for them may call for it.
- The keyboard comes first, and every view answers it.
- Show what the server said; a missing number stays missing.
- Widen nothing without a human decision.
