"""Load `_paths` before any test, and run `unittest.addModuleCleanup` callbacks under pytest, which
by itself never calls them.

A hook and an import, not a fixture: a fixture in the root conftest is `pf-fat-conftest`, and the
suite imports no third-party module.
"""

import unittest.case

import _paths  # noqa: F401 — the suite's isolation, before any test imports `quenching`


def pytest_collectstart(collector):
    # A module node's `teardown` runs after its fixtures, so after `tearDownModule`, as in unittest.
    if type(collector).__name__ == "Module":
        collector.teardown = unittest.case.doModuleCleanups
