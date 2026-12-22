"""`shared.git.branchNaming`: what `cq git conventions` answers under each value."""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401
from quenching.git.conventions import SEMANTIC_DIRECTIVES

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")


def conventions(root: str, *extra: str) -> str:
    done = subprocess.run([sys.executable, CQ, "git", "conventions", *extra], cwd=root,
                          capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise AssertionError(done.stderr)
    return done.stdout


class BranchNaming(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def ask(self, git: dict, **conventions_declared) -> dict:
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as f:
            json.dump({"shared": {"git": git, "gitConventions": conventions_declared}}, f)
        return json.loads(conventions(self.root, "--json"))

    def test_the_default_declares_nothing(self):
        bare = self.ask({})
        self.assertEqual({}, bare["config"])
        self.assertNotIn("branchNaming", bare)
        self.assertEqual(bare, self.ask({"branchNaming": "plan"}))

    def test_semantic_fills_what_the_target_did_not_write(self):
        found = self.ask({"branchNaming": "semantic"}, prTitle="O título da spec.", prBody="Corpo.")
        self.assertEqual("semantic", found["branchNaming"])
        self.assertEqual({**SEMANTIC_DIRECTIVES, "prTitle": "O título da spec.", "prBody": "Corpo."},
                         found["config"])
        self.assertEqual([], found["namingRefusedBy"])

    def test_a_declared_pattern_that_refuses_the_convention_is_named(self):
        found = self.ask({"branchNaming": "semantic", "branchPattern": "^plan/",
                          "subjectPatterns": ["^plan/", "^Merge "]})
        self.assertEqual(["shared.git.branchPattern", "shared.git.subjectPatterns"],
                         found["namingRefusedBy"])
        self.assertIn("shared.git.branchPattern and shared.git.subjectPatterns refuses",
                      conventions(self.root))
        self.assertEqual([], self.ask({"branchNaming": "semantic", "branchPattern": "^[a-z]+/",
                                       "subjectPatterns": ["^plan/", "^[a-z]+[(/]"]})["namingRefusedBy"])

    def test_an_unknown_value_is_reported_and_keeps_the_default(self):
        found = self.ask({"branchNaming": "ticket"})
        self.assertEqual((["shared.git.branchNaming"], {}), (found["configBad"], found["config"]))

    def test_this_repository_adopts_it_and_open_plan_branches_still_pass(self):
        repo = pathlib.Path(__file__).resolve().parents[2]
        found = json.loads(conventions(str(repo), "--json"))
        self.assertEqual(("semantic", []), (found["branchNaming"], found["namingRefusedBy"]))
        declared = json.loads((repo / ".agents" / "quenching.json").read_text(encoding="utf-8"))["shared"]["git"]
        accepts = [re.compile(p) for p in declared["subjectPatterns"]]
        for subject, want in (("plan/12-x: 1.1 Faz x", True), ("plan/12-x: conclude docs: x", True),
                              ("plan/12-x: merge (squash)", True), ("feat(git): 1.1 Faz x", True),
                              ("feat(git): adiciona x", False), ("fix: thing", False)):
            with self.subTest(subject=subject):
                self.assertEqual(want, any(p.search(subject) for p in accepts))
        for branch, want in (("plan/12-x", True), ("hotfix/12-x", True), ("develop", True),
                             ("feat/sem-id", False), ("estudo/12-x", False)):
            with self.subTest(branch=branch):
                self.assertEqual(want, re.search(declared["branchPattern"], branch) is not None)


if __name__ == "__main__":
    unittest.main()
