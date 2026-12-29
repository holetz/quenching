"""A usage error names the verb that was called and teaches the right call."""
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common import output
from quenching.common.output import USAGE

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"


def cq(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CQ), *argv], capture_output=True, text=True,
                          timeout=120)


class UnknownArgument(unittest.TestCase):
    def assert_refused_by(self, verb: str, *argv: str) -> None:
        run = cq(*argv)
        self.assertEqual(run.returncode, USAGE, run.stderr)
        self.assertTrue(run.stderr.startswith(f"usage: {verb} "), run.stderr)
        self.assertIn(f"{verb}: error: unrecognized arguments:", run.stderr)

    def test_the_usage_is_the_called_verbs_and_no_other(self):
        run = cq("specs", "section", "2742", "Problem", "Proposal", "--x")
        self.assert_refused_by("cq specs section", "specs", "section", "2742", "Problem",
                               "Proposal", "--x")
        self.assertNotIn("claim", run.stderr)

    def test_every_pillar_refuses_at_the_leaf(self):
        self.assert_refused_by("cq git base", "git", "base", "--bogus")
        self.assert_refused_by("cq git pr view", "git", "pr", "view", "--number", "1", "--bogus")
        self.assert_refused_by("cq components session digest", "components", "session", "digest",
                               "--bogus")


class UnknownVerb(unittest.TestCase):
    def test_the_refusal_is_one_short_line_naming_the_command(self):
        cases = {("specs", "create", "x"): "cq specs new",
                 ("specs", "check", "1"): "cq specs task --check",
                 ("specs", "section-write", "1"): "cq specs section",
                 ("specs", "statu"): "cq specs status",
                 ("git", "pr-view", "1"): "cq git pr view",
                 ("git", "branch"): "cq git worktree acquire",
                 ("specs", "finding-add"): "cq specs finding-new",
                 ("specs", "finding-list"): "cq specs findings",
                 ("specs", "archive"): "cq specs promote",
                 ("specs", "workarea"): "cq git workarea",
                 ("specs", "search"): "cq specs list",
                 ("config", "get"): "cq config show"}
        for argv, command in cases.items():
            with self.subTest(argv=argv):
                run = cq(*argv)
                self.assertEqual(run.returncode, USAGE, run.stderr)
                self.assertIn(f"did you mean `{command}`?", run.stderr)
                self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
                self.assertLessEqual(len(run.stdout + run.stderr), 300)

    def test_show_with_a_section_names_the_verb_that_reads_one(self):
        for argv in (("--section", "Problem"), ("--section=Problem",)):
            run = cq("specs", "show", "1", *argv)
            self.assertEqual(run.returncode, USAGE, run.stderr)
            self.assertIn("cq specs section <id> <heading>", run.stderr)

    def test_without_a_suggestion_each_verb_is_listed_once(self):
        run = cq("specs", "zzz")
        self.assertEqual(run.returncode, USAGE, run.stderr)
        self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
        listed = run.stderr.split("choose from ")[1].strip().split(", ")
        self.assertIn("status", listed)
        self.assertEqual(len(listed), len(set(listed)))

    def test_a_missing_catalog_falls_back_to_the_close_match(self):
        with mock.patch.dict(sys.modules, {"quenching.mcp.catalog": None}):
            self.assertEqual(output._suggested(["specs"], "statu", ["status"]), "specs status")
            self.assertIsNone(output._suggested(["specs"], "zzz", ["status"]))


if __name__ == "__main__":
    unittest.main()
