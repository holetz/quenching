"""The light gate runs in parts, and the one `Gate light` check is red unless all of them passed."""

from __future__ import annotations

import _paths  # noqa: F401
import os
import pathlib
import re
import shutil
import subprocess
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
TEXT = (REPO_ROOT / ".github" / "workflows" / "ci-develop.yml").read_text(encoding="utf-8")


def _job(name: str) -> str:
    return re.search(rf"(?ms)^  {name}:\n(.*?)(?=^  \S|\Z)", TEXT.split("\njobs:\n")[1]).group(1)


class TheParts(unittest.TestCase):
    def test_only_the_final_job_is_named_gate_light(self):
        self.assertEqual(["Gate light"], [name for name in re.findall(r"(?m)^    name: (.+)$", TEXT)
                                          if name.startswith("Gate light")])
        self.assertIn("    name: Gate light\n", _job("gate-light"))

    def test_the_final_job_runs_whatever_happened_to_the_parts(self):
        job = _job("gate-light")
        self.assertIn("    needs: suite\n", job)
        self.assertIn("    if: always()\n", job)
        self.assertIn('run: test "$SUITE" = success', job)
        self.assertIn("SUITE: ${{ needs.suite.result }}", job)
        self.assertIn('scripts.toolchain.shard check "$PART_1" "$PART_2"', job)

    @unittest.skipIf(os.name == "nt", "the step runs on the Linux runner's bash")
    def test_any_result_but_success_is_red(self):
        for result, code in (("success", 0), ("failure", 1), ("cancelled", 1), ("skipped", 1),
                             ("", 1)):
            done = subprocess.run([shutil.which("bash"), "-e", "-c", 'test "$SUITE" = success'],
                                  env={**os.environ, "SUITE": result}, check=False)
            self.assertEqual(code, done.returncode, result)

    def test_every_part_of_the_matrix_is_told_its_share_and_publishes_it(self):
        job = _job("suite")
        self.assertIn("part: [1, 2]", job)
        self.assertIn("fail-fast: false", job)
        self.assertIn("QUENCHING_GATE_PART: ${{ matrix.part }}/2", job)
        self.assertIn("PYTEST_RANDOMLY_SEED: ${{ github.run_id }}", job)
        for part in (1, 2):
            self.assertIn(f"part_{part}: ${{{{ steps.manifest.outputs.part_{part} }}}}", job)

    def test_the_steps_outside_pytest_run_once(self):
        steps = re.split(r"(?m)^      - ", _job("suite"))
        for name in ("Ruff (E, F)", "Static guard (selfcheck)"):
            step = next(step for step in steps if step.startswith(f"name: {name}\n"))
            self.assertIn("if: matrix.part == 1", step)


if __name__ == "__main__":
    unittest.main()
