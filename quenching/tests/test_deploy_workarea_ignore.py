"""A deploy leaves `.quenching` ignored in the target, through `info/exclude` alone."""
from __future__ import annotations

import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

import test_deploy  # noqa: E402  (the module, so its cases are not collected twice)


class WorkAreaIgnored(test_deploy.Deploy.__base__):
    setUp = test_deploy.Deploy.setUp
    git = test_deploy.Deploy.git
    run_deploy = test_deploy.Deploy.run_deploy

    def exclude(self) -> list[str]:
        return (self.target / ".git/info/exclude").read_text(encoding="utf-8").splitlines()

    def test_a_write_ignores_the_folder_once_and_leaves_gitignore_alone(self):
        (self.target / ".gitignore").write_text("*.log\n", encoding="utf-8")
        (self.target / ".quenching").mkdir()
        (self.target / ".quenching/kept.md").write_text("kept\n", encoding="utf-8")
        self.git("add", "-f", ".quenching/kept.md")

        self.assertEqual(0, self.run_deploy("--write")[0])
        self.assertEqual(0, self.run_deploy("--write")[0])

        self.assertEqual(1, self.exclude().count("/.quenching"))
        self.assertEqual("*.log\n", (self.target / ".gitignore").read_text(encoding="utf-8"))
        status = self.git("status", "--porcelain", "--untracked-files=all", "--", ".quenching")
        self.assertEqual("A  .quenching/kept.md", status.strip())

    def test_a_target_that_already_ignores_it_gets_no_line(self):
        (self.target / ".gitignore").write_text(".quenching/\n", encoding="utf-8")

        self.assertEqual(0, self.run_deploy("--write")[0])

        self.assertNotIn("/.quenching", self.exclude())


if __name__ == "__main__":
    unittest.main()
