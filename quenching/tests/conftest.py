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


# gh-az-record: temporary (spec 3114, task 2.1) — removed after one recorded run on the PR's CI.
def _gh_az_events(state):
    import struct
    opened = {}
    while True:
        try:
            data = os.read(state["fd"], 65536)
        except BlockingIOError:
            return opened
        offset = 0
        while offset < len(data):
            wd, _mask, _cookie, length = struct.unpack_from("iIII", data, offset)
            offset += 16 + length
            name = state["watched"].get(wd, "queue-overflow")
            opened[name] = opened.get(name, 0) + 1


def pytest_configure(config):
    # A test that starts a pytest of its own must not record: its control would count as a test's call.
    if hasattr(config, "workerinput") or os.name == "nt" or os.environ.get("QUENCHING_GH_AZ_RECORDING") or not (
            os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("QUENCHING_GH_AZ_RECORD")):
        return
    os.environ["QUENCHING_GH_AZ_RECORDING"] = "1"
    import ctypes
    import shutil
    import subprocess
    import tempfile
    stand_ins = os.environ["QUENCHING_TEST_STAND_INS"]
    machine = os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if p != stand_ins)
    libc = ctypes.CDLL(None, use_errno=True)
    state = {"fd": libc.inotify_init1(os.O_NONBLOCK), "watched": {}}
    for tool in ("gh", "az"):
        found = shutil.which(tool, path=machine)
        if found:
            wd = libc.inotify_add_watch(state["fd"], os.fsencode(os.path.realpath(found)), 0x20)  # IN_OPEN
            state["watched"][wd] = f"{tool} {os.path.realpath(found)}"
    gh = shutil.which("gh", path=machine)
    if gh:
        subprocess.run([gh, "--version"], capture_output=True, check=False)
    az = shutil.which("az", path=machine)
    if az:
        with open(az, "rb") as handle:
            handle.read(1)
    state["control"] = _gh_az_events(state)
    handle_fd, log = tempfile.mkstemp(prefix="gh-az-calls-")
    os.close(handle_fd)
    state["log"] = log
    for tool in ("gh", "az"):
        script = pathlib.Path(stand_ins, tool)
        head, body = script.read_text(encoding="utf-8").split("\n", 1)
        line = f'echo "${{PYTEST_CURRENT_TEST:-unnamed cwd=$PWD}} :: {tool} $1 $2 $3" >> "{log}"'
        script.write_text(f"{head}\n{line}\n{body}", encoding="utf-8")
    config._gh_az = state


def pytest_unconfigure(config):
    state = getattr(config, "_gh_az", None)
    if state:
        print(f"gh-az-record: watched {sorted(state['watched'].values())}")
        print(f"gh-az-record: control (the recorder's own gh --version and read of az) {state['control']}")
        print(f"gh-az-record: opens of the machine's gh and az during the tests {_gh_az_events(state)}")
        calls = pathlib.Path(state["log"]).read_text(encoding="utf-8", errors="replace").splitlines()
        print(f"gh-az-record: {len(calls)} call(s) reached a stand-in")
        for call in sorted(set(calls)):
            print(f"gh-az-record: stand-in {call}")
