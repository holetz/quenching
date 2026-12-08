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

    def test_the_full_gate_is_warned(self):
        self.assertWarned("full gate", "bash scripts/verify_repo.sh",
                          "cd . && ./scripts/verify_repo.sh 2>&1 | tail",
                          "QUENCHING_FULL_GATE=1 timeout 900 bash scripts/verify_repo.sh")

    def test_a_scoped_gate_or_a_mention_is_silent(self):
        self.assertSilent("QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh",
                          "env QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh",
                          "export QUENCHING_TEST_SCOPE=affected; bash scripts/verify_repo.sh",
                          "cat scripts/verify_repo.sh", "bash -n scripts/verify_repo.sh",
                          "echo 'bash scripts/verify_repo.sh'")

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
