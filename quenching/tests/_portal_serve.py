"""`serve` of `scripts/portal_round.py` over a light store, as a script of its own for the signal tests.

It never imports `_paths`: that module removes its run folder at exit, which would remove a store
`serve` left behind and hide the failure the tests look for. The environment it sets is inherited."""
from __future__ import annotations

import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from scripts import portal_round  # noqa: E402


def light_seed(base: pathlib.Path) -> tuple[pathlib.Path, dict]:
    """A store `serve` starts over, with no spec in it, for the tests that only signal the run: the full seed
    takes dozens of `cq` processes."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env |= {"XDG_CACHE_HOME": str(base / "cache"), "LOCALAPPDATA": str(base / "cache"),
            "QUENCHING_USER_CONFIG": str(base / "user.json")}
    project, origin = base / "project", base / "origin.git"
    portal_round._run(base, env, "git", "init", "--quiet", "--bare", str(origin))
    portal_round._run(base, env, "git", "clone", "--quiet", str(origin), str(project))
    (project / ".agents").mkdir()
    portal_round._configure(project, "en")
    return project, env


if __name__ == "__main__":
    portal_round.seed = light_seed
    sys.exit(portal_round.main())
