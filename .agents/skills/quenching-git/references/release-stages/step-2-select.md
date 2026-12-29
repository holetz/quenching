# /quenching-git release — step 2, select

```bash
git fetch <remote>
```
```text
git_read(verb="inventory")
specs_read(verb="status", specs=["<id>", …])   # title, stage and records.integrationDecision of each listed id
specs_read(verb="flow")                        # production.overAge
.agents/quenching/bin/cq toolchain outdated --rev "<remote>/<base>"   # newer versions and known vulnerabilities of the integration branch, for the sheet
```
Read each listed spec's `dependsOn` with `cq specs depends <id> --json`. <!-- cli: no tool reads it -->

**What can go.** A `blocked`, `reverted` or `doubtful` row cannot: show its `remedy`; `doubtful`
is an equal patch or a copy in part, and waits for a person (a sub-agent returns `needs-human:`). `integrationDecision`
`include` is pre-selected; `revert`, and `defer` whose `until` has not passed, start left out. Under
`promotion: merge` everything goes, and only the creation below runs.

**A listed spec whose records carry `released.date` is delivered with leftovers.** It is shown apart,
with that date and version, its stage and its pending commits, and is never in the proposal or in an
"all" answer: it goes only when the person names it, since a reopened spec may hold new commits. It
also satisfies a `dependsOn`. `specs:` naming one under `autonomous` is asked.

**One decision sheet** ([specs-develop/questions.md](.agents/quenching/references/specs-develop/questions.md)
§1) lists the specs in entry order with age, over-age mark and decision, then the proposal and the
alternatives. **The set is closed over `dependsOn`**: a dependency still in the inventory enters the
proposal by name, with the spec that brings it. `probableDependencies` left out are warnings.
`alsoNames` of a listed spec holds the other ids of its merges, each another spec or no spec at all: one
in the set, with that listed spec left out, is a warning too, since it is not released without it. So is one in
the `alsoNames` of an `unowned` commit: a person brings that commit by its `remedy`.
`specs:` with `autonomous` is the answer, unless it leaves a `dependsOn` out: then ask. A sub-agent
without an answer returns `STATE: blocked`, `NOTE: needs-human:` carrying the sheet.

**Dependencies go on the same sheet.** What the human approves of `outdated` becomes one maintenance spec (patch and minor together, each major its own answer), merged into the integration branch and selected before step 3; exit 1 stops the release, and `not-measured` is said as such. With `blockVulnerabilityFrom` declared, a dependency not checked for vulnerabilities (`unchecked`) is exit 1 too: show each one with its reason; fix the reason and run the verb again, or, for what cannot be checked, the human adds it with its reason to `specs.release.uncheckedExceptions`. Show each exception used and each that matches nothing.

**One spec** conducts its own release: nothing is created. **Several** → a release spec, a composite:
```text
specs_write(verb="create", name="release-<YYYY-MM-DD>", title="Release <YYYY-MM-DD> — <n>", type="<settings.workItemType>",
  sections=[{"heading": "Problem", "body": <what this release carries>},
            {"heading": "Out of Scope", "body": <each spec that stays on the integration branch, and why>}])
specs_write(verb="link_add", epic=<release>, members=[{"spec": <id>}, …])
```
Omit `type` when undeclared. The title is what marks it as a release; keep its shape.
