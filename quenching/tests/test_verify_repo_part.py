"""`QUENCHING_GATE_PART` in `scripts/verify_repo.sh`: one part of the suite, the other steps once.

The blocks are cut out of the real script between their markers and run in bash; a marker that
disappears fails the test instead of letting it pass empty.
"""

import _paths  # noqa: F401
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _tools import WINDOWS, bash  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
TEXT = (REPO_ROOT / "scripts" / "verify_repo.sh").read_text(encoding="utf-8")
BASH = bash()
ALL = "quenching/tests/test_verify_repo_part.py quenching/tests/test_toolchain_shard.py"


def _block(start: str, end: str) -> str:
    assert start in TEXT and end in TEXT, f"{start!r} or {end!r} moved in verify_repo.sh"
    return TEXT[TEXT.index(start) : TEXT.index(end)]


@unittest.skipIf(WINDOWS, "the parts run on the Linux runner's bash")
class TheGatePart(unittest.TestCase):
    def bash(self, script: str) -> subprocess.CompletedProcess:
        head = f'set -Eeuo pipefail\npython3() {{ "{sys.executable}" "$@"; }}\n'
        return subprocess.run([BASH, "-c", head + script], cwd=REPO_ROOT, capture_output=True,
                              text=True, check=False)

    def split(self, part: str, targets: str = ALL, coverage: int = 0, manifest: str = "",
              skip: str = "", measured: str = ""):
        done = self.bash(
            f'GATE_PART="{part}"\nGATE_PART_MANIFEST="{manifest}"\nWITH_COVERAGE={coverage}\n'
            f'GATE_PART_COVERAGE="{measured}"\n'
            f'SUITE_SKIP="{skip}"\nTARGETS=({targets})\n'
            + _block("# Split the selection", "# end split")
            + 'printf "T=%s\\n" "${TARGETS[*]-}"\nprintf "S=%s\\n" "$SUITE_SKIP"\n'
        )
        self.assertEqual(0, done.returncode, done.stderr)
        lines = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line[:2])
        return lines["T"].split(), lines["S"]

    def test_without_a_part_the_selection_is_untouched(self):
        self.assertEqual((ALL.split(), ""), self.split(""))

    def test_the_two_parts_add_up_to_the_selection_and_write_the_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "m.json")
            first, _ = self.split("1/2", manifest=str(path))
            self.assertEqual(first, json.loads(path.read_text(encoding="utf-8"))["files"])
        second, _ = self.split("2/2")
        self.assertEqual(sorted(ALL.split()), sorted(first + second))

    def test_a_part_with_no_file_skips_the_suite(self):
        one = "quenching/tests/test_toolchain_shard.py"
        results = [self.split(part, targets=one) for part in ("1/2", "2/2")]
        self.assertEqual([[], [one]], sorted(targets for targets, _ in results))
        self.assertIn("holds no test file", next(skip for targets, skip in results if not targets))

    def test_a_skipped_selection_stays_skipped(self):
        self.assertEqual(([], "no test"), self.split("1/2", targets="", skip="no test"))

    def test_a_measured_run_stays_whole_in_part_one(self):
        first, _ = self.split("1/2", coverage=1)
        second, _ = self.split("2/2", coverage=1)
        self.assertEqual((sorted(ALL.split()), []), (first, second))

    def test_a_measured_run_is_split_when_the_part_hands_its_data_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = pathlib.Path(tmp, "coverage.part")
            data.write_bytes(b"of an earlier run")
            manifest = pathlib.Path(tmp, "m.json")
            shares = [self.split(f"{part}/2", targets="quenching/tests", coverage=1,
                                 manifest=str(manifest), measured=str(data))[0] for part in (1, 2)]
            self.assertFalse(data.exists())
            selection = json.loads(manifest.read_text(encoding="utf-8"))["selection"]
        self.assertTrue(all(shares))
        self.assertEqual(selection, sorted(shares[0] + shares[1]))

    def test_coverage_of_a_part_without_a_part_a_manifest_or_the_full_scope_is_refused(self):
        for part, manifest, coverage in (("", "m", 1), ("1/2", "", 1), ("1/2", "m", 0)):
            done = self.bash(
                f'GATE_PART="{part}"\nGATE_PART_MANIFEST="{manifest}"\nWITH_COVERAGE={coverage}\n'
                'GATE_PART_COVERAGE=c\nSUITE_SKIP=""\nTARGETS=()\n'
                + _block("# Split the selection", "# end split"))
            self.assertEqual(2, done.returncode, (part, manifest, coverage))
            self.assertIn("QUENCHING_GATE_PART_COVERAGE needs", done.stderr)

    def measured_suite(self, skip: str = "") -> str:
        done = self.bash(
            'FAILED_STEPS=()\nrecord_failure() { FAILED_STEPS+=("$1"); }\n'
            'run_check() { printf "RAN %s\\n" "$*"; }\npytest_args=(a.py --cov-report=)\n'
            'GATE_PART_MANIFEST=m\nGATE_PART_COVERAGE=c\nCOVERAGE_FILE=d\n'
            f'SUITE_SKIP="{skip}"\nif false; then :\n'
            + _block("# suite of a measured part", "# end suite of a measured part")
            + 'fi\nprintf "F=%s\\n" "${FAILED_STEPS[*]-}"\n')
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stdout

    def test_a_measured_part_seals_its_data_and_leaves_the_floor(self):
        out = self.measured_suite()
        self.assertIn("RAN unit tests (randomized order, parallel, measured) uv run", out)
        self.assertIn("shard seal --manifest m --data d --coverage c\n", out)
        self.assertIn("==> coverage floor\nDEFERRED:", out)
        self.assertNotIn("ratchet", out)
        self.assertTrue(out.endswith("F=\n"))

    def test_a_measured_part_with_no_test_file_fails(self):
        out = self.measured_suite(skip="part 2/2 holds no test file")
        self.assertNotIn("RAN", out)
        self.assertTrue(out.endswith("F=unit tests\n"))

    def test_a_hand_off_is_never_printed_as_a_skip(self):
        # `ci_proof` hands every `SKIPPED:` step to the release, which must then run it.
        self.assertIn("==> other steps\nDEFERRED:", self.other_steps("2/2").stdout)
        for line in TEXT.splitlines():
            if "part 1 " in line and "printf" in line:
                self.assertNotIn("SKIPPED", line)

    def other_steps(self, part: str, failed: str = "") -> subprocess.CompletedProcess:
        return self.bash(f'GATE_PART="{part}"\nFAILED_STEPS=({failed})\n'
                         + _block("# The steps that are not pytest", "# end part")
                         + "echo REACHED\n")

    def test_the_other_steps_run_in_part_one_and_in_a_whole_gate(self):
        for part in ("", "1/2"):
            self.assertIn("REACHED", self.other_steps(part).stdout)

    def test_part_two_stops_after_pytest_and_keeps_a_red(self):
        done = self.other_steps("2/2")
        self.assertEqual(0, done.returncode)
        self.assertNotIn("REACHED", done.stdout)
        done = self.other_steps("2/2", failed="pytest")
        self.assertEqual(1, done.returncode)
        self.assertNotIn("REACHED", done.stdout)

    def test_a_gate_started_by_a_test_inherits_no_part(self):
        self.assertIn("unset QUENCHING_GATE_PART QUENCHING_GATE_PART_MANIFEST "
                      "QUENCHING_GATE_PART_COVERAGE\n", TEXT)

    def test_a_part_records_no_proof_for_a_merge(self):
        self.assertIn('if [ -n "$GATE_PART" ]; then scope=part; fi', TEXT)


if __name__ == "__main__":
    unittest.main()
