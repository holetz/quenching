"""`scripts/hooks/guard-test-scope.py` — this repository's warn on a wider test range than needed."""

import json
import pathlib
import subprocess
import sys
import unittest

import _paths  # noqa: F401  (temp root and git isolation)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
HANDLER = REPO_ROOT / "scripts" / "hooks" / "guard-test-scope.py"


def run(command):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    done = subprocess.run([sys.executable, "-I", str(HANDLER)], input=payload,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


class TestScope(unittest.TestCase):
    def assertWarned(self, text, *commands):
        for command in commands:
            with self.subTest(command=command):
                out = run(command)
                self.assertIn(text, out.get("systemMessage", ""))
                self.assertNotIn("permissionDecision", out["hookSpecificOutput"])

    def assertSilent(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual({}, run(command))

    def test_a_gate_run_is_left_to_the_shipped_hook(self):
        self.assertSilent("bash scripts/verify_repo.sh",
                          "QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh")

    def test_pytest_without_a_target_is_warned(self):
        self.assertWarned("whole suite", "pytest", "python3 -m pytest -q", "uv run pytest -n auto",
                          ".venv/bin/pytest -m integration 2>&1")

    def test_a_targeted_pytest_or_a_mention_is_silent(self):
        self.assertSilent("pytest quenching/tests/test_suite.py", "python3 -m pytest -k scope",
                          "pytest --lf", "pytest -n 4 quenching/tests", "pip install pytest",
                          "grep -r pytest docs", "git commit -m 'Run pytest'",
                          "python3 -m scripts.toolchain.test --affected")


if __name__ == "__main__":
    unittest.main()
