"""What `/release` checks in its primary checkout before it spends the gate or writes a bump.

    python -m scripts.release_preflight packages        # before the gate
    python -m scripts.release_preflight bump <version>  # before `cq specs release <version>`

`packages` compares every `integrations/*/node_modules` with its lockfile and installs nothing.
`bump` releases `<version>` in a throwaway clone with no remote, and runs there the test files that
read the version: the gate runs before the bump and cannot see them fail. The checkout it is run
from is never written.

Exit 0 is clear, exit 1 is a finding to fix before releasing, exit 2 means it could not be told.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

from scripts.toolchain import affected, npm_stale
from scripts.toolchain.test import interpreter

_READS_VERSION = re.compile(r"\bVERSION\b|\bplugin_version\b")
_SESSION_ENV = ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "COPILOT_HOME",
                "QUENCHING_COPILOT_HOME")


def packages(root: pathlib.Path) -> int:
    stale = 0
    for lock in sorted(root.glob("integrations/*/package-lock.json")):
        package = lock.parent.relative_to(root).as_posix()
        found = npm_stale.difference(lock.parent)
        if found:
            stale = 1
            print(f"{package}/node_modules is stale: {found} (run `npm ci --prefix {package}`).")
    return stale


def version_tests(root: pathlib.Path) -> list[str]:
    """The test files that read the version, found by their source and by the selector's rule for
    `quenching/VERSION`: a written list would miss the next one."""
    folder = root / affected.TESTS_DIR
    found = {path for path in folder.glob("test_*.py")
             if _READS_VERSION.search(path.read_text(encoding="utf-8", errors="replace"))}
    for rule in affected.RULES:
        if rule.prefixes == ("quenching/VERSION",):
            for name in rule.tests:
                found.update(folder.glob(f"{name}.py"))
    return sorted(path.relative_to(root).as_posix() for path in found)


def _run(cwd: pathlib.Path, *argv: str) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key not in _SESSION_ENV}
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def _cannot(what: str, proc: subprocess.CompletedProcess) -> int:
    print(f"the bump was not rehearsed: {what}\n{proc.stdout}{proc.stderr}".rstrip())
    return 2


def _rehearse(root: pathlib.Path, clone: pathlib.Path, version: str) -> int:
    proc = _run(root, "git", "clone", "--quiet", str(root), str(clone))
    if proc.returncode:
        return _cannot("git could not clone the checkout", proc)
    # With no remote, nothing the release verb writes can travel back.
    proc = _run(clone, "git", "remote", "remove", "origin")
    if proc.returncode:
        return _cannot("the clone kept its remote to the checkout", proc)
    for key in ("user.name", "user.email"):
        value = _run(root, "git", "config", key).stdout.strip()
        if value:
            _run(clone, "git", "config", key, value)
    # The release accepts a tree dirty with the changelog entry alone, which the clone lacks.
    if (root / "CHANGELOG.md").is_file():
        shutil.copyfile(root / "CHANGELOG.md", clone / "CHANGELOG.md")
    python, xdist, _note = interpreter(root)
    proc = _run(clone, python, "quenching/assets/bin/cq", "specs", "release", version, "--json")
    if proc.returncode:
        return _cannot(f"`cq specs release {version}` refused in the clone", proc)
    tests = version_tests(clone)
    if not tests:
        return _cannot("no test reads the version", proc)
    print(f"{len(tests)} test files read the version; running them on the bump to {version}")
    proc = _run(clone, python, "-m", "pytest", "-q", "-rfE", *(["-n", "auto"] if xdist else []),
                *tests)
    print(proc.stdout.rstrip())
    if proc.returncode == 0:
        return 0
    red = [line for line in proc.stdout.splitlines() if line.startswith(("FAILED ", "ERROR "))]
    # A python with no pytest also exits 1: red is a run that names what failed.
    if proc.returncode != 1 or not red:
        return _cannot(f"pytest exited {proc.returncode} and named no red test", proc)
    print(f"\nthe bump to {version} turns these red; release nothing:", *red, sep="\n  ")
    return 1


def bump(root: pathlib.Path, version: str) -> int:
    with tempfile.TemporaryDirectory(prefix="release-rehearsal-",
                                     ignore_cleanup_errors=True) as folder:
        return _rehearse(root, pathlib.Path(folder) / "clone", version)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="release_preflight")
    checks = parser.add_subparsers(dest="check", required=True)
    checks.add_parser("packages")
    checks.add_parser("bump").add_argument("version")
    args = parser.parse_args(argv)
    root = pathlib.Path.cwd()
    return packages(root) if args.check == "packages" else bump(root, args.version)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
