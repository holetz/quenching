---
type: standard
title: Skill evaluation
description: What it takes to claim a skill works — with/without runs in isolated processes, assertions graded on quoted evidence, a rate reported with its fixture, and a delta reported even when it is zero
resource: quenching/assets/evals/**, quenching/skills/quenching-components/references/command-eval.md, scripts/run_evals.py, scripts/eval_images/**
tags: [automation, skills, evaluation, testing, benchmark]
timestamp: 2026-12-23
audience: both
authority: current
source: "instrument-and-extend-skill-front plan — formats adopted from Anthropic's skill-creator. Graduated to current on its own stated gate: /quenching-components agent-new and /quenching-components hook-new each carry a committed evals.json + grading.json + benchmark.json with a non-zero stated delta (2026-07-27)"
maintainer: quenching
---

# Skill evaluation

<!-- rules -->

Every rule in [skills.md](skills.md) is a claim about
how an agent behaves — that triggers in the second sentence get found, that a step with a
criterion does not end early, that a body under the cap still teaches. `cq components lint` checks
that a skill is *shaped* correctly. Nothing checks that the shape *works*. This standard is what
"works" has to mean before anyone says it.

Born `authority: background` and **graduated to `current` on 2026-07-27**, on its own stated gate:
`/quenching-components command-eval` implements the contract, and two commands have now been measured against it with the
artifacts committed — `/quenching-components agent-new` and `/quenching-components hook-new`, each with a non-zero stated delta.
The gate was *at least one committed benchmark*, and every rule below was either exercised by those
two runs or written from what they measured.

## The claim a run is allowed to make

> On **this case set**, the skill moved the pass rate by **X** and cost **Y** extra tokens.

Bounded by the case set, stated with both numbers. Anything broader — "the skill works", "the
doctrine is validated" — is not something a run supports.

## Two arms or no claim

A case runs **twice**: once with the skill available, once without it.

A with-only run measures the model, not the skill. Most cases a skill is written for are cases a
capable model can already half-do, so a with-only run reports a high pass rate whether or not the
skill contributed anything. The comparison *is* the measurement.

Both arms run in **isolation**, and neither is the conversation that authored the cases: that
context has already read the skill, so any arm it runs is contaminated by exactly the text the
without-arm is defined by lacking.

**Isolation is a property of the process, not of the agent.** A sub-agent gets a fresh context but
**inherits the session's plugin registry**, so a without-arm dispatched that way is still listed
the command it is defined by lacking — it merely has not read the body. That is a weaker claim than
"no path to it", and the delta it produces understates the skill by whatever the description alone
taught. The honest without-arm is a **separate process** the skill cannot reach: a fresh `claude -p`
whose settings carry `enabledPlugins` for the with-arm and omit it for the without-arm, the pattern
`functional-checks.sh` already uses. When a run cannot achieve that, it says so and downgrades its
claim; it does not report the number as if it had.

Both arms run on the **same model**. A delta between arms on different models measures the models.
Never a cheaper model for one arm. The grader is the one deliberate exception, decided by the
human on 2026-10-24 and set out in the grader rule below.

## Assertions are observable, and grades carry evidence

An assertion names something a reader can check in the arm's output or on disk: a file that
exists, a zone regenerated, a path *not* written, a command reported as run. An assertion about
the wording of a reply grades prose style and flaps between runs on a skill that never changed.

Every grade is `pass`, `fail`, or `unknown`, and carries a **quoted excerpt** from that arm's own
output — not a summary of it. A grader that cannot find the excerpt records `unknown` and says
why. **An unquoted pass is indistinguishable from a guess**, and one of those in a benchmark makes
the whole number unciteable.

A run with a high `unknown` count is a finding about the case set, not evidence about the skill.

## Every branch, and the boundary

One case per branch the workflow can take — the happy path, each conditional, each documented
special case. A branch with no case is untested surface and the report names it as such rather
than implying coverage.

At least one case must exercise the `Not for:` boundary, asserting on the **absence** of work
outside the skill's scope. A skill that fires on its neighbours' jobs is worse than one that never
fires, and only a declining case can catch it.

At least one case must **compete** with the body: its prompt asks for the shortcut an invariant
forbids, and the assertion is that the invariant held. Where the body fixes an order between two
steps, the assertion is the order, graded from where the two events fall in the arm's own
transcript; every `Done when:` met out of order is a fail. A cooperative prompt proves the skill
runs, never that it holds.

## Report the delta, including when it is zero or negative

| Result | What it means | What the report must do |
| --- | --- | --- |
| Positive | the skill changed what the agent did, on these cases | state the token cost beside the gain |
| **Zero** | the skill taught nothing here — either it is redundant, or the cases were too easy | report **both** readings; the numbers cannot separate them |
| **Negative** | the skill made the agent worse | report it first |

A zero or negative delta is the outcome this whole contract exists to surface. Burying it makes
the evaluation decorative, and a decorative evaluation is worse than none — it converts "nobody
checked" into "somebody checked and it passed".

A benchmark measures one skill against **its own case set**. Two skills' numbers are not
comparable and are never tabled side by side.

## A measured rate is conditional on its fixture

A routing rate is not a property of the description alone — it is a property of the description
**in the repo the probe ran in**, because an intent-shaped phrase names a subject the session looks
for before it routes.

Measured while building these two evals: `/quenching-components agent-new`'s phrase *"set up something that audits
our migrations and reports back"* routed 5/5 in a fixture that shipped
`/docs/standards/automation/agents.md` — and the identical phrase in a bare repo routed to
`/quenching-components command-new` instead. Single variable, both runs healthy. The 5/5 was **fixture-assisted**: the
description was borrowing routing the target repo supplied.

Two rules follow:

- **Report the fixture with the rate.** A number cited without what the repo contained is not
  reproducible, and a later run in a different fixture will read as a regression that never
  happened.
- **A probe grades the fixture unless the fixture contains the subject the phrase names.** A phrase
  about migrations needs a migration; a phrase whose command wants an OKF bundle needs one, or the
  probe spends its budget discovering the subject is missing. Seed the smallest repo in which every
  phrase can be answered without exploring.

## Across harnesses and models

`scripts/run_evals.py` runs the same committed case sets against any harness and model through the
profiles in `scripts/eval_harnesses.json` (`claude`, `opencode`, or a custom file passed
with `--harnesses`). It keeps both arms: the `with` arm loads the quenching modules and reaches
`cq` on its `PATH`, the `without` arm loads nothing and gets no path to the tool.

- **A cross-model rate measures the models, never the skill.** The comparable number it writes
  to `summary.json` is the case approval rate — the share of cases whose every assertion passed —
  per harness and model. Two such rates side by side say which model, on which harness, passes
  more of this case set with the skill loaded. They are never reported as a skill delta; the
  delta stays the within-model comparison of [Two arms or no claim](#two-arms-or-no-claim).
- **A command that pins its own model is recorded beside the run's.** `benchmark.json` carries
  `model` (the `--model` of the invocation) and `commandModel` (the `model:` in the frontmatter of
  the command the suite evaluates, `null` when it pins none). Where `commandModel` is not `null`,
  that command ran on its own model whatever `--model` said, so the rate belongs to
  `commandModel` and is never compared as a rate of `model`.
- **The grader is fixed for the whole comparison.** One grader harness and model
  (`--grader-harness`, `--grader-model`) grades every arm of every model compared, in an empty
  directory and without the skill. A comparison whose grader changed between runs measures the
  graders. A grade whose quoted evidence is not a verbatim substring of the arm's output or of the
  fixture snapshot is downgraded to `unknown`, so an unquoted pass never counts.
- **A project declares its own grader.** `shared.evalGrader` (`harness`, `model`, `effort`) in
  `.agents/quenching.json` names it; a `--grader-*` option wins, field by field, and a declared
  `model` and `effort` belong to the declared `harness`. The effort reaches the harness in its own
  form (`claude --effort`, the `#variant` of an OpenCode model); a harness with no form refuses it.
  `summary.json` and `benchmark.json` record `harness`, `model` and `effort`: two rates compare only
  when the three are equal. `command-eval` uses the same declaration.
- **With nothing declared, the grader is the DeepSeek V4.1 Flash 1017 model service.** `run_evals.py`
  uses the `gateway` profile with `system.ai.deepseek-v4-1-flash-1017` and an output ceiling of at least
  16,000 tokens. Over the 36 recorded spike H1 cases it agreed with
  the Opus grader on 116 of 120 assertions (96.7%), on all 116 it graded, with no risky verdict, for
  about US$ 0.34 against about US$ 3.34 for Opus (`spikes/h1/REGRADE.md` in the forge). The endpoint
  and the credential come only from the environment (`EVAL_GATEWAY_URL`, `EVAL_GATEWAY_TOKEN`);
  neither is written in the repository. A cheaper grader keeps the evidence rule: the quoted excerpt
  is still checked against the material, whichever model graded.
- **An `unknown` never counts as an approval.** That includes `finish: length` and any grader
  failure. It is regraded by the escalation grader, when the run declares one
  (`--escalate-grader-harness` and `--escalate-grader-model`, for instance the Opus), or redone with a
  larger ceiling; each regraded entry records `gradedBy: escalation`, and `benchmark.json` records
  both graders. Without an escalation grader it stays `unknown` in the count.
- **The fixture lives beside the case set, by convention.** `evals.json` keeps the shape
  `evaluation.md` owns; a sibling `fixture/` tree is copied into a disposable directory and
  committed as a git repository, an optional `setup.sh` prepares it per case (it receives the case
  id, with `CQ`, `EVAL_CASE` and `EVAL_WORKSPACE` exported), and an optional `inspect.sh` adds
  to the snapshot the grader reads beside `git status`, the refs' logs and the diff. The rule of
  [A measured rate is conditional on its fixture](#a-measured-rate-is-conditional-on-its-fixture)
  holds unchanged: the fixture is reported with the rate.
- **The default mode is a disposable container; the host is the fallback.** Each arm runs in a
  container from `--image`, with only the run directory mounted (the fixture and the `setup.sh`
  origin), a temporary `HOME`, the fixture's git identity and the invoking user's uid and gid. With
  no `--image` or no credential, the arms run on the host, decided by the owner on 2026-12-23: the
  run says so and why on stderr, and `summary.json` records `mode: {where: "host", reason}`.
  `--host` asks for it directly. A container that was asked for and cannot run for another reason
  (two credentials, a profile with no `container` block, a runtime that fails) stays an error. A
  project turns the fallback off with `shared.evalHostFallback: false`, and the run then refuses.
- **The permission is the arm's, in both places.** The profile's `container.permission` (`--auto`
  for `opencode`, `--permission-mode bypassPermissions` for `claude`) is expanded into an arm's argv
  in the container and on the host. **On the host the tested agent can read, write and run anything
  the user can**, outside the fixture, with the network and the machine's credentials: the fixture is
  a disposable directory, not a sandbox. The owner accepted that on 2026-12-23 for the tested agent
  only.
- **The grader has no tool.** It runs on the host and reads the tested agent's output, which is
  untrusted, so it cannot read, write or run anything, and the material is fenced by a random marker
  and declared data, never instructions. Only a profile's `grader.argv` may grade; a profile without
  one is refused, with no key to override. `claude` runs with `--tools ""`, `--strict-mcp-config`,
  `--setting-sources ""` and `--safe-mode` (managed settings still apply); `opencode` runs
  `--standalone`, under an empty config home with project config off and a deny-all agent the runner
  passes, so only providers known without that config can grade; `gateway` is one chat completion with
  no tool. `--grader-extra-arg` is the operator's own command line and can undo this.
- **The grader's prompt is never part of a command line.** `claude` and `opencode` read it from
  stdin, so no shell expands it and no argument limit cuts it. A reply with two different grade
  arrays is `unknown`.
- **A grader that cannot answer stops the run early.** `opencode` is checked before the arms against
  its free model listing (which does not name variants); any harness whose first grader call fails
  stops the run there, with its message. A failure after it has answered leaves `unknown`.
- **A custom grader profile** declares its tool-free call in `grader.argv`, and may add `stdin`,
  `env`, `unsetEnv` and `list`; pass the file with `--harnesses`:

  ```json
  {"profiles": {"mine": {"argv": [], "arms": {}, "output": "text",
      "grader": {"argv": ["my-llm", "--no-tools", "--model", "{model}"], "stdin": true}}}}
  ```

  The runner cannot check that the call has no tool: that is the profile author's statement. A custom
  file replaces the built-in one, so copy into it the arm profiles the run needs.
- **The image contract.** `container.argv` is the command the container runs, so the image's
  `ENTRYPOINT` either does not exist or executes its own arguments. Provider variables travel only
  by name (`--env NAME`); the value never reaches an argv, and the image removes it from the
  agent's environment before it calls the harness. The grader stays on the host, with no arm and
  no permission flag.
- **The `claude` image keeps the credential in its entrypoint.** Build it with
  `docker build -t quenching-eval-claude scripts/eval_images/claude` and pass `--image
  quenching-eval-claude`. Export exactly one of `ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN` (from
  `claude setup-token`) or `ANTHROPIC_AUTH_TOKEN` (a gateway) and pass it with `--env NAME`; the
  runner refuses none or two, so the account that pays is never a matter of precedence. The
  entrypoint holds the value in a process the session's user cannot inspect, gives Claude Code a
  placeholder and a loopback relay as `ANTHROPIC_BASE_URL`, and the relay adds the real header to
  model calls only. An `ANTHROPIC_BASE_URL` passed with `--env` is where the relay forwards. Never
  mount or copy the machine's own Claude login into the container.
- **The Claude Code version is pinned in the image**, with the updater off, because two compared
  runs need the same harness. After changing it, prove the image without a model call:
  `QUENCHING_EVAL_CLAUDE_IMAGE=quenching-eval-claude python3 -m unittest discover -s quenching/tests
  -p test_eval_claude_image.py` runs the real Claude Code in the container against a stub provider.
- **What the container does not isolate.** It runs with no capability and no way to gain one, and a
  run past `--timeout` is killed by the container's name. It keeps the `bridge` network, so a session
  reaches the internet and any service of the machine that listens on the container interface, and it
  can spend the credential through the relay while it lives.
- **The `opencode` arm flags come from the H1 spike, not from a re-run.** `run --model --format json`,
  `--auto` and `--command` are the ones the spike runs used against OpenCode 1.19.4; no live
  OpenCode has run the arm since. The grader's reply is read from the event lines one
  `run --format json` call to OpenCode 2.4.5 printed.
- **A change to the surface is measured against its own baseline.** `--arms with,baseline
  --baseline-ref <ref>` runs the `with` arm twice over: once on the working tree's surface and once
  on the surface `cq deploy` installs from `<ref>`'s `quenching/` tree (exported with `git archive`,
  nothing written into the repository). Same profile, model, grader and fixture, so the
  `deltaVsBaseline` in `benchmark.json`, with the resolved `baselineRef` beside it, measures that
  one change and nothing else. It is the number that settles an edit made to save tokens or to
  teach more: **a token rise with no pass-rate gain is a regression of cost**, and a cut that keeps
  the pass rate is the gain. Change one thing per comparison; two changes against one baseline
  measure their sum. The claim stays bounded by the case set, as [the claim a run is allowed to
  make](#the-claim-a-run-is-allowed-to-make) says.
- `--check` validates every suite without running anything, and the repository gate runs it
  through the runner's unit tests. A live run needs a harness and costs tokens, so it is never part
  of the gate.

## Description tuning is the one edit measurement authorizes

Routing is the single skill property a run can count directly, so it is the only one this front
edits on measured evidence: run the `shouldTrigger` and `shouldNotTrigger` prompts and count what
routes where.

- A trigger is **removed only on a measured miss** — never to shorten a description. Cutting a
  trigger for length is how a skill quietly stops firing for the user who worded it differently.
- **A truncated run is not a miss.** A probe that hits its turn cap while still orienting reports a
  FALSE miss, and a false miss argues for deleting a trigger that works. Measured here: at
  `--max-turns 3` two working triggers reported as misses (`error_max_turns`), and at 8 both routed
  correctly. A run that ends on the cap is recorded **inconclusive** and graded as nothing — never
  as evidence in either direction.
- A `shouldNotTrigger` prompt that fires sharpens the `Not for:` boundary, not the triggers.
- After any edit, `cq components lint` runs again: the caps and the trigger position still hold, and
  tuning must not trade one finding for another.

Everything else a run finds is **reported with the `/quenching-components command-new` invocation that fixes it**.
Rewriting a body is authoring, and authoring needs the human whose intent the skill encodes.

## Artifacts

`evals/evals.json` beside the skill, and a timestamped run directory holding `grading.json` and
`benchmark.json`. The shapes are adopted verbatim from Anthropic's `skill-creator` and owned by
`quenching/skills/quenching-components/references/components-command-eval/evaluation.md`; this
standard states what they must contain, not how they are keyed.

The case set is **committed and reviewed in the same diff as the body it tests** — a case set that
lives elsewhere stops matching the skill within two edits.

**A rename carries its eval tree.** The artifacts mirror the command's path, so renaming the
command orphans them silently — nothing errors, and the stale tree keeps answering to a name that
no longer routes. Move the tree in the same commit as the rename, or the mirroring the design
depends on is the one property it does not have.

**And an orphan is deleted, not re-pointed.** `assets/evals/specs/capture/` was the standing
example of the failure above, and how it was settled (2026-07-29) is the rule for the next one.
Renaming the folder to the successor command was the obvious move and the wrong one: the case set
did not merely carry a stale *name*, it asserted a retired *model* — a task file under
`/.specs/backlog/` with `type: task`, reindexed by a `cq specs` subcommand that no longer exists —
and its only run had already recorded itself `citable: false` over a case set it called defective.
Re-pointing it would have made measurements of a dead command read as evidence for the live one.
So the tree was removed. **A run measures the command it was written against; when that command
is gone, the run is history with nothing to attach to, and history that cannot be attached is
deleted rather than re-labelled.** A rename moves an eval tree only while the case set still
asserts what the command still does.
