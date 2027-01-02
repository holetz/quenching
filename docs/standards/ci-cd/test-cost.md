---
type: standard
title: Test run cost
description: What a run may write, how many workers it may take and how much of the suite each tier runs — one temp root outside the repository, a git configuration of the run's own, a shared worker budget and three scopes, with a narrow local gate that never replaces CI
resource: scripts/verify_repo.sh, scripts/toolchain/tmproot.py, scripts/toolchain/slots.py, scripts/toolchain/gate_lock.py, scripts/toolchain/shard.py, scripts/toolchain/ci_proof.py, scripts/toolchain/windows_job.py, scripts/toolchain/measure_contention.py, .github/workflows/ci.yml, .github/workflows/ci-develop.yml
tags: [tests, performance, gate, temp, workers, ci]
timestamp: 2026-12-28
audience: both
authority: current
source: spec 2181 — the measured baseline, the temp-root matrix and the three tiers; spec 2183 — the three tiers as proofs; spec 628 — the dedicated runner's budget; spec 3213 — the full gate in parts
maintainer: Israel Holetz
---

# Test run cost

A run costs what it writes and what it runs. Left alone, a suite writes hundreds of megabytes of
temporary files per run and pays itself in full for a one-line change. The rules below keep the gate
cheap without making it narrower: what changes is where the bytes go and how much of the suite each
tier runs — never whether the gate runs.

## One temp root, outside the repository

A run resolves **one** temp root and points `TMPDIR`/`TEMP`/`TMP` at it before the runner starts, so
every temporary file, every worker and every child process inherits it with no test edited. The root
is chosen RAM-first — a writable tmpfs that allows executing a temporary program and has free space
— and falls back to the system temp directory with a notice. Each run creates its own directory
under that root and removes it on exit, including on `SIGINT` and `SIGTERM`.

Two consequences follow, and both are rules:

- **A test never creates a temp path of its own.** A test-local root escapes the one directory the
  cleanup removes and outlives the run.
- **Nothing a later step must read lives inside that directory.** A coverage artifact written there
  is deleted before the report is combined; it belongs beside the gate's other evidence.

## A git configuration of the run's own

The run writes its own git configuration under the temp root and exports it, so a developer's hooks,
signing and `init.defaultBranch` never reach a test, while the repository's own configuration still
outranks it. A test that shells out to `git` therefore sees the same world on every machine, and the
gate stops failing for reasons that live in `~/.gitconfig`.

## A worker budget, not a worker count

Parallelism is bounded for the machine, not chosen per invocation. Concurrent gates divide the
available cores through one shared budget held by a kernel lock, and a nested run executes serially
inside its parent's quota instead of queuing behind it. A run that takes every core turns two
concurrent gates into two slow gates: the measured contention case here ran 399 s against 227 s once
the workers were bounded.

Every pytest request is cut to the gate's share — `-n auto` and `-n N` alike. A lone gate takes half
the physical cores; with peers, `cores // live`. Gates waiting for a slot are served in arrival order, and a waiter
that dies leaves the queue with its kernel lock.

**Every run takes a slot, however it is called.** In this repository `pyproject.toml` loads the plugin
(`addopts` with `-p scripts.toolchain.slots`, and `pythonpath = ["."]` so the `pytest` script finds it),
so a bare `pytest <file>` is inside the budget too. A serial run takes one slot and writes no gate
registration, so many one-file runs do not shrink a gate's share; it waits 480 s in total, and a gate
waits 300 s in four cycles (`QUENCHING_TEST_SLOT_TIMEOUT` replaces the 480 and the 300). No slot and no
reading: an xdist worker, a nested run, `--collect-only`, `--help`, `--version` and the fixture and
marker listings. A run that turns the configuration off (`-o addopts=`, `-c`) and the `unittest`
fallback stay without a budget. The CI job that calls pytest directly declares the runner's CPUs, like
the others.

**No new run starts while the machine guard holds.** The head of the queue asks
[the machine guard](/docs/standards/workflows/machine-guard.md) before it takes a free slot; only
`hold` holds, `ok` and `unknown` proceed, and the suite has no threshold and no reader of its own. A
run already going is not touched. The wait is said once, and again only when its reason changes (busy
slots, or which signals hold; their figures moving is no change), never once per poll. A hold's line
names what holds and the guard's off switch (`shared.machineGuard.enabled false`). A hold that waiting cannot cure fails at
once; that one, and a hold still there at the end of the wait, end the run with a `machine-hold:` line
and exit 75, never a run without a slot. With `CI` set the machine is not read: the runner holds one
gate, and a hold there only spends the job's time limit.

**What the plugin adds to a bare one-file run is not measured** (spec 3163): the machine was never free
while it was built, and no load is removed or made for a measure.

**How many gates are running is a count of locks, never of processes.** `pgrep -fc verify_repo.sh`
counts every process of the wrapper (a gate is three, plus any shell whose command line holds the
string) and cannot see a full `pytest` run started by hand. `scripts/verify_repo.sh` and a whole-suite
`python3 -m scripts.toolchain.test` run each take one entry of a lock-directory semaphore under the
clone's git common directory, shared by every worktree and slot, and drop it on exit. A caller reads
`python3 -m scripts.toolchain.gate_lock count`, or asks `acquire --max 2` and gets a refusal at the cap.
A killed run leaks nothing: an entry counts only while its owner pid is alive.

**A dedicated runner declares its whole machine.** A lone gate takes half the physical cores, so a
peer that starts a second later finds its half free. A CI runner holds exactly one gate and no peer
ever arrives, so the workflow sets the budget to the runner's logical CPUs (`QUENCHING_TEST_SLOTS`);
left at the default, the gate ran on 2 workers on a 4-vCPU runner while the unbudgeted cell beside
it ran on 4. A declared budget is the one case a lone gate takes whole; peers still split it.

## Coverage is measured where it is cheap

The floor needs one measured run of the whole suite per commit, not one per interpreter. The
measured run belongs to the newest interpreter, where coverage traces through
`sys.monitoring`; the floor interpreter (`requires-python`) runs the whole suite unmeasured, which
is the compatibility proof. On 3.11 the C tracer made the suite cost 608 s against 170 s for the
same suite unmeasured on 3.13 in the same run, and that cell was the whole wall time of CI.

## Three tiers, one gate

The gate stays the only gate; what changes is what each stage proves. A task pays for the evidence
its own change needs, the close pays for the branch, and CI pays for the whole suite. A narrower
scope never replaces CI: the merge still waits for a green full run, or, under an integration
branch, for that branch's PR check.

| Stage | Proof | Suite |
| --- | --- | --- |
| a task | targeted — the file or directory the task touched | that file or directory's tests, their expensive layer included |
| a spec's close | the branch — the diff's selection | the same selection inside the whole gate, the coverage floor reported `SKIPPED` |
| CI and the release | the whole suite | everything, the floor enforced |

A task's `verify:` is not the repository gate. The gate is the close's proof and the branch's
contract; the cadence it runs at is the spec's `verification` policy — `per-task`, `per-section` or
`end-of-plan`, declared once per spec — never encoded in a task's command.

**A task scope has a slot for the target**, `<word>` or `{word}`: `npm test -- <path>`. A command
with no slot is the same for every task, so it can only be the whole suite or a selection by diff,
and a selection by diff grows with the branch. `<path>` is where the task puts the test file or
directory it touched.

**A named target keeps its expensive layer.** Deferring it is for a run nobody aimed, such as the
branch's selection; a task on a file of that layer would otherwise run nothing. A break in another
area shows at the close instead of at the task: that is the accepted price of the narrower scope.

The selector maps each source surface to the tests that cover it, adds the tests whose direct
imports reach a changed module, and takes the diff from the merge base plus the working tree plus
untracked files. It answers "the whole suite" whenever it cannot be sure — a global file, a path no
rule covers, a rule naming a test that no longer exists, an unresolvable base — and prints the
reason instead of guessing.

## The batch: the whole suite on the integration branch

Under an integration branch specs merge on the affected scope, so a regression the selection missed
stays there until the promotion, mixed with every spec merged since. The batch closes that gap: the
`ci` scope run on the integration branch, nightly or after a number of merged specs, whichever the
target declares. It is a cadence of the `ci` scope, not a fourth scope, and the full gate before a
release stays as it is.

A red run has to reach a queue somebody reads, and a run that did not end green is red, a timeout
and a cancellation included. A gate also checks what is not a test (a coverage floor, doctors); the
search below applies only when tests failed.

A red batch owes the culprit: the failure reproduced, the merges since the last green batch
bisected with one step per spec and only the failing tests run, and a captured spec that names the
merge, the failing tests and the reproduction. CI writes no spec; a session captures it with
`/quenching-specs create`.

**This repository's batch is nightly.** `ci.yml` runs on a schedule on `develop`, its default
branch, and by a manual start; a red run opens or comments on one issue and the next green run
closes it, and each part of the suite keeps its junit report as an artifact. No run follows N merges:
nothing measured asks for more than one a day. Measured in spec 3072: between 2026-11-29 and
2026-12-25 the full gate ran 22 times on promotions from `develop`, on 8 days, with gaps of 7 and 8
days, and was red twice, neither clearly a test the selection missed. The gaps are the reason for
the nightly run.

### Finding the culprit

`<red>` is the commit of the red run and `<green>` that of the last green one; the junit report of
the red run names the failing tests. Work in a temporary clone, so the checkout in use never moves,
and keep the probe outside it, so no checkout changes it:

```sh
git clone -q <repository> <dir>/clone && cd <dir>/clone && git switch -q --detach <red>
```

```sh
#!/bin/sh
# <dir>/probe.sh <test node id> <file with the collection errors of <red>, maybe empty>
id=$1 red_error=$2 file=${1%%::*}
export PYTHONDONTWRITEBYTECODE=1
run="python3 -m pytest -o addopts= -p no:cacheprovider -p no:randomly -q"
[ -f "$file" ] || exit 0
listed=$($run --collect-only "$file" 2>&1)
case $? in
  0) printf '%s\n' "$listed" | grep -qxF -- "$id" || exit 0 ;;
  5) exit 0 ;;
  *) here=$(printf '%s\n' "$listed" | grep '^E ')
     [ -n "$here" ] && [ "$here" = "$(cat "$red_error")" ] && exit 1
     exit 125 ;;
esac
$run "$id"
case $? in 0) exit 0 ;; 1) exit 1 ;; *) exit 125 ;; esac
```

For each failing test on its own, because two can have two culprits:

```sh
# at <red>: run the test three times; one pass means unstable, and the search stops
python3 -m pytest -o addopts= -q <id>
python3 -m pytest -o addopts= -q --collect-only <file of the id> | grep '^E ' > <dir>/red-error
git switch -q --detach <green> && sh <dir>/probe.sh <id> <dir>/red-error   # must exit 0
git bisect start --first-parent <red> <green>
git bisect run sh <dir>/probe.sh <id> <dir>/red-error
git log -1 --format=%s refs/bisect/bad
git bisect reset
```

Each rule answers a mistake a bare `git bisect run` makes:

- **Reproduce before searching.** An unstable test starts no search.
- **A probe that fails at `<green>`** means the range does not hold the regression.
- **Whether the test exists comes first.** An absent file or id is good. Pytest's exit 4 says
  nothing: a broken import gives it too.
- **A collection error is bad when `<red>` has the same one**; any other is skipped with 125.
- **A failure that does not reproduce alone** is run with the whole selection and the seed the red
  run recorded, or reported as not isolated.
- **No stale bytecode and no inherited options**: both can change the verdict of a step.

Another runner keeps the rules and changes the commands. From the culprit to its spec: a merge
commit's subject carries the branch, whose name has the spec's id; a squash commit gives the PR and
its title, and the spec is looked up there.

## Why the selection stays wide

Measured on 2026-12-25, spec 3073. The selector seldom narrows: over the 300 latest merges into
`develop` it ran the whole suite in 155 (52%), and a median of 281 of the 471 test files in the
others. It stays that way, because what narrowing was tried or estimated saves little and loses
real failures:

- **Spec 2812 tried it.** Over 60 merges and 31 red runs, the pure version lost a real failure and
  the corrected one saved no time.
- **A replay of 50 failed CI runs repeats it.** With `quenching/assets/bin/quenching/common/` and
  `quenching/references/` out of the global list, one run loses a failing test; following only
  direct imports, 7 lose one.
- **The gain is small.** An approximation of the narrower selection takes the mean share of suite
  time over those 300 merges from 80.6% to 74.5%; rules for the uncovered paths alone, to 79.9%.

**The bar for a new attempt** is both: no failing test lost in any replayable red run, and at least
10 points off the mean share of suite time over 300 merges. The share is the stored weight of the
selected files over the weight of all, on the current tree, a whole-suite merge counting as 100%. A
failure leaves the count only when the same test also failed on the base commit or passed on a rerun
of the same commit, and it is listed by name.

**What the selector was missing, spec 3107, 2026-12-26.** A test that joins a folder constant and a
file name, and whoever imports a deleted module, were not selected. Selecting both loses nothing:
over the 32 latest merges into `develop` each new selection contains the old one, at the same total
(13,717 test files, a whole-suite merge counting them all). One changed file at a time, over the 315
those merges touched, it is 52,840 against 52,799, and 10 files select more. Deleting one module at
a time, 218 of 316 select more than before.

**Same selection, less time, spec 3109, 2026-12-26.** A name is now resolved once per file, the
shipped modules are read by statements only and the garbage collector is paused during a selection.
Old and new selections are equal over the 32 latest merges into `develop`, over each of the 314 files
they touched and over 317 one-module deletions. CPU medians on a 12-thread machine at a load of 24-31, base
and tip alternated: selecting for `quenching-git/SKILL.md` went from 2.71 s to 1.58 s, and a made-up
chain of 19 reassigned names from 4.64 s to 0.0013 s. The thousand-notes portal test now seeds 200
notes and times one pair of reads: it went from 1.02 s to 0.59 s.

## The light gate runs in parts

`ci-develop.yml` runs the suite in 4 parallel jobs and sums them in one, named `Gate light`, the
check a ruleset requires and the merge reads. `QUENCHING_GATE_PART=i/n` picks a part; without it the
gate is whole, on every machine.

- **The matrix of the `suite` job sets the number of parts**; the job name and `QUENCHING_GATE_PART`
  take `n` from `strategy.job-total`. The job declares one manifest output per part, 4 today, and
  `shard check` skips the empty ones, so up to 4 parts that line alone changes. A part above 4 also
  needs its `part_<n>` in the `outputs` of `suite`, and its `PART_<n>` in the `env` and the arguments
  of the `shard check` step of the summing job.
- **A queue wait above 60 s at the 90th percentile of the four-part runs means going to 3 parts**: more
  jobs per run wait for a runner of the account. Before the change, over 25 runs of 2026-12-26, a part
  waited 9 s on average and 36 s at most.

- **The unit is the test file**, so fixtures shared by a class or a module stay in one job. Files are
  placed heaviest first on the lightest part (`scripts/toolchain/shard.py`), deterministically for a
  commit.
- **The weight of a slow file is its stored duration** (`scripts/toolchain/shard_weights.json`: the
  files of 10 s or more); any other file counts its `def test_` functions at the average stored
  there, and part 1 starts with the cost of the steps that are not pytest, in the same summed test
  seconds. Counting tests alone left the parts 4 minutes apart. The figures move the balance only, so
  a stale or missing one never drops or repeats a test; refresh them when the parts drift more than
  2 minutes apart.
- **The figures come from CI logs, never from a developer machine.** On GitHub Actions the root
  `conftest.py` ends a run with one `file durations:` line. `python -m scripts.toolchain.shard weigh
  --runs <id[:attempt]>... --write` reads the logs of `ci-develop.yml` runs that ran the whole suite,
  takes the median per file and stores the runs and the command under `source`. It prints for each
  run the parts as they ran and as the new figures split that run's own durations.
- **Part 1 also runs the steps that are not pytest**; the others stop after pytest. A part with no
  file of the selection says so and passes; a part with files keeps every pytest exit, 5 included.
- **A measured run is not split here**: the coverage floor cannot be proved on a piece, so part 1 runs
  the whole suite. Only a caller that sums the parts' data splits one (§The full gate runs in parts).
- **The final job runs always and is red** unless every part ended in `success` (a skipped required
  check counts as passed), and unless the parts' manifests agree on the commit, the seed and the
  selection, are disjoint and add up to it.
- **A part's gate record has scope `part`**, which no merge accepts as proof.

### The Windows job of a pull request

The light gate runs the focused Windows tests when the diff selects one of them.
`scripts/toolchain/windows_job.py` is the one place that says which tests are focused; `ci.yml` and
`ci-develop.yml` run them through it.

- **`windows-select` asks `scripts.toolchain.affected`** against the base of the suite, and answers yes
  for a whole-suite selection or a base it cannot read. No list of source paths is kept.
- **The job runs beside the suite**, so a run lasts the longer of the two.
- **`Gate light` accepts** a successful selection with a successful job, or with a skipped job that
  nothing selected. A red, cancelled or timed out job and a failed selection are red.

## The full gate runs in parts

`ci.yml` runs the suite in 4 parallel jobs on each Python, split as the light gate's by
`scripts/toolchain/shard.py` with the same stored weights. `suite` (3.13) and `suite-floor` (3.11) are
the parts; `gate` and `gate-floor` sum them and carry the names the ruleset of `main` requires,
`Gate (Python 3.13)` and `Gate (Python 3.11)`. The matrix of each sets its
number of parts, with the same additions above 4 as in the light gate.

- **A summing job always runs and is green only when** every part ended in `success` and
  `shard check --full` accepts the manifests: parts 1 to n once, one seed and selection, disjoint, none
  empty, the commit checked out, and a selection equal to every test file under `quenching/tests`. A
  part that is missing, empty, skipped, failed or cancelled is red.
- **The coverage floor is checked once, on the combined data of the 3.13 parts.** With
  `QUENCHING_GATE_PART_COVERAGE=<file>` a part measures its share, checks no floor, leaves its data in
  that file and seals the file's sha256 in its manifest. `gate` refuses a file that is missing, empty
  or not the sealed one before `coverage combine`, which takes fewer files in silence; a repeated run
  also keeps the artifacts of every attempt under one name, so `ci_proof` takes a part's junit report by
  id ([versioning-release.md](versioning-release.md) §The release takes the CI's proof).
- **A hand-off prints `DEFERRED:`, never `SKIPPED:`.** The release runs locally every step the CI
  skipped ([versioning-release.md](versioning-release.md) §The release takes the CI's proof), and what
  another part or job runs was not skipped.
- **Part 1 of 3.13 also runs the steps that are not pytest.** The 3.11 parts run pytest alone, on the
  files `shard split` names, and stop when it names none.
- **A part is limited to 20 minutes and a summing job to 10.**

**Why 4.** Before, one job per Python ran the whole suite: over the 6 green promotions of 2026-12-23 to
2026-12-27 a run took 837 s at the median (537 to 920 s), more than 90% of it pytest. Simulated with
the per-file durations of 22 green jobs, 3 parts end under the 8-minute target but pass it with a suite
25% longer; 4 stay at 6.8 minutes then, for 27.2 runner minutes against 23.4. A promotion now asks for
13 jobs instead of 5, so the queue bar of the light gate holds here too, with the same way out: 3 parts.

**Measured** on 2026-12-27, before the merge, over 4 manual runs on the spec's branches: 380, 403, 428
and 538 s, a median of 415 s with one run over the target. The jobs of the gate took 34 to 38 runner
minutes, more than simulated; one whole 3.13 gate took 13.5 minutes in the same hour. In 3 of the 4,
part 1 of 3.13 ended last. On one commit and one seed the parts and a whole run held the same 10,297
tests and 9 skips, and 91.923% of coverage against 91.929%.

## The evidence

Measured in spec 2181 on this plugin's own suite, before and after: with `-n auto` the suite went
from 688.6 MB written and 54,538 write operations in 63.0 s to 1.7 MB and 1,536 operations in 44.7 s;
the whole gate from 723.2 MB and 57,985 operations in 89.2 s to 36.3 MB and 3,002 operations in
79.8 s, the remainder being the documentation build. A task-sized diff ran 89 tests in 3.07 s
against 27.98 s for the whole suite.

### Runs of other repositories and a lone gate's half

Measured in spec 3074 on one machine (10 physical cores), 5 valid repetitions of each condition, on
five fixed test files, `-n auto` in every run. The neighbour is the same list in a second checkout.
The figure that decides is the time until the last run ends, here its median:

| Condition | This gate | Neighbour | Until the last ends |
| --- | --- | --- | --- |
| A | half the cores | none | 27 s |
| B | all the cores | none | 26 s |
| C | half the cores | starts together, no slots | 40 s |
| D | half the cores | starts together, takes slots | 36 s |
| E | all the cores | starts 5 s later, takes slots | 53 s |
| F | half the cores, temp root on the SSD | none | 28 s |

**Nothing changes: no shared budget between repositories, and a lone gate keeps half the cores.** The
rules, fixed before measuring, ask 20% less time: D took 9% less than C, and B 4% less than A. E took
45% more than D, over the 10% the second rule allows.

Read the figures with their limits. The machine's antivirus reacts to the files of the runs and took
about 1.2 CPUs by itself, so a run was repeated only above 2.5 CPUs used outside it, not the script's
default of 1.5. The limit was the same for all conditions, and the antivirus is in all of them. A run
that asks for a fixed `-n N` ignores `PYTEST_XDIST_AUTO_NUM_WORKERS`, and was not measured. The full
figures are in `scripts/toolchain/contention_report.json`; `python3 -m
scripts.toolchain.measure_contention` repeats them elsewhere, on Linux. The runs were taken before
every pytest of this repository took a slot; the script turns that configuration off for the
neighbour of C.

### Four slow tests cut by their own cause

A test is not split among workers, so the slowest one sets a floor for every run that selects it.
Measured in spec 3075 on one machine, best of three runs, one test at a time, in CPU seconds
(processes started included); no case or assertion left any of them:

| Test | Before | After | Cut |
| --- | --- | --- | --- |
| `test_hook_guard_shell.py`, past the recursion limit | 52.5 | 17.0 | heredocs of 200 lines instead of 500 |
| `test_portal_approve.py`, every stored shape (143 cases) | 38.1 | 8.4 | one in-memory store per heading, not one for all |
| `test_suite.py`, every deployed combination (8 cases) | 65.2 | 44.9 | each deployed file parsed once per content |
| `test_specs_okrs.py`, every JSON type stored (140 cases) | 38.1 | 18.2 | writes kept in the clone, with no push |

**A cut test still has to fail for its reason.** A bound on time lets load hide the defect, so the
first test now counts work done, the characters its guard hands to the tokenizer, and the JSON test
removes the stored element before each hand-edited entry, which otherwise hid the later values.
Measured in spec 3102, best and median of 5 runs of each version, alternated, in CPU seconds:

| Test | Before | After | Red with the protection removed |
| --- | --- | --- | --- |
| past the recursion limit | 25.9 / 31.3 | 8.0 / 14.0 | 20 of 20, without `TAIL_DEPTH` |
| every JSON type stored | 18.1 / 19.4 | 13.1 / 13.3 | 20 of 20, without the list guard of `results_of` |

### The walk that read the machine's sessions

Spec 3145, 2026-12-26. `test_specs_agent_run.py::EveryWriteVerb` took minutes on a loaded developer
machine (579 s and 175 s reported, not reproduced here) and 3 to 5 s per test on CI (run
52005519733, junit of 3.11 and 3.13). The cause was not the 969 `git` processes of a walk, 2.7 s of
them: `agent_time {"all": true}` read the whole session history of the machine, 17.1 of 20.5 s with
a 3.3 GB OpenCode store and 5.2 GB of Claude Code transcripts. The fixture now points
`QUENCHING_OPENCODE_DB` and `QUENCHING_TRANSCRIPTS_ROOT` at paths that do not exist. Every verb,
case and assertion stays. Best of 3, one target at a time on a 12-thread machine at a load of 4-11,
in seconds; CPU counts the processes started:

| Target | Wall before | Wall after | CPU before | CPU after |
| --- | --- | --- | --- | --- |
| no agent variable | 20.6 | 4.4 | 20.6 | 4.5 |
| the variable saying a person | 15.1 | 3.9 | 15.1 | 3.9 |
| no role checked | 14.1 | 4.6 | 14.2 | 4.4 |
| the class (4 tests) | 44.8 | 11.3 | 45.0 | 10.3 |

With the role guard of `service` removed from `roles.action_of`, the walk and two tests of
`NoNewLeniency` are red with the old file and with the new one. CI has no sessions to read, so its
times and the shard weights do not change. **A test that calls a verb which reads this machine's
state isolates that source.** For the two session stores the suite does it by default (spec 3171):
`quenching/tests/_paths.py` points both variables under the null device, an inherited value
included, and a test that needs history declares its own fixture. The same module removes an
inherited `XDG_DATA_HOME`, so OpenCode's store is isolated by a fake home too (spec 3117). The default
has a limit: a test that unsets one of them, or builds a child's environment by hand, with no fake
home can still reach the real store, and so can a module run alone through `unittest` without
importing `_paths`.

**A test does not change `os.environ` while a thread it started may start a program**: the start fails
with EFAULT (spec 3406). A test that serves writes it through `quenching/tests/_environment.py`,
and `conftest.py` fails by name the test that writes it while such a thread is up, or leaves a send alive (spec 3409).

**The next slowest are not worth a cut for time alone.** In the same run (3.11 / 3.13; suite wall
851 / 508 s, 3149 / 1865 summed test seconds) the longest tests are the three of
`test_functional_checks_isolation.py` at 31-33 / 18 s each, 95 / 55 s together,
`test_deploy_git_folder.py`, every way into the git folder, at 38 / 17 s and `test_suite.py`, every
deployed combination, at 31 / 18 s. Halving the first, the largest of them, saves 48 / 27 summed
seconds, about 13 / 7 s of wall at the run's 3.7 tests in parallel: under 2%.

### The release on the CI's proof

[versioning-release.md](versioning-release.md) §The release takes the CI's proof. Release 12.2.0, on
2026-12-25, **measured** before the change: the full gate on the promote PR took 14 min, the run on
`main` 17 min, and the local full gate 35 min and then 39 min.

The local remainder, **measured** once in spec 3076 (`verify_repo.sh --ci-proved` with surface-load
checks on, a skip list of 6 tests, load average between 3 and 11): 187 s, the 7 surface-load
assertions passing and the opencode-guard tests (13 s) its longest other step. One step was red on
that machine, `opencode-cache typecheck`, over a `node_modules` older than the lockfile.

| From the promote PR to a bump allowed | Minutes | Kind |
| --- | --- | --- |
| 12.2.0's sequence: promote CI, then the run on `main`, then one local full gate | 14 + 17 + 35 = 66 | sum of measured runs |
| On the proof: promote CI, then the local remainder | 19 | **measured**, release 12.3.0 |

Release 12.3.0, on 2026-12-26: the promote PR opened at 19:19 and merged at 19:34 (the slowest job
13 min 41 s), the proof answered at once, the local remainder took 175 s and the bump was made at
19:38; the tag, the push and the GitHub Release followed within 15 s. The back-merge then waited
more than 9 minutes on the push run of `main` over the same commit, with its own light checks green
at once; [branching.md](/docs/standards/git/branching.md) §Hotfix and the return to the integration
branch says what it waits for since.

## Adopting it in a target

The runner belongs to the target, and the plugin never installs one. What a target declares is the
contract, in `.agents/quenching.json`:

```json
{"proof": {"cost": {
  "tempRoot": "isolated",
  "workers": "auto",
  "scopes": {"task": "…", "close": "…", "ci": "…"}}}}
```

`tempRoot` is `isolated` (outside the repository, removed when the run ends) or `system`; `workers`
is `auto` or a positive integer; `scopes` names the three commands. `cq proof doctor` grades the
declaration and reports `pf-cost-undeclared` for what is missing, `pf-temp-shared` for a `system`
root, `pf-scope-wide` when the close scope is the CI scope, and `pf-task-wide` when the task scope is
the close scope or has no slot for the target (one name with no space or comma inside and no `$`
before it, so `${VAR}` and `{unit,int}` are not slots). The values are rendered into the generated proof README, so the declaration and the
file a reader opens cannot drift apart.

These are judgement findings, not repairs: moving a temp root, adding a diff selector, choosing a
narrower close scope and narrowing a task scope are changes to the target's runner, and the align
reports them with the command that closes them instead of editing the runner.

### Running a declared scope

`cq proof run <task|close|ci>` runs the declared command, keeps its whole output in
`.quenching/gate/<scope>.log` and prints only the end, so a session does not pay for the log. Declare
`"rerun"` beside `scopes` with the command that repeats only what failed (`npx jest
--onlyFailures`): a red run names it.

On Windows a scope's program written as a bare name is looked for in `PATH` alone: write
`./gradlew.bat` for a file at the top (inside a git hook or `shared.dispatch.bodies`, `.\gradlew`).

On a clean tree, `close` and `ci` also leave the record that `cq git pr merge` accepts where the
project does not demand CI (`shared.ci.enforce`): `ci` for any branch, `close` only for the
integration branch.

### The PR check as the closing check

A target whose PR check already runs the gate on the head merged into its base can name that check
in `AGENTS.md` as the closing check. `conclude` then waits for it instead of running the same gate
locally, under the conditions of `quenching-specs` `specs-conclude/step-7-gate.md` §The CI as the
closing gate. The proof align and its status say which check qualifies and whether it is named; the
owner writes the line, or writes that the local gate closes the specs.

The trade-off: the machine stops paying for the gate, and the merge starts waiting for the check. A
queued or slow runner delays the close, and a failure shows on the PR instead of in the session.
Without any PR check, the local gate is the only proof before the merge.

In this plugin's own repository, the local gate ran 296 times for 36.4 hours in the 12 days before
2026-12-23 and 5 times for 0.2 hours in the 3 days after, with more than 200 merges in those 3 days.
The second window is short.
