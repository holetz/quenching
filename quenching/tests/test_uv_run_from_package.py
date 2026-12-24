"""`uv run` from `quenching/` reaches the tests: the project is not installed and carries the dev group."""
import _paths  # noqa: F401
import tomllib
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def load(folder):
    return tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))


class UvRunFromPackageTest(unittest.TestCase):
    def test_uv_does_not_install_the_project(self):
        self.assertIs(False, load(PLUGIN)["tool"]["uv"]["package"])

    def test_the_dev_group_matches_the_root_one(self):
        self.assertEqual(load(PLUGIN.parent)["dependency-groups"]["dev"],
                         load(PLUGIN)["dependency-groups"]["dev"])

    def test_the_local_lock_stays_out_of_the_wheel(self):
        # The root .gitignore path does not reach hatchling, whose patterns start at this folder.
        self.assertIn("/uv.lock", load(PLUGIN)["tool"]["hatch"]["build"]["targets"]["wheel"]["exclude"])


if __name__ == "__main__":
    unittest.main()
