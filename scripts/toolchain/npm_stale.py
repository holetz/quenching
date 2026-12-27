"""Whether a package's `node_modules` holds what its `package-lock.json` locks.

`scripts/verify_repo.sh` asks before a step that reads `node_modules`: a red or a green over other
versions says nothing about the branch. Contents are compared, not file dates:
`node_modules/.package-lock.json` is what npm wrote at install, and a checkout rewrites the
lockfile's mtime without changing it. Stdlib only.

    python -m scripts.toolchain.npm_stale integrations/<package>

Exit 0 is not stale, exit 1 prints the first difference and the command that repairs it.
"""

from __future__ import annotations

import json
import pathlib
import sys


def _described(entry: dict) -> str:
    return "a link" if entry.get("link") else str(entry.get("version"))


def difference(package: pathlib.Path) -> str | None:
    """The first dependency whose installed entry differs from the locked one, or None."""
    try:
        installed = json.loads(
            (package / "node_modules" / ".package-lock.json").read_text(encoding="utf-8"))["packages"]
    except (OSError, ValueError, KeyError):
        return None
    locked = json.loads((package / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    # The "" entry is the package itself, which npm records only in `package-lock.json`.
    for path in sorted((locked.keys() | installed.keys()) - {""}):
        want, have = locked.get(path), installed.get(path)
        name = path.rpartition("node_modules/")[2]
        if have is None:
            # npm leaves out the optional packages of other platforms.
            if not (want.get("optional") or want.get("devOptional") or want.get("link")):
                return f"{name} is locked at {_described(want)} and not installed"
        elif want is None:
            return f"{name} is installed at {_described(have)} and not locked"
        elif want.get("version") != have.get("version"):
            return f"{name} is locked at {_described(want)} and installed at {_described(have)}"
    return None


def main(argv: list[str]) -> int:
    package = argv[0]
    found = difference(pathlib.Path(package))
    if found is None:
        return 0
    print(f"{package}/node_modules is stale: {found} (run `npm ci --prefix {package}`).")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
