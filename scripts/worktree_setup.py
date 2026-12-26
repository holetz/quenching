"""This repository's `shared.worktreeSetup`: `uv sync --frozen`, unless `.venv` is a link.

An adopted worktree links `.venv` to the primary checkout's (`shared.regenerablePaths`), where a
sync would rewrite the primary environment. Python and not a shell test, so it holds under `cmd`.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys


def is_linked(venv: pathlib.Path) -> bool:
    """A symlink, or a Windows junction, which `islink` does not report."""
    return os.path.lexists(venv) and os.path.realpath(venv) != os.path.join(
        os.path.realpath(venv.parent), venv.name)


def main(root: pathlib.Path) -> int:
    venv = root / ".venv"
    if is_linked(venv):
        print(f"worktree setup: {venv} is a link, sync skipped", file=sys.stderr)
        return 0
    return subprocess.call(["uv", "sync", "--frozen"], cwd=root)


if __name__ == "__main__":
    sys.exit(main(pathlib.Path.cwd()))
