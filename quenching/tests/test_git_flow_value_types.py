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
from quenching.common.config import (GitFlowRefusal, check_flow_branches, declared_promotion,
                                     load_config, resolve_flow)
from quenching.deploy.rules import CONSTANTS, git_settings
from quenching.git import window
from quenching.specs.commands import fields

ASSETS = pathlib.Path(__file__).resolve().parents[1] / "assets"
CQ = ASSETS / "bin" / "cq"
INTEGRATION = {"integrationBranch": "develop", "releaseBranch": "main"}
TRUNK_BAD_RELEASE = {"releaseBranch": ["main"]}
BAD = (("integrationBranch", {"integrationBranch": ["develop"]}),
       ("integrationBranch", {**INTEGRATION, "integrationBranch": 5, "promotion": "selective"}),
       ("releaseBranch", TRUNK_BAD_RELEASE),
       ("releaseBranch", {**INTEGRATION, "releaseBranch": 5}),
       ("promotion", {**INTEGRATION, "promotion": ["selective"]}),
       ("promotion", {**INTEGRATION, "promotion": "selectiv"}),
       ("promotion", {"promotion": True}))
ACTING = (("git", "base"), ("git", "inventory"),
          ("git", "promotion-branch", "--specs", "1", "--name", "promote/x"),
          ("git", "release", "status"), ("git", "stale"), ("git", "back-merge"),
          ("git", "pr", "create", "--base", "main", "--head", "work", "--title", "t", "--body", "b"))


class Reader(unittest.TestCase):
    def test_absent_null_and_right_values_read_as_before(self):
        for git in ({}, {"releaseBranch": None, "promotion": None}, {"releaseBranch": " "},
                    {"releaseBranch": "main", "promotion": "merge"}, {"promotion": ""},
                    {"promotion": " "}, {"integrationBranch": None}, {"integrationBranch": ""}):
            with self.subTest(git=git):
                cfg = {"shared": {"git": git}}
                check_flow_branches(cfg)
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
                if key == "promotion" and argv[1] in ("stale", "back-merge"):
                    continue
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

    def test_a_blank_promotion_answers_merge(self):
        for blank in ("", " "):
            self.declare({**INTEGRATION, "promotion": blank})
            for argv in (("git", "base"), ("git", "inventory"), ("git", "release", "status")):
                with self.subTest(blank=blank, verb=argv):
                    code, got = self.cq(*argv)
                    self.assertEqual((code, got.get("promotion")), (0, "merge"), got)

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

    def test_the_branch_record_guard_refuses_when_the_flow_cannot_be_read(self):
        for git in ({**INTEGRATION, "releaseBranch": ["main"]},
                    {**INTEGRATION, "integrationBranch": 5}):
            self.declare(git)
            for work in ("trunkdefault", "main", "plan/1-x"):
                with self.subTest(git=git, work=work):
                    got = fields._release_work_refusal(str(self.repo), work)
                    self.assertEqual((got or {}).get("code"), "git-config-value-invalid", got)
        self.declare(INTEGRATION)
        self.assertIsNone(fields._release_work_refusal(str(self.repo), "plan/1-x"))

    def test_an_unreadable_integration_branch_is_never_no_window(self):
        self.declare({"integrationBranch": ["develop"]})
        self.assertEqual(window.risk(str(self.repo))["status"], "unreadable")
        for git in ({}, TRUNK_BAD_RELEASE, INTEGRATION):
            self.declare(git)
            with self.subTest(git=git):
                self.assertIsNone(window.risk(str(self.repo)))

    def test_verbs_the_promotion_does_not_change_do_not_refuse_it(self):
        self.declare({**INTEGRATION, "promotion": "selectiv"})
        for argv in (("git", "release", "tag", "1.0.0"), ("git", "release", "draft", "1.0.0"),
                     ("git", "back-merge"), ("specs", "release", "1.0.0")):
            with self.subTest(verb=argv):
                _code, got = self.cq(*argv)
                self.assertNotEqual(got.get("code"), "git-config-value-invalid", got)
        for key in ("integrationBranch", "releaseBranch"):
            self.declare({**INTEGRATION, key: 5})
            for argv in (("git", "release", "tag", "1.0.0"), ("git", "back-merge")):
                with self.subTest(verb=argv, key=key):
                    code, got = self.cq(*argv)
                    self.assertEqual((code, got.get("key")), (2, f"shared.git.{key}"), got)

    def test_hooks_never_block_because_of_a_wrong_value(self):
        """A wrong value blocks nothing that the same configuration without that key allows."""
        rules = self.repo / ".agents" / "quenching" / "assets" / "hooks"
        rules.mkdir(parents=True, exist_ok=True)
        message = self.repo / "MSG"
        message.write_text("a subject\n", encoding="utf-8")
        self.run_git(self.repo, "checkout", "-q", "-b", "topic")

        def blocks(git, argv, stdin):
            self.declare(git)
            (rules / "rules.json").write_text(
                json.dumps({"version": 1, "constants": CONSTANTS, "git": git_settings(self.repo)}),
                encoding="utf-8")
            done = subprocess.run([sys.executable, str(ASSETS / "hooks" / argv[0]), *argv[1:]],
                                  cwd=self.repo, input=stdin, capture_output=True, text=True,
                                  encoding="utf-8", timeout=60)
            self.assertNotIn("Traceback", done.stderr)
            return done.returncode != 0 or '"deny"' in done.stdout

        def shell(command):
            return (("guard-shell.py",), json.dumps(
                {"tool_name": "Bash", "cwd": str(self.repo), "tool_input": {"command": command}}))

        push = "".join(f"refs/heads/x {'1' * 40} refs/heads/{b} {'0' * 40}\n"
                       for b in ("topic", "other"))
        calls = [shell(c) for c in (
            "git status", "gh pr create --base main --title t --body b",
            "gh pr create --base main --head topic --title t --body b", "gh pr edit 1 --base main",
            "az repos pr create --target-branch main", "gh pr create {--base,main}",
            "git commit -m x")]
        calls += [(("protect-branches.py", "pre-commit"), ""),
                  (("protect-branches.py", "pre-push"), push),
                  (("commit-msg.py", str(message)), ""), (("test-required.py", str(message)), ""),
                  (("warn-surface-version.py",), json.dumps({"cwd": str(self.repo)}))]
        base = {**INTEGRATION, "protectBranches": True, "promotion": "merge"}
        for key in ("integrationBranch", "releaseBranch", "promotion"):
            for mode in ("merge", "selective") if key != "promotion" else ("merge",):
                declared = {**base, "promotion": mode} if key != "promotion" else base
                without = {k: v for k, v in declared.items() if k != key}
                for value in (5, ["develop"], True, {"a": 1}) + (("selectiv",)
                                                                 if key == "promotion" else ()):
                    for argv, stdin in calls:
                        with self.subTest(key=key, value=value, mode=mode, argv=argv, stdin=stdin[:90]):
                            if blocks({**declared, key: value}, argv, stdin):
                                self.assertTrue(blocks(without, argv, stdin))

if __name__ == "__main__":
    unittest.main()
