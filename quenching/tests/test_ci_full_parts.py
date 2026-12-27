"""The full gate runs in parts, and no `Gate (Python …)` check is green unless all of them passed.

The steps of the summing jobs are cut out of `ci.yml` and run in bash with each result, manifest and
coverage file a part can leave.
"""

from __future__ import annotations

import _paths  # noqa: F401
import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import shard  # noqa: E402

TEXT = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
# The matrix, the job that sums it and its Python.
GATES = (("suite", "gate", "3.13"), ("suite-floor", "gate-floor", "3.11"))
SUCCESS = "Every part ended in success"
ADD_UP = "The parts add up to the whole suite"
FLOOR = "Coverage floor on the combined data of the parts"
UNIT = "Unit suite on the floor Python, this part"
BASH = shutil.which("bash")


def _job(name: str) -> str:
    return re.search(rf"(?ms)^  {name}:\n(.*?)(?=^  \S|\Z)", TEXT.split("\njobs:\n")[1]).group(1)


def _parts(job: str) -> list[int]:
    return [int(n) for n in re.search(r"(?m)^        part: \[(.+)\]$", job).group(1).split(",")]


def _steps(job: str) -> list[str]:
    return re.split(r"(?m)^      - ", job)[1:]


def _step(job: str, name: str) -> str:
    return next(step for step in _steps(job) if step.startswith(f"name: {name}\n"))


def _script(job: str, name: str) -> str:
    said = _step(job, name).split("        run: ", 1)[1]
    if said.startswith("|\n"):
        return textwrap.dedent(re.match(r"\|\n((?:          .*\n)+)", said).group(1))
    return said.splitlines()[0]


class TheShape(unittest.TestCase):
    def test_the_required_names_belong_to_the_jobs_that_sum_the_parts(self):
        named = re.findall(r"(?m)^    name: (Gate \(Python.*)$", TEXT)
        self.assertEqual(["Gate (Python 3.13)", "Gate (Python 3.11)"], named)
        for suite, gate, python in GATES:
            job = _job(gate)
            self.assertIn(f"    name: Gate (Python {python})\n    needs: {suite}\n", job)
            self.assertRegex(job, r"(?m)^    if: always\(\)$")
            self.assertTrue(_steps(job)[0].startswith(f"name: {SUCCESS}\n"))
            self.assertIn(f"SUITE: ${{{{ needs.{suite}.result }}}}\n", _steps(job)[0])

    def test_no_step_of_a_summing_job_may_fail_in_silence_or_be_skipped(self):
        for _, gate, _ in GATES:
            steps = "".join(_steps(_job(gate)))
            self.assertNotIn("if:", steps)
            self.assertNotIn("continue-on-error", TEXT)
            self.assertNotIn("|| true", steps)

    def test_every_part_is_told_its_share_and_its_manifest_reaches_the_sum(self):
        for suite, gate, python in GATES:
            job, final = _job(suite), _job(gate)
            parts = _parts(job)
            declared = [int(n) for n in re.findall(r"(?m)^      part_(\d+): ", job)]
            self.assertEqual(list(range(1, len(parts) + 1)), parts)
            self.assertEqual(list(range(1, len(declared) + 1)), declared)
            self.assertLessEqual(len(parts), len(declared), "a leg with no output publishes nothing")
            self.assertIn("fail-fast: false", job)
            self.assertIn(f"    name: Full suite {python} (part ${{{{ matrix.part }}}} of "
                          "${{ strategy.job-total }})\n", job)
            self.assertIn(": ${{ matrix.part }}/${{ strategy.job-total }}\n", job)
            self.assertIn(f"          name: junit-{python}-part-${{{{ matrix.part }}}}\n", job)
            self.assertIn(f"python-version: '{python}'\n", job)
            for part in declared:
                self.assertIn(f"part_{part}: ${{{{ steps.manifest.outputs.part_{part} }}}}\n", job)
                self.assertIn(f"PART_{part}: ${{{{ needs.{suite}.outputs.part_{part} }}}}\n", final)
            passed = " ".join(f'"$PART_{part}"' for part in declared)
            self.assertTrue(_script(final, ADD_UP).endswith(passed))
            self.assertIn("shard check --full ", _script(final, ADD_UP))

    def test_the_floor_reads_the_data_every_measured_part_handed_over_after_the_check(self):
        job, final = _job("suite"), _job("gate")
        self.assertIn("QUENCHING_GATE_PART_COVERAGE: "
                      "${{ runner.temp }}/coverage.part-${{ matrix.part }}\n", job)
        hand = _step(job, "Hand the coverage data to the job that sums the parts")
        self.assertIn("name: coverage-3.13-part-${{ matrix.part }}\n", hand)
        self.assertIn("if-no-files-found: error\n", hand)
        self.assertIn("pattern: coverage-3.13-part-*\n", final)
        order = [final.index(name) for name in (SUCCESS, "Take the coverage data", ADD_UP, FLOOR)]
        self.assertEqual(sorted(order), order)
        self.assertNotIn("coverage", _job("gate-floor").lower())


@unittest.skipIf(os.name == "nt", "the steps run on the Linux runner's bash")
class TheSummingSteps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.kept = pathlib.Path(folder.name)
        (cls.kept / "coverage").mkdir()
        cls.manifests = {}
        for part in _parts(_job("suite")):
            path, data = cls.kept / f"{part}.json", cls.kept / "data"
            data.write_bytes(f"part {part}".encode())
            with contextlib.redirect_stdout(io.StringIO()):
                of = len(_parts(_job("suite")))
                shard.main(["--root", str(REPO_ROOT), "split", "--part", f"{part}/{of}",
                            "--manifest", str(path), "--seed", "7", "quenching/tests"])
            shard.seal(path, data, cls.kept / "coverage" / f"coverage.part-{part}")
            cls.manifests[f"PART_{part}"] = path.read_text(encoding="utf-8").strip()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = pathlib.Path(folder.name)
        shutil.copytree(self.kept / "coverage", self.tmp / "coverage")

    def bash(self, script: str, cwd: pathlib.Path = REPO_ROOT, **env: str):
        # The gate exports a `python3` function; a step of the workflow starts without it, and it
        # would win over a stub on the PATH.
        clean = {name: value for name, value in os.environ.items()
                 if not name.startswith("BASH_FUNC_")}
        return subprocess.run([BASH, "-e", "-c", script], cwd=cwd, capture_output=True, text=True,
                              env={**clean, "RUNNER_TEMP": str(self.tmp), **env}, check=False)

    def test_any_result_of_the_parts_but_success_is_red(self):
        for _, gate, _ in GATES:
            script = _script(_job(gate), SUCCESS)
            for result in ("success", "failure", "cancelled", "skipped", ""):
                code = self.bash(script, SUITE=result).returncode
                self.assertEqual(result == "success", code == 0, (gate, result))

    def add_up(self, gate: str, **changed: str) -> int:
        return self.bash(_script(_job(gate), ADD_UP), **{**self.manifests, **changed}).returncode

    def test_the_parts_of_the_whole_suite_add_up(self):
        for _, gate, _ in GATES:
            self.assertEqual(0, self.add_up(gate), gate)

    def test_a_part_that_is_missing_empty_or_of_another_selection_is_red(self):
        first, second = (json.loads(self.manifests[f"PART_{part}"]) for part in (1, 2))
        everything = {**first, "files": sorted(first["files"] + second["files"])}
        for _, gate, _ in GATES:
            self.assertNotEqual(0, self.add_up(gate, PART_2=""), gate)
            self.assertNotEqual(0, self.add_up(gate, PART_2=self.manifests["PART_1"]), gate)
            self.assertNotEqual(0, self.add_up(gate, PART_1=json.dumps(everything),
                                               PART_2=json.dumps({**second, "files": []})), gate)
            smaller = {}
            for name, text in self.manifests.items():
                doc = json.loads(text)
                kept = [file for file in doc["selection"] if file != first["files"][0]]
                files = [file for file in doc["files"] if file in kept]
                smaller[name] = json.dumps({**doc, "selection": kept, "files": files})
            self.assertNotEqual(0, self.add_up(gate, **smaller), gate)

    def test_a_coverage_file_that_is_missing_empty_or_of_another_attempt_is_red(self):
        path = self.tmp / "coverage" / "coverage.part-3"
        for content in (b"", b"another attempt"):
            path.write_bytes(content)
            self.assertNotEqual(0, self.add_up("gate"), content)
        path.unlink()
        self.assertNotEqual(0, self.add_up("gate"))
        shutil.rmtree(self.tmp / "coverage")
        self.assertNotEqual(0, self.add_up("gate"))

    def stub(self, name: str, body: str) -> dict[str, str]:
        path = self.tmp / "bin" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        path.chmod(0o755)
        return {"PATH": f"{path.parent}{os.pathsep}{os.environ['PATH']}"}

    def test_the_floor_is_checked_on_the_combined_data_and_each_failure_is_red(self):
        script = _script(_job("gate"), FLOOR)
        said = self.tmp / "said"
        for failing, calls in ((" ratchet ", 3), (" json ", 2), (" combine ", 1), ("nothing", 3)):
            said.write_text("", encoding="utf-8")
            env = self.stub("uv", f'echo "$*" >> "{said}"\n[[ "$*" != *"{failing}"* ]]\n')
            code = self.bash(script, cwd=self.tmp, **env).returncode
            ran = said.read_text(encoding="utf-8").splitlines()
            self.assertEqual((failing == "nothing", calls), (code == 0, len(ran)), failing)
        self.assertEqual(len(self.manifests), ran[0].count("coverage.part-"))
        self.assertIn("proof ratchet --check --artifact .quenching/coverage/coverage.json", ran[2])
        self.assertIn("coverage json -o .quenching/coverage/coverage.json", ran[1])

    def test_a_part_of_the_floor_python_runs_its_files_and_stops_without_any(self):
        script, said = _script(_job("suite-floor"), UNIT), self.tmp / "said"
        env = {**self.stub("uv", f'printf "%s\\n" "$@" > "{said}"\n'), "PART": "2/4",
               "MANIFEST": str(self.tmp / "m.json"), "SEED": "7"}
        self.assertEqual(0, self.bash(script, **env).returncode)
        files = json.loads((self.tmp / "m.json").read_text(encoding="utf-8"))["files"]
        ran = said.read_text(encoding="utf-8").splitlines()
        self.assertEqual(files, [arg for arg in ran if arg.endswith(".py")])
        self.assertIn("--randomly-seed=7", ran)
        said.unlink()
        for body in ("exit 0\n", "exit 1\n"):  # a split that names no file, and one that fails
            self.stub("python3", body)
            self.assertNotEqual(0, self.bash(script, **env).returncode)
            self.assertFalse(said.exists())


if __name__ == "__main__":
    unittest.main()
