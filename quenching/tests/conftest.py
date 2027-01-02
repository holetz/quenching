"""Load `_paths` before any test, and run `unittest.addModuleCleanup` callbacks under pytest, which
by itself never calls them.

On GitHub Actions the run also ends with the seconds of each test file, one line that
`scripts/toolchain/shard.py weigh` reads from the log to keep the split of the light gate balanced.

Hooks and an import, not a fixture: a fixture in the root conftest is `pf-fat-conftest`, and the
suite imports no third-party module.
"""

import json
import os
import pathlib
import unittest.case

import _paths  # noqa: F401 — the suite's isolation, before any test imports `quenching`
import _environment

_environment.watch()


def pytest_collectstart(collector):
    # A module node's `teardown` runs after its fixtures, so after `tearDownModule`, as in unittest.
    if type(collector).__name__ == "Module":
        collector.teardown = unittest.case.doModuleCleanups


def pytest_terminal_summary(terminalreporter):
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    seconds: dict[str, float] = {}
    for reports in terminalreporter.stats.values():
        for report in reports:
            # A test's own three reports only: a subtest's time is already inside its test's.
            if type(report).__name__ == "TestReport":
                stem = pathlib.PurePosixPath(report.nodeid.partition("::")[0]).stem
                seconds[stem] = seconds.get(stem, 0.0) + report.duration
    if seconds:
        rounded = {stem: round(value, 2) for stem, value in sorted(seconds.items())}
        terminalreporter.write_line("file durations: " + json.dumps(rounded, separators=(",", ":")))
