"""Run `unittest.addModuleCleanup` callbacks under pytest, which by itself never calls them.

A hook, not a fixture: a fixture in the root conftest is `pf-fat-conftest`, and the suite imports
no third-party module.
"""

import unittest.case


def pytest_collectstart(collector):
    # A module node's `teardown` runs after its fixtures, so after `tearDownModule`, as in unittest.
    if type(collector).__name__ == "Module":
        collector.teardown = unittest.case.doModuleCleanups
