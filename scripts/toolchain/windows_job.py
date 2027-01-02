"""The focused tests of the Windows job: which they are, whether a diff selects one, and their run.

`FOCUSED` is the one place that says which tests are focused. `ci.yml` and `ci-develop.yml` run
them through `run`; `ci-develop.yml` starts its job only when `select` answers `run=true`.

Usage::

    python -m scripts.toolchain.windows_job select --base origin/develop
    python -m scripts.toolchain.windows_job run
"""

from __future__ import annotations

import argparse
import fnmatch
import pathlib
import subprocess
import sys

from scripts.toolchain import affected

# The Windows tool spawn, the search for a bare name, the session liveness, the junction fallback, the per-user setup, and the repository tooling
# the suite depends on (temp root, affected selector, runner, slot budget): the paths and locks they
# take are platform decisions. The cases that need pytest skip themselves, since the job installs
# no packages.
FOCUSED = (
    "test_windows_tools.py",
    "test_session_live.py",
    "test_windows_links.py",
    "test_windows_lines.py",
    "test_windows_bootstrap.py",
    "test_windows_bare_name.py",
    "test_toolchain_*.py",
)


def is_focused(test: str) -> bool:
    name = pathlib.PurePosixPath(test).name
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in FOCUSED)


def needed(selection: affected.Selection) -> list[str]:
    """Why the job runs for `selection`; empty when nothing selects it."""
    if selection.complete:
        return list(selection.reasons) or ["the selection is the whole suite"]
    return [test for test in selection.tests if is_focused(test)]


def select(root: pathlib.Path, base: str) -> list[str]:
    """`needed` for the diff against `base`; no base is a doubt, and a doubt runs the job."""
    if not base:
        return ["no base to diff against"]
    return needed(affected.select(root, base))


def run(root: pathlib.Path) -> int:
    """Each pattern under `unittest discover`, stopping at the first one that is not green.

    `unittest` on 3.11 exits 0 when a pattern matches no file, so a renamed test would leave the
    job green: a "Ran 0 tests" summary fails too.
    """
    for pattern in FOCUSED:
        print(f"== {pattern}", flush=True)
        empty = False
        with subprocess.Popen(
                [sys.executable, "-m", "unittest", "discover", "-s", affected.TESTS_DIR,
                 "-p", pattern],
                cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            # Bytes, so no line of a test depends on the console's code page.
            for line in proc.stdout:
                empty = empty or line.startswith(b"Ran 0 tests")
                sys.stdout.buffer.write(line)
                sys.stdout.flush()
        if proc.returncode or empty:
            why = "ran no test" if empty else f"exit {proc.returncode}"
            print(f"FAILED: {pattern}: {why}", flush=True)
            return proc.returncode or 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("select").add_argument("--base", required=True)
    commands.add_parser("run")
    args = parser.parse_args(argv)
    root = affected.import_root()
    if args.command == "run":
        return run(root)
    reasons = select(root, args.base)
    for reason in reasons[:20]:
        print(f"[windows] {reason}", file=sys.stderr)
    # The one line of stdout is the step's output (`>> "$GITHUB_OUTPUT"`).
    print(f"run={'true' if reasons else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
