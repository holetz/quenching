"""The light gate's suite must run in a checkout without `refs/remotes/origin/*`, as the promote's."""

from __future__ import annotations

import _paths  # noqa: F401
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci-develop.yml"
CHOOSE = "Choose the base of the affected scope"
DROP = "Drop the remote-tracking refs of origin"
GATE = "Repository gate, affected scope"


def _steps() -> list[tuple[str, str]]:
    """`(name, step text)` of every named step, in the order the job runs them."""
    blocks = re.split(r"(?m)^      - ", WORKFLOW.read_text(encoding="utf-8"))[1:]
    return [(block.splitlines()[0].removeprefix("name: "), block) for block in blocks]


def _script(name: str) -> str:
    block = dict(_steps())[name]
    body = re.search(r"(?m)^        run: \|\n((?:          .*\n|\n)+)", block).group(1)
    return textwrap.dedent(body)


@unittest.skipIf(os.name == "nt", "the step runs on the Linux runner's bash")
class TheLightGate(unittest.TestCase):
    def test_the_gate_runs_after_the_refs_are_dropped(self):
        names = [name for name, _ in _steps()]
        self.assertIn(DROP, names)
        self.assertLess(names.index(CHOOSE), names.index(DROP))
        self.assertLess(names.index(DROP), names.index(GATE))

    def test_the_steps_leave_no_origin_ref_and_a_base_that_still_resolves(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp, "repo")
            repo.mkdir()
            env_file = pathlib.Path(tmp, "github_env")
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
                   "EVENT": "pull_request", "BEFORE": "", "GITHUB_ENV": str(env_file)}

            def git(*argv: str) -> str:
                return subprocess.run(["git", *argv], cwd=repo, env=env, check=True,
                                      capture_output=True, text=True).stdout.strip()

            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "base")
            sha = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/origin/develop", sha)
            git("update-ref", "refs/remotes/origin/plan/other", sha)
            git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
            git("update-ref", "refs/remotes/pull/1/merge", sha)
            for name in (CHOOSE, DROP):
                subprocess.run([shutil.which("bash"), "-eo", "pipefail", "-c", _script(name)],
                               cwd=repo, env=env, check=True, capture_output=True)
            self.assertEqual("", git("for-each-ref", "refs/remotes/origin"))
            self.assertIn("refs/remotes/pull/1/merge", git("for-each-ref", "refs/remotes"))
            self.assertEqual(f"QUENCHING_TEST_BASE={sha}\n", env_file.read_text(encoding="utf-8"))

    def test_the_step_fails_when_a_ref_survives_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, shims = pathlib.Path(tmp, "repo"), pathlib.Path(tmp, "bin")
            repo.mkdir()
            shims.mkdir()
            real = shutil.which("git")
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
            for argv in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "base"],
                         ["update-ref", "refs/remotes/origin/develop", "HEAD"]):
                subprocess.run([real, *argv], cwd=repo, env=env, check=True, capture_output=True)
            shim = shims / "git"
            shim.write_text(f'#!/bin/sh\n[ "$1" = update-ref ] && exit 0\nexec "{real}" "$@"\n')
            shim.chmod(0o755)
            env["PATH"] = f"{shims}{os.pathsep}{env['PATH']}"
            done = subprocess.run([shutil.which("bash"), "-e", "-c", _script(DROP)], cwd=repo,
                                  env=env, capture_output=True)
            self.assertNotEqual(0, done.returncode)


class TheIssueForms(unittest.TestCase):
    def test_they_name_the_command_that_exists(self):
        for name in ("bug_report.yml", "feature_request.yml"):
            text = (REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / name).read_text(encoding="utf-8")
            self.assertIn("`/quenching-specs create`", text)
            self.assertNotIn(":specs:", text)


if __name__ == "__main__":
    unittest.main()
