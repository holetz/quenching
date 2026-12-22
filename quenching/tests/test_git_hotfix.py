"""`cq git hotfix-checks` (spec 2699): the preflight commands whose globs match a hotfix's diff,
listed and never run, over a real repository with a bare `origin`."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.config import declared_hotfix_preflight
from test_git_inventory import CQ, Flow, git

FLOW = {"integrationBranch": "develop", "releaseBranch": "main"}
PREFLIGHT = [{"paths": ["jobs/**", "*.sql"], "run": "make preflight-jobs"},
             {"paths": ["perms/*.yml"], "run": "touch ran.txt"}]


class HotfixChecks(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        self.declare({**FLOW, "hotfix": {"preflight": PREFLIGHT}})

    def declare(self, block: dict) -> None:
        """An untracked project file: the diff under test never carries it."""
        path = pathlib.Path(self.repo, ".agents", "quenching.json")
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"shared": {"git": block}}), encoding="utf-8")

    def cut(self, branch: str, start: str, files: dict[str, str]) -> None:
        git(self.repo, "checkout", "-q", "--no-track", "-b", branch, start)
        for path, text in files.items():
            self.flow.write(path, text)
        self.flow.commit(f"{branch}: 1.1 fix")

    def run_verb(self, *argv: str) -> tuple[int, dict]:
        proc = subprocess.run([sys.executable, CQ, "git", "hotfix-checks", "--json", *argv],
                              cwd=self.repo, capture_output=True, text=True)
        return proc.returncode, json.loads(proc.stdout)

    def test_only_the_commands_whose_globs_match_the_diff_are_listed(self):
        self.cut("hotfix/12-x", "origin/main", {"jobs/daily/run.py": "x\n", "notes.txt": "x\n"})
        code, out = self.run_verb()
        self.assertEqual(0, code, out)
        self.assertEqual([("make preflight-jobs", ["jobs/daily/run.py"])],
                         [(row["run"], row["matched"]) for row in out["checks"]])
        self.assertEqual(("origin/main", "hotfix/12-x", "hotfix", False),
                         (out["base"], out["branch"], out["branchType"], out["carriesIntegration"]))

    def test_a_matching_command_is_never_run(self):
        self.cut("hotfix/12-x", "origin/main", {"perms/a.yml": "x\n"})
        _, out = self.run_verb()
        self.assertEqual(["touch ran.txt"], [row["run"] for row in out["checks"]])
        self.assertFalse(pathlib.Path(self.repo, "ran.txt").exists())

    def test_a_star_stays_inside_one_segment(self):
        self.cut("hotfix/12-x", "origin/main", {"perms/deep/a.yml": "x\n", "db/a.sql": "x\n"})
        self.assertEqual([], self.run_verb()[1]["checks"])

    def test_a_moved_file_is_judged_by_its_old_path_too(self):
        git(self.repo, "checkout", "-q", "main")
        self.flow.write("jobs/a.py", "same content\n")
        self.flow.commit("seed")
        self.flow.push()
        git(self.repo, "checkout", "-q", "--no-track", "-b", "hotfix/12-x", "origin/main")
        pathlib.Path(self.repo, "lib").mkdir()
        git(self.repo, "mv", "jobs/a.py", "lib/a.py")
        self.flow.commit("hotfix/12-x: 1.1 move")
        self.assertEqual([["jobs/a.py"]], [r["matched"] for r in self.run_verb()[1]["checks"]])

    def test_without_the_key_the_list_is_empty(self):
        self.declare(FLOW)
        self.cut("hotfix/12-x", "origin/main", {"jobs/a.py": "x\n"})
        code, out = self.run_verb()
        self.assertEqual((0, [], []), (code, out["checks"], out["malformed"]))

    def test_a_hotfix_cut_from_the_integration_is_told_apart(self):
        self.flow.spec("plan/7-a", {"a.txt": "a\n"})
        self.cut("hotfix/12-x", "origin/develop", {"b.txt": "b\n"})
        self.assertIs(True, self.run_verb()[1]["carriesIntegration"])

    def test_an_explicit_base_and_one_git_does_not_know(self):
        self.cut("hotfix/12-x", "origin/main", {"jobs/a.py": "x\n"})
        self.assertEqual([], self.run_verb("--base", "HEAD")[1]["checks"])
        for base in ("origin/gone", "--output=ran.txt"):
            with self.subTest(base=base):
                code, out = self.run_verb(f"--base={base}")
                self.assertEqual((2, "git-hotfix-diff-failed"), (code, out["code"]))
        self.assertFalse(list(pathlib.Path(self.repo).glob("ran.txt*")))


class Declaration(unittest.TestCase):
    def test_an_entry_that_cannot_judge_is_named(self):
        good = {"paths": ["a/**"], "run": "x"}
        for block, entries, bad in (
                ({"preflight": [good, {"paths": [], "run": "x"}, {"paths": ["a"]}, "x"]}, [good], 3),
                ({"preflight": good}, [], 1), ("x", [], 1), ({}, [], 0)):
            with self.subTest(block=block):
                got, malformed = declared_hotfix_preflight({"shared": {"git": {"hotfix": block}}})
                self.assertEqual((entries, bad), (got, len(malformed)))


if __name__ == "__main__":
    unittest.main()
