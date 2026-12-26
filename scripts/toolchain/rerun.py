"""What a red suite leaves behind: the tests that failed, their first output, and the command that
reruns only them.

The gate loads this plugin with `QUENCHING_RED_RECORD` set, so a red run writes that record. Nothing
here reruns anything, and nothing turns the gate green: a person runs the printed command, and the
same plugin names each recorded test that now passes as intermittent. The rerun reads the record and
never writes it, so the first output stays.

    python -m scripts.toolchain.rerun <record>    # print the command the record asks for
"""
from __future__ import annotations

import json
import os
import pathlib
import shlex
import sys

import pytest

RECORD_ENV = "QUENCHING_RED_RECORD"
RECORD = ".quenching/coverage/red-tests.json"    # where the gate writes it, from the root
# The selectors the gate itself unsets, and its one timezone: the rerun sees what the gate saw.
PREFIX = ("env -u OPENCODE_SESSION_ID -u CLAUDE_CODE_SESSION_ID -u COPILOT_HOME "
          "-u QUENCHING_COPILOT_HOME TZ=UTC uv run python -m pytest -p scripts.toolchain.rerun -q")


def command(tests) -> str:
    return " ".join([PREFIX, *(shlex.quote(test) for test in tests)])


def covers(recorded: str, nodeid: str) -> bool:
    """A recorded file that did not even collect is answered by the tests in it."""
    return nodeid == recorded or nodeid.startswith(recorded + "::")


class Results:
    def __init__(self, write_to: str | None, root: pathlib.Path):
        self.write_to, self.root = write_to, root
        self.passed: set[str] = set()
        self.failed: dict[str, str] = {}

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.failed.setdefault(report.nodeid, report.longreprtext)
        elif report.passed and report.when == "call":
            self.passed.add(report.nodeid)

    def pytest_collectreport(self, report):
        if report.failed:
            self.failed.setdefault(report.nodeid, report.longreprtext)

    def pytest_sessionfinish(self, session):
        if not self.write_to:
            return
        record = pathlib.Path(self.write_to)
        record.unlink(missing_ok=True)
        if self.failed:
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_text(json.dumps({"tests": self.failed}, indent=1), encoding="utf-8")

    def pytest_terminal_summary(self, terminalreporter):
        if self.write_to:
            return
        for test in recorded(self.root / RECORD):
            if any(covers(test, nodeid) for nodeid in self.failed):
                terminalreporter.write_line(f"still red: {test}")
            elif any(covers(test, nodeid) for nodeid in self.passed):
                terminalreporter.write_line(
                    f"intermittent: {test} — failed in the red gate and passes now; the gate stays red")


def recorded(record: pathlib.Path) -> list[str]:
    try:
        return list(json.loads(record.read_text(encoding="utf-8"))["tests"])
    except (OSError, ValueError, KeyError):
        return []


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    if hasattr(config, "workerinput"):    # xdist: the controller receives every report
        os.environ.pop(RECORD_ENV, None)
        return
    # Taken out of the environment, so a pytest that a test starts never writes over the gate's.
    config.pluginmanager.register(Results(os.environ.pop(RECORD_ENV, None), config.rootpath))


def main(argv: list[str]) -> int:
    record = pathlib.Path(argv[0])
    tests = recorded(record)
    if tests:
        print(f"\nRerun only the {len(tests)} failed test(s); it does not turn this gate green. "
              f"A test that passes there is intermittent. First output: {record}\n  {command(tests)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
