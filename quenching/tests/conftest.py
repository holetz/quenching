"""Keep the person's user layer out of the suite, and run `unittest.addModuleCleanup` callbacks
under pytest, which by itself never calls them.

A hook and a module-level assignment, not a fixture: a fixture in the root conftest is
`pf-fat-conftest`, and the suite imports no third-party module.
"""

import os
import unittest.case

# A path under the null device cannot exist: no test reads `~/.config/quenching/config.json`, and
# child processes inherit it. A test that needs a user layer patches its own.
os.environ["QUENCHING_USER_CONFIG"] = os.path.join(os.devnull, "no-user-config.json")


def pytest_collectstart(collector):
    # A module node's `teardown` runs after its fixtures, so after `tearDownModule`, as in unittest.
    if type(collector).__name__ == "Module":
        collector.teardown = unittest.case.doModuleCleanups
