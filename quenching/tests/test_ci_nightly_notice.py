"""The `Nightly notice` step is told each needed job's name and result, and nothing else.

A variable holding the whole `needs` object grows with the parts' outputs until bash cannot start."""

from __future__ import annotations

import _paths  # noqa: F401
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

WORKFLOWS = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows"
FULL = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
JOB = re.search(r"(?ms)^  notice:\n(.*?)(?=^  \S|\Z)", FULL).group(1)
NEEDS = [name.strip() for name in re.search(r"(?m)^    needs: \[(.+)\]$", JOB).group(1).split(",")]
ENV = JOB.split("        env:\n")[1].split("        run: |\n")[0]
SCRIPT = "".join(line[10:] + "\n" for line in JOB.split("        run: |\n")[1].splitlines())
RESULT = re.compile(r"\$\{\{ needs\.([\w-]+)\.result \}\}")

FAKE_GH = """#!/usr/bin/env bash
case "$1 $2" in
  "api --paginate") case "$3" in *"/issues?"*) printf '%s' "$OPEN_ISSUE" ;; esac ;;
  *) printf '%s\\n' "$@" >> "$GH_LOG" ;;
esac
"""


def _env_values() -> dict[str, str]:
    """The step's `env:` mapping, a block scalar joined into its lines."""
    values: dict[str, str] = {}
    name = ""
    for line in ENV.splitlines():
        if line.startswith(" " * 12):
            values[name] += line[12:] + "\n"
            continue
        if line.lstrip().startswith("#"):
            continue
        name, value = line.strip().split(":", 1)
        values[name] = "" if value.strip() == "|" else value.strip()
    return values


class TheNoticeInput(unittest.TestCase):
    def test_no_step_is_passed_the_whole_needs_object(self):
        for name in ("ci.yml", "ci-develop.yml"):
            text = (WORKFLOWS / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(?i)toJSON\(\s*needs\s*\)", name)

    def test_the_step_is_given_nothing_of_a_job_but_its_result(self):
        for name, value in _env_values().items():
            self.assertNotRegex(RESULT.sub("", value), r"\bneeds\b", name)
        self.assertNotRegex(SCRIPT, r"\$\{\{")

    def test_every_needed_job_is_in_what_the_step_receives(self):
        received = re.findall(r"(?m)^([\w-]+) \$\{\{ needs\.([\w-]+)\.result \}\}$",
                              _env_values().get("NEEDS", ""))
        self.assertEqual([(job, job) for job in NEEDS], received)


@unittest.skipIf(os.name == "nt", "the step runs on the Linux runner's bash")
class TheNoticeStep(unittest.TestCase):
    def _gh_calls(self, results: dict[str, str], open_issue: str) -> list[str]:
        """What the step asked `gh` to write, run with each job's result."""
        with tempfile.TemporaryDirectory() as tmp:
            gh = pathlib.Path(tmp) / "gh"
            gh.write_text(FAKE_GH, encoding="utf-8")
            gh.chmod(0o755)
            log = pathlib.Path(tmp) / "log"
            env = {name: RESULT.sub(lambda m: results[m.group(1)], value)
                   for name, value in _env_values().items() if name == "NEEDS"}
            env.update(PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}", GH_LOG=str(log),
                       GH_REPO="o/r", GITHUB_RUN_ID="1", RUN="https://run", OPEN_ISSUE=open_issue)
            done = subprocess.run([shutil.which("bash"), "-e", "-c", SCRIPT], env=env,
                                  capture_output=True, text=True, check=False)
            self.assertEqual(0, done.returncode, done.stderr)
            return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def test_all_green_closes_the_open_issue_and_only_that(self):
        green = dict.fromkeys(NEEDS, "success")
        self.assertEqual(["issue", "close", "7", "--comment", "Green again: https://run"],
                         self._gh_calls(green, "7"))
        self.assertEqual([], self._gh_calls(green, ""))

    def test_any_job_not_successful_opens_or_comments_naming_it(self):
        for result in ("failure", "skipped", "cancelled", ""):
            results = {**dict.fromkeys(NEEDS, "success"), NEEDS[1]: result}
            for open_issue, call in (("", ["issue", "create"]), ("7", ["issue", "comment", "7"])):
                with self.subTest(result=result, open_issue=open_issue):
                    calls = self._gh_calls(results, open_issue)
                    self.assertEqual(call, calls[:len(call)])
                    self.assertEqual([f"- {NEEDS[1]}: {result}"],
                                     [line for line in calls if line.startswith("- ")])


if __name__ == "__main__":
    unittest.main()
