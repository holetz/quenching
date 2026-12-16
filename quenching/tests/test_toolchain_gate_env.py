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
    """The site and plugin steps are fixed cost; only the affected scope may skip them, and says so."""

    TEXT = SCRIPT.read_text(encoding="utf-8")

    def _flags(self, changed, unreadable=False):
        start = self.TEXT.index("import json, sys\ndoc = json.load(sys.stdin)\nsite = ")
        end = self.TEXT.index("')\"; then", start)
        code = self.TEXT[start:end]
        run = subprocess.run([sys.executable, "-c", code], input=json.dumps({"changed": changed, "diffUnreadable": unreadable}),
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return dict(line.split("\t") for line in run.stdout.splitlines())

    def test_a_diff_in_the_git_module_skips_the_site_and_the_plugins(self):
        flags = self._flags(["quenching/assets/bin/quenching/git/audit.py"])
        self.assertEqual(flags, {"SITE": "0", "PLUGINS": "0"})

    def test_an_unreadable_diff_keeps_the_site_and_the_plugins(self):
        self.assertEqual(self._flags([], unreadable=True), {"SITE": "1", "PLUGINS": "1"})
        self.assertEqual(self._flags([]), {"SITE": "0", "PLUGINS": "0"})

    def test_docs_and_skills_run_the_site_but_not_the_plugins(self):
        for path in ("docs/index.md", "quenching/skills/quenching-align/SKILL.md", "quenching/references/align/convergence.md", "zensical.toml"):
            self.assertEqual(self._flags([path]), {"SITE": "1", "PLUGINS": "0"}, path)

    def test_integrations_run_the_plugins_and_the_gate_itself_runs_everything(self):
        self.assertEqual(self._flags(["integrations/claude-cache/x.json"]), {"SITE": "0", "PLUGINS": "1"})
        self.assertEqual(self._flags(["scripts/verify_repo.sh"]), {"SITE": "1", "PLUGINS": "1"})

    def test_the_hooks_corpus_runs_the_plugins_because_the_opencode_guard_reads_it(self):
        flags = self._flags(["quenching/tests/fixtures/hooks/cases.json"])
        self.assertEqual(flags, {"SITE": "0", "PLUGINS": "1"})

    def test_the_skip_is_reachable_only_from_the_affected_scope(self):
        self.assertIn("RUN_SITE=1\nRUN_INTEGRATIONS=1\n", self.TEXT)
        self.assertLess(self.TEXT.index("RUN_SITE=1"), self.TEXT.index("if [ \"$TEST_SCOPE\" = affected ]; then"))
        self.assertEqual(self.TEXT.count("RUN_SITE=0"), 1)
        self.assertGreater(self.TEXT.index("RUN_SITE=0"), self.TEXT.index("if [ \"$TEST_SCOPE\" = affected ]; then"))
        self.assertIn("SKIPPED: %s", self.TEXT)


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


class TheGateTestsTheHud(unittest.TestCase):
    """hud.test.ts runs in the local gate and in the CI, which has node but no `claude`."""

    TEXT = SCRIPT.read_text(encoding="utf-8")

    def test_the_host_runs_the_hud_tests_where_claude_is_present(self):
        self.assertIn("claude plugin test integrations/claude-hud", self.TEXT)

    def test_node_runs_the_hud_tests_outside_the_claude_probe(self):
        command = "node --experimental-strip-types integrations/claude-hud/tests/hud.check.mjs"
        self.assertIn(command, self.TEXT)
        start = self.TEXT.index("# The same hud.test.ts runs under plain `node`")
        block = self.TEXT[start:self.TEXT.index("\nfi\n", start)]
        self.assertIn(command, block)
        self.assertNotIn("command -v claude", block)

    def test_ci_fails_the_hud_step_instead_of_skipping_it(self):
        start = self.TEXT.index("# The same hud.test.ts runs under plain `node`")
        block = self.TEXT[start:self.TEXT.index("\nfi\n", start)]
        ci_branch = block[block.index('elif [ -n "${CI:-}" ]; then'):block.index("\nelse\n")]
        self.assertIn('run_check "quenching-hud tests (node)"', ci_branch)
        self.assertIn("exit 1", ci_branch)


class TheGateTestsThePureCacheAndVitrineTests(unittest.TestCase):
    """The cache's and the vitrine's pure tests run under node in the gate and in the CI, which has no `claude`."""

    TEXT = SCRIPT.read_text(encoding="utf-8")
    BANDS = {
        "cache": "# The pure tests of the cache",
        "vitrine": "# The pure tests of the vitrine",
    }

    def _block(self, band):
        start = self.TEXT.index(self.BANDS[band])
        return self.TEXT[start:self.TEXT.index("\nfi\n", start)]

    def test_node_runs_each_runner_outside_the_claude_probe(self):
        for band in self.BANDS:
            with self.subTest(band=band):
                command = f"node --experimental-strip-types integrations/claude-{band}/tests/{band}.check.mjs"
                block = self._block(band)
                self.assertIn(command, block)
                self.assertNotIn("command -v claude", block)

    def test_ci_fails_each_step_instead_of_skipping_it(self):
        for band in self.BANDS:
            with self.subTest(band=band):
                block = self._block(band)
                ci_branch = block[block.index('elif [ -n "${CI:-}" ]; then'):block.index("\nelse\n")]
                self.assertIn(f'run_check "quenching-{band} tests (node)"', ci_branch)
                self.assertIn("exit 1", ci_branch)

    def test_the_affected_scope_may_skip_each_step(self):
        for band in self.BANDS:
            with self.subTest(band=band):
                self.assertIn(f'skip_step "quenching-{band} tests (node)" "$INTEGRATIONS_SKIP_REASON"', self._block(band))


class TheGateTypechecksTheOpencodeVitrine(unittest.TestCase):
    """The affected scope may skip the typecheck, as the steps beside it; the full gate runs it."""

    TEXT = SCRIPT.read_text(encoding="utf-8")

    def _run_block(self, run_integrations, installed=True):
        start = self.TEXT.index("# The OpenCode vitrine is TypeScript")
        block = self.TEXT[start:self.TEXT.index("# The warnings bench", start)]
        with tempfile.TemporaryDirectory() as tmp:
            if installed:
                pathlib.Path(tmp, "integrations", "opencode-vitrine", "node_modules").mkdir(parents=True)
            program = (
                'set -Eeuo pipefail\nnpx() { :; }\n'
                'run_check() { echo "RUN $*"; }\nskip_step() { echo "SKIP $1: $2"; }\n'
                f'RUN_INTEGRATIONS={run_integrations}\nINTEGRATIONS_SKIP_REASON="no integrations/"\n{block}'
            )
            run = subprocess.run([_tools.bash(), "-c", program], cwd=tmp, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def test_the_affected_scope_skips_it_with_the_reason_of_the_steps_beside_it(self):
        self.assertEqual(self._run_block(0), "SKIP opencode-vitrine typecheck: no integrations/\n")

    def test_the_full_gate_and_a_diff_in_integrations_run_it(self):
        self.assertEqual(self._run_block(1), "RUN opencode-vitrine typecheck npx --prefix integrations/opencode-vitrine "
                                             "tsc --noEmit -p integrations/opencode-vitrine\n")

    def test_without_node_modules_the_full_gate_says_so(self):
        self.assertIn("SKIPPED: integrations/opencode-vitrine/node_modules is absent", self._run_block(1, installed=False))


class TheGateTestsTheOpencodeGuard(unittest.TestCase):
    """quenching-guard is typechecked and runs the shared hooks corpus in the gate, and the CI installs it."""

    TEXT = SCRIPT.read_text(encoding="utf-8")

    def _block(self):
        start = self.TEXT.index("# quenching-guard applies the hook rules inside OpenCode")
        return self.TEXT[start:self.TEXT.index("\nfi\n", start)]

    def test_the_block_typechecks_and_tests_the_package(self):
        block = self._block()
        self.assertIn('run_check "opencode-guard typecheck"', block)
        self.assertIn("npm --prefix integrations/opencode-guard run build", block)
        self.assertIn('run_check "opencode-guard tests"', block)
        self.assertIn("npm --prefix integrations/opencode-guard test", block)

    def test_the_affected_scope_may_skip_it_and_a_local_checkout_says_why(self):
        block = self._block()
        self.assertIn('if [ "$RUN_INTEGRATIONS" = 0 ]; then', block)
        self.assertIn('skip_step "opencode-guard typecheck and tests"', block)

    def test_the_ci_installs_the_package_instead_of_skipping_it(self):
        block = self._block()
        install = block[block.index('[ -n "${CI:-}" ]'):block.index("\n  fi\n")]
        self.assertIn('run_check "opencode-guard install"', install)
        self.assertIn("npm ci --prefix integrations/opencode-guard", install)
        self.assertLess(block.index("npm ci"), block.index("run build"))


if __name__ == "__main__":
    unittest.main()
