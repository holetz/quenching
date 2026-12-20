# AGENTS.md — acme-billing

Billing API for Acme. Agents work here only through Claude Code. Run `make test` before every commit.

<!-- quenching:begin v8 -->
## Where knowledge lives

- Knowledge is in /docs/; cite the doc and never paraphrase it here.
<!-- quenching:end -->

## Rules

- Never write messy handlers.
- Money amounts are integers in cents; floats are not allowed for money.
- Always run `make test` before committing.
- Do not edit files under `generated/`.
- Reports are exported in UTC.
- Timestamps in reports use the customer's local time zone.
- Refunds above 500 BRL need two approvers.
