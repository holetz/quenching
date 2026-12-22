"""A usage error names the verb that was called and teaches the right call."""
import pathlib
import subprocess
import sys
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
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


if __name__ == "__main__":
    unittest.main()
