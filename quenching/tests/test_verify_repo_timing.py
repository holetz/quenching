"""The gate says how long each step took and where the pytest time goes.

`run_check` is cut out of the real `scripts/verify_repo.sh` and run in bash, so the test never drifts
from the script it guards; a marker that disappears fails the test instead of passing empty.
"""

import _paths  # noqa: F401
import pathlib
import re
import subprocess
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _tools import bash  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "scripts" / "verify_repo.sh"
TEXT = SCRIPT.read_text(encoding="utf-8")
BASH = bash()


def _function(name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", TEXT, re.S | re.M)
    assert match, f"{name} moved in verify_repo.sh"
    return match.group(0)


def _run_check_function() -> str:
    return "FAILED_STEPS=()\n" + _function("record_failure") + _function("run_check")


class RunCheckTiming(unittest.TestCase):
    def run_step(self, *step):
        script = "GATE_STEP_TIMES=()\n" + _run_check_function() + (
            'run_check "my step" ' + " ".join(step) + '\nrc=$?\n'
            'printf "rc=%s times=%s failed=%s\\n" "$rc" "${GATE_STEP_TIMES[*]}" "${FAILED_STEPS[*]}"\n'
        )
        return subprocess.run([BASH, "-c", script], capture_output=True, text=True, check=False)

    def test_passing_step_prints_its_seconds(self):
        out = self.run_step("true")
        self.assertRegex(out.stdout, r"<== my step: \d+s")
        self.assertIn("rc=0 times=my step", out.stdout)

    def test_failing_step_still_prints_seconds_and_keeps_the_failure(self):
        out = self.run_step("false")
        self.assertRegex(out.stdout, r"<== my step: \d+s")
        # The gate runs every step: a failure is recorded, not returned, so the next step still runs.
        self.assertIn("rc=0", out.stdout)
        self.assertIn("failed=my step", out.stdout)
        self.assertIn("FAILED: my step", out.stderr)


class GateScript(unittest.TestCase):
    def test_exit_trap_prints_the_slowest_steps(self):
        match = re.search(r"^finish_gate\(\) \{\n.*?^\}\n", TEXT, re.S | re.M)
        self.assertIsNotNone(match)
        self.assertIn("slowest steps", match.group(0))

    def test_pytest_reports_durations(self):
        self.assertIn("--durations=15", TEXT)


if __name__ == "__main__":
    unittest.main()
