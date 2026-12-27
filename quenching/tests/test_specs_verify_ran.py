"""`cq specs verify-ran`: a test run that executed no test does not pass the `verify:` chain."""
import pathlib
import shutil
import subprocess
import sys
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs.parse.run_counts import RunCounts

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"

# One line of real output per case, as each runner printed it.
NOTHING_RAN = {
    "pytest all skipped": "============================== 1 skipped in 0.04s ==============================",
    "pytest -q all skipped": "1 skipped in 0.01s",
    "pytest all deselected": "============================ 1 deselected in 0.03s =============================",
    "pytest nothing collected": "============================ no tests ran in 0.02s =============================",
    "unittest nothing": "Ran 0 tests in 0.000s\n\nNO TESTS RAN",
    "unittest all skipped": "Ran 1 test in 0.000s\n\nOK (skipped=1)",
    "jest all skipped": "Tests:       1 skipped, 1 total",
    "jest no test file": "No tests found, exiting with code 0",
    "vitest all skipped": "      Tests  1 skipped (1)",
    "vitest empty file": "      Tests  no tests",
    "vitest no test file": "No test files found, exiting with code 0",
    "node tap": "# tests 1\n# suites 0\n# pass 0\n# fail 0\n# cancelled 0\n# skipped 1",
    "node spec": "ℹ tests 1\nℹ suites 0\nℹ pass 0\nℹ fail 0\nℹ cancelled 0\nℹ skipped 1",
    "go no test matches": "ok  \texample.com/x/a\t0.004s [no tests to run]",
    "go no test file": "?   \texample.com/x/b\t[no test files]",
    "cargo all ignored": "test result: ok. 0 passed; 0 failed; 1 ignored; 0 measured; 0 filtered "
                         "out; finished in 0.00s",
    "dotnet all skipped": "Skipped! - Failed:     0, Passed:     0, Skipped:     1, Total:     1, "
                          "Duration: 1 ms - x.dll (net9.0)",
    "dotnet terminal logger": "Test summary: total: 1, failed: 0, succeeded: 0, \x1b[33;1mskipped: "
                              "1\x1b[m, duration: 2.6s",
    "dotnet no match": "No test matches the given testcase filter `Name=Nope` in /x/x.dll",
    "maven nothing": "[INFO] No tests to run.",
    "maven all skipped": "[WARNING] Tests run: 1, Failures: 0, Errors: 0, Skipped: 1",
    "phpunit nothing": "No tests executed!",
    "phpunit all skipped": "Tests: 1, Assertions: 0, Skipped: 1.",
}

SOMETHING_RAN = {
    "pytest": "=================== 2 passed, 1 skipped in 0.10s ===================",
    "pytest xfail": "1 xfailed in 0.01s",
    "unittest": "Ran 3 tests in 0.001s\n\nOK (skipped=2)",
    "jest": "Tests:       1 skipped, 1 todo, 1 passed, 3 total",
    "vitest": "      Tests  1 passed | 1 expected fail | 1 skipped | 1 todo (4)",
    "node": "ℹ tests 2\nℹ pass 1\nℹ fail 0",
    "go": "ok  \texample.com/x/c\t0.003s",
    "go beside empty packages": "?   \tx/b\t[no test files]\nok  \tx/c\t(cached)",
    "cargo, one empty binary beside": "test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; "
                                      "0 filtered out; finished in 0.00s\ntest result: ok. 2 "
                                      "passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; "
                                      "finished in 0.00s",
    "dotnet": "Passed!  - Failed:     0, Passed:     3, Skipped:     0, Total:     3, Duration: 1 ms",
    "maven": "[INFO] Tests run: 3, Failures: 0, Errors: 0, Skipped: 1",
    "phpunit": "OK (3 tests, 3 assertions)",
    "one run skipped, another not": "1 skipped in 0.01s\nTests:       1 passed, 1 total",
}

NO_COUNT = ["", "All checks passed!", "3 files would be left unchanged",
            "3 tests collected in 0.01s", "OK", "1 warning in 0.5s"]


def read(text: str) -> RunCounts:
    counts = RunCounts()
    for line in text.split("\n"):
        counts.feed(line + "\n")
    return counts


def run_filter(data: bytes) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CQ), "specs", "verify-ran"], input=data,
                          capture_output=True, timeout=60)


class Reader(unittest.TestCase):
    def test_a_run_with_no_executed_test_is_seen_as_zero(self):
        for name, text in NOTHING_RAN.items():
            with self.subTest(name):
                counts = read(text)
                self.assertEqual((counts.seen, counts.executed), (True, 0))

    def test_a_run_with_an_executed_test_is_counted(self):
        for name, text in SOMETHING_RAN.items():
            with self.subTest(name):
                self.assertGreater(read(text).executed, 0)

    def test_output_with_no_runner_summary_says_nothing(self):
        for text in NO_COUNT:
            with self.subTest(text):
                self.assertFalse(read(text).seen)


class Filter(unittest.TestCase):
    def test_the_input_goes_on_untouched_and_a_zero_run_is_refused(self):
        data = b"\x1b[1m\xff raw\r\n1 skipped in 0.01s\nno newline"
        done = run_filter(data)
        self.assertEqual((done.returncode, done.stdout), (1, data))
        self.assertIn(b"Leave it unchecked", done.stderr)

    def test_an_executed_run_and_an_output_with_no_count_pass_in_silence(self):
        for data in (b"2 passed in 0.01s\n", b"lint: nothing to say\n"):
            done = run_filter(data)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, data, b""))

    def test_the_commands_exit_is_kept_and_its_marker_taken_out(self):
        done = run_filter(b"============ no tests ran in 0.02s ============\ncq-verify-exit:5\n")
        self.assertEqual((done.returncode, done.stderr), (5, b""))
        self.assertNotIn(b"cq-verify-exit", done.stdout)
        done = run_filter(b"cut short cq-verify-exit:2\n")
        self.assertEqual((done.returncode, done.stdout), (2, b"cut short "))


@unittest.skipUnless(shutil.which("bash"), "the chain is a bash command")
class Chain(unittest.TestCase):
    def chain(self, verify: str) -> subprocess.CompletedProcess:
        script = (f'set -o pipefail && (\n( {verify}\n); echo "cq-verify-exit:$?"\n) 2>&1 '
                  f'| "{sys.executable}" "{CQ}" specs verify-ran && echo COMMITTED')
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)

    def test_a_red_verify_keeps_its_exit_code(self):
        for verify in ("exit 3", "echo '1 skipped in 0.01s'; false | true; exit 3"):
            done = self.chain(verify)
            self.assertEqual(done.returncode, 3)
            self.assertNotIn("COMMITTED", done.stdout)

    def test_an_all_skipped_verify_does_not_reach_the_next_step(self):
        done = self.chain("echo '1 skipped in 0.01s' >&2")
        self.assertEqual(done.returncode, 1)
        self.assertNotIn("COMMITTED", done.stdout)

    def test_a_green_verify_reaches_it(self):
        done = self.chain("true && echo '1 passed in 0.01s'")
        self.assertEqual(done.returncode, 0)
        self.assertIn("COMMITTED", done.stdout)


if __name__ == "__main__":
    unittest.main()
