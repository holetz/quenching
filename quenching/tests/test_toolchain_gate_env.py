"""`scripts/verify_repo.sh` pins the timezone before anything runs, so every tier of the gate
renders dates the same way on a laptop, in an agent session and in CI — and runs every `python3`
from the project's own environment."""

import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import _tools  # noqa: E402

SCRIPT = pathlib.Path(__file__).resolve().parent.parent.parent / "scripts" / "verify_repo.sh"


class TheGateEnvironment(unittest.TestCase):
    def test_tz_is_exported_as_utc_before_the_first_check(self):
        text = SCRIPT.read_text(encoding="utf-8")
        pin = re.search(r"^export TZ=UTC$", text, re.M)
        self.assertIsNotNone(pin, "verify_repo.sh no longer exports TZ=UTC")
        self.assertLess(pin.start(), text.index("pytest_args="))
        self.assertLess(pin.start(), text.index("run_check \""))

    def test_python3_in_the_gate_and_in_its_bash_children_is_the_venv(self):
        # On Windows the PATH's `python3` is the Microsoft Store alias, with none of the dev group.
        text = SCRIPT.read_text(encoding="utf-8")
        start = text.index("# Every `python3` below")
        end = text.index("export -f python3")
        block = text[start:end] + "export -f python3\n"
        with tempfile.TemporaryDirectory() as tmp:
            venv_python = pathlib.Path(tmp, ".venv", "bin", "python")
            venv_python.parent.mkdir(parents=True)
            venv_python.write_text('#!/bin/sh\necho "venv $*"\n', encoding="utf-8")
            venv_python.chmod(0o755)
            program = (
                f'ROOT="$(cd "{pathlib.Path(tmp).as_posix()}" && pwd)"\n{block}'
                'python3 -c gate\n"$BASH" -c "python3 -c child"\n'
            )
            run = subprocess.run([_tools.bash(), "-c", program], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.split("\n")[:2], ["venv -c gate", "venv -c child"])
        self.assertLess(start, text.index("TMPROOT="), "python3 is resolved after its first use")


class TheAffectedScopeSkipsStepsTheDiffDoesNotTouch(unittest.TestCase):
    """The plugin step is fixed cost; only the affected scope may skip it, and says so."""

    TEXT = SCRIPT.read_text(encoding="utf-8")

    def _flags(self, changed, unreadable=False):
        start = self.TEXT.index("import json, sys\ndoc = json.load(sys.stdin)\nplugins = ")
        end = self.TEXT.index("')\"; then", start)
        code = self.TEXT[start:end]
        run = subprocess.run([sys.executable, "-c", code], input=json.dumps({"changed": changed, "diffUnreadable": unreadable}),
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        flags = dict(line.split("\t") for line in run.stdout.splitlines())
        self.bands = (flags.pop("QUOTA"), flags.pop("CACHE"))
        return flags

    def test_a_diff_in_the_git_module_skips_the_plugins(self):
        flags = self._flags(["quenching/assets/bin/quenching/git/audit.py"])
        self.assertEqual(flags, {"PLUGINS": "0"})

    def test_an_unreadable_diff_keeps_the_plugins(self):
        self.assertEqual(self._flags([], unreadable=True), {"PLUGINS": "1"})
        self.assertEqual(self._flags([]), {"PLUGINS": "0"})

    def test_docs_and_skills_do_not_run_the_plugins(self):
        for path in ("docs/index.md", "quenching/skills/quenching-align/SKILL.md", "quenching/references/align/convergence.md"):
            self.assertEqual(self._flags([path]), {"PLUGINS": "0"}, path)

    def test_integrations_run_the_plugins_and_the_gate_itself_runs_everything(self):
        self.assertEqual(self._flags(["integrations/opencode-guard/x.json"]), {"PLUGINS": "1"})
        self.assertEqual(self._flags(["scripts/verify_repo.sh"]), {"PLUGINS": "1"})

    def test_a_band_is_touched_by_its_own_package_the_gate_or_an_unreadable_diff(self):
        for changed, bands in (
            (["integrations/opencode-quota/src/index.ts"], ("1", "0")),
            (["integrations/opencode-cache/README.md"], ("0", "1")),
            (["integrations/opencode-guard/x.json"], ("0", "0")),
            (["quenching/tests/fixtures/hooks/cases.json"], ("0", "0")),
            (["scripts/verify_repo.sh"], ("1", "1")),
        ):
            self._flags(changed)
            self.assertEqual(self.bands, bands, changed)
        self._flags([], unreadable=True)
        self.assertEqual(self.bands, ("1", "1"))

    def test_the_price_table_runs_the_cache_band_that_compares_it(self):
        flags = self._flags(["quenching/assets/bin/quenching/session/pricing.json"])
        self.assertEqual((flags, self.bands), ({"PLUGINS": "1"}, ("0", "1")))

    def test_the_hooks_corpus_runs_the_plugins_because_the_opencode_guard_reads_it(self):
        flags = self._flags(["quenching/tests/fixtures/hooks/cases.json"])
        self.assertEqual(flags, {"PLUGINS": "1"})

    def test_the_skip_is_reachable_only_from_the_affected_scope(self):
        self.assertIn("RUN_INTEGRATIONS=1\n", self.TEXT)
        self.assertLess(self.TEXT.index("RUN_INTEGRATIONS=1"), self.TEXT.index("if [ \"$TEST_SCOPE\" = affected ]; then"))
        self.assertEqual(self.TEXT.count("RUN_INTEGRATIONS=0"), 1)
        self.assertGreater(self.TEXT.index("RUN_INTEGRATIONS=0"), self.TEXT.index("if [ \"$TEST_SCOPE\" = affected ]; then"))
        self.assertIn("SKIPPED: %s", self.TEXT)
        self.assertNotIn("RUN_SITE", self.TEXT)


class TheGateRunsTheStaticFunctionalModesTheCiRuns(unittest.TestCase):
    """A static-guard violation the CI `functional` job refuses must fail the local gate too."""

    def test_every_functional_checks_mode_in_ci_is_a_top_level_run_check(self):
        ci = (SCRIPT.parent.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        modes = set(re.findall(r"functional-checks\.sh (--[a-z]+)", ci))
        self.assertTrue(modes, "ci.yml no longer runs functional-checks.sh in any mode")
        text = SCRIPT.read_text(encoding="utf-8")
        for mode in sorted(modes):
            # Unindented: no scope branch or tool probe may skip it.
            command = re.escape("quenching/assets/checks/functional-checks.sh " + mode)
            step = re.search(r'^run_check "[^"]+" \\\n\s+"\$BASH" ' + command + "$", text, re.M)
            self.assertIsNotNone(step, f"verify_repo.sh does not run functional-checks.sh {mode} as the CI does")


class TheGateChecksTheOpencodePackages(unittest.TestCase):
    """The CI installs the three packages and fails on what it cannot check; a laptop says why it skips."""

    TEXT = SCRIPT.read_text(encoding="utf-8")

    def _gate(self, ci, quota=1, cache=1, install_fails=False, broken="", old_node=False, run=1, stale="", installed=()):
        marker = "quenching/assets/checks/functional-checks.sh --selftest\n"
        start = self.TEXT.index(marker) + len(marker)
        block = self.TEXT[start:self.TEXT.index("# Surface-load checks spawn billed", start)]
        # A fake `npm` and `node`: `npm ci` creates node_modules, and `broken` names a failing call.
        # A fake `python3` stands for the stale-install comparison: `stale` names the stale package.
        fakes = f"""
run_check() {{ shift; "$@" || printf 'FAILED %s\\n' "$*"; }}
record_failure() {{ printf 'FAILED %s\\n' "$1"; }}
python3() {{ [ "$3" != "integrations/{stale}" ] || {{ printf 'stale\\n'; return 1; }}; }}
skip_step() {{ printf 'SKIPPED %s\\n' "$1"; }}
npm() {{
  printf 'npm %s\\n' "$*"
  if [ "$1" = ci ]; then [ {int(install_fails)} = 0 ] && mkdir -p "$3/node_modules"; return; fi
  [ "$2 $3 ${{4:-}}" != "{broken}" ] && [ "$2 $3" != "{broken}" ]
}}
node() {{ [ {int(old_node)} = 0 ]; }}
bash() {{ printf 'quota checks\\n'; }}
RUN_INTEGRATIONS={run}; QUOTA_TOUCHED={quota}; CACHE_TOUCHED={cache}; INTEGRATIONS_SKIP_REASON=untouched
CI={"true" if ci else ""}
"""
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("quota", "cache", "guard"):
                package = pathlib.Path(tmp, "integrations", f"opencode-{name}")
                package.mkdir(parents=True)
                if name in installed:
                    (package / "node_modules").mkdir()
            done = subprocess.run([_tools.bash(), "-c", fakes + block], cwd=tmp, capture_output=True,
                                  text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def _failures(self, lines):
        return [line for line in lines if line.startswith("FAILED")]

    def test_the_ci_installs_typechecks_and_checks_every_package(self):
        lines = self._gate(ci=True)
        for name in ("quota", "cache", "guard"):
            package = f"integrations/opencode-{name}"
            self.assertIn(f"npm ci --prefix {package} --no-audit --no-fund", lines)
            self.assertIn(f"npm --prefix {package} run build", lines)
        self.assertIn("quota checks", lines)
        self.assertIn("npm --prefix integrations/opencode-cache test", lines)
        self.assertEqual(self._failures(lines), [])

    def test_a_type_error_or_a_failing_check_in_a_band_is_red(self):
        for broken in ("integrations/opencode-quota run build", "integrations/opencode-cache run build",
                       "integrations/opencode-cache test"):
            self.assertEqual(self._failures(self._gate(ci=True, broken=broken)), [f"FAILED npm --prefix {broken}"])

    def test_on_ci_what_cannot_run_fails(self):
        failures = self._failures(self._gate(ci=True, install_fails=True))
        for name in ("quota", "cache", "guard"):
            self.assertIn(f"FAILED opencode-{name} typecheck", failures)
        failures = self._failures(self._gate(ci=True, old_node=True))
        self.assertEqual(failures, ["FAILED opencode-quota checks", "FAILED opencode-cache checks"])

    def test_an_untouched_band_installs_nothing_and_keeps_its_checks(self):
        lines = self._gate(ci=True, quota=0, cache=0)
        self.assertEqual([line for line in lines if line.startswith("npm ci")],
                         ["npm ci --prefix integrations/opencode-guard --no-audit --no-fund"])
        self.assertIn("SKIPPED opencode-quota typecheck", lines)
        self.assertIn("SKIPPED opencode-cache typecheck", lines)
        self.assertIn("quota checks", lines)
        self.assertIn("npm --prefix integrations/opencode-cache test", lines)
        self.assertEqual(self._failures(lines), [])

    def test_a_local_checkout_skips_and_installs_nothing(self):
        lines = self._gate(ci=False, old_node=True)
        self.assertEqual([line for line in lines if not line.startswith("SKIPPED")], [])
        self.assertIn("SKIPPED opencode-guard tests", lines)

    def test_a_stale_install_is_a_named_failure_and_its_step_does_not_run(self):
        for name, steps in (("quota", ["typecheck"]), ("cache", ["typecheck"]), ("guard", ["typecheck", "tests"])):
            package = f"integrations/opencode-{name}"
            for ci in (False, True):
                lines = self._gate(ci=ci, stale=f"opencode-{name}", installed=("quota", "cache", "guard"))
                self.assertEqual(self._failures(lines),
                                 [f"FAILED opencode-{name} {step} (stale node_modules)" for step in steps])
                self.assertNotIn(f"npm --prefix {package} run build", lines)
                if name == "guard":
                    self.assertNotIn(f"npm --prefix {package} test", lines)
                else:  # the node-only checks still run
                    self.assertIn("quota checks", lines)
                    self.assertIn("npm --prefix integrations/opencode-cache test", lines)

    def test_a_step_the_affected_scope_skips_stays_skipped_over_a_stale_install(self):
        lines = self._gate(ci=False, run=0, stale="opencode-guard", installed=("guard",))
        self.assertEqual([line for line in lines if not line.startswith("SKIPPED")], [])

    def test_a_missing_node_modules_keeps_the_answer_it_had(self):
        local = self._gate(ci=False, old_node=True, stale="opencode-guard")
        self.assertEqual([line for line in local if not line.startswith("SKIPPED")], [])
        failures = self._failures(self._gate(ci=True, install_fails=True, stale="opencode-guard"))
        self.assertIn("FAILED opencode-guard typecheck", failures)
        self.assertFalse([line for line in failures if "stale" in line])

    def test_the_affected_scope_may_skip_them_all(self):
        lines = self._gate(ci=True, run=0)
        self.assertEqual([line for line in lines if not line.startswith("SKIPPED")], [])


if __name__ == "__main__":
    unittest.main()
