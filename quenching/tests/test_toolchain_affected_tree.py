"""The selector assertions that read the real import graph, apart from the rest of its tests.

Any shipped module can change that graph, so `SWEEPS` adds this module to every change under
`assets/bin/`. Each `select` here reads the whole tree, which is seconds, not milliseconds: what it
derives from the files is built once per module run and shared by the cases.
"""

from __future__ import annotations

import functools
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import affected  # noqa: E402


def _once(function, key):
    """`function`, computed once per `key`; the tree does not change while this module runs."""
    seen = {}

    @functools.wraps(function)
    def cached(*args):
        found = key(*args)
        if found not in seen:
            seen[found] = function(*args)
        return seen[found]

    return cached


_PATCHERS: list = []


def setUpModule() -> None:
    for name, key in (("_Tests", lambda root: root),  # the parsed tests
                      ("_edges_of", lambda module, path, known: (module, path)),  # the import graph
                      ("_source_citations", lambda tree: tree)):
        patcher = mock.patch.object(affected, name, _once(getattr(affected, name), key))
        patcher.start()
        _PATCHERS.append(patcher)


def tearDownModule() -> None:
    # Not `addModuleCleanup`: pytest never runs it, and the memoized `_Tests` then reached every
    # later test of the worker, which read a changed file as it was before.
    while _PATCHERS:
        _PATCHERS.pop().stop()


class Selection(unittest.TestCase):
    def selected(self, *paths: str) -> affected.Selection:
        return affected.select(REPO_ROOT, files=list(paths))

    def test_a_mapped_source_selects_its_tests_alone(self):
        got = self.selected("quenching/assets/bin/quenching/git/audit.py")
        self.assertFalse(got.complete)
        self.assertIn("quenching/tests/test_git.py", got.tests)
        self.assertNotIn("quenching/tests/test_deploy.py", got.tests)

    def test_a_direct_import_adds_a_test_the_rule_does_not_name(self):
        got = self.selected("quenching/assets/bin/quenching/config/autonomy.py")
        self.assertFalse(got.complete)
        self.assertIn("quenching/tests/test_autonomy_config.py", got.tests)


class IndirectImports(unittest.TestCase):
    """A module reached by a test only through another module still selects that test."""

    PKG = "quenching/assets/bin/quenching"

    def test_a_module_imported_by_another_package_selects_the_tests_of_that_package(self):
        got = affected.select(REPO_ROOT, files=[f"{self.PKG}/session/worktrees.py"])
        self.assertFalse(got.complete)
        self.assertIn("quenching/tests/test_git.py", got.tests)


if __name__ == "__main__":
    unittest.main()
