"""A `shared.git.releaseBranch` that is not text, or a `shared.git.promotion` outside `merge` and
`selective`, is refused by every verb that acts on it, never read as the default.

The command cases run `cq` against a throwaway repository and a bare `origin` whose default branch
is neither `main` nor `develop`, so a silent fallback shows.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.config import (GitFlowRefusal, check_release_branch, declared_promotion,
                                     load_config, resolve_flow)
from quenching.deploy.rules import CONSTANTS, git_settings

ASSETS = pathlib.Path(__file__).resolve().parents[1] / "assets"
CQ = ASSETS / "bin" / "cq"
INTEGRATION = {"integrationBranch": "develop", "releaseBranch": "main"}
TRUNK_BAD_RELEASE = {"releaseBranch": ["main"]}
BAD = (("releaseBranch", TRUNK_BAD_RELEASE),
       ("releaseBranch", {**INTEGRATION, "releaseBranch": 5}),
       ("promotion", {**INTEGRATION, "promotion": ["selective"]}),
       ("promotion", {**INTEGRATION, "promotion": "selectiv"}),
       ("promotion", {"promotion": True}))
ACTING = (("git", "base"), ("git", "inventory"),
          ("git", "promotion-branch", "--specs", "1", "--name", "promote/x"),
          ("git", "release", "status"),
          ("git", "pr", "create", "--base", "main", "--head", "work", "--title", "t", "--body", "b"))


class Reader(unittest.TestCase):
    def test_absent_null_and_right_values_read_as_before(self):
        for git in ({}, {"releaseBranch": None, "promotion": None}, {"releaseBranch": " "},
                    {"releaseBranch": "main", "promotion": "merge"}):
            with self.subTest(git=git):
                cfg = {"shared": {"git": git}}
                check_release_branch(cfg)
                self.assertEqual(declared_promotion(cfg), "merge")
                self.assertEqual(resolve_flow(cfg, "main", None)["releaseBranch"], "main")

    def test_the_user_layer_is_named_when_it_declares_the_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            user = os.path.join(tmp, "user.json")
            pathlib.Path(user).write_text('{"shared": {"git": {"promotion": 3}}}', encoding="utf-8")
            old = os.environ.get("QUENCHING_USER_CONFIG")
            os.environ["QUENCHING_USER_CONFIG"] = user
            try:
                with self.assertRaises(GitFlowRefusal) as caught:
                    declared_promotion(load_config(tmp, detect_provider_info=False))
            finally:
                if old is None:
                    del os.environ["QUENCHING_USER_CONFIG"]
                else:
                    os.environ["QUENCHING_USER_CONFIG"] = old
            self.assertEqual(caught.exception.err["config"], user)


class Verbs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        self.repo = root / "work"
        self.run_git(root, "init", "-q", "--bare", "-b", "trunkdefault", "origin.git")
        self.run_git(root, "clone", "-q", "origin.git", "work")
        self.run_git(self.repo, "config", "user.name", "t")
        self.run_git(self.repo, "config", "user.email", "t@example.invalid")
        (self.repo / "f").write_text("x", encoding="utf-8")
        self.run_git(self.repo, "add", "f")
        self.run_git(self.repo, "commit", "-qm", "one")
        self.run_git(self.repo, "push", "-q", "origin", "HEAD:trunkdefault", "HEAD:main",
                     "HEAD:develop")
        self.run_git(self.repo, "remote", "set-head", "origin", "trunkdefault")
        (self.repo / ".agents").mkdir()

    def run_git(self, cwd, *argv):
        subprocess.run(["git", *argv], cwd=cwd, check=True, capture_output=True)

    def declare(self, git):
        (self.repo / ".agents" / "quenching.json").write_text(
            json.dumps({"shared": {"git": git}}), encoding="utf-8")

    def cq(self, *argv):
        done = subprocess.run([sys.executable, str(CQ), *argv, "--json"], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        return done.returncode, json.loads(done.stdout)

    def test_every_acting_verb_refuses_the_same_way(self):
        for key, git in BAD:
            self.declare(git)
            answers = set()
            for argv in ACTING:
                with self.subTest(git=git, verb=argv[:3]):
                    code, got = self.cq(*argv)
                    self.assertEqual((code, got["code"]), (2, "git-config-value-invalid"), got)
                    self.assertEqual(got["key"], f"shared.git.{key}")
                    self.assertIn(os.path.join(".agents", "quenching.json"), got["message"])
                    self.assertIn(got["expected"], got["message"])
                    answers.add(got["message"])
            self.assertEqual(len(answers), 1, answers)

    def test_a_right_value_still_answers(self):
        for git, release in (({}, "trunkdefault"), ({"releaseBranch": None}, "trunkdefault"),
                             ({**INTEGRATION, "promotion": None}, "main"),
                             ({**INTEGRATION, "promotion": "selective"}, "main")):
            self.declare(git)
            with self.subTest(git=git):
                code, got = self.cq("git", "base")
                self.assertEqual((code, got["releaseBranch"]), (0, release), got)

    def test_reads_unrelated_to_promotion_keep_answering(self):
        self.declare({**INTEGRATION, "promotion": "selectiv"})
        for argv in (("git", "state"), ("git", "stale"), ("git", "conventions"),
                     ("specs", "config")):
            with self.subTest(verb=argv):
                code, got = self.cq(*argv)
                self.assertEqual((code, got["ok"]), (0, True), got)
        self.declare(TRUNK_BAD_RELEASE)
        for argv in (("git", "state"), ("git", "conventions"), ("specs", "config")):
            with self.subTest(verb=argv):
                code, got = self.cq(*argv)
                self.assertEqual((code, got["ok"]), (0, True), got)

    def test_hooks_keep_failing_open(self):
        """The hooks judge `rules.json`, not this reader: a bad value blocks nothing."""
        def judge(hook, git, command):
            self.declare(git)
            rules = self.repo / ".agents" / "quenching" / "assets" / "hooks"
            rules.mkdir(parents=True, exist_ok=True)
            (rules / "rules.json").write_text(
                json.dumps({"version": 1, "constants": CONSTANTS, "git": git_settings(self.repo)}),
                encoding="utf-8")
            payload = {"tool_name": "Bash", "cwd": str(self.repo),
                       "tool_input": {"command": command}}
            done = subprocess.run([sys.executable, str(ASSETS / "hooks" / hook)], cwd=self.repo,
                                  input=json.dumps(payload), capture_output=True, text=True,
                                  encoding="utf-8", timeout=60)
            self.assertNotIn("Traceback", done.stderr)
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout

        for hook in ("guard-shell.py", "protect-branches.py", "warn-surface-version.py"):
            for git in (TRUNK_BAD_RELEASE, {**INTEGRATION, "promotion": "selectiv"}):
                with self.subTest(hook=hook, git=git):
                    self.assertNotIn('"deny"', judge(hook, git, "git status"))

if __name__ == "__main__":
    unittest.main()
