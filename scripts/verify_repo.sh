#!/usr/bin/env bash
# verify_repo.sh — the repository's single, deterministic verification gate.
#
# Keep the order here as the contract. Documentation, CI and local contributors all invoke this
# file instead of carrying their own partial copy of the repository checks.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# `--ci-proved` is the release's gate when the CI's full gate already judged HEAD's content
# (`scripts/toolchain/ci_proof.py`): the same steps, with the unit suite cut to the tests that run
# skipped. A proof that fails or cannot be read leaves the whole gate.
CI_PROVED_ASKED=0
case "${1:-}" in
  "") ;;
  --ci-proved) CI_PROVED_ASKED=1 ;;
  *) printf 'FAILED: unknown argument "%s" (the only one is --ci-proved)\n' "$1" >&2; exit 2 ;;
esac
CI_PROVED=0
RAN_STEPS=()

# A harness that runs the gate exports its own live session selector (OPENCODE_SESSION_ID here).
# A test that resolves a session must never measure the operator's session: the tree decides.
unset OPENCODE_SESSION_ID CLAUDE_CODE_SESSION_ID

# The Copilot client exports its own session selector through its home; a test that resolves a
# session must never measure the operator's store either.
unset COPILOT_HOME QUENCHING_COPILOT_HOME

# Every `python3` below is the project's own environment when one exists: on Windows the PATH's
# `python3` is the Microsoft Store alias, a different interpreter with none of the dev group.
if [ -x "$ROOT/.venv/bin/python" ]; then
  GATE_PYTHON="$ROOT/.venv/bin/python"
elif [ -x "$ROOT/.venv/Scripts/python.exe" ]; then
  GATE_PYTHON="$ROOT/.venv/Scripts/python.exe"
else
  GATE_PYTHON="$(command -v python3 || command -v python || printf python3)"
fi
python3() { "$GATE_PYTHON" "$@"; }
export GATE_PYTHON
export -f python3  # the bash checks this gate starts (citation-check) call `python3` too

# `QUENCHING_GATE_PART=i/n` runs one part of the suite (CI only, `ci-develop.yml` and `ci.yml`):
# every part runs its share of the selected test files, part 1 also runs every step that is not
# pytest, and `QUENCHING_GATE_PART_MANIFEST` receives what the parts are checked against.
# `QUENCHING_GATE_PART_COVERAGE` measures the part and receives its coverage data; the job that sums
# the parts checks the floor. Unset, the gate is whole. All are unexported, so a test that starts a
# gate of its own never inherits a part. What another part or job runs prints `DEFERRED:`, because
# the release runs locally every step the CI printed as `SKIPPED:`.
GATE_PART="${QUENCHING_GATE_PART:-}"
GATE_PART_MANIFEST="${QUENCHING_GATE_PART_MANIFEST:-}"
GATE_PART_COVERAGE="${QUENCHING_GATE_PART_COVERAGE:-}"
unset QUENCHING_GATE_PART QUENCHING_GATE_PART_MANIFEST QUENCHING_GATE_PART_COVERAGE

# `cq git pr merge` accepts a relaxed-CI merge only on this record: HEAD, the exit this gate ends
# with, its scope and whether the tree was clean. It is cleared now and written by the EXIT trap, so
# a gate that never finishes leaves none, and a caller's claim of a green gate proves nothing.
python3 -m scripts.toolchain.gate_record clear || true
GATE_TMP=""
# One entry in the machine-wide gate semaphore (`scripts/toolchain/gate_lock.py`) for as long as this
# gate runs: `python3 -m scripts.toolchain.gate_lock count` is the number of gates and full suites
# running, whatever wrapper started them. A nested run (the env var) adds none, and a failure to
# take one never fails the gate: the count is information, not a correctness condition.
GATE_LOCK_ENTRY=""
if [ -z "${QUENCHING_GATE_LOCK_HELD:-}" ]; then
  GATE_LOCK_ENTRY="$(python3 -m scripts.toolchain.gate_lock acquire --pid $$ --kind gate 2>/dev/null || true)"
  if [ -n "$GATE_LOCK_ENTRY" ]; then export QUENCHING_GATE_LOCK_HELD="$GATE_LOCK_ENTRY"; fi
fi
# Every `run_check` step appends `name<TAB>seconds` here; the EXIT trap prints the slowest ones so a
# gate that takes minutes says where the time went (a step that never reaches `run_check` is absent).
GATE_STEP_TIMES=()
finish_gate() {
  local rc=$?
  trap - EXIT
  if [ -n "$GATE_LOCK_ENTRY" ]; then python3 -m scripts.toolchain.gate_lock release "$GATE_LOCK_ENTRY" || true; fi
  if [ "${#GATE_STEP_TIMES[@]}" -gt 0 ]; then
    printf '\nslowest steps (total %ss):\n' "$SECONDS"
    printf '%s\n' "${GATE_STEP_TIMES[@]}" | sort -t$'\t' -k2 -nr | head -n 5 | awk -F'\t' '{printf "  %5ss  %s\n", $2, $1}' || true
  fi
  # A part is a subset of the gate: its record says so, and no merge accepts it as proof.
  local scope="${TEST_SCOPE:-unknown}"
  if [ -n "$GATE_PART" ]; then scope=part; fi
  # The suite ran in the CI, not here: no merge takes this record for a whole local gate.
  if [ "${CI_PROVED:-0}" = 1 ]; then scope=ci-proved; fi
  python3 -m scripts.toolchain.gate_record write --exit "$rc" --scope "$scope" || true
  # After a red suite: the command that reruns only its failed tests, printed last and never run.
  if [ "$rc" -ne 0 ] && [ -f "${RED_RECORD:-}" ]; then python3 -m scripts.toolchain.rerun "$RED_RECORD" >&2 || true; fi
  if [ -n "$GATE_TMP" ]; then rm -rf "$GATE_TMP"; fi
  exit "$rc"
}
trap finish_gate EXIT

# The gate runs every step even after one fails, so a flake never hides the steps behind it and one
# run reports every red. A failed step is recorded here and the gate exits non-zero at the end;
# `set -e` stays on for anything that is not a step, so a broken script still stops.
FAILED_STEPS=()
record_failure() {
  FAILED_STEPS+=("$1")
}

run_check() {
  local name="$1"
  shift
  RAN_STEPS+=("$name")
  printf '\n==> %s\n' "$name"
  printf '+ '
  printf '%q ' "$@"
  printf '\n'
  local started=$SECONDS elapsed
  if ! "$@"; then
    printf 'FAILED: %s\n' "$name" >&2
    record_failure "$name"
  fi
  elapsed=$((SECONDS - started))
  GATE_STEP_TIMES+=("$name"$'\t'"$elapsed")
  printf '<== %s: %ss\n' "$name" "$elapsed"
  return 0
}

# The suite runs ONCE per gate. `pytest-randomly` supplies the order evidence the proof contract
# requires, `pytest-xdist` keeps the deploy loop short, and `pytest-cov` combines the worker data
# (`coverage run -m pytest` would measure only the controller once tests move to workers). The JSON
# artifact is the coverage.py schema `cq proof ratchet` already reads. Without the dev group the
# gate falls back to the serial `coverage`/`unittest` path and states the skip loudly: a local gate
# must not demand an install, but CI and `/release` always run the measured, randomized path.
# `PYTEST_RANDOMLY_SEED` pins the order when a run must be reproducible (CI uses the run id);
# `.coverage-floor.json` is the floor, enforced by `cq proof ratchet --check`.
COVERAGE_DIR=".quenching/coverage"
COVERAGE_JSON="$COVERAGE_DIR/coverage.json"
mkdir -p "$COVERAGE_DIR"
# `COVERAGE_FILE` stays here, outside the per-gate temp directory: the EXIT trap removes that
# directory, and it would take the worker data with it before the report is combined.
export COVERAGE_FILE="$ROOT/$COVERAGE_DIR/.coverage"

# One timezone for every tier: a test that renders a date reads the same clock face on a laptop,
# in an agent session and in CI. The locale is left to the host — `C.UTF-8` is not a macOS locale.
export TZ=UTC

# One temp root for the whole run. `scripts.toolchain.tmproot` prefers a RAM-backed candidate and
# falls back to the disk with a NOTICE on stderr; it prints the chosen root on stdout. The
# `quenching-gate-*` directory under it is per run and removed on exit — normal, failed, SIGINT or
# SIGTERM — so a killed gate leaves nothing in RAM. Exporting all three variables is what makes
# every `tempfile` call, every xdist worker and every `git` child share the root with no test
# edited; `QUENCHING_TEST_TMPROOT` marks it as already resolved for `quenching/tests/_paths.py`.
TMPROOT="$(python3 -m scripts.toolchain.tmproot)" || exit 1
GATE_TMP="$(mktemp -d "$TMPROOT/quenching-gate-$$-XXXXXX")"
export TMPDIR="$GATE_TMP" TEMP="$GATE_TMP" TMP="$GATE_TMP"
export QUENCHING_TEST_TMPROOT="$GATE_TMP"
trap 'exit 130' INT
trap 'exit 143' TERM

# `QUENCHING_TEST_WORKERS` bounds the suite's parallelism (`auto` by default). A machine running
# several gates at once sets it lower so the gates share the cores instead of thrashing.
TEST_WORKERS="${QUENCHING_TEST_WORKERS:-auto}"
printf '\ntemp root: %s\nworkers: %s\n' "$GATE_TMP" "$TEST_WORKERS"

# line-endings notice: a checkout whose working copy is CRLF while the index holds LF (a reused slot
# after a `.gitattributes` change) fails every byte-exact test. A sample of the index is read, the fix
# command is named, and nothing is rewritten: the fix discards edits, so a human runs it on a clean tree.
eol_drift="$(git ls-files --eol 2>/dev/null | head -n 200 | awk '{ split($0, p, "\t") } $1 == "i/lf" && $2 == "w/crlf" && p[1] !~ /eol=crlf/' | wc -l)" || true
if [ "${eol_drift//[[:space:]]/}" -gt 0 ] 2>/dev/null; then
  printf 'NOTICE: %s of the first 200 tracked files are CRLF in the working copy and LF in the index; byte-exact tests will fail here. On a CLEAN tree run: git rm --cached -r -q . && git reset --hard -q\n' "${eol_drift//[[:space:]]/}"
fi
# end line-endings notice

# `QUENCHING_TEST_SCOPE` picks how much of the suite this gate runs. `full` is the contract: CI and
# `/release` always run it. `affected` is the close of a spec on a working machine — the tests the
# branch's diff reaches, with the whole suite as the safe answer whenever
# `scripts.toolchain.affected` cannot be sure. A subset cannot prove the coverage floor, so that
# check is skipped here and enforced by the full gate.
TEST_SCOPE="${QUENCHING_TEST_SCOPE:-full}"
# `QUENCHING_FULL_GATE=1` is the release's promise, not a second scope: an exported
# `QUENCHING_TEST_SCOPE=affected` in the shell must not narrow the gate that decides a tag.
if [ -n "${QUENCHING_FULL_GATE:-}" ] && [ "$TEST_SCOPE" != full ]; then
  printf 'scope: QUENCHING_FULL_GATE=1 forces the full suite (QUENCHING_TEST_SCOPE was %s)\n' "$TEST_SCOPE"
  TEST_SCOPE=full
fi
case "$TEST_SCOPE" in
  full|affected) ;;
  *) printf 'FAILED: QUENCHING_TEST_SCOPE must be full or affected, got "%s"\n' "$TEST_SCOPE" >&2; exit 2 ;;
esac
# The diff's base is the one `cq git base` resolves (the integration branch under the integration
# flow); `QUENCHING_TEST_BASE` overrides it, and a resolver that cannot answer keeps origin/main.
TEST_SCOPE_BASE="${QUENCHING_TEST_BASE:-$(python3 -m scripts.toolchain.test --print-base 2>/dev/null || echo origin/main)}"
TARGETS=(quenching/tests)
WITH_COVERAGE=1
SUITE_SKIP=""
# The plugin step is fixed cost the diff usually never touches. Only the affected scope, with a
# readable diff, may skip it; every other path (full scope, a selector that failed, an unreadable
# selection) keeps it at 1, so CI and `/release` run it as before.
RUN_INTEGRATIONS=1
# Whether the diff touches each OpenCode band package: CI installs and typechecks a touched one.
QUOTA_TOUCHED=1
CACHE_TOUCHED=1
INTEGRATIONS_SKIP_REASON=""
if [ "$TEST_SCOPE" = affected ]; then
  WITH_COVERAGE=0
  SELECTION_JSON="$(python3 -m scripts.toolchain.affected --json --base "$TEST_SCOPE_BASE")" || SELECTION_JSON=""
  if [ -z "$SELECTION_JSON" ]; then
    printf 'scope: affected — the selector failed, so the gate runs the whole suite\n'
  else
    MODE=full
    TARGETS=()
    if CHANGED_LINES="$(printf '%s' "$SELECTION_JSON" | python3 -c '
import json, sys
doc = json.load(sys.stdin)
plugins = ("integrations/", "scripts/verify_repo.sh")
# The hooks conformance corpus is also read by the integrations/opencode-guard tests.
plugins += ("quenching/tests/fixtures/hooks/",)
# The cache band compares this price table with the one the opencode-cache plugin ships.
pricing = "quenching/assets/bin/quenching/session/pricing.json"
plugins += (pricing,)
changed = doc["changed"]
unreadable = doc.get("diffUnreadable", False)
def hit(prefixes):
    return unreadable or any(p == q or p.startswith(q if q.endswith("/") else q + "/") for p in changed for q in prefixes)
print("PLUGINS\t" + ("1" if hit(plugins) else "0"))
for band in ("quota", "cache"):
    reads = (pricing,) if band == "cache" else ()
    print(band.upper() + "\t" + ("1" if hit(("integrations/opencode-" + band, "scripts/verify_repo.sh") + reads) else "0"))
')"; then
      while IFS=$'\t' read -r tag value; do
        case "$tag" in
          PLUGINS) if [ "$value" = 0 ]; then RUN_INTEGRATIONS=0; fi ;;
          QUOTA) QUOTA_TOUCHED="$value" ;;
          CACHE) CACHE_TOUCHED="$value" ;;
        esac
      done <<< "$CHANGED_LINES"
    fi
    if SELECTION_LINES="$(printf '%s' "$SELECTION_JSON" | python3 -c '
import json, sys
doc = json.load(sys.stdin)
print("MODE\tfull" if doc["complete"] else ("MODE\tskip" if not doc["tests"] else "MODE\taffected"))
for reason in doc["reasons"]:
    print("REASON\t" + reason)
for test in doc["tests"]:
    print("TARGET\t" + test)
')"; then
      while IFS=$'\t' read -r tag value; do
        case "$tag" in
          MODE) MODE="$value" ;;
          TARGET) TARGETS+=("$value") ;;
          REASON) printf 'scope: %s\n' "$value" ;;
        esac
      done <<< "$SELECTION_LINES"
      case "$MODE" in
        affected)
          if [ "${#TARGETS[@]}" -eq 0 ]; then
            TARGETS=(quenching/tests)
            printf 'scope: affected — the selection parsed no target, running the whole suite\n'
          else
            printf 'scope: affected against %s — %d test file(s)\n' "$TEST_SCOPE_BASE" "${#TARGETS[@]}"
          fi
          ;;
        skip) SUITE_SKIP="the diff reaches no test" ;;
        *) TARGETS=(quenching/tests); printf 'scope: affected — whole suite, see the reason above\n' ;;
      esac
    else
      TARGETS=(quenching/tests)
      printf 'scope: affected — the selection could not be parsed, running the whole suite\n'
    fi
  fi
fi

# Split the selection: the parts are disjoint and add up to it (`scripts/toolchain/shard.py`). A
# coverage floor cannot be proved on a piece of the suite, so a measured run stays whole in part 1
# unless the caller takes each part's data to sum it.
# A part with no file says so and skips pytest; a part with files keeps every pytest exit, 5 included.
SKIP_SCOPE=" (QUENCHING_TEST_SCOPE=affected)"
if [ -n "${GATE_PART_COVERAGE:-}" ]; then
  if [ -z "$GATE_PART" ] || [ -z "$GATE_PART_MANIFEST" ] || [ "$WITH_COVERAGE" != 1 ]; then
    printf 'FAILED: QUENCHING_GATE_PART_COVERAGE needs a part, its manifest and the full scope\n' >&2
    exit 2
  fi
  rm -f "$GATE_PART_COVERAGE"
fi
if [ -n "$GATE_PART" ]; then
  shard_args=(split --part "$GATE_PART" --seed "${PYTEST_RANDOMLY_SEED:-}")
  if [ -n "$GATE_PART_MANIFEST" ]; then shard_args+=(--manifest "$GATE_PART_MANIFEST"); fi
  if [ "$WITH_COVERAGE" = 1 ] && [ -z "${GATE_PART_COVERAGE:-}" ]; then shard_args+=(--whole); fi
  if [ -z "$SUITE_SKIP" ]; then shard_args+=("${TARGETS[@]}"); fi
  PART_LINES="$(python3 -m scripts.toolchain.shard "${shard_args[@]}")"
  TARGETS=()
  while IFS= read -r value; do
    if [ -n "$value" ]; then TARGETS+=("${value%$'\r'}"); fi
  done <<< "$PART_LINES"
  printf 'part %s: %d test file(s)\n' "$GATE_PART" "${#TARGETS[@]}"
  if [ "${#TARGETS[@]}" -eq 0 ] && [ -z "$SUITE_SKIP" ]; then
    SUITE_SKIP="part $GATE_PART holds no test file of the selection"
    SKIP_SCOPE=""
  fi
fi
# end split

# ci proof
if [ "$CI_PROVED_ASKED" = 1 ]; then
  printf '\n==> CI proof of HEAD\n'
  # The release writes its CHANGELOG entry before the gate; any other change is a content the CI
  # never saw.
  if ! git diff --quiet HEAD -- . ':(exclude)CHANGELOG.md'; then
    printf 'the tree differs from HEAD beyond CHANGELOG.md — the whole gate runs.\n'
  # What pytest could load and the CI never saw; only the committed ignore rules hide a file.
  elif ! CI_LOOSE="$(git ls-files --others --exclude-per-directory=.gitignore -- '*.py' '*.so' '*.pyd' \
      ':(glob)**/pytest.ini' ':(glob)**/.pytest.ini' ':(glob)**/pytest.toml' ':(glob)**/.pytest.toml' \
      ':(glob)**/tox.ini' ':(glob)**/setup.cfg' ':(glob)**/pyproject.toml')"; then
    printf 'the untracked files cannot be listed — the whole gate runs.\n'
  elif [ -n "$CI_LOOSE" ]; then
    printf 'untracked, and pytest may load it — the whole gate runs (move it and run again):\n%s\n' "$CI_LOOSE"
  elif python3 -m scripts.toolchain.ci_proof --commit HEAD --write "$GATE_TMP"; then
    CI_PROVED=1
    WITH_COVERAGE=0
    TARGETS=()
    while IFS= read -r value; do
      if [ -n "$value" ]; then TARGETS+=("${value%$'\r'}"); fi
    done < "$GATE_TMP/skipped-tests"
  else
    printf 'the whole gate runs.\n'
  fi
fi
# end ci proof

# A red suite records its failures and the gate prints the command that reruns only those
# (`scripts/toolchain/rerun.py`). It never runs it: the gate stays red. The last run's record goes
# first, so a gate whose suite did not run never prints an old one.
RED_RECORD="$ROOT/$COVERAGE_DIR/red-tests.json"
rm -f "$RED_RECORD"
export QUENCHING_RED_RECORD="$RED_RECORD"

pytest_args=("${TARGETS[@]}" -q -p randomly -p scripts.toolchain.slots -n "$TEST_WORKERS")
pytest_args+=(-p scripts.toolchain.rerun)
pytest_args+=(-p scripts.toolchain.quiet_progress)
pytest_args+=(--durations=15)
if [ "$WITH_COVERAGE" = 1 ]; then
  # Python >= 3.12 measures through `sys.monitoring` (`COVERAGE_CORE=sysmon`), cheaper than the C
  # tracer older interpreters default to; the totals are identical, so the floor is unchanged. An
  # operator's own `COVERAGE_CORE` wins. Data left by a killed run is dropped so the combine never
  # reads a stale `.coverage.*`.
  if [ -z "${COVERAGE_CORE:-}" ] && uv run python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >/dev/null 2>&1; then
    export COVERAGE_CORE=sysmon
  fi
  rm -f "$COVERAGE_FILE" "$COVERAGE_FILE".*
  pytest_args+=(--cov=quenching/assets/bin/quenching)
  # An empty report keeps the data file and writes nothing else.
  if [ -n "$GATE_PART_COVERAGE" ]; then
    pytest_args+=(--cov-report=)
  else
    pytest_args+=(--cov-report="json:$COVERAGE_JSON")
  fi
fi
if [ -n "${PYTEST_RANDOMLY_SEED:-}" ]; then
  pytest_args+=("--randomly-seed=$PYTEST_RANDOMLY_SEED")
fi
if [ "$CI_PROVED" = 1 ]; then
  if [ "${#TARGETS[@]}" -eq 0 ]; then
    printf '\n==> unit tests\nSKIPPED: the CI ran the whole suite on this content and skipped no test.\n'
  else
    run_check "unit tests (only those the CI skipped)" \
      uv run python -m pytest "${pytest_args[@]}" -rs
  fi
  printf '\n==> coverage floor\nSKIPPED: the CI run that proved HEAD checked the floor.\n'
# suite of a measured part
elif [ -n "$GATE_PART_COVERAGE" ]; then
  if [ -n "$SUITE_SKIP" ]; then
    printf '\n==> unit tests\nFAILED: %s, and a full gate has no empty part.\n' "$SUITE_SKIP" >&2
    record_failure "unit tests"
  else
    run_check "unit tests (randomized order, parallel, measured)" \
      uv run python -m pytest "${pytest_args[@]}"
    run_check "coverage data of the part" \
      python3 -m scripts.toolchain.shard seal --manifest "$GATE_PART_MANIFEST" \
      --data "$COVERAGE_FILE" --coverage "$GATE_PART_COVERAGE"
  fi
  printf '\n==> coverage floor\nDEFERRED: the job that sums the parts checks it on their combined data.\n'
# end suite of a measured part
elif [ -n "$SUITE_SKIP" ]; then
  printf '\n==> unit tests\nSKIPPED: %s%s.\n' "$SUITE_SKIP" "$SKIP_SCOPE"
  if [ "$WITH_COVERAGE" = 1 ]; then
    printf '\n==> coverage floor\nDEFERRED: part 1 measures the whole suite and checks the floor.\n'
  else
    printf '\n==> coverage floor\nSKIPPED: QUENCHING_TEST_SCOPE=affected runs a subset; the full gate checks the floor.\n'
  fi
elif [ "$WITH_COVERAGE" = 1 ] && uv run python -c "import pytest, pytest_randomly, xdist, pytest_cov" >/dev/null 2>&1; then
  run_check "unit tests (randomized order, parallel, measured)" \
    uv run python -m pytest "${pytest_args[@]}"
  run_check "coverage floor" \
    python3 quenching/assets/bin/cq proof ratchet --check --artifact "$COVERAGE_JSON"
elif [ "$WITH_COVERAGE" = 0 ] && uv run python -c "import pytest, pytest_randomly, xdist" >/dev/null 2>&1; then
  run_check "unit tests (randomized order, parallel, affected scope)" \
    uv run python -m pytest "${pytest_args[@]}"
  printf '\n==> coverage floor\nSKIPPED: QUENCHING_TEST_SCOPE=affected runs a subset; the full gate (CI and /release) checks the floor.\n'
elif [ "$WITH_COVERAGE" = 1 ] && python3 -c "import coverage" >/dev/null 2>&1; then
  printf '\n==> unit tests\nSKIPPED: pytest-xdist/pytest-cov are not installed (run `uv sync --all-groups`); the suite runs serially under coverage, without the randomized-order evidence.\n'
  run_check "unit tests (measured, serial fallback)" \
    python3 -m coverage run -m unittest discover -s quenching/tests
  run_check "coverage report" \
    python3 -m coverage json -q -o "$COVERAGE_JSON"
  run_check "coverage floor" \
    python3 quenching/assets/bin/cq proof ratchet --check --artifact "$COVERAGE_JSON"
else
  printf '\n==> coverage floor\nSKIPPED: the `coverage` package is not installed (run `uv sync --all-groups`); the floor in .coverage-floor.json was not checked.\n'
  if [ "$WITH_COVERAGE" = 0 ]; then
    printf 'NOTE: pytest-xdist is not installed, so the affected scope is ignored and the whole suite runs serially.\n'
  fi
  run_check "unit tests" \
    python3 -m unittest discover -s quenching/tests
fi
# Only the suite above writes the record: a later step that starts pytest must not replace it.
unset QUENCHING_RED_RECORD
# The steps that are not pytest run once, in part 1.
if [ -n "$GATE_PART" ] && [ "${GATE_PART%/*}" != 1 ]; then
  printf '\n==> other steps\nDEFERRED: part 1 runs the steps that are not pytest.\n'
  if [ -z "${FAILED_STEPS[*]-}" ]; then
    printf '\nRepository verification passed (part %s).\n' "$GATE_PART"
    exit 0
  fi
  printf '\nRepository verification FAILED (part %s): %s\n' "$GATE_PART" "${FAILED_STEPS[*]}" >&2
  exit 1
fi
# end part

# The CI `lint` job runs this exact command; the local gate must not pass what the CI refuses.
run_check "ruff" \
  uv run ruff check .
# The suite's temp root is one environment decision; a test that pins its own path escapes it
# silently. The guard reads the AST, so it costs milliseconds.
run_check "temp root guard" \
  python3 -m scripts.toolchain.check_tmp
# The leak gate's generic patterns, the same the hooks in scripts/githooks/ run locally (there is no
# private denylist since 2026-10-27).
run_check "leak gate (generic patterns)" \
  python3 quenching/assets/bin/cq security leak --all --generic-only
# A skill or agent body that cites a `cq` verb with no MCP tool fails here, whatever the affected
# scope selected: the body edit that introduces it touches no file this test imports.
run_check "MCP catalog coverage" \
  python3 -m unittest discover -s quenching/tests -p test_quenching_mcp_coverage.py
run_check "open source controls catalog" \
  python3 scripts/check_opensource_controls.py
# `cq config check` also exits 1 for seeded keys this repository leaves at their default; a refusal
# (a repeated key, a file that does not parse) and any other outcome fail.
config_check() {
  local out rc=0
  out="$(python3 quenching/assets/bin/cq config check 2>&1)" || rc=$?
  [ "$rc" -eq 0 ] && return 0
  [ "$rc" -eq 1 ] && [[ "$out" != *Traceback* ]] && return 0
  printf '%s\n' "$out" >&2
  return 1
}
run_check "repository configuration keys" config_check
run_check "proof doctor" \
  python3 quenching/assets/bin/cq proof doctor
# The ops front is not adopted here (no `ops.opsRoot`/`ops.router`): `op-config-missing` is expected
# and exits 2, which is inconclusive and reported, never green. Any other outcome must be clean.
printf '\n==> ops doctor\n'
ops_out="$(python3 quenching/assets/bin/cq ops doctor 2>&1)" && ops_rc=0 || ops_rc=$?
if [ "$ops_rc" -eq 2 ] && [[ "$ops_out" == *"opsRoot"* ]]; then
  printf 'INCONCLUSIVE: ops front not adopted in this repository (op-config-missing is expected).\n'
elif [ "$ops_rc" -ne 0 ]; then
  printf '%s\nFAILED: ops doctor\n' "$ops_out" >&2
  record_failure "ops doctor"
else
  printf '%s\n' "$ops_out"
fi
run_check "components doctor" \
  python3 quenching/assets/bin/cq --root quenching components doctor --json
run_check "components lint" \
  python3 quenching/assets/bin/cq --root quenching components lint --json
run_check "bench (fixed cost and flow ceilings)" \
  python3 quenching/assets/bin/cq components bench --layers superficie,direcionamento
run_check "harness (AGENTS.md)" \
  python3 scripts/check_claude_harness.py
run_check "docs bundle" \
  python3 quenching/assets/bin/cq knowledge validate docs
run_check "docs doctor" \
  python3 quenching/assets/bin/cq knowledge doctor docs
run_check "knowledge projection" \
  python3 quenching/assets/bin/cq knowledge project docs --check
# A checkout that installed the surface with `cq deploy` keeps it in lockstep with this source;
# `--check` with no flags reuses the manifest's recorded selection. A checkout that never adopted
# deploy mode has nothing to compare, and says so instead of reporting a green it did not measure.
if [ -f .agents/.quenching-deploy.json ]; then
  run_check "deployed surface lockstep" \
    python3 quenching/assets/bin/cq deploy --target . --check --json
else
  printf '\n==> deployed surface lockstep\nSKIPPED: this checkout does not use deploy mode (no .agents/.quenching-deploy.json).\n'
fi
# Pulled out so a step the affected scope skips says so, with the reason, instead of vanishing.
skip_step() {
  printf '\n==> %s\nSKIPPED: %s\n' "$1" "$2"
}
INTEGRATIONS_SKIP_REASON="QUENCHING_TEST_SCOPE=affected and the diff touches no integrations/; the full gate (CI and /release) runs it."
INTEGRATIONS_SKIP_REASON="$INTEGRATIONS_SKIP_REASON The hooks corpus (quenching/tests/fixtures/hooks/) counts as integrations/ here."
# `$BASH` is the shell running this gate: a bare `bash` may be another one (WSL's launcher on Windows).
run_check "citation checks" \
  "$BASH" quenching/assets/checks/citation-check.sh
# The CI `functional` job runs these two zero-cost modes (no `claude` session); the local gate must
# not pass what the CI refuses, so every scope runs them.
run_check "functional-checks selfcheck" \
  "$BASH" quenching/assets/checks/functional-checks.sh --selfcheck
run_check "functional-checks selftest" \
  "$BASH" quenching/assets/checks/functional-checks.sh --selftest

# The three OpenCode packages under integrations/. The CI has no `node_modules`, so it installs
# them here; a step it must run and cannot is a failure there, and a skip that says why elsewhere.
install_on_ci() {
  if [ ! -d "integrations/$1/node_modules" ] && [ -n "${CI:-}" ]; then
    run_check "$1 install" \
      npm ci --prefix "integrations/$1" --no-audit --no-fund
  fi
}
# package_step <name> <ready 0|1> <required on CI 0|1> <why it cannot run> <command...>
package_step() {
  local name="$1" ready="$2" required="$3" reason="$4"
  shift 4
  if [ "$ready" = 1 ]; then
    run_check "$name" "$@"
  elif [ "$required" = 1 ] && [ -n "${CI:-}" ]; then
    printf '\n==> %s\n' "$name"
    printf 'FAILED: %s — %s\n' "$name" "$reason" >&2
    record_failure "$name"
  else
    skip_step "$name" "$reason"
  fi
}
can_typecheck() {
  if [ -d "integrations/$1/node_modules" ] && command -v npm >/dev/null 2>&1; then echo 1; else echo 0; fi
}
# A `package_step` that reads `node_modules`: over an install that differs from its lockfile it fails
# by name without running. A step that would not run keeps `package_step`'s own answer.
installed_step() {
  local name="$1" ready="$2" stale
  if [ "$ready" = 1 ] && ! stale="$(python3 -m scripts.toolchain.npm_stale "integrations/${name%% *}")"; then
    printf '\n==> %s\n' "$name"
    printf 'FAILED: %s — %s\n' "$name" "${stale:-the stale-install check did not run}" >&2
    record_failure "$name (stale node_modules)"
  else
    package_step "$@"
  fi
}
can_strip_types() {
  if command -v node >/dev/null 2>&1 && node --experimental-strip-types -e '' >/dev/null 2>&1; then echo 1; else echo 0; fi
}

# The OpenCode quota band reads a credential and talks to the network, so its checks also hold the
# security contour (one destination, one process, no write, no log, nothing for the model). They need
# only `node`; the typecheck needs `npm ci`.
if [ "$RUN_INTEGRATIONS" = 0 ]; then
  skip_step "opencode-quota typecheck" "$INTEGRATIONS_SKIP_REASON"
  skip_step "opencode-quota checks" "$INTEGRATIONS_SKIP_REASON"
else
  if [ "$QUOTA_TOUCHED" = 1 ]; then install_on_ci opencode-quota; fi
  installed_step "opencode-quota typecheck" "$(can_typecheck opencode-quota)" "$QUOTA_TOUCHED" \
    "integrations/opencode-quota/node_modules is absent (run \`npm ci\` there); the quota band was not typechecked." \
    npm --prefix integrations/opencode-quota run build
  package_step "opencode-quota checks" "$(can_strip_types)" 1 \
    "no \`node\` with --experimental-strip-types (22.6+) on PATH; the quota band was not exercised." \
    bash -c 'cd integrations/opencode-quota && node --experimental-strip-types tests/usage.check.mjs && node --experimental-strip-types tests/fetch.check.mjs && node --experimental-strip-types tests/server.check.mjs && node tests/gui.check.mjs && node tests/surface.check.mjs'
fi

# The OpenCode prompt-cache band: its checks hold the state machine, the opt-in compaction and the same
# contour (no network, one process, nothing for the model but a handoff the person asks for).
if [ "$RUN_INTEGRATIONS" = 0 ]; then
  skip_step "opencode-cache typecheck" "$INTEGRATIONS_SKIP_REASON"
  skip_step "opencode-cache checks" "$INTEGRATIONS_SKIP_REASON"
else
  if [ "$CACHE_TOUCHED" = 1 ]; then install_on_ci opencode-cache; fi
  installed_step "opencode-cache typecheck" "$(can_typecheck opencode-cache)" "$CACHE_TOUCHED" \
    "integrations/opencode-cache/node_modules is absent (run \`npm ci\` there); the cache band was not typechecked." \
    npm --prefix integrations/opencode-cache run build
  package_step "opencode-cache checks" "$(can_strip_types)" 1 \
    "no \`node\` with --experimental-strip-types (22.6+) on PATH; the cache band was not exercised." \
    npm --prefix integrations/opencode-cache test
fi

# quenching-guard applies the hook rules inside OpenCode and answers the same conformance corpus as
# the Python hooks (quenching/tests/fixtures/hooks/cases.json), so a rule that drifts between the two
# engines fails here. Its typecheck and vitest need `npm ci`: only a run that reaches this step pays
# for it.
if [ "$RUN_INTEGRATIONS" = 0 ]; then
  skip_step "opencode-guard typecheck and tests" "$INTEGRATIONS_SKIP_REASON"
else
  install_on_ci opencode-guard
  guard_ready="$(can_typecheck opencode-guard)"
  guard_reason="integrations/opencode-guard/node_modules is absent (run \`npm ci\` there); the OpenCode guard was not typechecked or tested."
  installed_step "opencode-guard typecheck" "$guard_ready" 1 "$guard_reason" \
    npm --prefix integrations/opencode-guard run build
  installed_step "opencode-guard tests" "$guard_ready" 1 "$guard_reason" \
    npm --prefix integrations/opencode-guard test
fi

# Surface-load checks spawn billed `claude -p` sessions, so they are opt-in: without
# QUENCHING_FUNCTIONAL=1 the skip is stated and the gate stays deterministic. When asked for, an
# inconclusive run (exit 2) or a missing `claude` is a measurement that did not happen, so it fails.
printf '\n==> surface-load checks\n'
if [ "${QUENCHING_FUNCTIONAL:-}" != "1" ]; then
  printf 'SKIPPED: set QUENCHING_FUNCTIONAL=1 to measure that the command surface loads (the release runs it).\n'
elif ! command -v claude >/dev/null 2>&1; then
  printf 'FAILED: surface-load checks — QUENCHING_FUNCTIONAL=1 but `claude` is not on PATH.\n' >&2
  record_failure "surface-load checks"
else
  RAN_STEPS+=("surface-load checks")
  printf '+ bash quenching/assets/checks/functional-checks.sh\n'
  functional_rc=0
  bash quenching/assets/checks/functional-checks.sh || functional_rc=$?
  if [ "$functional_rc" -ne 0 ]; then
    printf 'FAILED: surface-load checks (exit %s; 2 is inconclusive and does not pass when the measurement was requested)\n' "$functional_rc" >&2
    record_failure "surface-load checks"
  fi
fi

# ci rest
# What the CI skipped is read from its run, never from a list here: each step must have run now.
if [ "${CI_PROVED:-0}" = 1 ]; then
  while IFS= read -r step; do
    step="${step%$'\r'}"
    ran=0
    for name in "${RAN_STEPS[@]-}"; do
      if [ "$name" = "$step" ]; then ran=1; fi
    done
    if [ "$ran" = 0 ]; then
      printf 'FAILED: %s — the CI skipped it and this run did not execute it\n' "$step" >&2
      record_failure "$step (skipped by the CI and here)"
    fi
  done < "$GATE_TMP/skipped-steps"
fi
# end ci rest

if [ "${#FAILED_STEPS[@]}" -gt 0 ]; then
  printf '\nRepository verification FAILED: %d step(s) failed:\n' "${#FAILED_STEPS[@]}" >&2
  printf '  - %s\n' "${FAILED_STEPS[@]}" >&2
  exit 1
fi
printf '\nRepository verification passed.\n'
