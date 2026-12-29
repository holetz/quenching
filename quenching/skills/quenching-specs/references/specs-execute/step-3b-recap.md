# /quenching-specs execute — 3b. The recap before the go

Loaded only when [step 3](.agents/skills/quenching-specs/references/specs-execute/step-3-settle-the-approval.md)
finds a `ready` spec with `approved` unset, outside `autonomous`. It lets the person see how the spec
was developed, and change it, before the approval.

**First, who holds the spec**, in a new `specs_read(verb="status", spec=<id>)`. A `claim` with `live`
true and either `mine` false or `stage` `revoke` (a revocation under way), or a `steps` row `open` or
`proposed`: **stop** before any recap, stamp or refinement, naming the holder and expiry, or each step with its owner and due. The build
could not start, and the claim still decides when it is taken.

**1. Read.** The base comes from `git_read(verb="base")`, unless already in hand:

```text
specs_read(verb="section", spec=<id>, headings=["Problem", "Proposal", "Out of Scope", "Impact", "Design", "Alternatives Considered", "Open Decisions", "Risks", "Tasks"])
```

```bash
git fetch origin <base>
git log --oneline --first-parent --since="<date>T00:00:00+14:00" origin/<base> -- <each path of the tasks' files:>
```

`<date>` is the `date` of `status`, the capture day, which no refinement moves. Keep the rest as
written: that is the earliest the day begins in any time zone. Keep `--first-parent`: it lists what was merged since, even when written before.
Pass each path without its trailing `(…)` mark, such as `(new)`, and leave `(operational)` out.
No path declared, or git failed → the recap says the changes were not measured.

**2. Show the recap**, at most 40 lines, in the conversation language and in plain words, for a
person who did not follow the development:

- **Problem and result** — what is wrong today and what will be true after the build.
- **Decisions** — each with its reason, the alternative left out and who took it: a person or an
  agent, as the spec records it, else `not recorded`.
- **Assumptions**, and **open decisions** with their recommendation.
- **Out of scope**.
- **Risks and cost** — the accepted risks, the task count and the `verification` policy.
- **Changed since <date>**, the capture — the commits that touch what the spec will change, and any that puts a
  decision in doubt.

Write `none` for an empty item. What does not fit is cut from the least consequential decisions, with
how many were left out. Close on the spec's `path`.

**3. Ask**, in one question ([questions.md](.agents/quenching/references/specs-develop/questions.md)
§The four shared mechanics §1), recommending what the recap supports. A `revoked` key in `status`
opens the question: its `date`, who (`person`, else `by`) and `reason`. A sub-agent with no question
tool returns `STATE: blocked` with `NOTE: needs-human:` carrying it.

- **Approve** → `specs_write(verb="record", spec=<id>, name="approved", by="human-in-context")`, which
  writes the date and that `by`: the yes is the go, so the stamp never asks it again.
- **Refine** → take which decisions and what is wrong with them, then run
  [develop](.agents/skills/quenching-specs/references/develop.md) from step 3 to step 7 with that as
  its refine ask. Skip its step 8: this question is its close. Then start again from the top, showing first
  what changed. A spec that is no longer `ready` goes back to step 3.
- **Stop** → end the run and write nothing more. A refinement already made stays in the spec: say so.

**Done when:** the person approved and the stamp is written, or the run ended on their stop.
