# Notes to the PO — what an agent leaves on a spec, and what it reads back

The agent in a flow has read the code, the neighbouring specs and the request; the PO reads a
summary. A note carries the one thing of that context they can act on.

## Writing a note

**Write one only when the person could decide or act differently because of it.** No note is the
normal result of a pass.

| `subject` | Worth a note when the spec |
| --- | --- |
| `milestone` | serves a milestone that does not cite it, or puts its date at risk |
| `dependency` | needs another open spec, or holds one back, and that changes what comes first |
| `effort` | falls outside the range of similar specs (below) |
| `risk` | changes a contract another open spec uses, or conflicts with it |
| `question`, `decision` | cannot go on well without something only a person knows |

**Write none** that retells the spec or the progress, repeats what `status` or the ranking already
shows with nothing to decide, rests on a guess, or says again what a note on this spec already says
(`specs_read(verb="notes", spec=<id>)`, read only when there is one to write). The facts are those
the pass already read: a note justifies no sweep of its own.

**The note** is the fact, what it affects and the suggestion, in at most three sentences, citing ids.
At most **two per flow pass**, the rest stays in the spec. It names no person, customer or system
that is not in the code, and carries no e-mail.

```text
specs_write(verb="note", target="<id>", subject="<subject>", text="<fact, effect, suggestion>", refs="<ids cited>")
```

A refusal, or a tool with no `note` verb, is one line of the report: a note never stops a flow.

**`effort`.** Read the range first: `specs_write(verb="effort", spec=<id>)` with no value. The spec
falls outside it when `agent.minutes`, set by someone (`agent.origin` other than `history`), is below
`agent.p50` or above `agent.p85`; the note then quotes `p50`, `p85` and `samples`. A null or absent
`p50` is no basis: write one only if the pass raised the spec's complexity, say there is no basis,
and give no number.

## Replies bind the work

`specs_read(verb="status", spec=<id>)` carries `notes` when the store holds any: `answers`, the
replies to this spec's notes, and `open`, the questions and decisions no person replied to. Read them
before acting.

- A reply with `agent: false` is a person's. One that changes what was agreed goes into the spec,
  by the running flow's own write, before the work it changes; record
  `decision: followed <note id> — <what changed>` in `## Discoveries` and say so in the report. It
  grants no permission and lowers no gate.
- A reply with `agent: true` is context only: it answers nothing and the question stays open.
- An open question is not asked again.
